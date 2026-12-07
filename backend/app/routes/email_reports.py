"""Admin API: mail server settings / test email, automatic notification controls, scheduled report emails,
delivery history."""
import calendar
import re

from flask import Blueprint, Response, g, jsonify, request
from sqlalchemy import select

from ..audit import audit, diff
from ..auth import perm_required
from ..db import db_session
from .. import notify_rules as rules
from ..mailer import (SECURITY, EMAIL_RE, MailError, encrypt_secret, env_mail_settings, mail_settings,
                      parse_addresses, render, send_mail, smtp_status)
from ..models import (REPORT_FREQUENCIES, REPORT_KINDS, Mall, ReportDispatch, ReportSchedule, iso, utcnow)
from ..report_export import REPORT_LABELS, period_label
from ..scheduler import build_report, describe, next_run, report_period, run_schedule
from ..utils import ApiError, accessible_malls, clean_str, has_all_malls, json_body, my_mall_ids, opt_date, to_int

from ..segments import segment_names
from ..clock import local_now

bp = Blueprint("email_reports", __name__, url_prefix="/api/admin/email")


def _mine(s: ReportSchedule) -> bool:
    """A schedule the signed-in user may see: its projects are all theirs ('all projects' needs every mall)."""
    if s.all_malls:
        return has_all_malls(g.user)
    return {m.id for m in s.malls} <= my_mall_ids(g.user)


def _schedule(sid):
    s = db_session.get(ReportSchedule, sid)
    if not s or not _mine(s):
        raise ApiError("Schedule not found", 404)
    return s


def _dict(s: ReportSchedule):
    now = local_now()
    nxt = s.next_run_at
    start, end = report_period(s, (nxt or now).date())
    return {"id": s.id, "name": s.name, "is_active": s.is_active, "frequency": s.frequency,
            "send_time": s.send_time, "weekday": s.weekday, "day_of_month": s.day_of_month, "month": s.month,
            "report_day": s.report_day, "reports": s.report_list, "all_malls": s.all_malls,
            "mall_ids": [m.id for m in s.malls], "mall_codes": [m.code for m in s.malls],
            "recipients": s.recipients, "cc": s.cc, "subject": s.subject, "attach_excel": s.attach_excel,
            "description": describe(s), "next_run_at": iso(nxt) if s.is_active else None,
            "next_period": period_label(start, end) if s.is_active else None,
            "last_run_at": iso(s.last_run_at), "last_status": s.last_status, "last_error": s.last_error,
            "recipient_count": len(parse_addresses(s.recipients)[0]) + len(parse_addresses(s.cc)[0])}


TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


def _company_wide(what):
    """The mail server and the automatic notifications cover every project."""
    if not has_all_malls(g.user):
        raise ApiError(f"{what} covers every project – only a user with access to every project can change it", 403)


@bp.get("/status")
@perm_required("email_reports.manage")
def status():
    return jsonify({**smtp_status(), "server_time": iso(local_now()), "base_url": smtp_status()["link_base"],
                    "can_change": has_all_malls(g.user)})


@bp.put("/server")
@perm_required("email_reports.manage")
def save_server():
    """Mail server settings. The password is only replaced when a new one is typed (or cleared on request)."""
    _company_wide("The mail server")
    data = json_body()
    s = mail_settings()
    host = clean_str(data.get("host"), 255)
    security = (data.get("security") or "starttls").strip().lower()
    if security not in SECURITY:
        raise ApiError("Security must be STARTTLS, SSL or none")
    port = to_int(data.get("port") or (465 if security == "ssl" else 587), "Port", minimum=1)
    if port > 65535:
        raise ApiError("Port must be between 1 and 65535")
    timeout = to_int(data.get("timeout") or 30, "Timeout", minimum=5)
    if timeout > 120:
        raise ApiError("Timeout must be at most 120 seconds")
    user = clean_str(data.get("user"), 255)
    from_addr = clean_str(data.get("from_address"), 255)
    if from_addr and not EMAIL_RE.match(from_addr):
        raise ApiError("Sender address is not a valid email address")
    if host and not (from_addr or EMAIL_RE.match(user or "")):
        raise ApiError("Enter the sender address (or a user name that is an email address)")
    app_url = clean_str(data.get("app_url"), 255).rstrip("/")
    if app_url and not re.match(r"^https?://[^\s/]+", app_url):
        raise ApiError("App address must start with http:// or https://")
    before = {"host": s.host, "port": s.port, "security": s.security, "user": s.username, "from": s.from_addr,
              "from_name": s.from_name, "timeout": s.timeout, "app_url": s.app_url}
    s.host, s.port, s.security, s.username, s.from_addr = host, port, security, user, from_addr
    s.from_name = clean_str(data.get("from_name"), 128) or "Facility DSR"
    s.timeout, s.app_url = timeout, app_url
    pw_changed = False
    if data.get("clear_password"):
        pw_changed, s.password_enc = bool(s.password_enc), ""
    elif data.get("password"):
        s.password_enc, pw_changed = encrypt_secret(str(data["password"])), True
    s.updated_by_name, s.updated_at = g.user.display_name, utcnow()
    after = {"host": s.host, "port": s.port, "security": s.security, "user": s.username, "from": s.from_addr,
             "from_name": s.from_name, "timeout": s.timeout, "app_url": s.app_url}
    changes = diff(before, after)
    if changes or pw_changed:
        audit("mail_server_updated", "Mail server settings changed" + (" (password changed)" if pw_changed else ""),
              entity="email", details={"changes": changes})  # the password itself is never logged
    db_session.commit()
    return jsonify({**smtp_status(), "message": "Mail server saved – send a test email to check it"})


