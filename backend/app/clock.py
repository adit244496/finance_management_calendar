"""The business clock: the current date and time in APP_TIMEZONE (default India, Asia/Kolkata).

Servers do not all run on local time - Azure runs on UTC - so nothing in the app reads the server clock
directly. "Today", the entry back-dating windows, the daily alerts and the report send times all use
local_now() / local_today(). Values are naive datetimes in the business time zone, the same form the
app has always stored (timestamps that are explicitly UTC still use models.utcnow()).
"""
from datetime import date, datetime, timedelta, timezone

from .config import Config

# India has no daylight saving, so a fixed +05:30 is exact if the time zone database is missing
# (Windows without the tzdata package).
_FIXED = {"Asia/Kolkata": timezone(timedelta(hours=5, minutes=30), "IST"), "Asia/Calcutta": timezone(timedelta(hours=5, minutes=30), "IST"),
          "UTC": timezone.utc}


def _load(name: str):
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name)
    except Exception:  # unknown name or no tz database
        if name in _FIXED:
            return _FIXED[name]
        raise RuntimeError(f"APP_TIMEZONE '{name}' is not a known time zone (e.g. Asia/Kolkata); "
                           "on Windows install the tzdata package (pip install tzdata)") from None


TZ = _load(Config.APP_TIMEZONE)


def local_now() -> datetime:
    """Current date and time in the business time zone (naive)."""
    return datetime.now(TZ).replace(tzinfo=None)


def local_today() -> date:
    return local_now().date()
