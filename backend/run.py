import os
import sys

from app import create_app
from app.db import DatabaseUnavailable, safe_url
from app.scheduler import start_scheduler

if __name__ == "__main__":
    try:
        app = create_app()
    except DatabaseUnavailable as err:
        print(f"\n[Facility DSR] Database error\n  {err}\n", file=sys.stderr)
        sys.exit(1)
    print(f"[Facility DSR] Database: {safe_url(app.config['DATABASE_URL'])}")
    for change in app.config.get("SCHEMA_CHANGES", []):
        print(f"[Facility DSR] Schema sync: {change}")
    if app.config.get("ADMIN_BOOTSTRAP"):
        print(f"[Facility DSR] {app.config['ADMIN_BOOTSTRAP']}")
    app.debug = os.environ.get("FLASK_DEBUG", "1") == "1"
    if start_scheduler(app) or app.debug:
        print("[Facility DSR] Email report scheduler active")
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("FLASK_DEBUG", "1") == "1")
else:  # imported by a WSGI server (e.g. `waitress-serve run:app`)
    app = create_app()
    start_scheduler(app)
