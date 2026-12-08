"""Yearly PPM plan rules: planning window, lock, submission and overdue alerts.

For financial year FY (1 Apr FY - 31 Mar FY+1):
  * planning opens   1 Jan FY   (three months before the previous financial year ends)
  * plan is due      1 Apr FY   (start of the financial year) - submitted with "Submit plan"
  * plan locks       1 Jul FY   (editable until 30 Jun); later changes need the
                                 'ppm_plan.override' right and a reason (audited)
If a project's plan is not submitted by 1 Apr, the people responsible (administrators and users
who manage PPM schedules or submit plans for that project) get an alert (email and / or the bell, as set in
Administration -> Email reports -> Automatic notifications) on the first scheduler run on/after 1 Apr at the
chosen time, and then every chosen weekday (Monday by default) until it is submitted.
"""
import html as _h
import logging
from datetime import date, datetime, timedelta

from flask import current_app
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .db import db_session
from . import notify_rules as rules
from .mailer import MailError, link, mail_ready, render, send_mail, table_html
from .models import Asset, Mall, Notification, PPMPlanStatus, PPMPlanWeek, PPMSchedule, User, iso
from .ppm import fy_of

log = logging.getLogger("app.ppm_plan")
RESPONSIBLE = ("maintenance.schedules", "ppm_plan.submit")


def fy_label(fy):
    return f"FY {fy}-{str(fy + 1)[-2:]}"


def sheet_upload_state(fy: int, today_: date, user=None):
    """(allowed, message) for uploading the plan sheet: only the NEXT financial year's plan, from 1 Jan until the
    current year ends (31 Mar) - it takes effect from that next FY. Downloading is allowed any time.
    Administrators (super admin) may upload any time, for the current financial year or a later one."""
    from .ppm import fy_of
    if user is not None and user.is_admin and fy >= fy_of(today_):
        return True, ""
    nxt = fy_of(today_) + 1
    if fy != nxt:
        return False, (f"Uploading a plan sheet is only for the next financial year ({fy_label(nxt)}), "
                       f"from 1 Jan {nxt} to 31 Mar {nxt}")
    if today_ < date(fy, 1, 1):
        return False, f"Uploading the {fy_label(fy)} plan sheet opens on 1 Jan {fy}"
    return True, ""


def window(fy: int, today_: date):
    opens, due, locks = date(fy, 1, 1), date(fy, 4, 1), date(fy, 7, 1)
    state = "not_open" if today_ < opens else "open" if today_ < locks else "locked"
    return {"fy": fy, "label": fy_label(fy), "opens": iso(opens), "due": iso(due), "locks": iso(locks),
            "last_edit_day": iso(locks - timedelta(days=1)), "state": state, "overdue": today_ >= due}


def edit_check(fy: int, user, today_: date):
    """(allowed, needs_reason, message) for changing the plan of `fy`."""
    w = window(fy, today_)
    if w["state"] == "not_open":
        return False, False, f"Planning for {w['label']} opens on {date(fy, 1, 1):%d %b %Y}"
    if w["state"] == "locked":
        if user.has("ppm_plan.override"):
            return True, True, f"The {w['label']} plan is locked since {date(fy, 7, 1):%d %b %Y}; changes need a reason"
        return False, False, (f"The {w['label']} plan was locked on {date(fy, 7, 1):%d %b %Y}. Ask someone with the right "
                              "'Edit the PPM plan after it is locked'")
    return user.has("maintenance.schedules"), False, ""


def status_row(mall_id, fy, create=False):
    row = db_session.scalar(select(PPMPlanStatus).where(PPMPlanStatus.mall_id == mall_id, PPMPlanStatus.fy == fy))
    if row is None and create:
        row = PPMPlanStatus(mall_id=mall_id, fy=fy)
        db_session.add(row)
        db_session.flush()
    return row


def status_dict(row):
    if not row or not row.submitted_at:
        return {"submitted": False}
    return {"submitted": True, "submitted_at": iso(row.submitted_at), "submitted_by": row.submitted_by_name}


