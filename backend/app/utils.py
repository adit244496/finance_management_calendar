import math
import re
from datetime import date, timedelta

from flask import g, request
from sqlalchemy import select

from .clock import local_today
from .db import db_session
from .models import Mall


class ApiError(Exception):
    def __init__(self, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.message = message
        self.status = status
        self.extra = extra


def validate_password(password: str, username: str = ""):
    """Password policy: 8+ characters, letters and digits, must not contain the username."""
    if len(password) < 8:
        raise ApiError("Password must be at least 8 characters")
    if not re.search(r"[A-Za-z]", password) or not re.search(r"\d", password):
        raise ApiError("Password must contain both letters and numbers")
    if username and len(username) >= 3 and username.lower() in password.lower():
        raise ApiError("Password must not contain the username")


def natural_key(text: str):
    """Sort 'DG #2' before 'DG #10'."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", text or "")]


def today() -> date:
    """Today's date (tests may pin it with app.config['TODAY_OVERRIDE'])."""
    try:
        from flask import current_app
        pinned = current_app.config.get("TODAY_OVERRIDE")
    except RuntimeError:
        pinned = None
    return pinned or local_today()


def json_body() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ApiError("Request body must be a JSON object")
    return data


def parse_date(value, field="date") -> date:
    if isinstance(value, date):
        return value
    if not value:
        raise ApiError(f"'{field}' is required")
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise ApiError(f"'{field}' must be a date in YYYY-MM-DD format")


def opt_date(value, field="date"):
    return parse_date(value, field) if value else None


def to_int(value, field, minimum=0, default=0) -> int:
    if value is None or value == "":
        return default
    try:
        f = float(value)
    except (TypeError, ValueError):
        raise ApiError(f"'{field}' must be a whole number")
    if not math.isfinite(f) or f != int(f):
        raise ApiError(f"'{field}' must be a whole number")
    n = int(f)
    if minimum is not None and n < minimum:
        raise ApiError(f"'{field}' cannot be less than {minimum}")
    return n


def to_float(value, field, minimum=0.0, default=0.0) -> float:
    if value is None or value == "":
        return default
    try:
        f = float(value)
    except (TypeError, ValueError):
        raise ApiError(f"'{field}' must be a number")
    if not math.isfinite(f):
        raise ApiError(f"'{field}' must be a number")
    if minimum is not None and f < minimum:
        raise ApiError(f"'{field}' cannot be less than {minimum}")
    return round(f, 2)


def clean_str(value, max_len=5000) -> str:
    return str(value or "").strip()[:max_len]


def date_range_args(default_days=30, max_days=400):
    """Read ?from=&to= query args (inclusive)."""
    end = opt_date(request.args.get("to"), "to") or today()
    start = opt_date(request.args.get("from"), "from") or (end - timedelta(days=default_days - 1))
    if start > end:
        raise ApiError("'from' must be on or before 'to'")
    if (end - start).days >= max_days:
        raise ApiError(f"Date range cannot exceed {max_days} days")
    return start, end


MAX_SHEET_DAYS = 31  # longest list of dates the multi-day entry sheets accept


def date_list(raw, label="dates", limit=MAX_SHEET_DAYS):
    """'2026-11-09,2026-11-10' -> sorted unique [date, ...] (1..limit dates)."""
    items = [x.strip() for x in (raw or "").split(",") if x.strip()]
    days = sorted({parse_date(x) for x in items})
    if not days:
        raise ApiError(f"Choose at least one date ({label})")
    if len(days) > limit:
        raise ApiError(f"Choose at most {limit} dates")
    return days


def clean_email(value) -> str:
    """'' or a single valid address (used for compliance reminders and scheduled reports)."""
    from .mailer import EMAIL_RE
    email = clean_str(value, 128)
    if email and not EMAIL_RE.match(email):
        raise ApiError(f"'{email}' is not a valid email address")
    return email


def accessible_malls(user):
    """Active malls assigned to the user on the Users page (administrators included - no exceptions)."""
    return [m for m in user.malls if m.is_active]


def my_mall_ids(user) -> set:
    """Ids of every mall assigned to the user (active or not)."""
    return {m.id for m in user.malls}


def has_all_malls(user) -> bool:
    """True when every active mall is assigned to the user (needed for company-wide actions)."""
    active = set(db_session.scalars(select(Mall.id).where(Mall.is_active)))
    return active <= my_mall_ids(user)


def get_mall(mall_id) -> Mall:
    mid = to_int(mall_id, "mall_id", minimum=1, default=None)
    if mid is None:
        raise ApiError("'mall_id' is required")
    mall = db_session.get(Mall, mid)
    if not mall or (not mall.is_active and not g.user.is_admin):
        raise ApiError("Project not found", 404)
    if not g.user.can_access_mall(mall.id):
        raise ApiError("You do not have access to this project", 403)
    return mall


def require_footfall(mall):
    """Footfall & parking is kept only for projects whose segment has it (malls) - not business parks etc."""
    if not mall.has_footfall:
        raise ApiError(f"Footfall & parking is not kept for {mall.name} ({mall.segment or 'no segment'} projects "
                       "have only manpower and equipment)", 400)


def require_view(form: str):
    if not g.user.can(form, "view"):
        raise ApiError("Your role does not have access to this form", 403)


def edit_state(user, form: str, day: date):
    """Return (editable, reason_if_not)."""
    if not user.can(form, "edit"):
        return False, "Your role has view-only access to this form."
    if day > today():
        return False, "Future dates cannot be filled."
    limit = user.role.backdate_days
    if not user.is_admin and limit is not None and (today() - day).days > limit:
        return False, (f"Entries older than {limit} day(s) are locked for your role. "
                       "Contact an administrator to change them.")
    return True, None


def require_edit(form: str, day: date):
    ok, reason = edit_state(g.user, form, day)
    if not ok:
        raise ApiError(reason, 403)
