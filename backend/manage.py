"""Management commands.

    python manage.py db-check                   # connect, create DB/tables/columns if missing, report
    python manage.py init                       # same + default masters, roles, admin user
    python manage.py demo                       # demo malls, users, daily reports and AMC/PPM data;
                                                # safe to re-run: only adds what is missing
    python manage.py create-admin USER PASS     # create / reset an administrator account
    python manage.py demo-asset-names           # DEMO / TRAINING DB ONLY: made-up actual names for PPM schedules
    python manage.py send-reports [--id N] [--to EMAIL]
                                                # send due scheduled email reports now (or one schedule)
    python manage.py copy-from-sqlite [PATH]    # copy all data from the old SQLite file into the
                                                # database configured in .env (target must be empty)
"""
import argparse
import sys

from sqlalchemy import create_engine, func, inspect, select, text

from app import create_app
from app.config import INSTANCE_DIR
from app.db import Base, DatabaseUnavailable, db_session, safe_url
from app.models import Role, User


def copy_from_sqlite(path):
    src = create_engine(f"sqlite:///{path}")
    dst = db_session.get_bind()
    if dst.dialect.name == "sqlite" and str(dst.url.database).replace("\\", "/") == str(path).replace("\\", "/"):
        sys.exit("Source and target are the same database.")
    src_tables = set(inspect(src).get_table_names())
    tables = Base.metadata.sorted_tables  # parents before children
    with dst.connect() as conn:
        populated = [t.name for t in tables if t.name not in ("roles", "users", "service_categories",
                     "service_posts", "equipment_categories", "equipment_items")
                     and conn.execute(select(func.count()).select_from(t)).scalar()]
    if populated:
        sys.exit(f"Target already has data in: {', '.join(populated)}. Copy aborted (use an empty database).")

    with src.connect() as s, dst.begin() as d:
        # Remove the default seed rows so IDs from the source are kept exactly.
        for t in reversed(tables):
            d.execute(t.delete())
        for t in tables:
            if t.name not in src_tables:
                continue
            src_cols = {c["name"] for c in inspect(src).get_columns(t.name)}
            cols = [c for c in t.columns if c.name in src_cols]
            rows = [dict(r._mapping) for r in s.execute(select(*cols))]
            if rows:
                d.execute(t.insert(), rows)
            print(f"  {t.name:<22} {len(rows):>7} rows")
        if dst.dialect.name == "postgresql":  # move id sequences past the copied ids
            for t in tables:
                if "id" in t.c and t.c.id.primary_key:
                    d.execute(text(
                        f"SELECT setval(pg_get_serial_sequence('{t.name}', 'id'), "
                        f"COALESCE((SELECT MAX(id) FROM {t.name}), 0) + 1, false)"))
    print(f"Copied data from {path} into {safe_url(dst.url)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("db-check")
    sub.add_parser("init")
    demo = sub.add_parser("demo", help="add demo projects (3 per segment), users, this month's daily entries, "
                                       "this year's PPM plan and legal compliance data (only what is missing)")
    demo.add_argument("--days", type=int, default=None,
                      help="also fill the last N days (default: only the current month up to yesterday)")
    demo.add_argument("--ppm-skip", default="",
                      help="comma-separated project codes whose PPM plan is NOT filled in (default: none)")
    rd = sub.add_parser("reset-demo", help="delete all entries and create correct demo entries "
                                             "(keeps malls, configuration, PPM setup and users)")
    rd.add_argument("--days", type=int, default=30, help="days of daily reports up to yesterday (default 30)")
    rd.add_argument("--ppm-skip", default="CCPT", help="mall codes without maintenance data (default CCPT)")
    rd.add_argument("--no-gaps", action="store_true", help="fill every day (no missed / half-filled days)")
    rd.add_argument("--yes", action="store_true", help="do not ask for confirmation")
    ca = sub.add_parser("create-admin")
    ca.add_argument("username")
    ca.add_argument("password")
    sr = sub.add_parser("send-reports")
    sr.add_argument("--id", type=int, help="send this schedule now, regardless of its timing")
    sr.add_argument("--to", help="send only to this address (test)")
    sub.add_parser("demo-asset-names", help="DEMO / TRAINING DATABASES ONLY: give every PPM schedule with an empty "
                                            "Title a made-up actual asset name (e.g. Cummins C500 D5 500 kVA)")
    cp = sub.add_parser("copy-from-sqlite")
    cp.add_argument("path", nargs="?", default=str(INSTANCE_DIR / "facility.db"))
    args = parser.parse_args()

    try:
        app = create_app()  # creates the database / tables / columns if missing and seeds basics
    except DatabaseUnavailable as err:
        sys.exit(f"Database error:\n  {err}")

    with app.app_context():
        url = safe_url(app.config["DATABASE_URL"])
        if args.cmd == "db-check":
            changes = app.config.get("SCHEMA_CHANGES", [])
            print(f"Connected: {url}")
            print("\n".join(f"  {c}" for c in changes) if changes else "  Schema is up to date.")
            for name in sorted(t.name for t in Base.metadata.sorted_tables):
                n = db_session.execute(text(f"SELECT COUNT(*) FROM {name}")).scalar()
                print(f"  {name:<22} {n:>7} rows")
        elif args.cmd == "init":
            print(f"Database ready: {url}. Default login: admin / Admin@123 (change it after first login).")
        elif args.cmd == "demo":
            from app.demo import seed_demo
            seed_demo(days=args.days, ppm_skip=[c for c in args.ppm_skip.split(",") if c.strip()])
        elif args.cmd == "reset-demo":
            if not args.yes:
                print(f"This DELETES every daily report, maintenance job and notification in {url}")
                print("and creates demo entries instead (malls, configuration, PPM setup, users and the legal compliance register are kept).")
                if input("Type RESET to continue: ").strip() != "RESET":
                    sys.exit("Cancelled - nothing was changed.")
            from app.demo import reset_demo
            reset_demo(days=args.days, ppm_skip=[c for c in args.ppm_skip.split(",") if c.strip()],
                       gaps=not args.no_gaps)
        elif args.cmd == "demo-asset-names":
            from app.assets import fill_demo_asset_names
            n = fill_demo_asset_names()
            db_session.commit()
            print(f"{url}: {n} PPM schedule(s) given a made-up actual asset name.")
        elif args.cmd == "create-admin":
            role = db_session.scalar(select(Role).where(Role.is_admin).limit(1))
            user = db_session.scalar(select(User).where(User.username == args.username.lower()))
            if user is None:
                user = User(username=args.username.lower(), full_name=args.username)
                db_session.add(user)
            user.role, user.is_active = role, True
            user.set_password(args.password)
            db_session.commit()
            print(f"Administrator '{user.username}' is ready.")
        elif args.cmd == "send-reports":
            from app.models import ReportSchedule
            from app.scheduler import run_due, run_schedule
            if args.id:
                s = db_session.get(ReportSchedule, args.id)
                if not s:
                    sys.exit(f"No schedule with id {args.id}")
                d = run_schedule(s, trigger="test" if args.to else "manual", to_override=args.to)
                print(f"{d.status}: {d.subject} -> {d.recipients}" + (f"  ERROR: {d.error}" if d.error else ""))
            else:
                print(f"{run_due()} due report email(s) processed")
        elif args.cmd == "copy-from-sqlite":
            db_session.remove()
            copy_from_sqlite(args.path)


if __name__ == "__main__":
    main()