def completeness(mall_id, fy):
    """Every active asset needs 'No PPM' or an active schedule; non-weekly schedules need planned weeks for fy."""
    start, end = date(fy, 4, 1), date(fy + 1, 3, 31)
    assets = db_session.scalars(select(Asset).where(Asset.mall_id == mall_id, Asset.is_active)).unique().all()
    scheds = db_session.scalars(select(PPMSchedule).join(Asset, PPMSchedule.asset_id == Asset.id).where(
        Asset.mall_id == mall_id, PPMSchedule.is_active)).unique().all()
    planned = set(db_session.scalars(select(PPMPlanWeek.schedule_id).where(PPMPlanWeek.fy == fy).distinct()))
    by_asset = {}
    for s in scheds:
        if s.start_date <= end and not (s.end_date and s.end_date < start):
            by_asset.setdefault(s.asset_id, []).append(s)
    missing = []
    for a in assets:
        if a.no_ppm:
            continue
        ss = by_asset.get(a.id, [])
        if not ss:
            missing.append({"asset": a.name, "reason": "No frequency chosen (pick one, or 'No PPM')"})
            continue
        for s in ss:
            if s.frequency != "weekly" and s.id not in planned:
                missing.append({"asset": a.name, "reason": f"{s.display_title}: weeks not planned for {fy_label(fy)}"})
    return {"complete": not missing and bool(assets), "assets": len(assets), "missing": missing}


def responsible_users(mall_id):
    users = db_session.scalars(select(User).where(User.is_active)).unique().all()
    return [u for u in users if u.can_access_mall(mall_id) and u.has(*RESPONSIBLE)]


def _alerts_from():
    return current_app.config.get("PPM_PLAN_ALERTS_FROM_FY") or 0


def alerts_for(user, today_: date):
    """In-app plan alerts for the projects this user is responsible for."""
    if not user.has(*RESPONSIBLE):
        return []
    from .utils import accessible_malls
    out = []
    cur = fy_of(today_)
    nxt = cur + 1
    for m in accessible_malls(user):
        if not m.is_active:
            continue
        st = status_row(m.id, cur)
        if not (st and st.submitted_at) and cur >= _alerts_from():
            out.append({"mall_id": m.id, "mall": m.name, "fy": cur, "label": fy_label(cur), "kind": "overdue",
                        "due": iso(date(cur, 4, 1)), "locks": iso(date(cur, 7, 1))})
        if window(nxt, today_)["state"] == "open":
            st2 = status_row(m.id, nxt)
            if not (st2 and st2.submitted_at):
                out.append({"mall_id": m.id, "mall": m.name, "fy": nxt, "label": fy_label(nxt), "kind": "upcoming",
                            "due": iso(date(nxt, 4, 1)), "locks": iso(date(nxt, 7, 1))})
    return out


def planner_link(mall_id, fy):
    return f"/maintenance/schedules?view=planner&mall={mall_id}&fy={fy}"


