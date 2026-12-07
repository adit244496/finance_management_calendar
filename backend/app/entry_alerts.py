"""Daily entry status and the missed / half-filled entry alerts (Administration → Alert control centre).

``day_states`` says, for one mall and form, which saved days are complete and which are only half filled:
  footfall  : a saved day is always complete
  manpower  : complete when every active post configured for the mall has figures
  equipment : complete when every active equipment item configured for the mall has figures
Days without a report are simply absent (not filled).

``run_entry_alerts`` (called by the background scheduler) sends, once a day at the chosen time, one alert per
mall and form to the staff assigned to that mall who may enter that form, listing the days that are still
not filled or half filled ``grace_days`` after the date. The admins' choices live in ``EntryAlertSettings``.
"""
import html
import logging
from datetime import date, datetime, time as dtime, timedelta

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .db import db_session
from .mailer import MailError, button_html, mail_ready, parse_addresses, render, send_mail
from .models import (FORMS, REPORT_MODELS, EntryAlertSettings, EquipmentCategory, EquipmentEntry, EquipmentItem,
                     Mall, MallEquipment, MallPost, ManpowerEntry, Notification, ServiceCategory, ServicePost,
                     User, utcnow)
from .utils import edit_state, today
from .clock import local_now

log = logging.getLogger("app.entry_alerts")
FORM_TITLES = {"footfall": "Footfall & parking", "manpower": "Outsourced manpower", "equipment": "Equipment status"}
CHANNELS = ("app", "email", "both")
WINDOW_CAP_DAYS = 90      # "back-dating window" look-back never goes further than this
MAX_LINK_DAYS = 31        # the Daily entry sheet opens at most 31 ticked days


# --------------------------------------------------------------------------- complete / half filled
def required_ids(mall_id, form):
    """Active posts / equipment configured for the mall (what a complete day must cover)."""
    if form == "manpower":
        stmt = (select(MallPost.post_id).join(ServicePost, MallPost.post_id == ServicePost.id)
                .join(ServiceCategory, ServicePost.category_id == ServiceCategory.id)
                .where(MallPost.mall_id == mall_id, ServicePost.is_active, ServiceCategory.is_active))
    else:
        stmt = (select(MallEquipment.item_id).join(EquipmentItem, MallEquipment.item_id == EquipmentItem.id)
                .join(EquipmentCategory, EquipmentItem.category_id == EquipmentCategory.id)
                .where(MallEquipment.mall_id == mall_id, EquipmentItem.is_active, EquipmentCategory.is_active))
    return set(db_session.scalars(stmt))


def day_states(mall_id, form, start: date, end: date, need=None) -> dict:
    """{date: 'complete' | 'partial'} for the saved days of a form at a mall between start and end."""
    Model = REPORT_MODELS[form]
    if form == "footfall":
        return {d: "complete" for d in db_session.scalars(select(Model.report_date).where(
            Model.mall_id == mall_id, Model.report_date.between(start, end)))}
    Entry, fk = (ManpowerEntry, ManpowerEntry.post_id) if form == "manpower" else (EquipmentEntry, EquipmentEntry.item_id)
    need = required_ids(mall_id, form) if need is None else need
    have = {}
    for d, iid in db_session.execute(select(Model.report_date, fk).join(Entry, Entry.report_id == Model.id, isouter=True)
                                     .where(Model.mall_id == mall_id, Model.report_date.between(start, end))):
        ids = have.setdefault(d, set())
        if iid is not None:
            ids.add(iid)
    return {d: ("complete" if need <= ids else "partial") for d, ids in have.items()}


# --------------------------------------------------------------------------- settings
def get_settings() -> EntryAlertSettings:
    s = db_session.get(EntryAlertSettings, 1)
    if s is None:
        s = EntryAlertSettings(id=1)
        db_session.add(s)
        try:
            db_session.commit()
        except IntegrityError:  # the page asks twice at once on first open: the other request created it
            db_session.rollback()
            s = db_session.get(EntryAlertSettings, 1)
    return s


def _send_at(s):
    try:
        h, m = (int(x) for x in (s.send_time or "09:00").split(":"))
        return dtime(h, m)
    except ValueError:
        return dtime(9, 0)


