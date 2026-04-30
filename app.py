"""
WealthDrive — Open Access edition.

No authentication. Single shared database. Root URL serves the dashboard
directly. All Vehicle / WorkLog / OdometerReading / Setting rows are
global (no user_id).

Original auth-protected version is in your git history if you ever want
to put it back.
"""

from flask import Flask, request, jsonify, send_from_directory, render_template, send_file, url_for
from flask_sqlalchemy import SQLAlchemy
try:
    from flask_cors import CORS
except ImportError:
    CORS = None
from werkzeug.utils import secure_filename
from werkzeug.middleware.proxy_fix import ProxyFix
from datetime import datetime, date, timedelta
import os
import shutil
import io
from fpdf import FPDF
try:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
except ImportError:
    openpyxl = None

# Load .env if present
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass


# ---------------------------------------------------------------------------
# App & Config
# ---------------------------------------------------------------------------
app = Flask(__name__, static_folder='.', static_url_path='')

# ProxyFix for Render's HTTPS load balancer
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

# SECRET_KEY only used by Flask's flash() / session() — kept defensive
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'open-access-no-auth')

def _resolve_database_url():
    url = os.environ.get('DATABASE_URL', '').strip()
    if not url:
        return 'sqlite:///' + os.path.join(os.getcwd(), 'gm_tracker.db')
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    return url

app.config['SQLALCHEMY_DATABASE_URI'] = _resolve_database_url()
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {'pool_pre_ping': True, 'pool_recycle': 280}

db = SQLAlchemy(app)
if CORS:
    CORS(app)

UPLOAD_FOLDER = 'receipt_storage'
REPORT_FOLDER = 'reports'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(REPORT_FOLDER, exist_ok=True)


# ---------------------------------------------------------------------------
# Models — all tables are GLOBAL (no user_id)
# ---------------------------------------------------------------------------

class Vehicle(db.Model):
    PRIMARY_USES   = ('Uber', 'Hauling', 'Commute')
    TAX_CATEGORIES = ('Schedule C - Business', 'W-2 Commute')

    id                    = db.Column(db.Integer, primary_key=True)
    nickname              = db.Column(db.String(80),  nullable=False)
    make                  = db.Column(db.String(80),  nullable=False)
    model                 = db.Column(db.String(80),  nullable=False)
    year                  = db.Column(db.Integer,     nullable=False)
    engine_type           = db.Column(db.String(80),  default='')
    oil_specification     = db.Column(db.String(80),  default='')
    primary_use           = db.Column(db.String(20),  default='Uber')
    tax_category          = db.Column(db.String(40),  default='Schedule C - Business')
    mileage_threshold     = db.Column(db.Float,       default=5000.0)
    last_service_mileage  = db.Column(db.Float,       default=0.0)
    is_active             = db.Column(db.Boolean,     default=False, nullable=False)
    created_at            = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    def to_dict(self):
        return {
            'id':                   self.id,
            'nickname':             self.nickname,
            'vehicle_nickname':     self.nickname,
            'make':                 self.make,
            'model':                self.model,
            'year':                 self.year,
            'engine_type':          self.engine_type or '',
            'oil_specification':    self.oil_specification or '',
            'oil_type_required':    self.oil_specification or '',
            'primary_use':          self.primary_use or 'Uber',
            'tax_category':         self.tax_category or 'Schedule C - Business',
            'mileage_threshold':    self.mileage_threshold or 5000.0,
            'last_service_mileage': self.last_service_mileage or 0,
            'is_active':            bool(self.is_active),
        }


