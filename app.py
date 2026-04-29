from flask import Flask, request, jsonify, send_from_directory, render_template, send_file, url_for
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin, LoginManager, login_user, logout_user, login_required, current_user
try:
    from flask_cors import CORS
except ImportError:
    CORS = None
try:
    from flask_mail import Mail, Message
except ImportError:
    Mail = None
    Message = None
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from werkzeug.utils import secure_filename
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix
from datetime import datetime, date, timedelta
import os
import shutil
import json
import io
from fpdf import FPDF
try:
    import openpyxl
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
except ImportError:
    openpyxl = None  # /odometer/export.xlsx will return 503 until installed

# Load environment variables from a .env file in the project root (if present)
# BEFORE we read any os.environ.get(...) values below.
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    # python-dotenv isn't installed — fall back to OS env vars only.
    # Install with:  pip install python-dotenv
    pass

# ---------------------------------------------------------------------------
# App & Config
# ---------------------------------------------------------------------------
app = Flask(__name__, static_folder='.', static_url_path='')

# Render (and any reverse proxy) terminates HTTPS at the load balancer and
# forwards to us via plain HTTP. Without ProxyFix, url_for(_external=True)
# would generate http:// links even though the user is on https://. Trust:
#   - X-Forwarded-Proto (1 hop)  -> drives request.scheme so links are https
#   - X-Forwarded-Host  (1 hop)  -> drives request.host so links use our domain
app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

# SECRET_KEY is loaded from the environment (set in .env or your OS).
# Never hardcode this value in source code.
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'dev-only-fallback-do-not-use-in-production')

# ---------------------------------------------------------------------------
# Database URL
# ---------------------------------------------------------------------------
# Render injects DATABASE_URL for managed Postgres. We also normalize the
# legacy "postgres://" prefix to "postgresql://" — SQLAlchemy 1.4+ requires
# the longer form. Local dev falls back to a SQLite file in the project root.
def _resolve_database_url():
    url = os.environ.get('DATABASE_URL', '').strip()
    if not url:
        return 'sqlite:///' + os.path.join(os.getcwd(), 'gm_tracker.db')
    if url.startswith('postgres://'):
        url = 'postgresql://' + url[len('postgres://'):]
    return url

app.config['SQLALCHEMY_DATABASE_URI'] = _resolve_database_url()
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
# Recycle connections proactively — managed Postgres providers often kill
# idle connections after ~5 min, which causes "server closed the connection"
# errors on the next query if we don't pre-empt them.
app.config['SQLALCHEMY_ENGINE_OPTIONS'] = {
    'pool_pre_ping': True,
    'pool_recycle':  280,
}

# ---------------------------------------------------------------------------
# Mail (Gmail SMTP by default — override via .env)
# ---------------------------------------------------------------------------
# To use Gmail you need a Google App Password (NOT your regular password):
#     https://myaccount.google.com/apppasswords
app.config['MAIL_SERVER']         = os.environ.get('MAIL_SERVER', 'smtp.gmail.com')
app.config['MAIL_PORT']           = int(os.environ.get('MAIL_PORT', 587))
app.config['MAIL_USE_TLS']        = os.environ.get('MAIL_USE_TLS', 'true').lower() == 'true'
app.config['MAIL_USE_SSL']        = os.environ.get('MAIL_USE_SSL', 'false').lower() == 'true'
app.config['MAIL_USERNAME']       = os.environ.get('MAIL_USERNAME')
app.config['MAIL_PASSWORD']       = os.environ.get('MAIL_PASSWORD')
app.config['MAIL_DEFAULT_SENDER'] = os.environ.get('MAIL_DEFAULT_SENDER',
                                                   app.config['MAIL_USERNAME'])

# Public base URL used to build reset-password links emailed to users
app.config['APP_BASE_URL'] = os.environ.get('APP_BASE_URL', 'http://localhost:5000')

# How long a reset token is valid (seconds)
RESET_TOKEN_MAX_AGE = 3600  # 1 hour

db = SQLAlchemy(app)

mail = Mail(app) if Mail else None

# itsdangerous serializer for password-reset tokens. Tied to SECRET_KEY,
# so rotating the key invalidates every outstanding token.
reset_serializer = URLSafeTimedSerializer(app.config['SECRET_KEY'],
                                          salt='password-reset')

login_manager = LoginManager(app)
login_manager.login_view = 'index'

if CORS:
    CORS(app)

# ---------------------------------------------------------------------------
# File storage folders (receipts still stored on disk)
# ---------------------------------------------------------------------------
UPLOAD_FOLDER = 'receipt_storage'
REPORT_FOLDER = 'reports'
os.makedirs(UPLOAD_FOLDER, exist_ok=True)
os.makedirs(REPORT_FOLDER, exist_ok=True)


# ---------------------------------------------------------------------------
# Models
# ---------------------------------------------------------------------------

class User(UserMixin, db.Model):
    """One row per registered user. Passwords are hashed with Werkzeug."""
    id             = db.Column(db.Integer, primary_key=True)
    username       = db.Column(db.String(80), unique=True, nullable=False)
    # Nullable so legacy accounts without an email still load. Required at
    # registration time for new users so they can use Forgot Password.
    email          = db.Column(db.String(255), unique=True, nullable=True)
    password       = db.Column(db.String(255), nullable=False)
    savings_percent = db.Column(db.Float, default=40.0)
    # Free-text vehicle description used in Daily Audit reports
    # (e.g. "2018 RAM 1500 - 5.7L V8 HEMI").
    vehicle_profile = db.Column(db.String(255), nullable=True)
    # Odometer reading at the start of the audit window — usually the
    # dealer-disclosed mileage on the day of purchase. Used as the anchor
    # for tampering analysis.
    odometer_baseline = db.Column(db.Float, nullable=True)
    # Truck odometer reading at the most recent oil change. Doubles as the
    # "ground truth" anchor when you want to reset mileage to a known value.
    last_oil_change = db.Column(db.Float, nullable=True)
    # IRS standard mileage rate used to compute the Potential Return widget.
    # 2024 = $0.67/mi, 2025 = $0.70/mi. The user can override in Settings.
    tax_deduction_rate = db.Column(db.Float, default=0.67, nullable=False)
    # Currently-selected vehicle for dashboard widgets (Watchdog, oil spec,
    # tax calc). NULL means "no vehicle yet — redirect to /add-vehicle".
    active_vehicle_id = db.Column(db.Integer, db.ForeignKey('vehicle.id'),
                                  nullable=True)

    # Relationships – back-references let us do user.logs and user.settings
    logs     = db.relationship('WorkLog',     backref='user', lazy=True, cascade='all, delete-orphan')
    settings = db.relationship('UserSetting', backref='user', lazy=True, cascade='all, delete-orphan')
    vehicles = db.relationship('Vehicle',     backref='user', lazy=True,
                               cascade='all, delete-orphan',
                               foreign_keys='Vehicle.user_id')