# --------------------------------------------------------------------------- what is due
def plan(s: EntryAlertSettings, today_: date):
    """Alerts due today: [{mall, form, missing, partial, recipients: [{user, missing, partial}]}] (dates as date)."""
    end = today_ - timedelta(days=max(s.grace_days, 0))
    users = [u for u in db_session.scalars(select(User).where(User.is_active)).unique().all()]
    malls = db_session.scalars(select(Mall).where(Mall.is_active).order_by(Mall.name)).all()
    out = []
    for m in malls:
        for form in s.form_list:
            if form == "footfall" and not m.has_footfall:
                continue  # footfall & parking is kept only for malls
            # staff assigned to the mall who may enter the form (administrators of the mall only if chosen)
            people = [u for u in users if u.can(form, "edit") and any(x.id == m.id for x in u.malls)
                      and (s.include_admins or not u.is_admin)]
            if not people:
                continue
            if s.lookback == "window":
                limits = [u.role.backdate_days for u in people]
                back = WINDOW_CAP_DAYS if any(x is None for x in limits) or any(u.is_admin for u in people) \
                    else min(max(limits), WINDOW_CAP_DAYS)
            else:
                back = s.lookback_days
            start = max(today_ - timedelta(days=back), m.created_at.date() if m.created_at else today_)
            if start > end:
                continue
            states = day_states(m.id, form, start, end)
            dates = [start + timedelta(days=i) for i in range((end - start).days + 1)]
            missing = [d for d in dates if d not in states]
            partial = [d for d in dates if states.get(d) == "partial"] if s.include_partial else []
            if not missing and not partial:
                continue
            recipients = []
            for u in people:
                if s.lookback == "window":  # only days this person can still enter
                    um = [d for d in missing if edit_state(u, form, d)[0]]
                    up = [d for d in partial if edit_state(u, form, d)[0]]
                else:
                    um, up = missing, partial
                if um or up:
                    recipients.append({"user": u, "missing": um, "partial": up})
            if recipients:
                out.append({"mall": m, "form": form, "missing": missing, "partial": partial, "recipients": recipients})
    return out


def _day(d):
    return f"{d:%a} {d.day} {d:%b}"


def message(mall, form, missing, partial):
    """(title, body, link) of one alert."""
    bits = []
    if missing:
        bits.append(f"{len(missing)} day{'s' if len(missing) > 1 else ''} not filled")
    if partial:
        bits.append(f"{len(partial)} half filled")
    title = f"{mall.code} – {FORM_TITLES[form]}: {', '.join(bits)}"
    lines = []
    if missing:
        lines.append("Not filled: " + ", ".join(_day(d) for d in missing))
    if partial:
        lines.append("Half filled: " + ", ".join(_day(d) for d in partial))
    lines.append(f"Please complete them in Daily entry → {FORM_TITLES[form]} for {mall.name}.")
    days = sorted(missing + partial)[-MAX_LINK_DAYS:]
    link = f"/entry/{form}?date={days[-1].isoformat()}&days={','.join(d.isoformat() for d in days)}&mall={mall.id}"
    return title, "\n".join(lines), link


def preview(s, today_):
    """JSON-safe view of plan() for the control centre."""
    rows = []
    for it in plan(s, today_):
        title, body, link = message(it["mall"], it["form"], it["missing"], it["partial"])
        rows.append({"mall": it["mall"].to_dict(), "form": it["form"], "form_title": FORM_TITLES[it["form"]],
                     "missing": [d.isoformat() for d in it["missing"]], "partial": [d.isoformat() for d in it["partial"]],
                     "title": title, "link": link,
                     "recipients": [{"id": r["user"].id, "name": r["user"].display_name, "email": (r["user"].email or "").strip(),
                                     "days": len(r["missing"]) + len(r["partial"])} for r in it["recipients"]]})
    return rows


