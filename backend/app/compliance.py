"""Legal compliance: statutory licences, approvals, NOCs and insurance per project (the Legal Requirement Matrix).

Status of a record is worked out from its stage and dates, never typed:
  * stage ``obtained``      -> Valid / Due for renewal (within the due window) / Expired, from the expiry date
                               (no expiry date = a one-time licence, always valid);
  * stage ``applied``       -> Renewal applied (still shown as expired once the old licence has run out);
  * stage ``not_obtained``  -> Not obtained;
  * stage ``not_applicable``-> Not applicable (left out of the compliance %).

Escalation matrix (per project): Level 1 unit head, Level 2 compliance team (per category, or for all
categories), Level 3 segment head, Level 4 business head. The reminder ladder (Masters -> Escalation matrix
-> Reminder ladder) says how many days before the expiry date each level is told, and how often after expiry.
Once a renewal is applied for, the before-expiry reminders stop; after expiry Levels 1 and 2 keep getting the
repeat reminders until the new licence is entered.

Who may update a project's records: users with the "manage" right, plus Level 1 and / or Level 2 of that
project - chosen per project (and per category) on the escalation matrix.

Every reminder is logged in ``compliance_reminders`` (record, step, expiry date) so it is sent exactly once,
also with several server processes. Reminders that fell due more than GRACE_DAYS ago when first seen (e.g. a
record entered late) are logged as skipped instead of being sent in a burst.
"""
import html
import io
import logging
import time
from collections import OrderedDict
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .clock import local_now
from .db import db_session
from . import notify_rules as rules
from .mailer import MailError, link, mail_ready, render, send_mail, table_html
from .models import (LEVELS, ComplianceCategory, ComplianceContact, ComplianceItem, ComplianceReminder,
                     ComplianceRoute, ComplianceSettings, Notification, User, utcnow, validity_label)
from .utils import accessible_malls, natural_key
from .utils import today as _today

log = logging.getLogger(__name__)
GRACE_DAYS = 3
RUN_EVERY_SECONDS = 600
DIGEST_HOUR = 8  # default send time of the daily digest (now set in Automatic notifications)
_last_run = 0.0

STATE_LABEL = {"valid": "Valid", "due": "Due for renewal", "expired": "Expired", "applied": "Renewal applied",
               "missing": "Not obtained", "na": "Not applicable"}
STAGE_LABEL = {"obtained": "Licence in hand", "applied": "Renewal applied", "not_obtained": "Not obtained",
               "not_applicable": "Not applicable"}
ATTENTION = ("due", "expired", "missing")


# --------------------------------------------------------------------------- settings
def settings() -> ComplianceSettings:
    row = db_session.scalar(select(ComplianceSettings).order_by(ComplianceSettings.id).limit(1))
    if row is None:
        row = ComplianceSettings()
        db_session.add(row)
        try:
            db_session.commit()
        except IntegrityError:
            db_session.rollback()
            row = db_session.scalar(select(ComplianceSettings).order_by(ComplianceSettings.id).limit(1))
    return row


# --------------------------------------------------------------------------- facts
def facts(it: ComplianceItem, today_: date, window: int) -> dict:
    left = (it.expiry_date - today_).days if it.expiry_date else None
    if it.stage == "not_applicable":
        state = "na"
    elif it.stage == "not_obtained":
        state = "missing"
    elif it.stage == "applied":
        state = "applied"
    elif left is None:
        state = "valid"
    elif left < 0:
        state = "expired"
    elif left <= window:
        state = "due"
    else:
        state = "valid"
    expired = left is not None and left < 0 and it.stage in ("obtained", "applied")
    label = STATE_LABEL[state]
    if state == "valid" and left is None:
        label = "Valid (one time)" if it.validity == "one_time" else "Valid (no expiry date)"
    if state == "applied" and expired:
        label = "Renewal applied – expired"
    return {"state": state, "state_label": label, "days_left": left, "expired": expired,
            # a renewal applied for counts as compliant until the old licence runs out (a first application does not)
            "compliant": state in ("valid", "due") or (state == "applied" and it.expiry_date is not None and not expired),
            "attention": state in ATTENTION or (state == "applied" and expired)}


