WealthDrive

A self-hosted Flask app for gig drivers who want to treat each session
like a P&L entry — track earnings and miles per gig, audit your odometer
against trip logs to catch fraud, monitor your vehicle’s maintenance
schedule, and surface your IRS standard-mileage tax deduction in real
time.

Built for the rideshare / delivery / hauling driver who wants more than
a generic mileage tracker. Currently optimized for a 2020 RAM 1500 5.7L
V8 HEMI; the Vehicle model lets you onboard any car or truck.

------------------------------------------------------------------------

Features

-   Session tracking — Start/stop a gig session, capture starting miles,
    log gas, earnings, and a receipt photo. Per-session net profit and
    tax-deduction math.
-   Multi-vehicle fleet — Register every truck/car you drive (nickname,
    make, model, year, engine_type, oil_specification, primary_use,
    tax_category, mileage_threshold). The dashboard’s active-vehicle
    dropdown drives every contextual widget.
-   Potential Tax Return (the headline) — Multiplies your business miles
    by the IRS standard mileage rate (default $0.67/mi, configurable in
    Settings). Only Schedule C - Business vehicles count; W-2 Commute
    vehicles dim the card to $0 because those miles aren’t deductible.
-   Maintenance Watchdog — Seven-item severe-duty schedule (Oil, Tires,
    Air filter, Brake fluid, Transmission, Spark plugs, Coolant) with
    per-item health bars that flip green → yellow → red as you
    accumulate miles. The active vehicle’s oil_specification is shown
    inline on the Oil row, and mileage_threshold overrides the Oil
    item’s interval.
-   Daily Audit (odometer integrity) — Morning blocking modal that asks
    for your physical odometer reading. Computes
    expected = previous_reading + miles_logged_between and flags any
    unexplained gap ≥ 1 mi as a Discrepancy. Designed for catching
    dealer odometer tampering or unauthorized truck use. Exports to
    court-ready PDF or editable Excel.
-   Authentication — Username/email/password sign-up, hashed with
    Werkzeug’s PBKDF2. Forgot-password flow uses signed itsdangerous
    tokens (1 hr expiry) emailed via Flask-Mail. Account-enumeration
    safe.
-   Wealth Builder — Dashboard widget that auto-allocates a configurable
    percentage of every session’s net (default 40%) to a savings stash.

------------------------------------------------------------------------

Tech stack

  -----------------------------------------------------------------------
  Layer                               What
  ----------------------------------- -----------------------------------
  Backend                             Flask 3.0, Flask-SQLAlchemy 3.1,
                                      Flask-Login, Flask-Mail,
                                      itsdangerous

  Database                            SQLite for local dev, PostgreSQL on
                                      production via DATABASE_URL

  Frontend                            Vanilla HTML / CSS / JS — no build
                                      step. Chart.js, Tesseract.js
                                      (receipt OCR), Font Awesome

  Auth tokens                         itsdangerous
                                      URLSafeTimedSerializer, salted with
                                      password-reset

  Email                               SMTP via Flask-Mail (Gmail App
                                      Password by default)

  PDF / Excel                         fpdf2 + openpyxl

  Production server                   gunicorn behind Render’s reverse
                                      proxy (HTTPS terminated by Render,
                                      app trusts X-Forwarded-Proto via
                                      ProxyFix)
  -----------------------------------------------------------------------

------------------------------------------------------------------------

Project layout

    WealthDrive/
    ├── app.py                       # Flask app, all models, all routes
    ├── migrate_csv_to_db.py         # One-time CSV → SQLite import script
    ├── gm_tracker.db                # Local SQLite (gitignored)
    ├── work_logs.csv                # Legacy CSV import source
    ├── Procfile                     # Render: starts gunicorn
    ├── requirements.txt             # Pinned production deps
    ├── .env                         # Secrets — gitignored
    ├── .gitignore
    ├── templates/
    │   ├── login.html               # Sign-in / Sign-up / Forgot-password
    │   ├── reset_password.html      # New-password form (rendered when token is valid)
    │   ├── add_vehicle.html         # Glassmorphism onboarding form
    │   └── index.html               # Dashboard (single-page app)
    ├── static/
    │   ├── images/
    │   ├── webfonts/
    │   └── ...                      # Chart.js, Tesseract.js, etc.
    ├── receipt_storage/             # Per-user receipt uploads (gitignored)
    └── reports/                     # Generated PDF outputs (gitignored)