class WorkLog(db.Model):
    """
    One row per gig session. Replaces the per-user CSV files.
    All dollar amounts stored as Float. Miles stored as Float.
    """
    id                  = db.Column(db.Integer,  primary_key=True)
    user_id             = db.Column(db.Integer,  db.ForeignKey('user.id'), nullable=False)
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
        """Serialize to the same JSON shape the frontend already expects."""
        return {
            'id':                  self.id,
            'date':                self.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
            'app':                 self.app,
            'startMiles':          self.start_miles,
            'endMiles':            self.end_miles,
            'earnings':            self.earnings,
            'gas':                 self.gas_cost,
            'maintenance':         self.maintenance,
            'net':                 self.net,
            'deduction':           self.deduction,
            'image_filename':      self.receipt_file,
            'duration':            self.duration,
            'receipt_type':        self.receipt_type,
            'maintenance_details': self.maintenance_details,
            'notes':               self.notes,
        }


class Vehicle(db.Model):
    """
    One row per truck/car a user has registered. The user picks an
    'active' one (User.active_vehicle_id) for the dashboard widgets.

    Memory-Bank field aliases (exposed in to_dict for clarity):
      nickname          <-> vehicle_nickname
      oil_specification <-> oil_type_required
    """
    PRIMARY_USES   = ('Uber', 'Hauling', 'Commute')
    TAX_CATEGORIES = ('Schedule C - Business', 'W-2 Commute')

    id                    = db.Column(db.Integer, primary_key=True)
    user_id               = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    nickname              = db.Column(db.String(80),  nullable=False)   # "vehicle_nickname"
    make                  = db.Column(db.String(80),  nullable=False)
    model                 = db.Column(db.String(80),  nullable=False)
    year                  = db.Column(db.Integer,     nullable=False)
    engine_type           = db.Column(db.String(80),  default='')
    oil_specification     = db.Column(db.String(80),  default='')       # "oil_type_required"
    primary_use           = db.Column(db.String(20),  default='Uber')   # Uber / Hauling / Commute
    last_service_mileage  = db.Column(db.Float,       default=0.0)
    # NEW: tax filing classification. Drives the Potential Return calc —
    # only "Schedule C - Business" miles are counted toward the deduction.
    tax_category          = db.Column(db.String(40),  default='Schedule C - Business')
    # NEW: per-vehicle override for the Maintenance Watchdog "red alert"
    # mileage. When milesSinceLastService crosses this, the bar trips red.
    mileage_threshold     = db.Column(db.Float,       default=5000.0)
    created_at            = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    def to_dict(self):
        return {
            'id':                   self.id,
            'nickname':             self.nickname,
            'vehicle_nickname':     self.nickname,                 # alias
            'make':                 self.make,
            'model':                self.model,
            'year':                 self.year,
            'engine_type':          self.engine_type or '',
            'oil_specification':    self.oil_specification or '',
            'oil_type_required':    self.oil_specification or '',  # alias
            'primary_use':          self.primary_use or 'Uber',
            'tax_category':         self.tax_category or 'Schedule C - Business',
            'mileage_threshold':    self.mileage_threshold or 5000.0,
            'last_service_mileage': self.last_service_mileage or 0,
        }


class OdometerReading(db.Model):
    """
    Daily audit log. One row per (user, date). The first row a user enters
    is marked is_baseline=True and has no expected/discrepancy values —
    everything after that chains off the previous reading + any work-log
    miles driven between the two dates.

    discrepancy_mi > 0  -> truck moved more than the user logged (red flag)
    discrepancy_mi < 0  -> reading is lower than expected (rollback?)
    discrepancy_mi = 0  -> matches; everything accounted for
    """
    id                     = db.Column(db.Integer, primary_key=True)
    user_id                = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    reading_date           = db.Column(db.Date,    nullable=False, index=True)
    reading_mi             = db.Column(db.Float,   nullable=False)
    expected_mi            = db.Column(db.Float,   nullable=True)
    logged_miles_since_prev = db.Column(db.Float,  nullable=True)
    discrepancy_mi         = db.Column(db.Float,   nullable=True)
    is_baseline            = db.Column(db.Boolean, default=False, nullable=False)
    explanation            = db.Column(db.Text,    default='')   # user-added note for explained gaps
    notes                  = db.Column(db.Text,    default='')
    created_at             = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        db.UniqueConstraint('user_id', 'reading_date', name='uq_user_reading_date'),
    )

    def to_dict(self):
        return {
            'id':                       self.id,
            'date':                     self.reading_date.strftime('%Y-%m-%d'),
            'reading_mi':               self.reading_mi,
            'expected_mi':              self.expected_mi,
            'logged_miles_since_prev':  self.logged_miles_since_prev,
            'discrepancy_mi':           self.discrepancy_mi,
            'is_baseline':              self.is_baseline,
            'explanation':              self.explanation or '',
            'notes':                    self.notes or '',
        }


class UserSetting(db.Model):
    """
    Key-value store for per-user settings. Replaces the per-user JSON files.
    The unique constraint on (user_id, key) means we can upsert safely.
    """
    id      = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    key     = db.Column(db.String(80),  nullable=False)
    value   = db.Column(db.Text)

    __table_args__ = (db.UniqueConstraint('user_id', 'key', name='uq_user_setting'),)