def when_text(days):
    if days is None:
        return "no expiry date"
    if days > 1:
        return f"expires in {days} days"
    if days == 1:
        return "expires tomorrow"
    if days == 0:
        return "expires today"
    return f"expired {-days} day{'s' if days != -1 else ''} ago"


# --------------------------------------------------------------------------- access
class Access:
    """What one user may see and update (built once per request)."""

    def __init__(self, user):
        self.user = user
        self.manage = user.has("renewals.manage")
        self.view = user.has("renewals.view", "renewals.manage")
        self.malls = {m.id: m for m in accessible_malls(user)}
        self.levels = {}   # mall_id -> [(level, category_id)]
        for c in db_session.scalars(select(ComplianceContact).where(ComplianceContact.user_id == user.id)):
            self.levels.setdefault(c.mall_id, []).append((c.level, c.category_id))
        ids = list(self.malls)
        self.routes = {(r.mall_id, r.category_id): r.updated_by for r in db_session.scalars(
            select(ComplianceRoute).where(ComplianceRoute.mall_id.in_(ids)))} if ids else {}

    def sees(self, mall_id) -> bool:
        return mall_id in self.malls and (self.view or mall_id in self.levels)

    def visible_malls(self):
        return [m for m in self.malls.values() if self.sees(m.id)]

    def route(self, mall_id, category_id) -> str:
        return self.routes.get((mall_id, category_id)) or self.routes.get((mall_id, None)) or "both"

    def my_levels(self, mall_id, category_id=None):
        return {lv for lv, cat in self.levels.get(mall_id, []) if lv != 2 or cat is None or cat == category_id}

    def edits(self, mall_id, category_id) -> bool:
        if mall_id not in self.malls:
            return False
        if self.manage:
            return True
        lv, rt = self.my_levels(mall_id, category_id), self.route(mall_id, category_id)
        return (1 in lv and rt in ("both", "l1")) or (2 in lv and rt in ("both", "l2"))

    def edit_categories(self, mall_id, categories):
        """Category ids the user may add / update records of in a project (all of them for managers)."""
        return [c.id for c in categories if self.edits(mall_id, c.id)]


def level_people(it: ComplianceItem, level: int, contacts=None):
    """Active users at a level of the record's project (Level 2: the category's people, else the general ones)."""
    rows = contacts if contacts is not None else db_session.scalars(select(ComplianceContact).where(
        ComplianceContact.mall_id == it.mall_id, ComplianceContact.level == level)).all()
    rows = [c for c in rows if c.level == level and c.mall_id == it.mall_id]
    if level == 2:
        own = [c for c in rows if c.category_id == it.category_id]
        rows = own or [c for c in rows if c.category_id is None]
    users = {c.user.id: c.user for c in rows if c.user and c.user.is_active and c.user.can_access_mall(it.mall_id)}
    return list(users.values())


def managers_of(mall_id):
    """Fallback when a project has nobody at Level 1 / 2: whoever manages compliance there."""
    users = db_session.scalars(select(User).where(User.is_active)).unique().all()
    found = [u for u in users if not u.is_admin and u.has("renewals.manage") and u.can_access_mall(mall_id)]
    return found or [u for u in users if u.is_admin and u.can_access_mall(mall_id)]