------------------------------------------------------------------------

Local setup

    # 1. Clone and enter
    git clone <your-repo>
    cd "GM Tracker"

    # 2. Create a virtual env (recommended)
    python -m venv venv
    .\venv\Scripts\activate            # Windows PowerShell
    # or: source venv/bin/activate     # macOS/Linux

    # 3. Install deps
    pip install -r requirements.txt

    # 4. Set up environment variables (see below)
    # Create a .env file in the project root.

    # 5. Run
    python app.py

App is live at http://localhost:5000.

Environment variables

Create .env in the project root (already .gitignore-d):

    # Required: Flask session-cookie key. Generate fresh with:
    #   python -c "import secrets; print(secrets.token_hex(32))"
    SECRET_KEY=<64 hex chars>

    # Optional: Postgres URL. Leave blank for local SQLite.
    # Render injects this automatically when you link a Postgres addon.
    DATABASE_URL=

    # Mail (Gmail SMTP — uses an App Password, not your Google password)
    MAIL_SERVER=smtp.gmail.com
    MAIL_PORT=587
    MAIL_USE_TLS=true
    MAIL_USE_SSL=false
    MAIL_USERNAME=you@gmail.com
    MAIL_PASSWORD=<16-char Gmail App Password>
    MAIL_DEFAULT_SENDER=you@gmail.com

    # Public base URL — fallback only. Reset emails prefer the live request host.
    APP_BASE_URL=http://localhost:5000

    FLASK_ENV=development

Generate a Gmail App Password at
https://myaccount.google.com/apppasswords (2-Step Verification must be
on). If MAIL_PASSWORD is blank, password-reset emails are logged to the
Flask console for local testing.

------------------------------------------------------------------------

Importing legacy CSV data

If you have a work_logs.csv with
Date, App, Miles, Earnings, Gas, Net, Receipt columns:

    python migrate_csv_to_db.py --csv work_logs.csv

Idempotent — re-running skips already-imported rows. The script creates
user princot if missing (you’ll be prompted for a password) and sets
default odometer baselines.

------------------------------------------------------------------------

Deployment (Render)

1.  Push to GitHub. The repo currently has zero commits — commit and
    push first.

2.  New Web Service on Render → connect the repo. Build command:

        pip install -r requirements.txt

    Start command: leave blank (Procfile handles it).

3.  Add a PostgreSQL addon and link it to the service. Render
    auto-injects DATABASE_URL. The app normalizes Render’s postgres://
    prefix to postgresql:// automatically.

4.  Set environment variables in Render’s dashboard:

    -   SECRET_KEY — generate a fresh one, don’t reuse local .env value
    -   MAIL_USERNAME, MAIL_PASSWORD, MAIL_DEFAULT_SENDER
    -   FLASK_ENV=production

5.  Add a release command so tables get created on each deploy:

        python -c "from app import app, db; app.app_context().push(); db.create_all()"

    (Gunicorn doesn’t run the if __name__ == '__main__' branch where
    db.create_all() lives.)

6.  The app sits behind Render’s reverse proxy. ProxyFix is already
    wired so HTTPS reset-password URLs come out correctly via
    url_for(_external=True).

⚠️ Heads up — requirements.txt may be UTF-16 encoded if you regenerated
it via PowerShell’s pip freeze > requirements.txt. Render’s pip will
fail on this. Either re-encode as UTF-8
(pip freeze | Out-File -Encoding ascii requirements.txt) or use the
hand-curated production list. The minimum needed for production is:

    Flask>=3.0,<4
    Werkzeug>=3.0,<4
    Flask-SQLAlchemy>=3.1,<4
    SQLAlchemy>=2.0,<3
    psycopg2-binary>=2.9
    Flask-Login>=0.6
    Flask-Cors>=4
    Flask-Mail>=0.10
    itsdangerous>=2.2
    python-dotenv>=1
    fpdf2>=2.7
    openpyxl>=3.1
    gunicorn>=23