# ---------------------------------------------------------------------------
# Flask-Login user loader
# ---------------------------------------------------------------------------
@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


# ---------------------------------------------------------------------------
# Helper – upload folder per user
# ---------------------------------------------------------------------------
def get_user_upload_folder():
    path = os.path.join(UPLOAD_FOLDER, str(current_user.id))
    os.makedirs(path, exist_ok=True)
    return path


# ---------------------------------------------------------------------------
# Auth routes  (Sign-up / Login / Logout / Status)
# ---------------------------------------------------------------------------

@app.route('/register', methods=['POST'])
def register():
    """
    Create a new user account.
    Expects JSON: { "username": "...", "password": "..." }
    Returns 201 on success, 400 if username taken or fields missing.
    """
    try:
        data     = request.get_json(silent=True) or {}
        username = data.get('username', '').strip()
        email    = data.get('email', '').strip().lower()
        password = data.get('password', '')

        if not username or not password or not email:
            return jsonify({'status': 'error', 'message': 'Username, email, and password are required.'}), 400

        if '@' not in email or '.' not in email:
            return jsonify({'status': 'error', 'message': 'Please enter a valid email address.'}), 400

        if len(password) < 8:
            return jsonify({'status': 'error', 'message': 'Password must be at least 8 characters.'}), 400

        if User.query.filter_by(username=username).first():
            return jsonify({'status': 'error', 'message': 'That username is already taken.'}), 400

        if User.query.filter_by(email=email).first():
            return jsonify({'status': 'error', 'message': 'That email is already registered.'}), 400

        new_user = User(
            username=username,
            email=email,
            password=generate_password_hash(password)
        )
        db.session.add(new_user)
        db.session.commit()

        return jsonify({'status': 'success', 'message': 'Account created! You can now log in.'}), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/login', methods=['POST'])
def login():
    """
    Log in an existing user.
    Expects JSON: { "username": "...", "password": "..." }
    Returns the user's savings_percent so the frontend can apply the 60/40 split immediately.
    """
    try:
        data     = request.get_json(silent=True) or {}
        username = data.get('username', '').strip()
        password = data.get('password', '')

        user = User.query.filter_by(username=username).first()

        if not user or not check_password_hash(user.password, password):
            return jsonify({'status': 'error', 'message': 'Invalid username or password.'}), 401

        login_user(user, remember=data.get('remember', False))

        has_vehicle = Vehicle.query.filter_by(user_id=user.id).first() is not None

        return jsonify({
            'status':   'success',
            'message':  f'Welcome back, {user.username}!',
            'redirect': '/add-vehicle' if not has_vehicle else '/',
            'user': {
                'id':                 user.id,
                'username':           user.username,
                'savings_percent':    user.savings_percent,
                'tax_deduction_rate': user.tax_deduction_rate,
                'has_vehicle':        has_vehicle,
            }
        }), 200

    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/logout', methods=['POST'])
@login_required
def logout():
    logout_user()
    return jsonify({'status': 'success', 'message': 'Logged out successfully.'}), 200


@app.route('/get-user-status')
def get_user_status():
    """Lets the frontend check whether a session is active on page load."""
    if current_user.is_authenticated:
        return jsonify({
            'logged_in':       True,
            'username':        current_user.username,
            'savings_percent': current_user.savings_percent,
        })
    return jsonify({'logged_in': False})


# ---------------------------------------------------------------------------
# Password reset flow  (uses itsdangerous tokens + Flask-Mail)
# ---------------------------------------------------------------------------

def _send_reset_email(user, token):
    """
    Send the password-reset email. If Flask-Mail isn't installed or SMTP
    isn't configured, fall back to printing the link in the server log so
    you can still test the flow in dev.

    The reset URL is built via Flask's url_for(_external=True), which
    respects the active request's host AND scheme. ProxyFix (configured
    on app.wsgi_app) ensures Render's X-Forwarded-Proto header is honored,
    so the link comes out as https://gm-tracker.onrender.com/... rather
    than http://. CLI scripts (no request context) fall back to APP_BASE_URL.
    """
    try:
        reset_url = url_for('reset_password', token=token, _external=True)
    except RuntimeError:
        # No request context — fall back to the configured base URL.
        base = app.config['APP_BASE_URL'].rstrip('/')
        reset_url = f"{base}/reset-password/{token}"

    body = (
        f"Hi {user.username},\n\n"
        f"Someone (hopefully you) requested a password reset for your "
        f"WealthDrive account.\n\n"
        f"Click the link below to set a new password. It expires in "
        f"{RESET_TOKEN_MAX_AGE // 60} minutes.\n\n"
        f"{reset_url}\n\n"
        f"If you didn't request this, you can safely ignore this email — "
        f"your password will stay the same.\n\n"
        f"— WealthDrive"
    )

    smtp_ready = mail and app.config.get('MAIL_USERNAME') and app.config.get('MAIL_PASSWORD')

    if not smtp_ready:
        # Dev fallback: log to console so the developer can copy the link.
        print('\n' + '=' * 60)
        print('  PASSWORD RESET (dev mode — no SMTP configured)')
        print(f"  to:    {user.email}")
        print(f"  user:  {user.username}")
        print(f"  link:  {reset_url}")
        print('=' * 60 + '\n')
        return

    msg = Message(
        subject='Reset your WealthDrive password',
        recipients=[user.email],
        body=body,
    )
    mail.send(msg)


@app.route('/forgot-password', methods=['POST'])
def forgot_password():
    """
    Kick off a password reset.
    Expects JSON: { "email": "..." }
    Always returns 200 with the same generic message — never reveal whether
    an email is registered (prevents account enumeration).
    """
    GENERIC = {
        'status':  'success',
        'message': "If that email is registered, we've sent a reset link.",
    }
    try:
        data  = request.get_json(silent=True) or {}
        email = data.get('email', '').strip().lower()

        if not email:
            return jsonify({'status': 'error', 'message': 'Email is required.'}), 400

        user = User.query.filter_by(email=email).first()
        if user:
            token = reset_serializer.dumps(user.email)
            try:
                _send_reset_email(user, token)
            except Exception as send_err:
                # Log the real error server-side, but keep the response generic.
                print(f"[forgot-password] mail send failed: {send_err}")

        return jsonify(GENERIC), 200

    except Exception as e:
        # Even on unexpected errors keep the response generic externally.
        print(f"[forgot-password] error: {e}")
        return jsonify(GENERIC), 200


