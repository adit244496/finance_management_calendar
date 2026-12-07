"""Settings. Every value comes from an environment variable, with defaults that work both on a local PC
and on Azure App Service, so the same code runs anywhere:

* Local PC / office server: optional backend/.env file (real environment variables win over it).
* Azure App Service: "Environment variables" (App settings) in the portal - no .env file needed. Azure is
  detected from WEBSITE_SITE_NAME; there files live in the persistent /home share, the app runs in
  production mode, trusts Azure's front end for HTTPS, and builds its links from WEBSITE_HOSTNAME.
"""
import os
import secrets
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy.engine import URL, make_url

BASE_DIR = Path(__file__).resolve().parent.parent  # .../backend

# backend/.env holds local settings (database credentials etc.). It is optional.
# Real environment variables always win over values in the file.
load_dotenv(BASE_DIR / ".env", override=False)

DEFAULT_SECRET = "dev-secret-change-me-in-production"


def _env(name: str, default: str = "") -> str:
    return (os.environ.get(name) or "").strip() or default


# Azure App Service sets WEBSITE_SITE_NAME / WEBSITE_HOSTNAME for every app.
ON_AZURE = bool(_env("WEBSITE_SITE_NAME"))


def _data_dir() -> Path:
    """Where the app keeps files that must survive restarts and redeploys (uploads, logs, secret key).
    Locally: backend/instance. On Azure App Service: the persistent /home share (not the app folder,
    which a redeploy replaces). DATA_DIR overrides both."""
    if _env("DATA_DIR"):
        return Path(_env("DATA_DIR"))
    if ON_AZURE and _env("HOME"):
        return Path(_env("HOME")) / "facility-dsr"
    return BASE_DIR / "instance"


INSTANCE_DIR = _data_dir()
INSTANCE_DIR.mkdir(parents=True, exist_ok=True)


def _secret_key() -> str:
    """SECRET_KEY if set; otherwise a random key generated once and kept in the data folder, so sign-ins
    survive restarts without anyone having to invent a key."""
    if _env("SECRET_KEY"):
        return _env("SECRET_KEY")
    path = INSTANCE_DIR / "secret_key"
    try:
        if path.exists() and path.read_text(encoding="utf-8").strip():
            return path.read_text(encoding="utf-8").strip()
        key = secrets.token_urlsafe(48)
        path.write_text(key, encoding="utf-8")
        return key
    except OSError:
        return DEFAULT_SECRET  # read-only disk: development default (refused in production)


def _with_ssl(url: str) -> str:
    """Azure Database for PostgreSQL only accepts encrypted connections: add sslmode=require for its
    hosts (or DB_SSLMODE for any server) unless the URL already says otherwise."""
    mode = _env("DB_SSLMODE")
    try:
        u = make_url(url)
    except Exception:
        return url
    if not u.drivername.startswith("postgresql") or "sslmode" in u.query:
        return url
    if not mode and (u.host or "").endswith(".postgres.database.azure.com"):
        mode = "require"
    return u.update_query_dict({"sslmode": mode}).render_as_string(hide_password=False) if mode else url


def build_database_url() -> str:
    """DATABASE_URL wins if set; otherwise build it from DB_ENGINE / DB_HOST / DB_PORT / DB_NAME /
    DB_USER / DB_PASSWORD (passwords with special characters are escaped correctly)."""
    explicit = os.environ.get("DATABASE_URL", "").strip()
    if explicit:
        return _with_ssl(explicit)
    # No DB_ENGINE: PostgreSQL as soon as any server detail is given, else the local SQLite file.
    pg_given = any(_env(k) for k in ("DB_HOST", "DB_USER", "DB_PASSWORD", "DB_NAME"))
    engine = _env("DB_ENGINE", "postgresql" if pg_given else "sqlite").lower()
    if engine in ("postgres", "postgresql"):
        url = URL.create(
            drivername=_env("DB_DRIVER", "postgresql+psycopg2"),
            username=os.environ.get("DB_USER") or None,
            password=os.environ.get("DB_PASSWORD") or None,
            host=_env("DB_HOST", "localhost"),
            port=int(os.environ.get("DB_PORT") or 5432),
            database=_env("DB_NAME", "facility_dsr"),
        ).render_as_string(hide_password=False)
        return _with_ssl(url)
    return f"sqlite:///{(INSTANCE_DIR / 'facility.db').as_posix()}"