# --------------------------------------------------------------------------- reminder plan
def reminder_plan(it: ComplianceItem, st: ComplianceSettings, today_: date, upcoming_only=False) -> list:
    """Every reminder of the current expiry date: [{key, level, fire, label}]."""
    exp = it.expiry_date
    if it.stage not in ("obtained", "applied") or exp is None:
        return []
    plan = []
    for lv in LEVELS:
        if it.stage == "obtained":   # renewal applied -> no more before-expiry reminders
            for d in st.days(lv):
                plan.append({"key": f"L{lv}:{d}", "level": lv, "fire": exp - timedelta(days=d),
                             "label": "On the expiry date" if d == 0 else f"{d} days before expiry"})
        every = st.after(lv)
        if every > 0 and (it.stage == "obtained" or lv in (1, 2)):
            k, last = 1, max(today_, exp) + timedelta(days=every)
            while exp + timedelta(days=every * k) <= last:
                plan.append({"key": f"L{lv}:a{k}", "level": lv, "fire": exp + timedelta(days=every * k),
                             "label": f"Every {every} days after expiry until renewed"})
                k += 1
    plan.sort(key=lambda p: (p["fire"], p["level"]))
    if upcoming_only:
        plan = [p for p in plan if p["fire"] >= today_]
    return plan


# --------------------------------------------------------------------------- messages
def _link(it):
    return f"/compliance?open={it.id}"


def subject_of(it, level, today_):
    days = (it.expiry_date - today_).days if it.expiry_date else None
    head = f"Escalation (Level {level}): " if level >= 3 else ""
    return f"{head}{it.particulars} – {it.mall.code}: {when_text(days)}"[:250]


def body_of(it, level, today_):
    days = (it.expiry_date - today_).days if it.expiry_date else None
    lines = [f"{it.particulars}{f' ({it.location})' if it.location else ''} at {it.mall.name} {when_text(days)}"
             f" – expiry date {it.expiry_date:%d %b %Y}."]
    if it.stage == "applied":
        lines.append(f"Renewal applied{f' on {it.applied_on:%d %b %Y}' if it.applied_on else ''}"
                     f"{f' (ref. {it.application_ref})' if it.application_ref else ''} – enter the new licence once it is issued.")
    else:
        lines.append("Please apply for the renewal and update the register (Legal compliance).")
    if level >= 3:
        lines.append(f"You receive this as Level {level} of the escalation matrix.")
    return "\n".join(lines)


def details_of(it):
    return {"Project": f"{it.mall.code} · {it.mall.name}", "Category": it.category.name, "Licence / approval": it.particulars,
            "Location": it.location or "-", "Licence no.": it.licence_no or "-", "Authority": it.authority or "-",
            "Expiry date": f"{it.expiry_date:%d %b %Y}" if it.expiry_date else "-",
            "Company": it.company.name if it.company else "-"}


def _tone(it, level, today_):
    days = (it.expiry_date - today_).days if it.expiry_date else None
    return "danger" if level >= 3 or (days is not None and days < 0) else "warn"


def _single_email(u, it, level, subject, body, today_):
    """(html, text) of one reminder: what expires when, the licence facts, what to do, and a button to the record."""
    facts = list(details_of(it).items())
    days = (it.expiry_date - today_).days if it.expiry_date else None
    if days is not None:
        w = when_text(days)
        facts.insert(0, ("Status", (w[:1].upper() + w[1:], "#b42323" if days < 0 else "#b7791f")))
    if level >= 3:
        facts.append(("Escalation", f"Level {level}"))
    return render(kicker="Legal compliance" + (f" · Escalation level {level}" if level >= 3 else ""), title=subject,
                  greeting=u.display_name if u else None, intro=body.split("\n"), details=facts,
                  tone=_tone(it, level, today_), button=("Open this licence in Legal compliance", _link(it)),
                  why="You get this because you are on this project's escalation matrix for legal compliance.")