@app.route('/reset-password/<token>', methods=['GET', 'POST'])
def reset_password(token):
    """
    GET  -> renders reset_password.html (with the token embedded).
    POST -> validates the token + new password, updates the user.
    """
    # Validate the token (same logic for both methods)
    try:
        email = reset_serializer.loads(token, max_age=RESET_TOKEN_MAX_AGE)
    except SignatureExpired:
        if request.method == 'GET':
            return render_template('reset_password.html',
                                   token=token, error='This reset link has expired. Please request a new one.')
        return jsonify({'status': 'error', 'message': 'This reset link has expired.'}), 400
    except BadSignature:
        if request.method == 'GET':
            return render_template('reset_password.html',
                                   token=token, error='This reset link is invalid.')
        return jsonify({'status': 'error', 'message': 'Invalid reset link.'}), 400

    user = User.query.filter_by(email=email).first()
    if not user:
        if request.method == 'GET':
            return render_template('reset_password.html',
                                   token=token, error='Account not found.')
        return jsonify({'status': 'error', 'message': 'Account not found.'}), 404

    if request.method == 'GET':
        return render_template('reset_password.html', token=token, error=None)

    # --- POST: actually change the password ---
    try:
        data        = request.get_json(silent=True) or {}
        new_pw      = data.get('password', '')
        confirm_pw  = data.get('confirm_password', new_pw)

        if not new_pw or len(new_pw) < 8:
            return jsonify({'status': 'error', 'message': 'Password must be at least 8 characters.'}), 400
        if new_pw != confirm_pw:
            return jsonify({'status': 'error', 'message': 'Passwords do not match.'}), 400

        user.password = generate_password_hash(new_pw)
        db.session.commit()

        return jsonify({'status': 'success',
                        'message': 'Password updated! You can now sign in.'}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


# ---------------------------------------------------------------------------
# Daily Audit  (odometer integrity tracking)
# ---------------------------------------------------------------------------
DISCREPANCY_THRESHOLD_MI = 1.0  # any gap >= 1 mi is flagged

def _logged_miles_between(user_id, start_date, end_date):
    """
    Sum (end_miles - start_miles) for all WorkLogs whose timestamp date
    is in (start_date, end_date]. Excludes start_date itself so the
    previous reading day's miles aren't double-counted.
    """
    start_dt = datetime.combine(start_date, datetime.min.time()) + timedelta(microseconds=1)
    end_dt   = datetime.combine(end_date,   datetime.max.time())
    logs = (
        WorkLog.query
        .filter(WorkLog.user_id == user_id)
        .filter(WorkLog.timestamp > start_dt)
        .filter(WorkLog.timestamp <= end_dt)
        .all()
    )
    return float(sum((l.end_miles or 0) - (l.start_miles or 0) for l in logs))


@app.route('/odometer/today', methods=['GET'])
@login_required
def odometer_today():
    """
    Returns:
      {
        "vehicle_profile": "...",
        "today": "YYYY-MM-DD",
        "today_reading": <existing row or null>,
        "previous_reading": <most recent prior row or null>,
        "needs_check_in": bool
      }
    """
    today = date.today()
    today_row = (OdometerReading.query
                 .filter_by(user_id=current_user.id, reading_date=today)
                 .first())
    previous = (OdometerReading.query
                .filter(OdometerReading.user_id == current_user.id,
                        OdometerReading.reading_date < today)
                .order_by(OdometerReading.reading_date.desc())
                .first())
    return jsonify({
        'vehicle_profile':  current_user.vehicle_profile or '',
        'today':            today.strftime('%Y-%m-%d'),
        'today_reading':    today_row.to_dict() if today_row else None,
        'previous_reading': previous.to_dict()  if previous  else None,
        'needs_check_in':   today_row is None,
    })


@app.route('/odometer/check-in', methods=['POST'])
@login_required
def odometer_check_in():
    """
    Submit today's odometer reading.
    Body: { "reading_mi": <float>, "notes": "...", "is_baseline": bool? }
    Computes expected_mi and discrepancy_mi against the previous reading.
    Re-submitting on the same day overwrites the row (no duplicates).
    """
    try:
        data = request.get_json(silent=True) or {}
        try:
            reading = float(data.get('reading_mi'))
        except (TypeError, ValueError):
            return jsonify({'status': 'error', 'message': 'reading_mi must be a number.'}), 400
        if reading < 0:
            return jsonify({'status': 'error', 'message': 'Odometer reading cannot be negative.'}), 400

        notes        = (data.get('notes') or '').strip()
        force_base   = bool(data.get('is_baseline'))
        today        = date.today()

        previous = (OdometerReading.query
                    .filter(OdometerReading.user_id == current_user.id,
                            OdometerReading.reading_date < today)
                    .order_by(OdometerReading.reading_date.desc())
                    .first())

        is_baseline = force_base or previous is None
        if is_baseline:
            expected     = None
            logged_miles = None
            discrepancy  = None
        else:
            logged_miles = _logged_miles_between(
                current_user.id, previous.reading_date, today
            )
            expected    = float(previous.reading_mi) + logged_miles
            discrepancy = reading - expected

        existing = (OdometerReading.query
                    .filter_by(user_id=current_user.id, reading_date=today)
                    .first())
        if existing:
            existing.reading_mi              = reading
            existing.expected_mi             = expected
            existing.logged_miles_since_prev = logged_miles
            existing.discrepancy_mi          = discrepancy
            existing.is_baseline             = is_baseline
            existing.notes                   = notes
            row = existing
        else:
            row = OdometerReading(
                user_id                 = current_user.id,
                reading_date            = today,
                reading_mi              = reading,
                expected_mi             = expected,
                logged_miles_since_prev = logged_miles,
                discrepancy_mi          = discrepancy,
                is_baseline             = is_baseline,
                notes                   = notes,
            )
            db.session.add(row)

        db.session.commit()

        return jsonify({
            'status':    'success',
            'reading':   row.to_dict(),
            'flagged':   bool(discrepancy is not None and abs(discrepancy) >= DISCREPANCY_THRESHOLD_MI),
            'threshold': DISCREPANCY_THRESHOLD_MI,
        }), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/odometer/log', methods=['GET'])
@login_required
def odometer_log():
    """All audit rows for the current user, newest first."""
    rows = (OdometerReading.query
            .filter_by(user_id=current_user.id)
            .order_by(OdometerReading.reading_date.desc())
            .all())
    return jsonify({
        'vehicle_profile': current_user.vehicle_profile or '',
        'threshold':       DISCREPANCY_THRESHOLD_MI,
        'rows':            [r.to_dict() for r in rows],
    })


@app.route('/odometer/explain/<int:row_id>', methods=['POST'])
@login_required
def odometer_explain(row_id):
    """Add or update a free-text explanation for a flagged row."""
    try:
        row = OdometerReading.query.filter_by(id=row_id, user_id=current_user.id).first()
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
@login_required
def odometer_reset_baseline():
    """
    Hard reset: wipe every existing reading and insert a single baseline row
    for today at the supplied reading_mi. Use this when you have ground-truth
    odometer evidence and want to start audit-from-now.

    Body: { "reading_mi": <float>, "notes": "..." }
    """
    try:
        data = request.get_json(silent=True) or {}
        try:
            reading = float(data.get('reading_mi'))
        except (TypeError, ValueError):
            return jsonify({'status': 'error', 'message': 'reading_mi must be a number.'}), 400

        OdometerReading.query.filter_by(user_id=current_user.id).delete()
        db.session.add(OdometerReading(
            user_id      = current_user.id,
            reading_date = date.today(),
            reading_mi   = reading,
            is_baseline  = True,
            notes        = (data.get('notes') or 'Baseline reset').strip(),
        ))
        db.session.commit()
        return jsonify({'status': 'success', 'message': f'Baseline set to {reading:.0f} mi.'}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


def _audit_rows_for_export(user):
    rows = (OdometerReading.query
            .filter_by(user_id=user.id)
            .order_by(OdometerReading.reading_date.asc())
            .all())
    return rows


@app.route('/odometer/export.pdf', methods=['GET'])
@login_required
def odometer_export_pdf():
    """Court/dealer-ready PDF of the audit log."""
    rows = _audit_rows_for_export(current_user)

    pdf = FPDF(orientation='L', unit='mm', format='Letter')
    pdf.add_page()
    pdf.set_font('Arial', 'B', 16)
    pdf.cell(0, 10, 'WEALTHDRIVE - DAILY ODOMETER AUDIT', ln=True, align='C')

    pdf.set_font('Arial', '', 10)
    pdf.cell(0, 6, f"Account:          {current_user.username} ({current_user.email or '-'})", ln=True)
    pdf.cell(0, 6, f"Vehicle profile:  {current_user.vehicle_profile or '(not set)'}", ln=True)
    pdf.cell(0, 6, f"Generated:        {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}", ln=True)
    pdf.cell(0, 6, f"Discrepancy threshold: >= {DISCREPANCY_THRESHOLD_MI:.0f} mi flagged in red", ln=True)
    pdf.ln(4)

    headers = ['Date', 'Reading (mi)', 'Expected (mi)', 'Logged (mi)', 'Discrepancy', 'Type', 'Notes / Explanation']
    widths  = [25, 30, 30, 25, 30, 22, 75]

    pdf.set_font('Arial', 'B', 10)
    pdf.set_fill_color(220, 220, 220)
    for h, w in zip(headers, widths):
        pdf.cell(w, 8, h, border=1, align='C', fill=True)
    pdf.ln()

    pdf.set_font('Arial', '', 9)
    for r in rows:
        flagged = (r.discrepancy_mi is not None and abs(r.discrepancy_mi) >= DISCREPANCY_THRESHOLD_MI)
        if flagged:
            pdf.set_text_color(178, 0, 30)   # red
        else:
            pdf.set_text_color(0, 0, 0)


        cells = [
            r.reading_date.strftime('%Y-%m-%d'),
            f"{r.reading_mi:,.0f}",
            f"{r.expected_mi:,.1f}" if r.expected_mi is not None else '-',
            f"{r.logged_miles_since_prev:,.1f}" if r.logged_miles_since_prev is not None else '-',
            f"{r.discrepancy_mi:+,.1f}" if r.discrepancy_mi is not None else '-',
            'BASELINE' if r.is_baseline else ('FLAGGED' if flagged else 'OK'),
            (r.explanation or r.notes or '')[:50],
        ]
        for c, w in zip(cells, widths):
            pdf.cell(w, 7, c, border=1)
        pdf.ln()

    pdf.set_text_color(0, 0, 0)
    pdf.ln(8)
    pdf.set_font('Arial', 'I', 8)
    pdf.cell(0, 5, 'Signature: _______________________________________     Date: _______________', ln=True)

    out = pdf.output(dest='S')
    if isinstance(out, str):
        out = out.encode('latin-1')
    return send_file(io.BytesIO(out),
                     mimetype='application/pdf',
                     as_attachment=True,
                     download_name=f"odometer_audit_{date.today().isoformat()}.pdf")


@app.route('/odometer/export.xlsx', methods=['GET'])
@login_required
def odometer_export_xlsx():
    """Editable Excel of the audit log."""
    if openpyxl is None:
        return jsonify({'status': 'error',
                        'message': 'openpyxl is not installed. Run: pip install openpyxl'}), 503

    rows = _audit_rows_for_export(current_user)
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Audit Log'

    bold = Font(bold=True)
    red_fill   = PatternFill('solid', fgColor='FFC7CE')
    green_fill = PatternFill('solid', fgColor='C6EFCE')
    grey_fill  = PatternFill('solid', fgColor='D9D9D9')
    border = Border(*([Side(style='thin', color='999999')] * 4))

    ws['A1'] = 'WealthDrive - Daily Odometer Audit'
    ws['A1'].font = Font(bold=True, size=14)
    ws['A2'] = 'Account';        ws['B2'] = f"{current_user.username} ({current_user.email or '-'})"
    ws['A3'] = 'Vehicle';        ws['B3'] = current_user.vehicle_profile or '(not set)'
    ws['A4'] = 'Generated';      ws['B4'] = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
    ws['A5'] = 'Threshold (mi)'; ws['B5'] = DISCREPANCY_THRESHOLD_MI
    for cell in ('A2', 'A3', 'A4', 'A5'):
        ws[cell].font = bold

    headers = ['Date', 'Reading (mi)', 'Expected (mi)', 'Logged (mi)',
               'Discrepancy (mi)', 'Type', 'Notes', 'Explanation']
    header_row = 7
    for col, h in enumerate(headers, start=1):
        cell = ws.cell(row=header_row, column=col, value=h)
        cell.font = bold
        cell.fill = grey_fill
        cell.border = border
        cell.alignment = Alignment(horizontal='center')

    for i, r in enumerate(rows, start=header_row + 1):
        flagged = (r.discrepancy_mi is not None and abs(r.discrepancy_mi) >= DISCREPANCY_THRESHOLD_MI)
        kind = 'BASELINE' if r.is_baseline else ('FLAGGED' if flagged else 'OK')

        ws.cell(row=i, column=1, value=r.reading_date)
        ws.cell(row=i, column=2, value=r.reading_mi)
        ws.cell(row=i, column=3, value=r.expected_mi)
        ws.cell(row=i, column=4, value=r.logged_miles_since_prev)
        ws.cell(row=i, column=5, value=r.discrepancy_mi)
        ws.cell(row=i, column=6, value=kind)
        ws.cell(row=i, column=7, value=r.notes or '')
        ws.cell(row=i, column=8, value=r.explanation or '')

        fill = red_fill if flagged else (green_fill if not r.is_baseline else None)
        for col in range(1, 9):
            cell = ws.cell(row=i, column=col)
            cell.border = border
            if fill is not None:
                cell.fill = fill

    for col, w in enumerate([12, 14, 14, 14, 18, 12, 32, 32], start=1):
        ws.column_dimensions[openpyxl.utils.get_column_letter(col)].width = w

    out = io.BytesIO()
    wb.save(out)
    out.seek(0)
    return send_file(out,
                     mimetype='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
                     as_attachment=True,
                     download_name=f"odometer_audit_{date.today().isoformat()}.xlsx")


@app.route('/vehicle-profile', methods=['POST'])
@login_required
def update_vehicle_profile():
    """Allow the user to set/edit their vehicle profile string."""
    try:
        data = request.get_json(silent=True) or {}
        profile = (data.get('vehicle_profile') or '').strip()
        current_user.vehicle_profile = profile
        db.session.commit()
        return jsonify({'status': 'success', 'vehicle_profile': profile}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


# ---------------------------------------------------------------------------
# Vehicle Fleet (multi-vehicle CRUD)
# ---------------------------------------------------------------------------

@app.route('/get-vehicles', methods=['GET'])
@login_required
def get_vehicles():
    """All vehicles owned by the current user, plus which one is active."""
    rows = (Vehicle.query
            .filter_by(user_id=current_user.id)
            .order_by(Vehicle.created_at.asc())
            .all())
    return jsonify({
        'active_vehicle_id': current_user.active_vehicle_id,
        'vehicles':          [v.to_dict() for v in rows],
    })


@app.route('/add-vehicle', methods=['POST'])
@login_required
def add_vehicle_api():
    """
    Create a new vehicle. If this is the user's first one, it's automatically
    set as the active vehicle.
    Body: { nickname, make, model, year, engine_type?, oil_specification?,
            primary_use?, last_service_mileage? }
    """
    try:
        data = request.get_json(silent=True) or {}
        nickname = (data.get('nickname') or '').strip()
        make     = (data.get('make')     or '').strip()
        model    = (data.get('model')    or '').strip()
        year_raw = data.get('year')

        if not nickname or not make or not model or not year_raw:
            return jsonify({'status': 'error',
                            'message': 'Nickname, make, model, and year are required.'}), 400
        try:
            year = int(year_raw)
        except (TypeError, ValueError):
            return jsonify({'status': 'error', 'message': 'Year must be a number.'}), 400
        if year < 1900 or year > datetime.utcnow().year + 2:
            return jsonify({'status': 'error', 'message': 'Year is out of range.'}), 400

        primary_use = (data.get('primary_use') or 'Uber').strip()
        if primary_use not in Vehicle.PRIMARY_USES:
            primary_use = 'Uber'

        # tax_category drives whether miles count toward the Potential Return
        tax_category = (data.get('tax_category') or 'Schedule C - Business').strip()
        if tax_category not in Vehicle.TAX_CATEGORIES:
            tax_category = 'Schedule C - Business'

        try:
            last_service_mileage = float(data.get('last_service_mileage') or 0)
        except (TypeError, ValueError):
            last_service_mileage = 0.0

        try:
            mileage_threshold = float(data.get('mileage_threshold') or 5000)
        except (TypeError, ValueError):
            mileage_threshold = 5000.0
        if mileage_threshold <= 0:
            mileage_threshold = 5000.0

        # Accept both the new "memory-bank" names and the existing column names
        nickname_in       = (data.get('vehicle_nickname') or data.get('nickname') or '').strip() or nickname
        oil_specification = (data.get('oil_type_required') or data.get('oil_specification') or '').strip()

        v = Vehicle(
            user_id              = current_user.id,
            nickname             = nickname_in,
            make                 = make,
            model                = model,
            year                 = year,
            engine_type          = (data.get('engine_type') or '').strip(),
            oil_specification    = oil_specification,
            primary_use          = primary_use,
            tax_category         = tax_category,
            mileage_threshold    = mileage_threshold,
            last_service_mileage = last_service_mileage,
        )
        db.session.add(v)
        db.session.commit()  # flush so v.id is populated

        # First vehicle? Make it active automatically.
        if current_user.active_vehicle_id is None:
            current_user.active_vehicle_id = v.id
            db.session.commit()

        return jsonify({'status': 'success', 'vehicle': v.to_dict()}), 201

    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/delete-vehicle/<int:vehicle_id>', methods=['POST'])
@login_required
def delete_vehicle(vehicle_id):
    """Delete a vehicle. If it was the active one, pick another or clear."""
    try:
        v = Vehicle.query.filter_by(id=vehicle_id, user_id=current_user.id).first()
        if not v:
            return jsonify({'status': 'error', 'message': 'Vehicle not found.'}), 404

        was_active = (current_user.active_vehicle_id == v.id)
        db.session.delete(v)
        db.session.flush()

        if was_active:
            # Pick the oldest remaining vehicle as the new active, or clear.
            replacement = (Vehicle.query
                           .filter_by(user_id=current_user.id)
                           .order_by(Vehicle.created_at.asc())
                           .first())
            current_user.active_vehicle_id = replacement.id if replacement else None

        db.session.commit()
        return jsonify({'status': 'success',
                        'active_vehicle_id': current_user.active_vehicle_id}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/set-active-vehicle/<int:vehicle_id>', methods=['POST'])
@login_required
def set_active_vehicle(vehicle_id):
    """Switch the dashboard's selected vehicle."""
    try:
        v = Vehicle.query.filter_by(id=vehicle_id, user_id=current_user.id).first()
        if not v:
            return jsonify({'status': 'error', 'message': 'Vehicle not found.'}), 404
        current_user.active_vehicle_id = v.id
        db.session.commit()
        return jsonify({'status': 'success', 'active_vehicle_id': v.id}), 200
    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


# ---------------------------------------------------------------------------
# Settings routes  (now backed by UserSetting table)
# ---------------------------------------------------------------------------

@app.route('/get-settings', methods=['GET'])
@login_required
def get_settings():
    rows = UserSetting.query.filter_by(user_id=current_user.id).all()
    return jsonify({row.key: row.value for row in rows})


@app.route('/save-settings', methods=['POST'])
@login_required
def save_settings():
    try:
        settings = request.get_json(silent=True) or {}

        for key, value in settings.items():
            existing = UserSetting.query.filter_by(
                user_id=current_user.id, key=key
            ).first()
            if existing:
                existing.value = str(value)
            else:
                db.session.add(UserSetting(
                    user_id=current_user.id,
                    key=key,
                    value=str(value)
                ))

        if 'savings_percent' in settings:
            current_user.savings_percent = float(settings['savings_percent'])

        db.session.commit()
        return jsonify({'status': 'success'})

    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


# ---------------------------------------------------------------------------
# Work log routes  (now backed by WorkLog table)
# ---------------------------------------------------------------------------

@app.route('/upload', methods=['POST'])
@app.route('/save-session', methods=['POST'])
@login_required
def upload_data():
    """Save a gig session. Handles optional receipt image upload."""
    try:
        user_upload_folder = get_user_upload_folder()
        file = request.files.get('receipt') or request.files.get('receipt_image')

        receipt_filename = 'no_receipt.jpg'
        receipt_type = request.form.get('receipt_type', 'gas').upper()

        if file and file.filename:
            app_name      = request.form.get('app', 'unknown')
            clean_app     = app_name.replace(' ', '_').replace('/', '-')
            prefix        = 'GAS' if receipt_type == 'GAS' else 'MAINTENANCE'
            filename      = secure_filename(
                f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{clean_app}.jpg"
            )
            file_path     = os.path.join(user_upload_folder, filename)
            file.save(file_path)
            receipt_filename = os.path.join(str(current_user.id), filename)

        log = WorkLog(
            user_id             = current_user.id,
            app                 = request.form.get('app'),
            start_miles         = float(request.form.get('startMiles') or 0),
            end_miles           = float(request.form.get('endMiles')   or 0),
            earnings            = float(request.form.get('earnings')   or 0),
            gas_cost            = float(request.form.get('gas')        or 0),
            maintenance         = float(request.form.get('maintenance', 0)),
            net                 = float(request.form.get('net')        or 0),
            deduction           = float(request.form.get('deduction',  0)),
            duration            = float(request.form.get('duration',   0)),
            receipt_file        = receipt_filename,
            receipt_type        = receipt_type,
            maintenance_details = request.form.get('maintenance_details', ''),
            notes               = request.form.get('notes', ''),
        )
        db.session.add(log)
        db.session.commit()

        return jsonify({'status': 'success', 'id': log.id, 'file': receipt_filename}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/upload-receipt', methods=['POST'])
@login_required
def upload_receipt_only():
    """Upload a receipt image without creating a full log entry."""
    try:
        file = request.files.get('receipt') or request.files.get('receipt_image')
        if not file or not file.filename:
            return jsonify({'message': 'No file provided'}), 400

        user_upload_folder = get_user_upload_folder()
        receipt_type = request.form.get('receipt_type', 'gas').upper()
        app_name     = request.form.get('app', 'unknown')
        clean_app    = app_name.replace(' ', '_').replace('/', '-')
        prefix       = 'GAS' if receipt_type == 'GAS' else 'MAINTENANCE'
        filename     = secure_filename(
            f"{prefix}_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{clean_app}.jpg"
        )
        file.save(os.path.join(user_upload_folder, filename))
        receipt_filename = os.path.join(str(current_user.id), filename)
        return jsonify({'message': 'Saved', 'file': receipt_filename}), 200

    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/get-logs')
@login_required
def get_logs():
    logs = (
        WorkLog.query
        .filter_by(user_id=current_user.id)
        .order_by(WorkLog.timestamp.desc())
        .all()
    )
    return jsonify([log.to_dict() for log in logs])


@app.route('/delete-log', methods=['POST'])
@login_required
def delete_log():
    try:
        data = request.get_json(silent=True) or {}
        log_id = data.get('id')

        if log_id is None:
            return jsonify({'status': 'error', 'message': 'No log id provided.'}), 400

        log = WorkLog.query.filter_by(id=log_id, user_id=current_user.id).first()
        if not log:
            return jsonify({'status': 'error', 'message': 'Log not found.'}), 404

        if log.receipt_file and log.receipt_file != 'no_receipt.jpg':
            receipt_path = os.path.join(UPLOAD_FOLDER, log.receipt_file)
            if os.path.exists(receipt_path):
                os.remove(receipt_path)

        db.session.delete(log)
        db.session.commit()
        return jsonify({'status': 'success', 'message': 'Log deleted.'}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/edit-log', methods=['POST'])
@login_required
def edit_log():
    try:
        data        = request.get_json(silent=True) or {}
        log_id      = data.get('id')
        updated_log = data.get('log', {})

        if log_id is None or not updated_log:
            return jsonify({'status': 'error', 'message': 'Missing data.'}), 400

        log = WorkLog.query.filter_by(id=log_id, user_id=current_user.id).first()
        if not log:
            return jsonify({'status': 'error', 'message': 'Log not found.'}), 404

        log.app                 = updated_log.get('app', log.app)
        log.start_miles         = float(updated_log.get('startMiles',  log.start_miles))
        log.end_miles           = float(updated_log.get('endMiles',    log.end_miles))
        log.earnings            = float(updated_log.get('earnings',    log.earnings))
        log.gas_cost            = float(updated_log.get('gas',         log.gas_cost))
        log.maintenance         = float(updated_log.get('maintenance', log.maintenance))
        log.net                 = float(updated_log.get('net',         log.net))
        log.deduction           = float(updated_log.get('deduction',   log.deduction))
        log.duration            = float(updated_log.get('duration',    log.duration))
        log.receipt_file        = updated_log.get('image_filename',      log.receipt_file)
        log.receipt_type        = updated_log.get('receipt_type',        log.receipt_type)
        log.maintenance_details = updated_log.get('maintenance_details', log.maintenance_details)
        log.notes               = updated_log.get('notes',               log.notes)

        db.session.commit()
        return jsonify({'status': 'success', 'message': 'Log updated.'}), 200

    except Exception as e:
        db.session.rollback()
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/reset-data', methods=['POST'])
@login_required
def reset_data():
    """Delete all logs and settings for the current user."""
    try:
        WorkLog.query.filter_by(user_id=current_user.id).delete()
        UserSetting.query.filter_by(user_id=current_user.id).delete()
        current_user.savings_percent = 40.0
        db.session.commit()

        user_upload_folder = os.path.join(UPLOAD_FOLDER, str(current_user.id))
        if os.path.exists(user_upload_folder):
            shutil.rmtree(user_upload_folder)
            os.makedirs(user_upload_folder, exist_ok=True)

        return jsonify({'status': 'success', 'message': 'All user data reset.'})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


# ---------------------------------------------------------------------------
# Receipt static files
# ---------------------------------------------------------------------------

@app.route('/static/receipt_storage/<path:filename>')
@app.route('/receipt_storage/<path:filename>')
def get_receipt_static(filename):
    return send_from_directory(UPLOAD_FOLDER, filename)


# ---------------------------------------------------------------------------
# PDF report generation
# ---------------------------------------------------------------------------

def generate_trip_report(trip_data):
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font('Arial', 'B', 16)
    pdf.cell(200, 10, txt='WEALTHDRIVE - OFFICIAL TRIP REPORT', ln=True, align='C')
    now = datetime.now().strftime('%Y-%m-%d %H:%M')
    pdf.set_font('Arial', size=12)
    pdf.cell(200, 10, txt=f'Generated on: {now}', ln=True, align='C')
    pdf.ln(10)
    pdf.cell(200, 10, txt=f"App: {trip_data.get('app', 'Unknown')}",        ln=True)
    pdf.cell(200, 10, txt=f"Gross Income: ${trip_data['earnings']}",         ln=True)
    pdf.cell(200, 10, txt=f"Miles Driven: {trip_data['miles']}",             ln=True)
    pdf.cell(200, 10, txt=f"Net Profit: ${trip_data['net_profit']}",         ln=True)
    pdf.cell(200, 10, txt=f"Wealth Builder (40%): ${trip_data['wealth_stash']}", ln=True)
    filename  = f"WealthDrive_{datetime.now().strftime('%Y-%m-%d_%H-%M')}.pdf"
    file_path = os.path.join(REPORT_FOLDER, filename)
    pdf.output(file_path)
    return filename


@app.route('/generate-report', methods=['POST'])
def generate_report():
    try:
        trip_data = request.get_json(silent=True)
        if not trip_data:
            return jsonify({'status': 'error', 'message': 'No data provided.'}), 400
        filename = generate_trip_report(trip_data)
        return jsonify({'status': 'success', 'filename': filename})
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500


@app.route('/reports/<path:filename>')
def get_report(filename):
    return send_from_directory(REPORT_FOLDER, filename)


# ---------------------------------------------------------------------------
# Gas prices (stub – replace with a live API)
# ---------------------------------------------------------------------------

@app.route('/get_gas_prices')
def get_gas_prices():
    return jsonify({
        'cheapest': 3.15,
        'average':  3.45,
        'station':  'Costco - Mason, OH',
    })


# ---------------------------------------------------------------------------
# Add-vehicle page (rendered template)
# ---------------------------------------------------------------------------

@app.route('/add-vehicle', methods=['GET'])
@login_required
def add_vehicle_page():
    """Renders the standalone Add Vehicle form."""
    return render_template('add_vehicle.html')


# ---------------------------------------------------------------------------
# Main entry-point
# ---------------------------------------------------------------------------

@app.route('/')
def index():
    """
    Front door:
      - Guests (not logged in)              -> login.html
      - Authenticated users with no vehicle -> /add-vehicle
      - Authenticated users                 -> index.html (the main app)
    """
    if not current_user.is_authenticated:
        return render_template('login.html')
    if not Vehicle.query.filter_by(user_id=current_user.id).first():
        return render_template('add_vehicle.html')
    return render_template('index.html')


if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        print('Database tables created / verified.')
    app.run(host='0.0.0.0', port=5000, debug=True)