------------------------------------------------------------------------

API surface

Auth

  Method       Path                      Purpose
  ------------ ------------------------- --------------------------------------------------------------
  POST         /register                 Create account
  POST         /login                    Log in (returns redirect: /add-vehicle for first-time users)
  POST         /logout                   Clear session
  GET          /get-user-status          Has the current session expired?
  POST         /forgot-password          Send reset email
  GET / POST   /reset-password/<token>   Render form / change password

Fleet

  Method   Path                       Purpose
  -------- -------------------------- -------------------------------------
  GET      /get-vehicles              List all vehicles + active id
  POST     /add-vehicle               Create a new vehicle
  GET      /add-vehicle               Render the onboarding form
  POST     /delete-vehicle/<id>       Delete a vehicle
  POST     /set-active-vehicle/<id>   Switch dashboard’s active vehicle
  POST     /vehicle-profile           Update legacy single-string profile

Sessions / Logs

  Method   Path                     Purpose
  -------- ------------------------ ---------------------------------------------
  POST     /save-session, /upload   Save a gig session (multipart for receipts)
  POST     /upload-receipt          Receipt-only upload
  GET      /get-logs                All logs for current user
  POST     /edit-log                Update one log
  POST     /delete-log              Delete one log
  POST     /reset-data              Wipe all logs + settings

Daily Audit

  Method   Path                       Purpose
  -------- -------------------------- ----------------------------------------
  GET      /odometer/today            Has the user already checked in today?
  POST     /odometer/check-in         Submit today’s odometer reading
  GET      /odometer/log              Full audit history
  POST     /odometer/explain/<id>     Add an explanation to a flagged row
  POST     /odometer/reset-baseline   Hard-reset baseline to a known value
  GET      /odometer/export.pdf       Download court/dealer-ready PDF
  GET      /odometer/export.xlsx      Download editable Excel

Settings & Reports

  Method   Path                  Purpose
  -------- --------------------- ------------------------------
  GET      /get-settings         Per-user key/value settings
  POST     /save-settings        Upsert settings
  POST     /generate-report      Render a per-trip PDF
  GET      /reports/<filename>   Serve a generated report
  GET      /get_gas_prices       Stub — replace with live API

------------------------------------------------------------------------

Database schema (high level)

-   user — id, username, email (unique, optional), hashed password,
    savings_percent, vehicle_profile (legacy), odometer_baseline,
    last_oil_change, tax_deduction_rate (default 0.67),
    active_vehicle_id (FK)
-   vehicle — id, user_id, nickname, make, model, year, engine_type,
    oil_specification (a.k.a. oil_type_required), primary_use,
    tax_category (Schedule C - Business / W-2 Commute),
    mileage_threshold, last_service_mileage
-   work_log — id, user_id, timestamp, app, start_miles, end_miles,
    earnings, gas_cost, maintenance, net, deduction, duration,
    receipt_file, receipt_type, notes
-   odometer_reading — id, user_id, reading_date (unique per user),
    reading_mi, expected_mi, logged_miles_since_prev, discrepancy_mi,
    is_baseline, explanation, notes
-   user_setting — id, user_id, key, value (per-user key/value bag for
    app settings)

------------------------------------------------------------------------

Development tips

-   Run from PowerShell on Windows, the file paths in .env and static/
    are case-sensitive once you ship to Linux.
-   Add *.db, __pycache__/, .venv/, and .env* to .gitignore — already
    done.
-   Don’t commit .env. If it ever leaks, regenerate SECRET_KEY
    (invalidates all sessions) and revoke your Gmail App Password.
-   Migrations are SQL-direct. There’s no Alembic yet — schema changes
    go through db.create_all() for new tables and ad-hoc ALTER TABLE for
    new columns. If you outgrow this, drop in Flask-Migrate.

------------------------------------------------------------------------

License

Personal project. No license file yet. Don’t redistribute the
receipt-OCR pipeline or any user data.