def notify(users, title, body, link_path, *, email=True, app=True, details=None):
    """In-app notification and/or email to staff users. Returns (emails sent, error or '')."""
    if app:
        for u in users:
            db_session.add(Notification(user_id=u.id, kind="renewal", title=title[:250], body=body, link=link_path))
    if not email:
        return 0, ""
    instant = [u for u in users if not u.reminder_digest]  # digest users get it in tomorrow's summary
    if users and not instant:
        return 0, ""
    to = sorted({u.email.strip() for u in instant if (u.email or "").strip()})
    if not to:
        return 0, "no recipient has an email address"
    page, text = render(kicker="Legal compliance", title=title, intro=body.split("\n"),
                        details=list((details or {}).items()), button=("Open in Legal compliance", link_path), tone="warn")
    try:
        send_mail(to, title, page, text, cc=rules.cc_of("compliance_reminders"))
        return len(to), ""
    except MailError as e:
        return 0, str(e)


# --------------------------------------------------------------------------- the scheduler job
def run_compliance_reminders(now: datetime | None = None, force=False) -> int:
    """Send every reminder that is due (once). Called by the background scheduler; does real work at most
    every RUN_EVERY_SECONDS. Returns the number of reminders sent."""
    global _last_run
    if not force and time.monotonic() - _last_run < RUN_EVERY_SECONDS:
        return 0
    _last_run = time.monotonic()
    today_ = now.date() if now else _today()
    clock = now or local_now()
    mail_ok = mail_ready()
    # controls (Administration -> Email reports -> Automatic notifications)
    by_app, by_email = rules.by_app("compliance_reminders"), rules.by_email("compliance_reminders")
    if not (rules.enabled("compliance_reminders") and rules.time_reached("compliance_reminders", clock)):
        _digest_if_due(clock, today_, mail_ok and by_email)
        return 0
    st = settings()
    items = db_session.scalars(select(ComplianceItem).where(ComplianceItem.stage.in_(("obtained", "applied")),
                                                            ComplianceItem.expiry_date.is_not(None))).unique().all()
    contacts = {}
    for c in db_session.scalars(select(ComplianceContact)).unique():
        contacts.setdefault(c.mall_id, []).append(c)
    outbox = OrderedDict()   # user id -> (user, [(item, level, subject, body)])
    rows_of = {}             # user id -> reminder log rows that go out in that user's email
    sent = 0
    for it in items:
        done = set(db_session.scalars(select(ComplianceReminder.rule_key).where(
            ComplianceReminder.item_id == it.id, ComplianceReminder.term_end == it.expiry_date)))
        for p in reminder_plan(it, st, today_):
            if p["fire"] > today_ or p["key"] in done:
                continue
            late = p["fire"] < today_ - timedelta(days=GRACE_DAYS)
            row = ComplianceReminder(item_id=it.id, level=p["level"], rule_key=p["key"], term_end=it.expiry_date,
                                     fire_date=p["fire"], status="skipped" if late else "sent")
            db_session.add(row)
            try:
                db_session.commit()  # claims this reminder (unique per record, step and expiry date)
            except IntegrityError:
                db_session.rollback()
                continue
            if late:
                continue
            users = level_people(it, p["level"], contacts.get(it.mall_id, []))
            if not users and p["level"] in (1, 2):
                users = managers_of(it.mall_id)
            subject, body = subject_of(it, p["level"], today_), body_of(it, p["level"], today_)
            row.subject = subject
            if not users:
                row.status = "nobody"
                row.error = f"Nobody at Level {p['level']} on the escalation matrix"
                db_session.commit()
                continue
            row.recipients = ", ".join(u.display_name for u in users)
            for u in users:
                # the bell; digest users also need it when emails are on (their daily email is built from these)
                if by_app or (by_email and u.reminder_digest):
                    db_session.add(Notification(user_id=u.id, kind="renewal", title=subject, body=body, link=_link(it)))
                outbox.setdefault(u.id, (u, []))[1].append((it, p["level"], subject, body))
                rows_of.setdefault(u.id, []).append(row)
            db_session.commit()
            sent += 1
    if mail_ok and by_email:
        _send_grouped(outbox, rows_of, today_)
    if sent:
        log.info("Compliance reminders: %s sent", sent)
    _digest_if_due(clock, today_, mail_ok and by_email)
    return sent