def run_plan_alerts(now: datetime | None = None):
    """Alert the people responsible for every project whose current-FY plan is not submitted.
    Sends on the first run on/after 1 Apr and then on the chosen weekday, at / after the chosen time;
    each project at most once a day."""
    from .clock import local_now
    from .utils import today as _today
    clock = now or local_now()
    today_ = now.date() if now else _today()
    fy = fy_of(today_)
    if today_ < date(fy, 4, 1) or fy < _alerts_from():
        return 0
    if not rules.enabled("ppm_plan") or not rules.time_reached("ppm_plan", clock):
        return 0
    by_app, by_email = rules.by_app("ppm_plan"), rules.by_email("ppm_plan") and mail_ready()
    if not by_app and not by_email:
        return 0  # email only, and no mail server yet: wait (nothing is claimed)
    weekday = rules.rule("ppm_plan").weekday
    weekday = 0 if weekday is None else weekday
    pending = []
    for m in db_session.scalars(select(Mall).where(Mall.is_active)):
        st = status_row(m.id, fy)
        if st is None:
            try:
                st = status_row(m.id, fy, create=True)
                db_session.commit()
            except IntegrityError:
                db_session.rollback()
                st = status_row(m.id, fy)
        if st.submitted_at:
            continue
        if st.last_alert_on is not None and (st.last_alert_on >= today_ or today_.weekday() != weekday):
            continue
        # claim this project's alert for today (exactly once even with several workers)
        claimed = db_session.execute(update(PPMPlanStatus).where(
            PPMPlanStatus.id == st.id, (PPMPlanStatus.last_alert_on.is_(None)) | (PPMPlanStatus.last_alert_on < today_))
            .values(last_alert_on=today_)).rowcount
        db_session.commit()
        if claimed:
            pending.append(m)
    if not pending:
        return 0
    due, locks = date(fy, 4, 1), date(fy, 7, 1)
    late = (today_ - due).days
    left = (locks - today_).days
    lock_text = (f"{left} day{'s' if left != 1 else ''} left – editable until 30 Jun {fy}" if left > 0
                 else f"locked since 1 Jul {fy} – changes need the 'edit after lock' right")
    by_user = {}
    for m in pending:
        for u in responsible_users(m.id):
            if by_app:
                db_session.add(Notification(user_id=u.id, kind="ppm_plan", link=planner_link(m.id, fy),
                                            title=f"{m.code} – {fy_label(fy)} PPM plan not submitted"[:250],
                                            body=f"The PPM plan of {m.name} was due on 1 Apr {fy}; {lock_text}."))
            if u.email:
                by_user.setdefault(u.email.lower(), (u, []))[1].append(m)
    db_session.commit()
    sent = 0
    if not by_email:
        log.info("PPM plan alerts: %s project(s), bell only", len(pending))
        return len(pending)
    cc = rules.cc_of("ppm_plan")
    for email, (u, malls) in by_user.items():
        names = ", ".join(m.name for m in malls)
        facts = [("Financial year", f"{fy_label(fy)} (1 Apr {fy} – 31 Mar {fy + 1})"),
                 ("Plan was due", (f"1 Apr {fy}" + (f" – {late} day{'s' if late != 1 else ''} ago" if late > 0 else " – today"),
                                   "#b42323")),
                 ("Lock", lock_text)]
        intro = [f"The {fy_label(fy)} PPM year plan has not been submitted for "
                 f"{'this project' if len(malls) == 1 else 'these projects'}. Plan one week in every period for each "
                 "equipment in the Year planner and press Submit plan."]
        if len(malls) == 1:
            m = malls[0]
            facts.insert(0, ("Project", f"{m.code} · {m.name}"))
            body = ""
            lines = ()
        else:
            body = table_html(["Project", ""], [[f"<strong>{_h.escape(m.code)}</strong> · {_h.escape(m.name)}",
                                                 f"<a href='{link(planner_link(m.id, fy))}' style='color:#1f66be;font-weight:600'>"
                                                 "Open its Year planner</a>"] for m in malls])
            lines = [""] + [f"- {m.code} · {m.name}: {link(planner_link(m.id, fy))}" for m in malls]
        page, text = render(kicker="PPM year plan", title=f"Action needed: {fy_label(fy)} PPM plan not submitted",
                            greeting=u.display_name, intro=intro, details=facts, body_html=body, text_lines=lines,
                            tone="danger" if left <= 0 else "warn",
                            button=(f"Open the Year planner{'' if len(malls) == 1 else ' – ' + malls[0].code}",
                                    planner_link(malls[0].id, fy)),
                            why="You get this because you manage PPM schedules or submit the plan for "
                                f"{'this project' if len(malls) == 1 else 'these projects'}. It repeats weekly until the plan is submitted.")
        try:
            send_mail([email], f"Action needed: {fy_label(fy)} PPM plan not submitted – {names}", page, text, cc=cc)
            sent += 1
        except MailError as e:
            log.warning("PPM plan alert to %s failed: %s", email, e)
    log.info("PPM plan alerts: %s project(s), %s email(s)", len(pending), sent)
    return sent
