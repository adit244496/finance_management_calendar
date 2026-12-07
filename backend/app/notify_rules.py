"""Controls of the automatic notifications (Administration -> Email reports -> Automatic notifications).

Every automatic email has: on / off, bell / email / both (where both make sense), send time (and weekday for
weekly ones) and extra CC addresses. Entry alerts keep their controls in EntryAlertSettings (also edited in the
Alert control centre); the others in NotificationRule rows, created with defaults that match how they worked
before these controls existed.
"""
from datetime import datetime, time as dtime

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .db import db_session
from .mailer import parse_addresses

# key -> what the admin page shows, and the defaults (= the behaviour before the controls existed)
KINDS = {
    "entry_alerts": {
        "title": "Missed & half-filled entry alerts",
        "about": "Tells each project's entry staff which daily reports (footfall, manpower, equipment) are still not "
                 "filled or only half filled a few days later. Button opens those days in Daily entry.",
        "who": "Staff assigned to the project who may enter that report",
        "channels": ("app", "email", "both"), "weekly": False,
        "more": {"label": "More settings in Alert control centre", "path": "/admin/entry-alerts"},
    },
    "compliance_reminders": {
        "title": "Legal compliance renewal reminders",
        "about": "Licence / approval about to expire or expired, by the reminder ladder and escalation matrix. "
                 "Button opens the licence in Legal compliance.",
        "who": "People on the project's escalation matrix (Level 1 – 4)",
        "channels": ("app", "email", "both"), "weekly": False,
        "default": {"enabled": True, "channel": "both", "send_time": "00:00"},
        "more": {"label": "Reminder days in Legal compliance → Escalation", "path": "/compliance/escalation"},
    },
    "compliance_digest": {
        "title": "Legal compliance daily digest",
        "about": "One summary email a day instead of single reminders, for people who chose a daily digest "
                 "(bell → settings). Button opens Legal compliance.",
        "who": "People who chose one daily email",
        "channels": ("email",), "weekly": False,
        "default": {"enabled": True, "channel": "email", "send_time": "08:00"},
    },
    "ppm_plan": {
        "title": "PPM year plan not submitted",
        "about": "From 1 Apr, while a project's PPM plan for the financial year is not submitted: the due and lock "
                 "dates. Sent on the first day and then once a week. Button opens the project's Year planner.",
        "who": "Administrators and people who manage PPM schedules or submit the plan for the project",
        "channels": ("app", "email", "both"), "weekly": True,
        "default": {"enabled": True, "channel": "email", "send_time": "00:00", "weekday": 0},
    },
}
WEEKDAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")


def rule(kind):
    """NotificationRule of a kind (not entry_alerts), created with the defaults on first use."""
    from flask import current_app
    from .models import NotificationRule
    row = db_session.scalar(select(NotificationRule).where(NotificationRule.kind == kind))
    if row is None:
        d = dict(KINDS[kind]["default"])
        if kind == "compliance_digest" and current_app.config.get("RENEWAL_DIGEST_HOUR") is not None:
            d["send_time"] = f"{int(current_app.config['RENEWAL_DIGEST_HOUR']):02d}:00"  # the old setting, if given
        row = NotificationRule(kind=kind, cc="", **d)
        db_session.add(row)
        try:
            db_session.commit()
        except IntegrityError:
            db_session.rollback()
            row = db_session.scalar(select(NotificationRule).where(NotificationRule.kind == kind))
    return row


def _store(kind):
    if kind == "entry_alerts":
        from .entry_alerts import get_settings
        return get_settings()
    return rule(kind)


def send_at(hhmm) -> dtime:
    try:
        h, m = (int(x) for x in (hhmm or "00:00").split(":"))
        return dtime(h, m)
    except ValueError:
        return dtime(0, 0)


def time_reached(kind, now: datetime) -> bool:
    return now.time() >= send_at(_store(kind).send_time)


def enabled(kind) -> bool:
    return bool(_store(kind).enabled)


def by_app(kind) -> bool:
    return _store(kind).channel in ("app", "both")


def by_email(kind) -> bool:
    return _store(kind).channel in ("email", "both")


def cc_of(kind):
    """Valid extra CC addresses of a kind."""
    return parse_addresses(_store(kind).cc or "")[0]


def as_dict(kind):
    from .models import iso
    s = _store(kind)
    meta = KINDS[kind]
    return {"kind": kind, "title": meta["title"], "about": meta["about"], "who": meta["who"],
            "channels": list(meta["channels"]), "weekly": meta["weekly"], "more": meta.get("more"),
            "enabled": bool(s.enabled), "channel": s.channel, "send_time": s.send_time,
            "weekday": getattr(s, "weekday", None), "cc": s.cc or "",
            "updated_by": s.updated_by_name, "updated_at": iso(s.updated_at)}


def all_rules():
    return [as_dict(k) for k in KINDS]