def _digest_if_due(clock, today_, can_email):
    """The daily digest, at or after its send time (only while reminders go by email)."""
    if can_email and rules.enabled("compliance_digest") and rules.time_reached("compliance_digest", clock):
        send_digests(today_)


def _send_grouped(outbox, rows_of, today_=None):
    """One email per person with every reminder they got in this round (digest users: none - see send_digests)."""
    today_ = today_ or _today()
    cc = rules.cc_of("compliance_reminders")
    for uid, (u, entries) in outbox.items():
        if u.reminder_digest:
            continue
        addr = (u.email or "").strip()
        if not addr:
            for row in rows_of[uid]:
                row.error = row.error or "no email address for some recipients"
            continue
        if len(entries) == 1:
            it, level, subject, body = entries[0]
            page, text = _single_email(u, it, level, subject, body, today_)
        else:
            subject = f"Legal compliance – {len(entries)} licences need attention"
            rows = []
            for it, lv, s_, _ in entries:
                days = (it.expiry_date - today_).days if it.expiry_date else None
                colour = "#b42323" if days is not None and days < 0 else "#b7791f"
                rows.append([html.escape(it.mall.code),
                             f"<a href='{html.escape(link(_link(it)))}' style='color:#1f66be;font-weight:600'>"
                             f"{html.escape(it.particulars)}</a>" + html.escape(f" ({it.location})" if it.location else ""),
                             f"{it.expiry_date:%d %b %Y}" if it.expiry_date else "-",
                             f"<span style='color:{colour};font-weight:600'>{html.escape(s_.split(': ')[-1])}</span>"
                             + (f" · Level {lv}" if lv >= 3 else "")])
            worst = max(lv for _, lv, _, _ in entries)
            expired = any(it.expiry_date and it.expiry_date < today_ for it, _, _, _ in entries)
            page, text = render(
                kicker="Legal compliance", title=f"{len(entries)} licences / approvals need attention",
                greeting=u.display_name, tone="danger" if worst >= 3 or expired else "warn",
                intro=["These licences / approvals are expiring or have expired. Click one to open it, then apply for "
                       "the renewal or enter the renewed licence."],
                body_html=table_html(["Project", "Licence / approval", "Expiry", "Status"], rows),
                text_lines=[""] + [f"- {s_}: {link(_link(it))}" for it, _, s_, _ in entries],
                button=("Open Legal compliance", "/compliance"),
                why="You get this because you are on these projects' escalation matrix for legal compliance.")
        try:
            send_mail([addr], subject, page, text, cc=cc)
        except MailError as e:
            for row in rows_of[uid]:
                row.status, row.error = "failed", str(e)[:500]
    db_session.commit()


def send_digests(today_: date) -> int:
    """One email per digest user with the reminder notifications received since their last digest."""
    from sqlalchemy import update
    sent = 0
    for u in db_session.scalars(select(User).where(User.is_active, User.reminder_digest)).unique().all():
        if (u.last_digest_on and u.last_digest_on >= today_) or not (u.email or "").strip():
            continue
        since = datetime.combine(u.last_digest_on, datetime.min.time()) if u.last_digest_on else utcnow() - timedelta(days=1)
        claimed = db_session.execute(update(User).where(User.id == u.id, (User.last_digest_on.is_(None)) | (User.last_digest_on < today_))
                                     .values(last_digest_on=today_).execution_options(synchronize_session=False)).rowcount
        db_session.commit()
        if not claimed:
            continue
        items = db_session.scalars(select(Notification).where(Notification.user_id == u.id, Notification.kind == "renewal",
                                                              Notification.created_at >= since)
                                   .order_by(Notification.created_at)).all()
        if not items:
            continue
        rows = [[f"<a href='{html.escape(link(n.link))}' style='color:#1f66be;font-weight:600'>{html.escape(n.title)}</a>",
                 html.escape(n.body.split(chr(10))[0])] for n in items]
        page, text = render(
            kicker="Legal compliance · daily digest",
            title=f"{len(items)} legal compliance reminder{'s' if len(items) != 1 else ''}",
            greeting=u.display_name, tone="warn",
            intro=[f"Your legal compliance reminders up to {today_:%d %b %Y}. Click a licence to open it."],
            body_html=table_html(["Licence / approval", "What is due"], rows),
            text_lines=[""] + [f"- {n.title}: {link(n.link)}" for n in items],
            button=("Open Legal compliance", "/compliance"),
            why="You chose one daily email instead of single reminders – change it from the bell in the app.")
        try:
            send_mail([u.email.strip()], f"Legal compliance – {len(items)} reminder(s) for {today_:%d %b %Y}",
                      page, text, cc=rules.cc_of("compliance_digest"))
            sent += 1
        except MailError as e:
            log.warning("Compliance digest to %s failed: %s", u.email, e)
    return sent