@bp.post("/server/import-env")
@perm_required("email_reports.manage")
def import_env():
    """One-time copy of the old SMTP_* lines of backend/.env into the app (they are not used for sending)."""
    _company_wide("The mail server")
    env = env_mail_settings()
    if not env:
        raise ApiError("backend/.env has no mail server settings to copy", 404)
    s = mail_settings()
    if s.host:
        raise ApiError("A mail server is already set in the app", 409)
    s.host, s.port, s.username, s.from_addr = env["host"], env["port"], env["username"], env["from_addr"]
    s.security = env["security"] if env["security"] in SECURITY else "starttls"
    s.from_name, s.timeout = env["from_name"] or "Facility DSR", env["timeout"] or 30
    s.password_enc = encrypt_secret(env["password"] or "")
    s.updated_by_name, s.updated_at = g.user.display_name, utcnow()
    audit("mail_server_updated", "Mail server settings copied from backend/.env", entity="email")
    db_session.commit()
    return jsonify({**smtp_status(), "message": "Mail server copied from backend/.env – send a test email to check it"})


@bp.post("/test")
@perm_required("email_reports.manage")
def test_email():
    to, bad = parse_addresses(json_body().get("to") or "")
    if bad or not to:
        raise ApiError("Enter a valid email address")
    st = smtp_status()
    page, text = render(kicker="Test email", title="Email is working", tone="good",
                        intro=["This test message confirms that Facility DSR can send email with the mail server set in "
                               "Administration → Email reports."],
                        details=[("Mail server", f"{st['host']}:{st['port']} · {(st['security'] or '').upper()}"),
                                 ("Sender", f"{st['from_name']} <{st['from']}>"),
                                 ("Sent by", g.user.display_name), ("Sent at", f"{local_now():%d %b %Y %H:%M}")],
                        button=("Open Email reports", "/admin/email-reports"),
                        why="An administrator sent this test from Administration → Email reports.")
    try:
        send_mail(to, "Facility DSR – test email", page, text)
    except MailError as e:
        audit("report_email_test_failed", f"Test email to {', '.join(to)} failed", entity="email", details={"error": str(e)})
        db_session.commit()
        raise ApiError(str(e), 502)
    audit("report_email_test", f"Test email sent to {', '.join(to)}", entity="email")
    db_session.commit()
    return jsonify({"message": f"Test email sent to {', '.join(to)}"})


# --------------------------------------------------------------------------- automatic notifications
@bp.get("/notifications")
@perm_required("email_reports.manage")
def notifications_get():
    return jsonify({"rules": rules.all_rules(), "weekdays": list(rules.WEEKDAYS), "can_change": has_all_malls(g.user),
                    "mail_ready": smtp_status()["configured"]})


