"""Start Facility DSR - the standard (and fastest) way:

    python main.py

Runs the app on Waitress: a multi-threaded production server (several users and requests at once,
no debug overhead, no auto-reloader). The built frontend (frontend/dist) is served from the same
address, so open http://127.0.0.1:5000 on this PC, or http://<this-PC's-IP>:5000 from other PCs.

The same command runs on a local PC, an office server or Azure App Service (startup command
`python backend/main.py`). Settings come from real environment variables (Azure: App settings), or
from an optional backend/.env file on a PC:
    HOST     address to listen on       (default 0.0.0.0 = this PC and the office network)
    PORT     port                       (default 5000; on Azure the port Azure gives the app, else 8000)
    THREADS  requests handled at once   (default 8)
    TRUSTED_PROXY  IP of a reverse proxy (IIS / nginx) in front of the app, if any

For development with auto-reload on code changes use `python run.py` instead (slower).
"""
import os
import socket
import sys

from waitress import serve

from app import create_app
from app.db import DatabaseUnavailable, safe_url
from app.scheduler import start_scheduler


def _lan_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no traffic is sent; picks the outgoing interface
            return s.getsockname()[0]
    except OSError:
        return None


def main():
    sys.stdout.reconfigure(line_buffering=True)  # start-up lines show at once in log files / Azure log stream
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
    if start_scheduler(app):
        print("[Facility DSR] Email report scheduler active")

    host = os.environ.get("HOST", "0.0.0.0")
    on_azure = app.config["ON_AZURE"]
    # Azure App Service (Linux) passes PORT / WEBSITES_PORT; Windows hosting passes HTTP_PLATFORM_PORT.
    port = int(os.environ.get("PORT") or os.environ.get("HTTP_PLATFORM_PORT") or os.environ.get("WEBSITES_PORT")
               or (8000 if on_azure else 5000))
    threads = int(os.environ.get("THREADS", 8))
    # Azure App Service is only reachable through Azure's HTTPS front end: trust its X-Forwarded-* headers.
    proxy = os.environ.get("TRUSTED_PROXY") or ("*" if on_azure else None)
    ip = _lan_ip() if host in ("0.0.0.0", "") and not on_azure else None
    if not app.config["APP_BASE_URL_SET"] and not on_azure:
        # Email / notification links: this PC's network address (reachable from the office), not localhost.
        app.config["APP_BASE_URL"] = f"http://{ip or '127.0.0.1'}:{port}"
    if on_azure:
        print(f"[Facility DSR] Azure App Service - port {port} - {app.config['APP_BASE_URL']}")
    else:
        print(f"[Facility DSR] Open http://127.0.0.1:{port}", end="")
        print(f"  -  other PCs: http://{ip}:{port}" if ip else "")
    print(f"[Facility DSR] Time zone {app.config['APP_TIMEZONE']} - data folder {app.config['DATA_DIR']} - links {app.config['APP_BASE_URL']}")
    if not os.path.isdir(app.config["FRONTEND_DIST"]):
        print("[Facility DSR] Note: frontend/dist is missing - run `npm ci` and `npm run build` in /frontend")
    print(f"[Facility DSR] Waitress, {threads} threads, env={app.config['APP_ENV']} - press Ctrl+C to stop")
    extra = {"trusted_proxy": proxy, "trusted_proxy_headers": {"x-forwarded-for", "x-forwarded-proto"}} if proxy else {}
    serve(app, host=host, port=port, threads=threads, ident="FacilityDSR",
          connection_limit=200, channel_timeout=300,
          max_request_body_size=max(1 << 30, app.config["BACKUP_MAX_MB"] << 20), **extra)  # full-backup restore


if __name__ == "__main__":
    main()
