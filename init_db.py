"""
init_db.py — schema bootstrap for the Open Access edition.

Run this on Render as your `releaseCommand` (or as a one-off shell job)
to make sure all four tables exist. Idempotent — safe to re-run.

Usage:
    python init_db.py                  # create missing tables, verify, exit
    python init_db.py --seed-vehicle   # also seed princot's RAM 1500
"""

import sys
from sqlalchemy import inspect

# Importing app.py registers all models with the metadata.
from app import app, db, Vehicle, WorkLog, OdometerReading, Setting

EXPECTED_TABLES = ['vehicle', 'work_log', 'odometer_reading', 'setting']


def banner(msg, char='='):
    print(f"\n{char * 60}\n  {msg}\n{char * 60}")


def init():
    banner('init_db.py — bootstrapping schema')
    print(f"  database URL: {app.config['SQLALCHEMY_DATABASE_URI'].split('@')[-1]}")

    with app.app_context():
        inspector = inspect(db.engine)
        before = set(inspector.get_table_names())
        print(f"  tables before: {sorted(before) or '(empty database)'}")

        db.create_all()

        inspector = inspect(db.engine)
        after = set(inspector.get_table_names())
        created = sorted(after - before)
        print(f"  tables after : {sorted(after)}")
        print(f"  newly created: {created or '(none — all already existed)'}")

        missing = [t for t in EXPECTED_TABLES if t not in after]
        if missing:
            print(f"\n  [FAIL] still missing: {missing}")
            sys.exit(1)

        print(f"\n  [ok] all {len(EXPECTED_TABLES)} expected tables exist.")


def seed_vehicle():
    """Seed princot's RAM 1500 as the active vehicle if no vehicles exist."""
    banner('seeding default vehicle', char='-')
    with app.app_context():
        if Vehicle.query.count() > 0:
            print("  [skip] at least one vehicle already exists.")
            return

        v = Vehicle(
            nickname='Big Red',
            make='RAM', model='1500', year=2020,
            engine_type='5.7L V8 HEMI',
            oil_specification='5W-20 Full Synthetic (Mopar MS-6395)',
            primary_use='Uber',
            tax_category='Schedule C - Business',
            mileage_threshold=5000.0,
            last_service_mileage=141224.0,
            is_active=True,
        )
        db.session.add(v)
        db.session.commit()
        print(f"  [ok] seeded vehicle '{v.nickname}' (id={v.id}) — set as active.")


if __name__ == '__main__':
    init()
    if '--seed-vehicle' in sys.argv:
        seed_vehicle()
    print()