@bp.put("/notifications/<kind>")
@perm_required("email_reports.manage")
def notifications_save(kind):
    if kind not in rules.KINDS:
        raise ApiError("Unknown notification", 404)
    _company_wide("This notification")
    if kind == "entry_alerts" and not g.user.has("alerts.manage"):
        raise ApiError("Changing entry alerts needs the Alert control centre right", 403)
    meta = rules.KINDS[kind]
    data = json_body()
    row = rules._store(kind)
    before = rules.as_dict(kind)
    channel = data.get("channel", row.channel)
    if channel not in meta["channels"]:
        raise ApiError("Choose bell, email or both")
    send_time = (data.get("send_time") or row.send_time or "00:00").strip()
    if not TIME_RE.match(send_time):
        raise ApiError("Send time must be HH:MM (24-hour)")
    cc_text = data.get("cc", row.cc) or ""
    cc, bad = parse_addresses(cc_text)
    if bad:
        raise ApiError(f"Not a valid email address: {', '.join(bad)}")
    row.enabled = bool(data.get("enabled", row.enabled))
    row.channel, row.send_time, row.cc = channel, send_time, "\n".join(cc)
    if meta["weekly"]:
        wd = to_int(data.get("weekday", row.weekday if row.weekday is not None else 0), "Weekday", minimum=0)
        if wd > 6:
            raise ApiError("Choose a weekday")
        row.weekday = wd
    row.updated_by_name, row.updated_at = g.user.display_name, utcnow()
    after = rules.as_dict(kind)
    keys = ("enabled", "channel", "send_time", "weekday", "cc")
    changes = diff({k: before[k] for k in keys}, {k: after[k] for k in keys})
    if changes:
        audit("notification_rule_updated", f"Automatic notification changed: {meta['title']}", entity="email",
              details={"kind": kind, "changes": changes})
    db_session.commit()
    return jsonify({**rules.as_dict(kind), "message": f"{meta['title']}: saved"})


@bp.get("/schedules")
@perm_required("email_reports.manage")
def schedules():
    rows = db_session.scalars(select(ReportSchedule).order_by(ReportSchedule.name)).unique().all()
    return jsonify([_dict(s) for s in rows if _mine(s)])


def _apply(s: ReportSchedule, data):
    s.name = clean_str(data.get("name"), 128)
    if not s.name:
        raise ApiError("Give the report a name")
    freq = data.get("frequency")
    if freq not in REPORT_FREQUENCIES:
        raise ApiError("Choose daily, weekly, monthly or yearly")
    s.frequency = freq
    t = str(data.get("send_time") or "09:00")
    try:
        h, m = (int(x) for x in t.split(":"))
        assert 0 <= h < 24 and 0 <= m < 60
    except Exception:
        raise ApiError("Send time must be HH:MM")
    s.send_time = f"{h:02d}:{m:02d}"
    s.weekday = to_int(data.get("weekday"), "weekday", default=0)
    if s.weekday > 6:
        raise ApiError("Invalid weekday")
    s.day_of_month = to_int(data.get("day_of_month"), "day of month", minimum=1, default=1)
    if s.day_of_month > 31:
        raise ApiError("Day of month must be 1–31")
    s.month = to_int(data.get("month"), "month", minimum=1, default=4)
    if s.month > 12:
        raise ApiError("Invalid month")
    s.report_day = "same" if data.get("report_day") == "same" else "previous"
    reports = [r for r in (data.get("reports") or []) if r in REPORT_KINDS]
    if not reports:
        raise ApiError("Choose at least one report")
    s.reports = ",".join(r for r in REPORT_KINDS if r in reports)
    s.all_malls = bool(data.get("all_malls"))
    if s.all_malls and not has_all_malls(g.user):
        raise ApiError("'All projects' needs access to every project – choose your projects instead")
    ids = {to_int(i, "mall_ids", minimum=1) for i in data.get("mall_ids") or []}
    if ids - my_mall_ids(g.user):
        raise ApiError("You can only choose your own projects")
    s.malls = [] if s.all_malls else db_session.scalars(select(Mall).where(Mall.id.in_(ids))).all() if ids else []
    if not s.all_malls and not s.malls:
        raise ApiError("Choose at least one project, or 'All projects'")
    to, bad = parse_addresses(data.get("recipients") or "")
    cc, bad_cc = parse_addresses(data.get("cc") or "")
    if bad or bad_cc:
        raise ApiError(f"Invalid email address: {', '.join(bad + bad_cc)}")
    if not to:
        raise ApiError("Add at least one recipient")
    in_to = {a.lower() for a in to}
    cc = [a for a in cc if a.lower() not in in_to]  # no duplicates between To and CC
    s.recipients, s.cc = "\n".join(to), "\n".join(cc)
    s.subject = clean_str(data.get("subject"), 200)
    s.attach_excel = bool(data.get("attach_excel", True))
    s.is_active = bool(data.get("is_active", True))
    s.next_run_at = next_run(s, local_now()) if s.is_active else None


