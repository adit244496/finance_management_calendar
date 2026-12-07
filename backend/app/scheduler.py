"""Scheduled email reports: period/next-run calculation, running a schedule, and the background loop.

Times are server local time. The loop wakes every SCHEDULER_INTERVAL seconds and sends every active
schedule whose next_run_at has passed. A run is *claimed* with a conditional UPDATE, so even with
several worker processes (or the Flask debug reloader) each email is sent exactly once.
If the server was down at the scheduled time, the missed email is sent once on the next start.
"""
import calendar
import logging
import os
import threading
import time
from datetime import date, datetime, timedelta

from sqlalchemy import select, update

from .audit import audit
from .db import db_session, single_runner
from .mailer import MailError, app_url, parse_addresses, send_mail
from .models import Mall, ReportDispatch, ReportSchedule
from .report_export import REPORT_LABELS, build_html, build_text, build_workbook, collect, period_label
from .clock import local_now

log = logging.getLogger("app.scheduler")
FREQ_TITLES = {"daily": "Daily", "weekly": "Weekly", "monthly": "Monthly", "yearly": "Annual"}


# --------------------------------------------------------------------------- periods & next run
def _parse_time(hhmm):
    h, m = (int(x) for x in (hhmm or "09:00").split(":"))
    return h, m


def _clamp_day(year, month, day):
    return min(max(1, day), calendar.monthrange(year, month)[1])


def report_period(s: ReportSchedule, run_day: date):
    """The date range an email sent on run_day reports on."""
    if s.frequency == "daily":
        d = run_day if s.report_day == "same" else run_day - timedelta(days=1)
        return d, d
    if s.frequency == "weekly":  # previous full week, Monday - Sunday
        end = run_day - timedelta(days=run_day.weekday() + 1)
        return end - timedelta(days=6), end
    if s.frequency == "monthly":  # previous calendar month
        end = run_day.replace(day=1) - timedelta(days=1)
        return end.replace(day=1), end
    # yearly: previous financial year (April - March)
    fy_start = date(run_day.year if run_day.month >= 4 else run_day.year - 1, 4, 1)
    return date(fy_start.year - 1, 4, 1), fy_start - timedelta(days=1)


def next_run(s: ReportSchedule, after: datetime) -> datetime:
    """First scheduled send time strictly after `after`."""
    h, m = _parse_time(s.send_time)
    d = after.date()
    if s.frequency == "daily":
        cand = datetime(d.year, d.month, d.day, h, m)
        return cand if cand > after else cand + timedelta(days=1)
    if s.frequency == "weekly":
        cand = datetime(d.year, d.month, d.day, h, m) + timedelta(days=(s.weekday - d.weekday()) % 7)
        return cand if cand > after else cand + timedelta(days=7)
    if s.frequency == "monthly":
        y, mo = d.year, d.month
        for _ in range(3):
            cand = datetime(y, mo, _clamp_day(y, mo, s.day_of_month), h, m)
            if cand > after:
                return cand
            y, mo = (y + 1, 1) if mo == 12 else (y, mo + 1)
    y = d.year  # yearly
    for _ in range(3):
        cand = datetime(y, s.month, _clamp_day(y, s.month, s.day_of_month), h, m)
        if cand > after:
            return cand
        y += 1
    raise ValueError("could not compute next run")


def describe(s: ReportSchedule) -> str:
    t = s.send_time
    if s.frequency == "daily":
        return f"Every day at {t} – {'same day' if s.report_day == 'same' else 'previous day'}"
    if s.frequency == "weekly":
        return f"Every {calendar.day_name[s.weekday]} at {t} – previous week (Mon–Sun)"
    if s.frequency == "monthly":
        return f"Monthly on day {s.day_of_month} at {t} – previous month"
    return f"Every year on {s.day_of_month} {calendar.month_name[s.month]} at {t} – previous financial year"


# --------------------------------------------------------------------------- run
def schedule_malls(s: ReportSchedule):
    if s.all_malls:
        return db_session.scalars(select(Mall).where(Mall.is_active)).all()
    return [m for m in s.malls if m.is_active]


def build_report(s: ReportSchedule, start: date, end: date):
    malls = schedule_malls(s)
    if not malls:
        raise MailError("No active projects selected for this report")
    reports = s.report_list or ["footfall", "manpower", "equipment"]
    data = collect(malls, start, end, reports)
    title = f"{FREQ_TITLES[s.frequency]} DSR report"
    xlsx = build_workbook(data, reports) if s.attach_excel else None
    return data, reports, title, xlsx


