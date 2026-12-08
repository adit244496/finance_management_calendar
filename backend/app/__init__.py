import logging
import os
import gzip
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from flask import Flask, g, jsonify, request, send_from_directory
from flask import Request, current_app
from flask_cors import CORS
from werkzeug.exceptions import HTTPException
from werkzeug.middleware.proxy_fix import ProxyFix

from .clock import local_now
from .config import DEFAULT_SECRET, Config
from .db import DatabaseUnavailable, create_all, db_session, ensure_database, init_engine, safe_url
from .utils import ApiError

SPA_CSP = ("default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; "
           "script-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'")


def _setup_logging(app: Flask):
    if any(getattr(h, "_fm_handler", False) for h in app.logger.handlers):
        return
    log_dir = Path(app.config["LOG_DIR"])
    log_dir.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(log_dir / "app.log", maxBytes=5_000_000, backupCount=10,
                                  encoding="utf-8", delay=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s [%(name)s] %(message)s")
    fmt.converter = lambda *_: local_now().timetuple()  # log times in the business time zone, not the server's
    handler.setFormatter(fmt)
    handler.setLevel(logging.INFO)
    handler._fm_handler = True
    app.logger.addHandler(handler)
    app.logger.setLevel(logging.INFO)
    logging.getLogger("app.db").addHandler(handler)


RESTORE_PATH = "/api/admin/system/restore"


class _AppRequest(Request):
    """Uploads are limited to MAX_CONTENT_LENGTH, except a full-backup restore (workbook + every document and
    photo), which may be up to BACKUP_MAX_MB."""
    @property
    def max_content_length(self):
        if self.path == RESTORE_PATH:
            return current_app.config["BACKUP_MAX_MB"] * 1024 * 1024
        return Request.max_content_length.fget(self)


def create_app(overrides: dict | None = None) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.request_class = _AppRequest
    app.config.from_object(Config)
    if overrides:
        app.config.update(overrides)
    app.json.sort_keys = False

    if app.config["APP_ENV"] == "production" and app.config["SECRET_KEY"] == DEFAULT_SECRET:
        raise RuntimeError("SECRET_KEY must be set to a long random value when APP_ENV=production")

    _setup_logging(app)
    if app.config["TRUST_PROXY"]:
        # Behind a proxy that ends HTTPS (Azure's front end, IIS, nginx): take http/https from
        # X-Forwarded-Proto, so the app knows the page was served over HTTPS.
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=0, x_proto=1, x_host=0)
    CORS(app, resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}})
    # Provision the database: create the database (PostgreSQL), then any missing tables,
    # columns and indexes. Raises DatabaseUnavailable with a clear message on failure.
    url = app.config["DATABASE_URL"]
    if ensure_database(url, auto_create=app.config["DB_AUTO_CREATE"]):
        app.logger.warning("Database created: %s", safe_url(url))
    init_engine(url, pool_size=app.config["DB_POOL_SIZE"])
    try:
        changes = create_all()
    except Exception as err:  # e.g. permission denied on CREATE TABLE
        raise DatabaseUnavailable(f"Could not create/update tables in {safe_url(url)}: "
                                  f"{str(getattr(err, 'orig', err)).strip().splitlines()[0]}") from err
    app.logger.info("Database ready: %s (%d schema change(s) applied)", safe_url(url), len(changes))
    app.config["SCHEMA_CHANGES"] = changes

    from .seed import apply_permission_upgrades, seed_basics
    apply_permission_upgrades(changes)
    app.config["ADMIN_BOOTSTRAP"] = seed_basics()  # also guarantees an active administrator
    db_session.remove()

    from .auth import bp as auth_bp
    from .routes.admin import bp as admin_bp
    from .routes.common import bp as common_bp
    from .routes.email_reports import bp as email_bp
    from .routes.bulk import bp as bulk_bp
    from .routes.ppm_planner import bp as planner_bp
    from .routes.compliance import bp as compliance_bp
    from .routes.entry_alerts import bp as entry_alerts_bp
    from .routes.forms import bp as forms_bp
    from .routes.maintenance import bp as maintenance_bp
    from .routes.reports import bp as reports_bp
    from .routes.system import bp as system_bp
    from .routes.assistant import bp as assistant_bp
    from .routes.past_data import bp as past_data_bp
    for bp in (auth_bp, common_bp, forms_bp, reports_bp, admin_bp, system_bp, maintenance_bp, email_bp, bulk_bp, planner_bp, compliance_bp, entry_alerts_bp, assistant_bp, past_data_bp):
        app.register_blueprint(bp)

    @app.before_request
    def _start_timer():
        g.t0 = time.perf_counter()

    @app.after_request
    def _headers_and_log(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if request.path.startswith("/api/"):
            if request.method in ("POST", "PUT", "PATCH", "DELETE") and resp.status_code < 400:
                from .cache import bump
                bump()  # a save: remembered dashboard / status results are worked out afresh
            resp.headers["Cache-Control"] = "no-store"
            user = getattr(g, "user", None)
            ms = (time.perf_counter() - g.get("t0", time.perf_counter())) * 1000
            app.logger.info("%s %s %s %.0fms user=%s ip=%s", request.method, request.path,
                            resp.status_code, ms, user.username if user else "-", request.remote_addr)
        else:
            resp.headers.setdefault("Content-Security-Policy", SPA_CSP)
        if app.config["APP_ENV"] == "production" and request.is_secure:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        # gzip larger JSON answers (planner / reports send a few hundred KB of very repetitive JSON)
        if (resp.mimetype == "application/json" and resp.status_code == 200 and not resp.direct_passthrough
                and "gzip" in request.headers.get("Accept-Encoding", "") and "Content-Encoding" not in resp.headers):
            body = resp.get_data()
            if len(body) > 2048:
                resp.set_data(gzip.compress(body, compresslevel=5))
                resp.headers["Content-Encoding"] = "gzip"
                resp.headers["Vary"] = "Accept-Encoding"
        return resp

    @app.teardown_appcontext
    def _remove_session(_exc=None):
        db_session.remove()

    @app.errorhandler(ApiError)
    def _api_error(err: ApiError):
        db_session.rollback()
        return jsonify({"error": err.message, **err.extra}), err.status

    @app.errorhandler(HTTPException)
    def _http_error(err: HTTPException):
        if request.path.startswith("/api/"):
            return jsonify({"error": err.description}), err.code
        return err

    @app.errorhandler(Exception)
    def _unhandled(err: Exception):
        db_session.rollback()
        app.logger.exception("Unhandled error on %s %s", request.method, request.path)
        return jsonify({"error": "Internal server error. The incident has been logged."}), 500

    @app.get("/api/health")
    def health():
        from sqlalchemy import text
        db_session.execute(text("SELECT 1"))
        return jsonify({"status": "ok", "version": app.config["APP_VERSION"]})

    # Serve the built React app (frontend/dist) when it exists.
    dist = app.config["FRONTEND_DIST"]
    gz_cache = {}  # path -> (mtime, gzipped bytes); each built file is compressed once

    def _compressed_asset(root, path):
        """Gzipped copy of a JS / CSS / SVG build file (about 3-4x smaller) for browsers that accept it."""
        if not path.endswith((".js", ".css", ".svg", ".json")) or "gzip" not in request.headers.get("Accept-Encoding", ""):
            return None
        full = os.path.join(root, path)
        mtime = os.path.getmtime(full)
        hit = gz_cache.get(path)
        if hit is None or hit[0] != mtime:
            with open(full, "rb") as fh:
                hit = gz_cache[path] = (mtime, gzip.compress(fh.read(), compresslevel=9))
        mime = {"js": "text/javascript", "css": "text/css", "svg": "image/svg+xml", "json": "application/json"}[path.rsplit(".", 1)[1]]
        resp = app.response_class(hit[1], mimetype=mime)
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Vary"] = "Accept-Encoding"
        return resp

    @app.get("/")
    @app.get("/<path:path>")
    def spa(path=""):
        if path.startswith("api/"):
            return jsonify({"error": "Not found"}), 404
        if not os.path.isdir(dist):
            return ("Frontend not built. Run `npm run build` in /frontend, "
                    "or use the Vite dev server on http://localhost:5173."), 404
        if path and os.path.isfile(os.path.join(dist, path)):
            if path.startswith("assets/"):  # content-hashed by Vite: cache for a year, send compressed
                resp = _compressed_asset(dist, path) or send_from_directory(dist, path)
                resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
                return resp
            if path in ("sw.js", "manifest.webmanifest"):  # installed app: always check for a newer version
                resp = send_from_directory(dist, path, mimetype="application/manifest+json" if path.endswith(".webmanifest") else None)
                resp.headers["Cache-Control"] = "no-cache"
                return resp
            return send_from_directory(dist, path)
        resp = send_from_directory(dist, "index.html")
        resp.headers["Cache-Control"] = "no-cache"
        return resp

    return app