# --------------------------------------------------------------------------- sending
def _email(u, msgs, today_, s):
    """One email per person: every alert of today's run, each with its facts and a button to those days."""
    late = f"{s.grace_days} day{'s' if s.grace_days != 1 else ''}"
    blocks = []
    for m, form, missing, partial, title, link in msgs:
        facts = [("Project", f"{m.code} · {m.name}"), ("Report", FORM_TITLES[form])]
        if missing:
            facts.append(("Not filled", (f"{len(missing)} day{'s' if len(missing) > 1 else ''}: "
                                         + ", ".join(_day(d) for d in missing), "#b42323")))
        if partial:
            facts.append(("Half filled", (f"{len(partial)} day{'s' if len(partial) > 1 else ''}: "
                                          + ", ".join(_day(d) for d in partial), "#6d3fc0")))
        blocks.append((title, facts, link))
    n = len(blocks)
    subject = f"Facility DSR – {n} entry alert{'s' if n > 1 else ''} for {today_:%d %b %Y}"
    intro = [f"{'These daily reports are' if n > 1 else 'This daily report is'} still not filled or only half filled "
             f"{late} or more after the date. Please complete {'them' if n > 1 else 'it'} – "
             f"the button opens the sheet with exactly these days ticked."]
    if n == 1:
        title, facts, link = blocks[0]
        page, text = render(kicker="Entry alert", title=title, greeting=u.display_name, intro=intro, details=facts,
                            button=(f"Open {FORM_TITLES[msgs[0][1]]} for these days", link), tone="warn",
                            why="You get this because you enter this report for the project.")
    else:
        from .mailer import details_html
        body = "".join(f"<div style='margin:16px 0 0;padding:12px 14px;border:1px solid #e5e9f0;border-radius:8px'>"
                       f"<div style='font-weight:700;font-size:14.5px'>{html.escape(t)}</div>{details_html(f)}"
                       f"{button_html('Open these days', link, small=True)}</div>" for t, f, link in blocks)
        from .mailer import link as full_link
        lines = [""] + [f"- {t}: {full_link(l_)}" for t, _, l_ in blocks]
        page, text = render(kicker="Entry alerts", title=f"{n} daily reports need completing", greeting=u.display_name,
                            intro=intro, body_html=body, tone="warn", text_lines=lines,
                            why="You get this because you enter these reports for the projects.")
    send_mail([u.email.strip()], subject, page, text, cc=parse_addresses(s.cc or "")[0])


def send(s, today_):
    """Send today's alerts with the chosen channel; returns a summary dict (also stored on the settings)."""
    items = plan(s, today_)
    in_app = s.channel in ("app", "both")
    by_email = s.channel in ("email", "both")
    mail_ok = mail_ready()
    per_user, people = {}, set()
    notes = 0
    for it in items:
        for r in it["recipients"]:
            t, body, link = message(it["mall"], it["form"], r["missing"], r["partial"])
            people.add(r["user"].id)
            if in_app:
                db_session.add(Notification(user_id=r["user"].id, kind="entry", title=t[:250], body=body, link=link))
                notes += 1
            per_user.setdefault(r["user"].id, (r["user"], []))[1].append((it["mall"], it["form"], r["missing"], r["partial"], t, link))
    db_session.commit()
    emails, no_email, failed = 0, 0, ""
    if by_email:
        if not mail_ok:
            failed = "email is not configured (Administration → Email reports)"
        else:
            for u, msgs in per_user.values():
                if not (u.email or "").strip():
                    no_email += 1
                    continue
                try:
                    _email(u, msgs, today_, s)
                    emails += 1
                except MailError as e:
                    failed = str(e)
    result = {"alerts": len(items), "people": len(people), "notifications": notes, "emails": emails,
              "no_email": no_email, "error": failed}
    text = (f"{len(items)} alert(s) for {len(people)} person(s)"
            + (f" · {notes} bell notification(s)" if in_app else "")
            + (f" · {emails} email(s)" if by_email else "")
            + (f" · {no_email} without an email address" if no_email else "")
            + (f" · email failed: {failed}" if failed else ""))
    s.last_run_on, s.last_run_at, s.last_result = today_, utcnow(), text
    db_session.commit()
    log.info("Entry alerts: %s", text)
    return {**result, "summary": text}


def run_entry_alerts(now: datetime | None = None):
    """Scheduler hook (every tick): sends today's alerts once, at or after the chosen time."""
    s = get_settings()
    now = now or local_now()
    today_ = now.date()
    if not s.enabled or now.time() < _send_at(s) or (s.last_run_on and s.last_run_on >= today_):
        return None
    # claim today's run so several worker processes never send twice
    claimed = db_session.execute(update(EntryAlertSettings).where(
        EntryAlertSettings.id == s.id,
        (EntryAlertSettings.last_run_on.is_(None)) | (EntryAlertSettings.last_run_on < today_))
        .values(last_run_on=today_).execution_options(synchronize_session=False)).rowcount
    db_session.commit()
    if not claimed:
        return None
    db_session.refresh(s)
    return send(s, today_)


__all__ = ["FORM_TITLES", "CHANNELS", "day_states", "required_ids", "get_settings", "plan", "preview", "send",
           "run_entry_alerts", "today", "FORMS"]