def run_schedule(s: ReportSchedule, trigger="schedule", run_at: datetime | None = None, user=None, to_override=None):
    """Build and send one email for schedule `s`. Always records a ReportDispatch; returns it."""
    run_at = run_at or local_now()
    start, end = report_period(s, run_at.date())
    to, _ = parse_addresses(to_override if to_override else s.recipients)
    cc, _ = ([], []) if to_override else parse_addresses(s.cc)
    subject = (s.subject.strip() or f"{FREQ_TITLES[s.frequency]} DSR report") + f" – {period_label(start, end)}"
    d = ReportDispatch(schedule_id=s.id, schedule_name=s.name, trigger=trigger, ran_at=local_now(),
                       period_from=start, period_to=end, recipients=", ".join(to + cc), subject=subject,
                       status="", error="", attachment_bytes=0,
                       user_name=user.display_name if user else "scheduler")
    try:
        data, reports, title, xlsx = build_report(s, start, end)
        html_body = build_html(data, reports, f"{title}", s.name, app_url())
        text_body = build_text(data, reports, title)
        attachments = []
        if xlsx:
            fname = f"DSR_{s.frequency}_{start:%Y%m%d}" + ("" if start == end else f"_{end:%Y%m%d}") + ".xlsx"
            attachments.append((fname, xlsx, "application",
                                "vnd.openxmlformats-officedocument.spreadsheetml.sheet"))
            d.attachment_bytes = len(xlsx)
        send_mail(to, subject, html_body, text_body, cc=cc, attachments=attachments)
        d.status = "sent"
    except Exception as e:  # recorded, never raised into the scheduler loop
        log.exception("Report email failed for schedule %s", s.id)
        d.status, d.error = "failed", str(e)[:2000]
    if trigger != "test":
        s.last_run_at, s.last_status, s.last_error = d.ran_at, d.status, d.error
    db_session.add(d)
    audit("report_email_" + d.status, f"{s.name}: {subject} -> {d.recipients or 'no recipients'}"
          + (f" ({d.error[:120]})" if d.error else ""), entity="report_schedule", entity_id=s.id, user=user)
    db_session.commit()
    return d


def run_due(now: datetime | None = None):
    """Send every due schedule once. Returns number of emails attempted."""
    now = now or local_now()
    due = db_session.execute(select(ReportSchedule.id, ReportSchedule.next_run_at).where(
        ReportSchedule.is_active, ReportSchedule.next_run_at.is_not(None),
        ReportSchedule.next_run_at <= now)).all()
    sent = 0
    for sid, scheduled in due:
        s = db_session.get(ReportSchedule, sid)
        new_next = next_run(s, now)
        claimed = db_session.execute(
            update(ReportSchedule).where(ReportSchedule.id == sid, ReportSchedule.next_run_at == scheduled)
            .values(next_run_at=new_next).execution_options(synchronize_session=False)).rowcount
        db_session.commit()
        if not claimed:
            continue  # another worker took it
        db_session.refresh(s)
        run_schedule(s, trigger="schedule", run_at=scheduled)
        sent += 1
    return sent


# --------------------------------------------------------------------------- background thread
_started = False


def start_scheduler(app):
    """Start the background loop once per process (skipped in the debug reloader's parent process)."""
    global _started
    if _started or app.config.get("TESTING"):
        return False
    if app.debug and os.environ.get("WERKZEUG_RUN_MAIN") != "true":
        return False
    _started = True
    interval = app.config["SCHEDULER_INTERVAL"]

    def loop():
        log.info("Report scheduler started (every %ss)", interval)
        while True:
            try:
                with app.app_context(), single_runner() as mine:
                    if mine:  # another copy of the app (scale-out) is already running this round
                        n = run_due()
                        if n:
                            log.info("Report scheduler sent %s email(s)", n)
                        from .ppm_plan import run_plan_alerts
                        run_plan_alerts()
                        from .compliance import run_compliance_reminders
                        run_compliance_reminders()  # legal compliance reminders (does real work every 10 minutes)
                        from .entry_alerts import run_entry_alerts
                        run_entry_alerts()  # missed / half-filled entry alerts (once a day at the chosen time)
            except Exception:
                log.exception("Report scheduler tick failed")
            finally:
                db_session.remove()
            time.sleep(interval)

    threading.Thread(target=loop, name="report-scheduler", daemon=True).start()
    return True