@bp.post("/schedules")
@perm_required("email_reports.manage")
def schedule_create():
    s = ReportSchedule(created_by_id=g.user.id)
    _apply(s, json_body())
    db_session.add(s)
    db_session.flush()
    audit("report_schedule_created", f"Email report '{s.name}' created ({describe(s)})", entity="report_schedule",
          entity_id=s.id, details={"recipients": s.recipients, "cc": s.cc, "reports": s.reports})
    db_session.commit()
    return jsonify(_dict(s)), 201


@bp.put("/schedules/<int:sid>")
@perm_required("email_reports.manage")
def schedule_update(sid):
    s = _schedule(sid)
    _apply(s, json_body())
    audit("report_schedule_updated", f"Email report '{s.name}' updated ({describe(s)})", entity="report_schedule",
          entity_id=s.id, details={"recipients": s.recipients, "cc": s.cc, "reports": s.reports})
    db_session.commit()
    return jsonify(_dict(s))


@bp.delete("/schedules/<int:sid>")
@perm_required("email_reports.manage")
def schedule_delete(sid):
    s = _schedule(sid)
    audit("report_schedule_deleted", f"Email report '{s.name}' deleted", entity="report_schedule", entity_id=s.id)
    db_session.delete(s)
    db_session.commit()
    return jsonify({"message": "Email report deleted"})


@bp.post("/schedules/<int:sid>/send-now")
@perm_required("email_reports.manage")
def send_now(sid):
    """Send immediately (does not change the schedule). Optional 'to' sends only to that address."""
    s = _schedule(sid)
    data = request.get_json(silent=True) or {}
    to_override = None
    if data.get("to"):
        to, bad = parse_addresses(data["to"])
        if bad or not to:
            raise ApiError("Enter a valid email address")
        to_override = ", ".join(to)
    d = run_schedule(s, trigger="test" if to_override else "manual", user=g.user, to_override=to_override)
    if d.status != "sent":
        raise ApiError(d.error or "Sending failed", 502)
    return jsonify({"message": f"Report sent to {d.recipients}", "dispatch": d.to_dict()})


@bp.get("/schedules/<int:sid>/excel")
@perm_required("email_reports.manage")
def download_excel(sid):
    """Download the Excel report this schedule would send (for the next period, or ?date=)."""
    s = _schedule(sid)
    day = opt_date(request.args.get("date"), "date") or (s.next_run_at or local_now()).date()
    start, end = report_period(s, day)
    try:
        _, _, _, xlsx = build_report(s, start, end)
    except MailError as e:
        raise ApiError(str(e))
    if xlsx is None:  # attachments switched off for this schedule – still allow a download
        from ..report_export import build_workbook, collect
        from ..scheduler import schedule_malls
        reports = s.report_list
        xlsx = build_workbook(collect(schedule_malls(s), start, end, reports), reports)
    name = f"DSR_{s.frequency}_{start:%Y%m%d}" + ("" if start == end else f"_{end:%Y%m%d}") + ".xlsx"
    return Response(xlsx, mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


@bp.get("/dispatches")
@perm_required("email_reports.manage")
def dispatches():
    q = select(ReportDispatch).order_by(ReportDispatch.id.desc()).limit(200)
    if request.args.get("schedule_id"):
        q = q.where(ReportDispatch.schedule_id == to_int(request.args["schedule_id"], "schedule_id"))
    ok = {s.id for s in db_session.scalars(select(ReportSchedule)).unique().all() if _mine(s)}
    return jsonify([d.to_dict() for d in db_session.scalars(q) if d.schedule_id in ok])


@bp.get("/options")
@perm_required("email_reports.manage")
def options():
    malls = accessible_malls(g.user)
    return jsonify({"all_malls_allowed": has_all_malls(g.user),
                    "reports": [{"key": k, "label": REPORT_LABELS[k]} for k in REPORT_KINDS],
                    "malls": [m.to_dict() for m in malls],
                    "segments": segment_names(),
                    "weekdays": list(calendar.day_name), "months": list(calendar.month_name)[1:]})