class Config:
    APP_NAME = "Facility DSR"
    APP_VERSION = "2.0.0"
    ON_AZURE = ON_AZURE
    DATA_DIR = str(INSTANCE_DIR)
    # "production" refuses the development secret key and sends HSTS over HTTPS. Azure defaults to production.
    APP_ENV = _env("APP_ENV", "production" if ON_AZURE else "development")
    SECRET_KEY = _secret_key()
    # Business time zone: "today", entry back-dating windows, alert and report send times all follow it,
    # whatever the server clock is set to (Azure servers run on UTC).
    APP_TIMEZONE = _env("APP_TIMEZONE", "Asia/Kolkata")
    DATABASE_URL = build_database_url()
    # Create the database itself (PostgreSQL) when it does not exist yet. Needs CREATEDB rights.
    DB_AUTO_CREATE = os.environ.get("DB_AUTO_CREATE", "1") == "1"
    DB_POOL_SIZE = int(os.environ.get("DB_POOL_SIZE", 10))
    # Auth token lifetime in seconds (default 12 hours)
    TOKEN_MAX_AGE = int(os.environ.get("TOKEN_MAX_AGE", 12 * 3600))
    # Only needed when the page and the API are on different addresses (the Vite dev server)
    CORS_ORIGINS = [o.strip() for o in os.environ.get(
        "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()]
    # Account lockout
    MAX_FAILED_LOGINS = int(os.environ.get("MAX_FAILED_LOGINS", 5))
    LOCKOUT_MINUTES = int(os.environ.get("LOCKOUT_MINUTES", 15))
    # Set to 1 when running behind a reverse proxy so client IPs come from X-Forwarded-For
    # (Azure App Service always sits behind its HTTPS front end, so it is on there by default.)
    TRUST_PROXY = _env("TRUST_PROXY", "1" if ON_AZURE else "0") == "1"
    LOG_DIR = os.environ.get("LOG_DIR", str(INSTANCE_DIR / "logs"))
    MAX_CONTENT_LENGTH = 52 * 1024 * 1024  # up to 6 photos x 8 MB per maintenance form
    UPLOAD_DIR = os.environ.get("UPLOAD_DIR", str(INSTANCE_DIR / "uploads"))
    # Full backup / restore (Administration -> System & data): safety copies made before every restore, and the
    # largest backup file that may be uploaded for a restore (the workbook plus every document and photo).
    BACKUP_DIR = os.environ.get("BACKUP_DIR", str(INSTANCE_DIR / "backups"))
    BACKUP_MAX_MB = int(os.environ.get("BACKUP_MAX_MB") or 2048)
    # Old .env mail settings: NOT used for sending (the mail server is set in the app, table mail_settings);
    # only offered once as "Copy them from .env" on Administration -> Email reports.
    SMTP_HOST = os.environ.get("SMTP_HOST", "").strip()
    SMTP_PORT = int(os.environ.get("SMTP_PORT") or 587)
    SMTP_SECURITY = os.environ.get("SMTP_SECURITY", "starttls").strip().lower()  # starttls | ssl | none
    SMTP_USER = os.environ.get("SMTP_USER", "").strip()
    SMTP_PASSWORD = os.environ.get("SMTP_PASSWORD", "")
    SMTP_FROM = os.environ.get("SMTP_FROM", "").strip()
    SMTP_FROM_NAME = os.environ.get("SMTP_FROM_NAME", "Facility DSR").strip()
    SMTP_TIMEOUT = int(os.environ.get("SMTP_TIMEOUT") or 30)
    MAIL_SUPPRESS_SEND = os.environ.get("MAIL_SUPPRESS_SEND", "0") == "1"   # testing: keep mails in memory
    # Address placed in email / notification links. Default: the Azure site address, or (set by main.py
    # at start-up) this PC's own address and port.
    APP_BASE_URL = _env("APP_BASE_URL", f"https://{_env('WEBSITE_HOSTNAME')}" if _env("WEBSITE_HOSTNAME") else "http://localhost:5173").rstrip("/")
    APP_BASE_URL_SET = bool(_env("APP_BASE_URL"))
    SCHEDULER_INTERVAL = int(os.environ.get("SCHEDULER_INTERVAL") or 30)    # seconds between checks
    # First financial year whose unsubmitted PPM plan triggers alerts (empty = every year).
    PPM_PLAN_ALERTS_FROM_FY = int(os.environ.get("PPM_PLAN_ALERTS_FROM_FY") or 0)
    # Built React app; served by Flask when present (single-server deployment)
    FRONTEND_DIST = os.environ.get(
        "FRONTEND_DIST", str(BASE_DIR.parent / "frontend" / "dist"))