# --------------------------------------------------------------------------- summary (dashboard, email)
def summarize(items, malls, today_, window):
    """Per project and category: counts by state and compliance %."""
    cats = OrderedDict()
    per = {m.id: {"counts": {k: 0 for k in STATE_LABEL}, "cells": {}} for m in malls}
    for it in items:
        if it.mall_id not in per:
            continue
        f = facts(it, today_, window)
        p = per[it.mall_id]
        p["counts"][f["state"]] += 1
        cats.setdefault(it.category_id, it.category)
        cell = p["cells"].setdefault(it.category_id, {"total": 0, "ok": 0, "attention": 0, "expired": 0, "na": 0})
        if f["state"] == "na":
            cell["na"] += 1
            continue
        cell["total"] += 1
        cell["ok"] += 1 if f["compliant"] else 0
        cell["attention"] += 1 if f["attention"] else 0
        cell["expired"] += 1 if (f["expired"] or f["state"] == "missing") else 0
    for p in per.values():
        applicable = sum(c["total"] for c in p["cells"].values())
        ok = sum(c["ok"] for c in p["cells"].values())
        p["applicable"], p["compliant"] = applicable, ok
        p["pct"] = round(ok * 100 / applicable, 1) if applicable else None
    order = sorted(cats.values(), key=lambda c: (c.sort_order, c.name))
    return per, order


# --------------------------------------------------------------------------- Legal Requirement Matrix (Excel)
def matrix_items(mall_ids):
    if not mall_ids:
        return []
    rows = db_session.scalars(select(ComplianceItem).where(ComplianceItem.mall_id.in_(mall_ids))).unique().all()
    return sorted(rows, key=lambda i: (i.category.sort_order, i.category.name, natural_key(i.particulars),
                                       natural_key(i.location or ""), i.id))


