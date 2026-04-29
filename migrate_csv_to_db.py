"""
One-time migration: import work_logs.csv into the SQLite DB
under the user 'princot'.

- Creates the 'princot' user if it doesn't exist (you'll be prompted for
  a password the first time, or pass --password on the CLI).
- Skips rows whose (timestamp, app, earnings) already exist for that user,
  so it's safe to re-run.

Usage:
    python migrate_csv_to_db.py
    python migrate_csv_to_db.py --csv work_logs.csv --username princot
"""

import argparse
import csv
import getpass
import os
import sys
from datetime import datetime

# Reuse the app + models so we get the exact same DB binding/config.
from app import app, db, User, WorkLog
from werkzeug.security import generate_password_hash


def parse_date(raw: str) -> datetime:
    """Accept either YYYY/MM/DD or YYYY-MM-DD (with optional time)."""
    raw = (raw or '').strip()
    candidates = (
        '%Y/%m/%d %H:%M:%S',
        '%Y-%m-%d %H:%M:%S',
        '%Y/%m/%d',
        '%Y-%m-%d',
    )
    for fmt in candidates:
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date format: {raw!r}")


def to_float(value, default=0.0) -> float:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


def get_or_create_user(username: str, password: str | None) -> User:
    user = User.query.filter_by(username=username).first()
    if user:
        print(f"[ok] Using existing user '{username}' (id={user.id}).")
        return user

    if not password:
        password = getpass.getpass(
            f"User '{username}' does not exist. Set a password to create it: "
        )
        if len(password) < 8:
            sys.exit("Password must be at least 8 characters.")

    user = User(
        username=username,
        password=generate_password_hash(password),
        odometer_baseline=140333.0,  # Set purchase baseline
        last_oil_change=141214.0     # Set current odometer as last oil change
    )
    db.session.add(user)
    db.session.commit()
    print(f"[ok] Created new user '{username}' (id={user.id}).")
    return user


def already_imported(user_id: int, ts: datetime, app_name: str, earnings: float) -> bool:
    """Cheap dedupe key so re-running the script doesn't double-insert."""
    return (
        WorkLog.query
        .filter_by(user_id=user_id, timestamp=ts, app=app_name, earnings=earnings)
        .first()
        is not None
    )


def migrate(csv_path: str, username: str, password: str | None) -> None:
    if not os.path.exists(csv_path):
        sys.exit(f"CSV not found: {csv_path}")

    with app.app_context():
        db.create_all()  # ensure tables exist
        user = get_or_create_user(username, password)

        inserted = skipped = 0

        with open(csv_path, newline='', encoding='utf-8') as fh:
            reader = csv.DictReader(fh)
            for row_num, row in enumerate(reader, start=2):  # row 1 is header
                try:
                    ts        = parse_date(row.get('Date', ''))
                    app_name  = (row.get('App') or '').strip() or 'Unknown'
                    miles     = to_float(row.get('Miles'))
                    earnings  = to_float(row.get('Earnings'))
                    gas_cost  = to_float(row.get('Gas'))
                    net       = to_float(row.get('Net'), default=earnings - gas_cost)
                    receipt   = (row.get('Receipt') or 'no_receipt.jpg').strip()
                except Exception as exc:
                    print(f"[skip] Row {row_num}: parse error -> {exc}")
                    skipped += 1
                    continue

                if already_imported(user.id, ts, app_name, earnings):
                    print(f"[skip] Row {row_num}: already imported.")
                    skipped += 1
                    continue

                log = WorkLog(
                    user_id      = user.id,
                    timestamp    = ts,
                    app          = app_name,
                    start_miles  = 0.0,
                    end_miles    = miles,    # CSV has total miles only
                    earnings     = earnings,
                    gas_cost     = gas_cost,
                    maintenance  = 0.0,
                    net          = net,
                    deduction    = 0.0,
                    duration     = 0.0,
                    receipt_file = receipt,
                    receipt_type = 'GAS',
                    notes        = 'Imported from work_logs.csv',
                )
                db.session.add(log)
                inserted += 1

            db.session.commit()

        total = WorkLog.query.filter_by(user_id=user.id).count()
        print(
            f"\nDone. Inserted {inserted} new row(s), skipped {skipped}. "
            f"Total logs for '{username}': {total}."
        )


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--csv',      default='work_logs.csv')
    parser.add_argument('--password', default=None,
                        help="Only used if the user has to be created.")
    args = parser.parse_args()
    migrate(args.csv, args.username, args.password)