class WorkLog(db.Model):
    id                  = db.Column(db.Integer, primary_key=True)
    timestamp           = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    app                 = db.Column(db.String(50))
    start_miles         = db.Column(db.Float, default=0.0)
    end_miles           = db.Column(db.Float, default=0.0)
    earnings            = db.Column(db.Float, default=0.0)
    gas_cost            = db.Column(db.Float, default=0.0)
    maintenance         = db.Column(db.Float, default=0.0)
    net                 = db.Column(db.Float, default=0.0)
    deduction           = db.Column(db.Float, default=0.0)
    duration            = db.Column(db.Float, default=0.0)
    receipt_file        = db.Column(db.String(255), default='no_receipt.jpg')
    receipt_type        = db.Column(db.String(20),  default='GAS')
    maintenance_details = db.Column(db.Text, default='')
    notes               = db.Column(db.Text, default='')

    def to_dict(self):
        return {
            'id': self.id,
            'date': self.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
            'app': self.app, 'startMiles': self.start_miles, 'endMiles': self.end_miles,
            'earnings': self.earnings, 'gas': self.gas_cost,
            'maintenance': self.maintenance, 'net': self.net, 'deduction': self.deduction,
            'image_filename': self.receipt_file, 'duration': self.duration,
            'receipt_type': self.receipt_type, 'maintenance_details': self.maintenance_details,
            'notes': self.notes,
        }


class OdometerReading(db.Model):
    id                       = db.Column(db.Integer, primary_key=True)
    reading_date             = db.Column(db.Date, nullable=False, unique=True, index=True)
    reading_mi               = db.Column(db.Float, nullable=False)
    expected_mi              = db.Column(db.Float, nullable=True)
    logged_miles_since_prev  = db.Column(db.Float, nullable=True)
    discrepancy_mi           = db.Column(db.Float, nullable=True)
    is_baseline              = db.Column(db.Boolean, default=False, nullable=False)
    explanation              = db.Column(db.Text, default='')
    notes                    = db.Column(db.Text, default='')
    created_at               = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    def to_dict(self):
        return {
            'id': self.id,
            'date': self.reading_date.strftime('%Y-%m-%d'),
            'reading_mi': self.reading_mi, 'expected_mi': self.expected_mi,
            'logged_miles_since_prev': self.logged_miles_since_prev,
            'discrepancy_mi': self.discrepancy_mi, 'is_baseline': self.is_baseline,
            'explanation': self.explanation or '', 'notes': self.notes or '',
        }


class Setting(db.Model):
    """Global key/value config. Replaces per-user UserSetting."""
    id    = db.Column(db.Integer, primary_key=True)
    key   = db.Column(db.String(80), nullable=False, unique=True)
    value = db.Column(db.Text)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
DISCREPANCY_THRESHOLD_MI = 1.0

def _logged_miles_between(start_date, end_date):
    start_dt = datetime.combine(start_date, datetime.min.time()) + timedelta(microseconds=1)
    end_dt   = datetime.combine(end_date,   datetime.max.time())
    logs = WorkLog.query.filter(WorkLog.timestamp > start_dt, WorkLog.timestamp <= end_dt).all()
    return float(sum((l.end_miles or 0) - (l.start_miles or 0) for l in logs))

def _get_active_vehicle():
    return Vehicle.query.filter_by(is_active=True).first() or Vehicle.query.order_by(Vehicle.created_at.asc()).first()


# ---------------------------------------------------------------------------
# Auth-stub routes (frontend still calls these — return open-access success)
# ---------------------------------------------------------------------------
@app.route('/get-user-status')
def get_user_status():
    return jsonify({
        'logged_in': True, 'username': 'Driver',
        'savings_percent': 40.0, 'tax_deduction_rate': 0.67,
        'open_access': True,
    })

@app.route('/login', methods=['POST'])
def login_stub():
    return jsonify({'status': 'success', 'message': 'Open access — no login needed.', 'redirect': '/'}), 200

@app.route('/logout', methods=['POST'])
def logout_stub():
    return jsonify({'status': 'success', 'message': 'Open access — no logout needed.'}), 200

@app.route('/register', methods=['POST'])
def register_stub():
    return jsonify({'status': 'success', 'message': 'Open access — no registration needed.'}), 200


# ---------------------------------------------------------------------------
# Settings (global)
# ---------------------------------------------------------------------------
@app.route('/get-settings')
def get_settings():
    return jsonify({s.key: s.value for s in Setting.query.all()})