def add_matrix_sheets(wb, malls, as_on: date, window: int, items=None):
    """A summary sheet plus one 'LEGAL REQUIREMENT MATRIX' sheet per project (status as on a date)."""
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    thin = Side(style="thin", color="9AA4B5")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    head_fill, cat_fill = PatternFill("solid", fgColor="DCE6F2"), PatternFill("solid", fgColor="F2F4F7")
    fills = {"expired": "FDECEC", "missing": "FDECEC", "due": "FFF4D6", "applied": "E8F0FE", "na": "F2F2F2"}
    wrap = Alignment(wrap_text=True, vertical="center")
    center = Alignment(horizontal="center", vertical="center", wrap_text=True)
    bold = Font(bold=True)
    items = items if items is not None else matrix_items([m.id for m in malls])
    per, cats = summarize(items, malls, as_on, window)

    ws = wb.create_sheet("Compliance summary")
    ws["A1"] = "LEGAL REQUIREMENT MATRIX – SUMMARY"
    ws["A1"].font = Font(bold=True, size=14, color="1F4E79")
    ws["A2"] = f"Status as on {as_on:%d %b %Y}"
    heads = ["Project", "Applicable", "Valid", "Due for renewal", "Renewal applied", "Expired", "Not obtained",
             "Not applicable", "Compliance %"]
    for i, h in enumerate(heads, 1):
        c = ws.cell(4, i, h)
        c.font, c.fill, c.border, c.alignment = bold, head_fill, border, center
        ws.column_dimensions[get_column_letter(i)].width = 16 if i > 1 else 34
    r = 5
    for m in malls:
        p = per[m.id]
        k = p["counts"]
        vals = [f"{m.code} · {m.name}", p["applicable"], k["valid"], k["due"], k["applied"], k["expired"], k["missing"],
                k["na"], p["pct"]]
        for i, v in enumerate(vals, 1):
            c = ws.cell(r, i, v)
            c.border, c.alignment = border, wrap if i == 1 else center
            if i == 6 and v:
                c.fill = PatternFill("solid", fgColor=fills["expired"])
        r += 1

    cols = [("Sl", 5), ("Particulars", 34), ("Location", 18), ("No.", 6), ("Licence / Registration No.", 22),
            ("Issuing authority", 22), ("Rules / Act", 24), ("Validity", 11), ("Issue date", 12), ("Expiry date", 12),
            ("Status", 20), ("Company", 14), ("Remarks", 30)]
    used = set(ws.title for ws in wb.worksheets)
    for m in malls:
        name = (m.code or m.name)[:28]
        base, n = name, 2
        while name in used:
            name, n = f"{base[:25]} {n}", n + 1
        used.add(name)
        sh = wb.create_sheet(name)
        sh["A1"] = f"LEGAL REQUIREMENT MATRIX ({m.name})"
        sh["A1"].font = Font(bold=True, size=13, color="1F4E79")
        sh["A2"] = f"Status as on {as_on:%d %b %Y}"
        for i, (h, w) in enumerate(cols, 1):
            c = sh.cell(4, i, h)
            c.font, c.fill, c.border, c.alignment = bold, head_fill, border, center
            sh.column_dimensions[get_column_letter(i)].width = w
        sh.freeze_panes = "A5"
        r, cat, sl = 5, None, 0
        mine = [it for it in items if it.mall_id == m.id]
        if not mine:
            sh.cell(5, 1, "No compliance records for this project yet.")
        for it in mine:
            if it.category_id != cat:
                cat = it.category_id
                sh.merge_cells(start_row=r, start_column=1, end_row=r, end_column=len(cols))
                c = sh.cell(r, 1, it.category.name.upper())
                c.font, c.fill, c.border = bold, cat_fill, border
                r += 1
            sl += 1
            f = facts(it, as_on, window)
            status = f["state_label"]
            if it.stage == "applied" and it.applied_on:
                status += f" ({it.applied_on:%d.%m.%Y})"
            vals = [sl, it.particulars, it.location, it.quantity, it.licence_no, it.authority, it.act,
                    validity_label(it.validity, it.validity_n), it.issue_date,
                    it.expiry_date if it.expiry_date else ("ONE TIME" if it.validity == "one_time" else ""),
                    status, it.company.code or it.company.name if it.company else "", it.remarks]
            for i, v in enumerate(vals, 1):
                c = sh.cell(r, i, v)
                c.border = border
                c.alignment = center if i in (1, 4, 8, 9, 10) else wrap
                if isinstance(v, date):
                    c.number_format = "dd.mm.yyyy"
                if i == 11 and f["state"] in fills:
                    c.fill = PatternFill("solid", fgColor=fills["expired" if f["expired"] else f["state"]])
            r += 1
        sh.page_setup.orientation = "landscape"
        sh.page_setup.fitToWidth = 1
    return per, cats


def matrix_workbook(malls, as_on: date, window: int) -> bytes:
    from openpyxl import Workbook
    wb = Workbook()
    wb.remove(wb.active)
    add_matrix_sheets(wb, malls, as_on, window)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def categories():
    return db_session.scalars(select(ComplianceCategory).order_by(ComplianceCategory.sort_order, ComplianceCategory.name)).all()
