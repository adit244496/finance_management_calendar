"""Alert control centre: settings, a preview of today's alerts, and "send now"."""
import re

from flask import Blueprint, g, jsonify

from ..audit import audit, diff
from ..auth import perm_required
from ..db import db_session
from ..entry_alerts import CHANNELS, FORM_TITLES, get_settings, preview, send
from ..mailer import parse_addresses, smtp_status
from ..models import FORMS, utcnow
from ..utils import ApiError, has_all_malls, json_body, my_mall_ids, to_int, today

bp = Blueprint("entry_alerts", __name__, url_prefix="/api/admin/entry-alerts")
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _state(s):
    return {"settings": s.to_dict(), "forms": FORM_TITLES, "email_configured": bool(smtp_status().get("configured")),
            "can_change": has_all_malls(g.user)}


def _company_wide():
    """The settings and 'send now' cover every mall, so they need access to every mall."""
    if not has_all_malls(g.user):
        raise ApiError("These alerts cover every project – only a user with access to every project can change or send them", 403)


@bp.get("")
@perm_required("alerts.manage")
def alerts_get():
    return jsonify(_state(get_settings()))


@bp.put("")
@perm_required("alerts.manage")
def alerts_save():
    _company_wide()
    data = json_body()
    s = get_settings()
    before = s.to_dict()
    channel = data.get("channel", s.channel)
    if channel not in CHANNELS:
        raise ApiError("Choose how alerts are sent: bell, email or both")
    lookback = data.get("lookback", s.lookback)
    if lookback not in ("days", "window"):
        raise ApiError("Choose how far back to look")
    forms = [f for f in (data.get("forms") if data.get("forms") is not None else s.form_list) if f in FORMS]
    send_time = (data.get("send_time") or s.send_time or "09:00").strip()
    if not TIME_RE.match(send_time):
        raise ApiError("Send time must be HH:MM (24-hour)")
    grace = to_int(data.get("grace_days", s.grace_days), "Days late", minimum=1)
    days = to_int(data.get("lookback_days", s.lookback_days), "Look-back days", minimum=1)
    if grace > 14:
        raise ApiError("Alert after at most 14 days")
    if days > 90:
        raise ApiError("Look back at most 90 days")
    if days < grace:
        raise ApiError("Look back at least as many days as the delay before an alert")
    s.enabled = bool(data.get("enabled", s.enabled))
    s.channel, s.lookback, s.forms, s.send_time = channel, lookback, ",".join(forms), send_time
    s.grace_days, s.lookback_days = grace, days
    s.include_partial = bool(data.get("include_partial", s.include_partial))
    s.include_admins = bool(data.get("include_admins", s.include_admins))
    if "cc" in data:
        cc, bad = parse_addresses(data.get("cc") or "")
        if bad:
            raise ApiError(f"Not a valid email address: {', '.join(bad)}")
        s.cc = "\n".join(cc)
    s.updated_by_name, s.updated_at = g.user.display_name, utcnow()
    after = s.to_dict()
    keys = ("enabled", "channel", "grace_days", "lookback", "lookback_days", "forms", "include_partial", "include_admins",
            "send_time", "cc")
    changes = diff({k: before[k] for k in keys}, {k: after[k] for k in keys})
    if changes:
        audit("entry_alerts_updated", "Alert control centre settings changed", entity="entry_alerts", details={"changes": changes})
    db_session.commit()
    return jsonify({**_state(s), "message": "Alert settings saved"})


@bp.get("/preview")
@perm_required("alerts.manage")
def alerts_preview():
    """The alerts that today's run would send (with the current settings)."""
    mine = my_mall_ids(g.user)
    rows = [r for r in preview(get_settings(), today()) if r["mall"]["id"] in mine]  # only the user's malls
    return jsonify({"today": today().isoformat(), "rows": rows,
                    "people": len({r["id"] for row in rows for r in row["recipients"]})})


@bp.post("/run")
@perm_required("alerts.manage")
def alerts_run():
    """Send today's alerts now (also marks today as done, so the scheduled run does not repeat them)."""
    _company_wide()
    s = get_settings()
    result = send(s, today())
    audit("entry_alerts_sent", f"Entry alerts sent now: {result['summary']}", entity="entry_alerts")
    db_session.commit()
    return jsonify({**_state(s), "result": result, "message": result["summary"]})