@app.route('/save-settings', methods=['POST'])
def save_settings():
    try:
        payload = request.get_json(silent=True) or {}
        for key, value in payload.items():
            row = Setting.query.filter_by(key=key).first()
            if row:
                row.value = str(value)
            else:
                db.session.add(Setting(key=key, value=str(value)))
        db.session.commit()
        return jsonify({'status': 'success'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


# ---------------------------------------------------------------------------
# Daily Audit
# ---------------------------------------------------------------------------
@app.route('/odometer/today')
def odometer_today():
    today = date.today()
    today_row = OdometerReading.query.filter_by(reading_date=today).first()
    previous = (OdometerReading.query
                .filter(OdometerReading.reading_date < today)
                .order_by(OdometerReading.reading_date.desc()).first())
    v = _get_active_vehicle()
    profile = (f"{v.year} {v.make} {v.model} — {v.engine_type}".strip(' —') if v else '')
    return jsonify({
        'vehicle_profile': profile,
        'today': today.strftime('%Y-%m-%d'),
        'today_reading': today_row.to_dict() if today_row else None,
        'previous_reading': previous.to_dict() if previous else None,
        'needs_check_in': today_row is None,
    })

@app.route('/odometer/check-in', methods=['POST'])
def odometer_check_in():
    try:
        data = request.get_json(silent=True) or {}
        try: reading = float(data.get('reading_mi'))
        except (TypeError, ValueError):
            return jsonify({'status': 'error', 'message': 'reading_mi must be a number.'}), 400
        if reading < 0:
            return jsonify({'status': 'error', 'message': 'Negative odometer reading.'}), 400

        notes = (data.get('notes') or '').strip()
        force_base = bool(data.get('is_baseline'))
        today = date.today()

        previous = (OdometerReading.query
                    .filter(OdometerReading.reading_date < today)
                    .order_by(OdometerReading.reading_date.desc()).first())

        is_baseline = force_base or previous is None
        if is_baseline:
            expected = logged_miles = discrepancy = None
        else:
            logged_miles = _logged_miles_between(previous.reading_date, today)
            expected = float(previous.reading_mi) + logged_miles
            discrepancy = reading - expected

        existing = OdometerReading.query.filter_by(reading_date=today).first()
        if existing:
            existing.reading_mi = reading; existing.expected_mi = expected
            existing.logged_miles_since_prev = logged_miles
            existing.discrepancy_mi = discrepancy; existing.is_baseline = is_baseline
            existing.notes = notes
            row = existing
        else:
            row = OdometerReading(reading_date=today, reading_mi=reading,
                expected_mi=expected, logged_miles_since_prev=logged_miles,
                discrepancy_mi=discrepancy, is_baseline=is_baseline, notes=notes)
            db.session.add(row)
        db.session.commit()
        return jsonify({'status': 'success', 'reading': row.to_dict(),
            'flagged': bool(discrepancy is not None and abs(discrepancy) >= DISCREPANCY_THRESHOLD_MI),
            'threshold': DISCREPANCY_THRESHOLD_MI}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/odometer/log')
def odometer_log():
    rows = OdometerReading.query.order_by(OdometerReading.reading_date.desc()).all()
    v = _get_active_vehicle()
    profile = (f"{v.year} {v.make} {v.model} — {v.engine_type}".strip(' —') if v else '')
    return jsonify({'vehicle_profile': profile, 'threshold': DISCREPANCY_THRESHOLD_MI,
                    'rows': [r.to_dict() for r in rows]})

@app.route('/odometer/explain/<int:row_id>', methods=['POST'])
def odometer_explain(row_id):
    try:
        row = OdometerReading.query.get(row_id)
        if not row:
            return jsonify({'status': 'error', 'message': 'Row not found.'}), 404
        data = request.get_json(silent=True) or {}
        row.explanation = (data.get('explanation') or '').strip()
        db.session.commit()
        return jsonify({'status': 'success', 'reading': row.to_dict()}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/odometer/reset-baseline', methods=['POST'])
def odometer_reset_baseline():
    try:
        data = request.get_json(silent=True) or {}
        try: reading = float(data.get('reading_mi'))
        except (TypeError, ValueError):
            return jsonify({'status': 'error', 'message': 'reading_mi must be a number.'}), 400
        OdometerReading.query.delete()
        db.session.add(OdometerReading(reading_date=date.today(), reading_mi=reading,
            is_baseline=True, notes=(data.get('notes') or 'Baseline reset').strip()))
        db.session.commit()
        return jsonify({'status': 'success', 'message': f'Baseline set to {reading:.0f} mi.'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500

def _audit_rows_for_export():
    return OdometerReading.query.order_by(OdometerReading.reading_date.asc()).all()

@app.route('/odometer/export.pdf')
def odometer_export_pdf():
    rows = _audit_rows_for_export()
    v = _get_active_vehicle()
    profile = (f"{v.year} {v.make} {v.model} — {v.engine_type}".strip(' —') if v else '(not set)')

    pdf = FPDF(orientation='L', unit='mm', format='Letter')
    pdf.add_page()
    pdf.set_font('Arial', 'B', 16)
    pdf.cell(0, 10, 'WEALTHDRIVE - DAILY ODOMETER AUDIT', ln=True, align='C')
    pdf.set_font('Arial', '', 10)
    pdf.cell(0, 6, f"Vehicle:   {profile}", ln=True)
    pdf.cell(0, 6, f"Generated: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", ln=True)
    pdf.cell(0, 6, f"Discrepancy threshold: >= {DISCREPANCY_THRESHOLD_MI:.0f} mi flagged in red", ln=True)
    pdf.ln(4)
    headers = ['Date', 'Reading (mi)', 'Expected (mi)', 'Logged (mi)', 'Discrepancy', 'Type', 'Notes / Explanation']
    widths  = [25, 30, 30, 25, 30, 22, 80]
    pdf.set_font('Arial', 'B', 10); pdf.set_fill_color(220, 220, 220)
    for h, w in zip(headers, widths):
        pdf.cell(w, 8, h, border=1, align='C', fill=True)
    pdf.ln()
    pdf.set_font('Arial', '', 9)
    for r in rows:
        flagged = (r.discrepancy_mi is not None and abs(r.discrepancy_mi) >= DISCREPANCY_THRESHOLD_MI)
        pdf.set_text_color(178, 0, 30) if flagged else pdf.set_text_color(0, 0, 0)
        cells = [r.reading_date.strftime('%Y-%m-%d'),
                 f"{r.reading_mi:,.0f}",
                 f"{r.expected_mi:,.1f}" if r.expected_mi is not None else '-',
                 f"{r.logged_miles_since_prev:,.1f}" if r.logged_miles_since_prev is not None else '-',
                 f"{r.discrepancy_mi:+,.1f}" if r.discrepancy_mi is not None else '-',
                 'BASELINE' if r.is_baseline else ('FLAGGED' if flagged else 'OK'),
                 (r.explanation or r.notes or '')[:55]]
        for c, w in zip(cells, widths):
            pdf.cell(w, 7, c, border=1)
        pdf.ln()
    pdf.set_text_color(0, 0, 0); pdf.ln(8)
    pdf.set_font('Arial', 'I', 8)
    pdf.cell(0, 5, 'Signature: _______________________________________     Date: _______________', ln=True)
    out = pdf.output(dest='S')
    if isinstance(out, str): out = out.encode('latin-1')
    return send_file(io.BytesIO(out), mimetype='application/pdf', as_attachment=True,
                     download_name=f"odometer_audit_{date.today().isoformat()}.pdf")

@app.route('/odometer/export.xlsx')
def odometer_export_xlsx():
    if openpyxl is None:
        return jsonify({'status': 'error', 'message': 'openpyxl not installed.'}), 503
    rows = _audit_rows_for_export()
    v = _get_active_vehicle()
    profile = (f"{v.year} {v.make} {v.model} — {v.engine_type}".strip(' —') if v else '(not set)')
    wb = openpyxl.Workbook(); ws = wb.active; ws.title = 'Audit Log'
    bold = Font(bold=True)
    red_fill = PatternFill('solid', fgColor='FFC7CE')
    green_fill = PatternFill('solid', fgColor='C6EFCE')
    grey_fill = PatternFill('solid', fgColor='D9D9D9')
    border = Border(*([Side(style='thin', color='999999')]*4))
    ws['A1'] = 'WealthDrive - Daily Odometer Audit'; ws['A1'].font = Font(bold=True, size=14)
    ws['A2'] = 'Vehicle';        ws['B2'] = profile; ws['A2'].font = bold
    ws['A3'] = 'Generated';      ws['B3'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S'); ws['A3'].font = bold
    ws['A4'] = 'Threshold (mi)'; ws['B4'] = DISCREPANCY_THRESHOLD_MI; ws['A4'].font = bold
    headers = ['Date', 'Reading (mi)', 'Expected (mi)', 'Logged (mi)',
               'Discrepancy (mi)', 'Type', 'Notes', 'Explanation']
    for col, h in enumerate(headers, start=1):
        cell = ws.cell(row=6, column=col, value=h)
        cell.font = bold; cell.fill = grey_fill; cell.border = border
        cell.alignment = Alignment(horizontal='center')
    for i, r in enumerate(rows, start=7):
        flagged = (r.discrepancy_mi is not None and abs(r.discrepancy_mi) >= DISCREPANCY_THRESHOLD_MI)
        kind = 'BASELINE' if r.is_baseline else ('FLAGGED' if flagged else 'OK')
        vals = [r.reading_date, r.reading_mi, r.expected_mi, r.logged_miles_since_prev,
                r.discrepancy_mi, kind, r.notes or '', r.explanation or '']
        for col, v_ in enumerate(vals, start=1):
            ws.cell(row=i, column=col, value=v_).border = border
        fill = red_fill if flagged else (green_fill if not r.is_baseline else None)
        if fill:
            for col in range(1, 9):
                ws.cell(row=i, column=col).fill = fill
    for col, w in enumerate([12, 14, 14, 14, 18, 12, 32, 32], start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = w
    out = io.BytesIO(); wb.save(out); out.seek(0)
    return send_file(out, mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                     as_attachment=True, download_name=f"odometer_audit_{date.today().isoformat()}.xlsx")


# ---------------------------------------------------------------------------
# Vehicle Fleet
# ---------------------------------------------------------------------------
@app.route('/get-vehicles')
def get_vehicles():
    rows = Vehicle.query.order_by(Vehicle.created_at.asc()).all()
    active = next((v for v in rows if v.is_active), None) or (rows[0] if rows else None)
    return jsonify({
        'active_vehicle_id': active.id if active else None,
        'vehicles': [v.to_dict() for v in rows],
    })

@app.route('/add-vehicle', methods=['POST'])
def add_vehicle_api():
    try:
        data = request.get_json(silent=True) or {}
        nickname = (data.get('vehicle_nickname') or data.get('nickname') or '').strip()
        make  = (data.get('make')  or '').strip()
        model = (data.get('model') or '').strip()
        try:    year = int(data.get('year'))
        except (TypeError, ValueError):
            return jsonify({'status': 'error', 'message': 'Year must be a number.'}), 400
        if not nickname or not make or not model:
            return jsonify({'status': 'error', 'message': 'Nickname, make, model, year are required.'}), 400

        primary_use = (data.get('primary_use') or 'Uber').strip()
        if primary_use not in Vehicle.PRIMARY_USES: primary_use = 'Uber'
        tax_category = (data.get('tax_category') or 'Schedule C - Business').strip()
        if tax_category not in Vehicle.TAX_CATEGORIES: tax_category = 'Schedule C - Business'
        try: last_service_mileage = float(data.get('last_service_mileage') or 0)
        except: last_service_mileage = 0.0
        try: mileage_threshold = float(data.get('mileage_threshold') or 5000)
        except: mileage_threshold = 5000.0
        if mileage_threshold <= 0: mileage_threshold = 5000.0

        is_first = Vehicle.query.count() == 0
        v = Vehicle(
            nickname=nickname, make=make, model=model, year=year,
            engine_type=(data.get('engine_type') or '').strip(),
            oil_specification=(data.get('oil_type_required') or data.get('oil_specification') or '').strip(),
            primary_use=primary_use, tax_category=tax_category,
            mileage_threshold=mileage_threshold, last_service_mileage=last_service_mileage,
            is_active=is_first,
        )
        db.session.add(v); db.session.commit()
        return jsonify({'status': 'success', 'vehicle': v.to_dict()}), 201
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/delete-vehicle/<int:vehicle_id>', methods=['POST'])
def delete_vehicle(vehicle_id):
    try:
        v = Vehicle.query.get(vehicle_id)
        if not v: return jsonify({'status': 'error', 'message': 'Not found.'}), 404
        was_active = v.is_active
        db.session.delete(v); db.session.flush()
        if was_active:
            r = Vehicle.query.order_by(Vehicle.created_at.asc()).first()
            if r: r.is_active = True
        db.session.commit()
        return jsonify({'status': 'success'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/set-active-vehicle/<int:vehicle_id>', methods=['POST'])
def set_active_vehicle(vehicle_id):
    try:
        target = Vehicle.query.get(vehicle_id)
        if not target: return jsonify({'status': 'error', 'message': 'Not found.'}), 404
        Vehicle.query.update({Vehicle.is_active: False})
        target.is_active = True
        db.session.commit()
        return jsonify({'status': 'success', 'active_vehicle_id': target.id}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/add-vehicle', methods=['GET'])
def add_vehicle_page():
    return render_template('add_vehicle.html')


# ---------------------------------------------------------------------------
# Work logs (global)
# ---------------------------------------------------------------------------
@app.route('/upload', methods=['POST'])
@app.route('/save-session', methods=['POST'])
def upload_data():
    try:
        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        file = request.files.get('receipt') or request.files.get('receipt_image')
        receipt_filename = 'no_receipt.jpg'
        receipt_type = request.form.get('receipt_type', 'gas').upper()
        if file and file.filename:
            app_name = request.form.get('app', 'unknown')
            clean_app = app_name.replace(' ', '_').replace('/', '-')
            prefix = 'GAS' if receipt_type == 'GAS' else 'MAINTENANCE'
            filename = secure_filename(
                f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{clean_app}.jpg")
            file.save(os.path.join(UPLOAD_FOLDER, filename))
            receipt_filename = filename
        log = WorkLog(
            app=request.form.get('app'),
            start_miles=float(request.form.get('startMiles') or 0),
            end_miles=float(request.form.get('endMiles') or 0),
            earnings=float(request.form.get('earnings') or 0),
            gas_cost=float(request.form.get('gas') or 0),
            maintenance=float(request.form.get('maintenance', 0)),
            net=float(request.form.get('net') or 0),
            deduction=float(request.form.get('deduction', 0)),
            duration=float(request.form.get('duration', 0)),
            receipt_file=receipt_filename, receipt_type=receipt_type,
            maintenance_details=request.form.get('maintenance_details', ''),
            notes=request.form.get('notes', ''),
        )
        db.session.add(log); db.session.commit()
        return jsonify({'status': 'success', 'id': log.id, 'file': receipt_filename}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/upload-receipt', methods=['POST'])
def upload_receipt_only():
    try:
        file = request.files.get('receipt') or request.files.get('receipt_image')
        if not file or not file.filename:
            return jsonify({'message': 'No file provided'}), 400
        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        receipt_type = request.form.get('receipt_type', 'gas').upper()
        app_name = request.form.get('app', 'unknown')
        clean_app = app_name.replace(' ', '_').replace('/', '-')
        prefix = 'GAS' if receipt_type == 'GAS' else 'MAINTENANCE'
        filename = secure_filename(
            f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{clean_app}.jpg")
        file.save(os.path.join(UPLOAD_FOLDER, filename))
        return jsonify({'message': 'Saved', 'file': filename}), 200
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/get-logs')
def get_logs():
    logs = WorkLog.query.order_by(WorkLog.timestamp.desc()).all()
    return jsonify([l.to_dict() for l in logs])

@app.route('/delete-log', methods=['POST'])
def delete_log():
    try:
        data = request.get_json(silent=True) or {}
        log = WorkLog.query.get(data.get('id'))
        if not log: return jsonify({'status': 'error', 'message': 'Not found.'}), 404
        if log.receipt_file and log.receipt_file != 'no_receipt.jpg':
            p = os.path.join(UPLOAD_FOLDER, log.receipt_file)
            if os.path.exists(p): os.remove(p)
        db.session.delete(log); db.session.commit()
        return jsonify({'status': 'success'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/edit-log', methods=['POST'])
def edit_log():
    try:
        data = request.get_json(silent=True) or {}
        log = WorkLog.query.get(data.get('id'))
        if not log: return jsonify({'status': 'error', 'message': 'Not found.'}), 404
        u = data.get('log', {})
        log.app = u.get('app', log.app)
        log.start_miles = float(u.get('startMiles', log.start_miles))
        log.end_miles   = float(u.get('endMiles', log.end_miles))
        log.earnings    = float(u.get('earnings', log.earnings))
        log.gas_cost    = float(u.get('gas', log.gas_cost))
        log.maintenance = float(u.get('maintenance', log.maintenance))
        log.net         = float(u.get('net', log.net))
        log.deduction   = float(u.get('deduction', log.deduction))
        log.duration    = float(u.get('duration', log.duration))
        log.receipt_file        = u.get('image_filename', log.receipt_file)
        log.receipt_type        = u.get('receipt_type', log.receipt_type)
        log.maintenance_details = u.get('maintenance_details', log.maintenance_details)
        log.notes               = u.get('notes', log.notes)
        db.session.commit()
        return jsonify({'status': 'success'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/reset-data', methods=['POST'])
def reset_data():
    try:
        WorkLog.query.delete()
        Setting.query.delete()
        OdometerReading.query.delete()
        db.session.commit()
        if os.path.exists(UPLOAD_FOLDER):
            shutil.rmtree(UPLOAD_FOLDER)
        os.makedirs(UPLOAD_FOLDER, exist_ok=True)
        return jsonify({'status': 'success', 'message': 'All data reset.'})
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


# ---------------------------------------------------------------------------
# Static / receipts / reports
# ---------------------------------------------------------------------------
@app.route('/static/receipt_storage/<path:filename>')
@app.route('/receipt_storage/<path:filename>')
def get_receipt_static(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)

def generate_trip_report(trip_data):
    pdf = FPDF(); pdf.add_page()
    pdf.set_font('Arial', 'B', 16)
    pdf.cell(200, 10, txt='WEALTHDRIVE - OFFICIAL TRIP REPORT', ln=True, align='C')
    pdf.set_font('Arial', size=12)
    pdf.cell(200, 10, txt=f"Generated on: {datetime.now().strftime('%Y-%m-%d %H:%M')}", ln=True, align='C')
    pdf.ln(10)
    pdf.cell(200, 10, txt=f"App: {trip_data.get('app', 'Unknown')}", ln=True)
    pdf.cell(200, 10, txt=f"Gross Income: ${trip_data['earnings']}", ln=True)
    pdf.cell(200, 10, txt=f"Miles Driven: {trip_data['miles']}", ln=True)
    pdf.cell(200, 10, txt=f"Net Profit: ${trip_data['net_profit']}", ln=True)
    pdf.cell(200, 10, txt=f"Wealth Builder (40%): ${trip_data['wealth_stash']}", ln=True)
    filename = f"WealthDrive_{datetime.now().strftime('%Y-%m-%d_%H-%M')}.pdf"
    pdf.output(os.path.join(REPORT_FOLDER, filename))
    return filename

@app.route('/generate-report', methods=['POST'])
def generate_report():
    try:
        data = request.get_json(silent=True)
        if not data: return jsonify({'status': 'error', 'message': 'No data.'}), 400
        return jsonify({'status': 'success', 'filename': generate_trip_report(data)})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/reports/<path:filename>')
def get_report(filename):
    return send_from_directory(REPORT_FOLDER, filename)

@app.route('/get_gas_prices')
def get_gas_prices():
    return jsonify({'cheapest': 3.15, 'average': 3.45, 'station': 'Costco - Mason, OH'})


# ---------------------------------------------------------------------------
# Front door — straight to dashboard, no login.
# First-run users with no vehicles get the Add Vehicle page.
# ---------------------------------------------------------------------------
@app.route('/')
def index():
    if Vehicle.query.count() == 0:
        return render_template('add_vehicle.html')
    return render_template('index.html')


# ---------------------------------------------------------------------------
# Boot-time schema bootstrap
# ---------------------------------------------------------------------------
try:
    with app.app_context():
        db.create_all()
        print('[boot] db.create_all() ok — tables present.')
except Exception as _e:
    print(f'[boot] db.create_all() failed: {_e}')


if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=True)
