"""PPM scheduling engine.

Periods follow the Indian financial year (April-March):
  weekly       Mon-Sun                      -> due on Sunday
  monthly      calendar month               -> due on the last day of the month
  quarterly    Apr-Jun, Jul-Sep, Oct-Dec, Jan-Mar
  half_yearly  Apr-Sep, Oct-Mar
  yearly       Apr-Mar                      -> due on 31 March
A service can be done any time within its period; it is due on the period's last day and
overdue after that.

Planned weeks (the financial-year planner): when a schedule has weeks ticked for a financial year,
those weeks replace the automatic dates for that year - each job is dated the week's first day
(Monday, or 1 April for the part-week) and is overdue after that week's Sunday. Exactly one week is
planned per period (validated when the plan is saved). Weekly schedules simply run every week.

Pending occurrences are *computed* from schedules; a MaintenanceTask row is only stored once an
occurrence is completed or cancelled. This keeps schedules editable without regenerating rows.
"""
from calendar import monthrange
from functools import lru_cache
from datetime import date, timedelta

from types import SimpleNamespace

from sqlalchemy import select

from .db import db_session
from .models import FREQ_LABELS, Asset, MaintenancePhoto, MaintenanceTask, PPMPlanWeek, PPMSchedule, User, iso
from .utils import natural_key

PERIOD_MONTHS = {"monthly": 1, "quarterly": 3, "half_yearly": 6, "yearly": 12}


def _shift_month(year, month, k):
    i = year * 12 + (month - 1) + k
    return i // 12, i % 12 + 1


@lru_cache(maxsize=65536)
def period_of(freq: str, d: date):
    """(start, end) of the schedule period that contains date d. Pure, so results are cached (it is called
    tens of thousands of times per request for the same few dates)."""
    if freq == "weekly":
        start = d - timedelta(days=d.weekday())
        return start, start + timedelta(days=6)
    n = PERIOD_MONTHS[freq]
    fy_year = d.year if d.month >= 4 else d.year - 1
    offset = (d.month - 4) % 12              # months since 1 April
    sy, sm = _shift_month(fy_year, 4, offset - offset % n)
    ey, em = _shift_month(sy, sm, n - 1)
    return date(sy, sm, 1), date(ey, em, monthrange(ey, em)[1])


def fy_of(d: date) -> int:
    return d.year if d.month >= 4 else d.year - 1


def fy_bounds(fy: int):
    return date(fy, 4, 1), date(fy + 1, 3, 31)


def fy_weeks(fy: int):
    """[(n, first_day, last_day)] - Monday-Sunday weeks of the financial year, clipped to 1 Apr / 31 Mar."""
    start, end = fy_bounds(fy)
    out, d, n = [], start, 1
    while d <= end:
        e = min(d + timedelta(days=6 - d.weekday()), end)
        out.append((n, d, e))
        d, n = e + timedelta(days=1), n + 1
    return out


def week_no(fy: int, d: date) -> int:
    start = fy_bounds(fy)[0]
    return ((d - start).days + start.weekday()) // 7 + 1


def week_end(d: date) -> date:
    """Sunday of d's week, clipped to the financial-year end."""
    return min(d + timedelta(days=6 - d.weekday()), fy_bounds(fy_of(d))[1])


def fy_periods(freq: str, fy: int):
    """[(start, end)] of every period of `freq` within the financial year (not weekly)."""
    start, end = fy_bounds(fy)
    out, d = [], start
    while d <= end:
        ps, pe = period_of(freq, d)
        out.append((ps, pe))
        d = pe + timedelta(days=1)
    return out


def load_plans(schedule_ids, fys=None, mall_ids=None):
    """{schedule_id: {fy: [plan_date, ...]}} for the given schedules - optionally only the financial years
    `fys` (as years of plans pile up, a date range never needs them all). With `mall_ids` the schedules are
    picked by project instead of a long id list."""
    out = {}
    if not schedule_ids:
        return out
    q = select(PPMPlanWeek.schedule_id, PPMPlanWeek.fy, PPMPlanWeek.plan_date)
    if mall_ids is not None:
        q = (q.join(PPMSchedule, PPMPlanWeek.schedule_id == PPMSchedule.id).join(Asset, PPMSchedule.asset_id == Asset.id)
             .where(Asset.mall_id.in_(list(mall_ids))))
    else:
        q = q.where(PPMPlanWeek.schedule_id.in_(list(schedule_ids)))
    if fys is not None:
        q = q.where(PPMPlanWeek.fy.in_(list(fys)))
    wanted = set(schedule_ids)
    rows = [r for r in db_session.execute(q) if r[0] in wanted]
    for sid, fy, d in rows:
        out.setdefault(sid, {}).setdefault(fy, []).append(d)
    for fys in out.values():
        for v in fys.values():
            v.sort()
    return out


def _auto_occurrences(schedule, start, end):
    out = []
    d = max(start, schedule.start_date)
    while True:
        ps, due = period_of(schedule.frequency, d)
        if due > end or (schedule.end_date and ps > schedule.end_date):
            break
        out.append((ps, due))
        d = due + timedelta(days=1)
    return out


def occurrences(schedule: PPMSchedule, start: date, end: date, plans=None):
    """[(period_start, due_date)] for every occurrence due within [start, end].
    Financial years with planned weeks use those weeks; other years use the automatic period ends."""
    if plans is None:
        plans = load_plans([schedule.id])
    sp = {} if schedule.frequency == "weekly" else plans.get(schedule.id, {})
    out = [(ps, due) for ps, due in _auto_occurrences(schedule, start, end) if fy_of(due) not in sp]
    for dates in sp.values():
        for pd in dates:
            due = week_end(pd)
            if start <= due <= end and due >= schedule.start_date and not (schedule.end_date and pd > schedule.end_date):
                out.append((pd, due))
    out.sort(key=lambda x: x[1])
    return out


def occurrence_at(schedule: PPMSchedule, due: date, plans=None):
    """period_start of the occurrence due on `due`, or None if that is not a due date of the schedule."""
    for ps, d in occurrences(schedule, due, due, plans):
        if d == due:
            return ps
    return None


def alert_date(kind, period_start, due):
    """Day the job shows on calendars: the planned week's Monday for week-long PPM windows
    (planned weeks and weekly schedules), otherwise the due date."""
    if kind == "ppm" and period_start and 0 <= (due - period_start).days <= 6:
        return period_start
    return due


def task_status(status, period_start, due, today_):
    if status in ("done", "cancelled"):
        return status
    if due < today_:
        return "overdue"
    if (period_start or due) <= today_:
        return "due"
    return "upcoming"


def _user_brief(u):
    return {"id": u.id, "name": u.display_name} if u else None


def can_complete(user, assigned_user_id, status):
    """Assigned user or an administrator (or anyone with edit rights when unassigned)."""
    if status in ("done", "cancelled"):
        return False
    if user.is_admin:
        return True
    if not user.has("maintenance.complete"):
        return False
    return assigned_user_id is None or assigned_user_id == user.id


def _memo(memo, key, make):
    """Per-request cache for values shared by many jobs (asset / user details)."""
    if memo is None:
        return make()
    val = memo.get(key)
    if val is None:
        val = memo[key] = make()
    return val


def task_dict(t: MaintenanceTask, user, today_, memo=None):
    st = task_status(t.status, t.period_start, t.due_date, today_)
    return {
        "key": f"t{t.id}", "id": t.id, "schedule_id": t.schedule_id, "kind": t.kind,
        "frequency": t.frequency, "frequency_label": FREQ_LABELS.get(t.frequency, ""),
        "title": t.title, "description": t.description, "priority": t.priority,
        "mall_id": t.mall_id, "asset": _memo(memo, ("a", t.asset_id), t.asset.brief),
        "period_start": iso(t.period_start), "due_date": iso(t.due_date), "status": st,
        "alert_date": iso(alert_date(t.kind, t.period_start, t.due_date)),
        "assigned_user": _memo(memo, ("u", t.assigned_user_id), lambda: _user_brief(t.assignee)),
        "checklist": t.schedule.checklist if t.schedule else "",
        "vendor": t.schedule.vendor if t.schedule else "",
        "done_date": iso(t.done_date), "performed_by": t.performed_by, "result": t.result,
        "remarks": t.remarks, "completed_by": t.completed_by_name, "completed_at": iso(t.completed_at),
        "created_by": t.created_by_name, "cancel_reason": t.cancel_reason,
        "photo_count": len(t.photos), "photo_ids": [p.id for p in t.photos],
        "can_complete": can_complete(user, t.assigned_user_id, st),
    }


def virtual_dict(s: PPMSchedule, ps: date, due: date, user, today_, memo=None):
    st = task_status("pending", ps, due, today_)
    return {
        "key": f"s{s.id}-{due.isoformat()}", "id": None, "schedule_id": s.id, "kind": "ppm",
        "frequency": s.frequency, "frequency_label": FREQ_LABELS[s.frequency],
        "title": s.display_title, "description": "", "priority": "normal",
        "mall_id": s.asset.mall_id, "asset": _memo(memo, ("a", s.asset_id), s.asset.brief),
        "period_start": iso(ps), "due_date": iso(due), "status": st,
        "alert_date": iso(alert_date("ppm", ps, due)),
        "assigned_user": _memo(memo, ("u", s.assigned_user_id), lambda: _user_brief(s.assignee)), "checklist": s.checklist, "vendor": s.vendor,
        "done_date": None, "performed_by": "", "result": "", "remarks": "", "completed_by": "",
        "completed_at": None, "created_by": "", "cancel_reason": "", "photo_count": 0, "photo_ids": [],
        "can_complete": can_complete(user, s.assigned_user_id, st) and ps <= today_,
    }


def ppm_counts(mall_ids, start: date, end: date, today_):
    """{"overdue": n, "open_breakdowns": n} for jobs due within [start, end] - the same numbers as counting
    collect_tasks(...), without building any job details (the live strip on every page)."""
    T = MaintenanceTask
    stored = db_session.execute(select(T.schedule_id, T.kind, T.status, T.period_start, T.due_date)
                                .where(T.mall_id.in_(list(mall_ids)), T.due_date.between(start, end))).all()
    overdue = sum(1 for r in stored if task_status(r.status, r.period_start, r.due_date, today_) == "overdue")
    breakdowns = sum(1 for r in stored if r.kind == "breakdown" and r.status not in ("done", "cancelled"))
    taken = {(r.schedule_id, r.due_date) for r in stored if r.schedule_id}
    scheds = [SimpleNamespace(id=i, frequency=f, start_date=sd, end_date=ed) for i, f, sd, ed in db_session.execute(
        select(PPMSchedule.id, PPMSchedule.frequency, PPMSchedule.start_date, PPMSchedule.end_date)
        .join(Asset, PPMSchedule.asset_id == Asset.id)
        .where(Asset.mall_id.in_(list(mall_ids)), PPMSchedule.is_active, Asset.is_active))]
    plans = load_plans([s.id for s in scheds], fys=_window_fys(start, end), mall_ids=mall_ids)
    closed = _closed_periods(mall_ids, {s.id: s.frequency for s in scheds}, start, end)
    for s in scheds:
        for ps, due in occurrences(s, start, end, plans):
            if (s.id, due) in taken or (s.id, period_of(s.frequency, ps)[0]) in closed:
                continue
            if task_status("pending", ps, due, today_) == "overdue":
                overdue += 1
    return {"overdue": overdue, "open_breakdowns": breakdowns}


def active_schedules(mall_ids):
    return db_session.scalars(
        select(PPMSchedule).join(Asset, PPMSchedule.asset_id == Asset.id)
        .where(Asset.mall_id.in_(mall_ids), PPMSchedule.is_active, Asset.is_active)).unique().all()


_STORED_COLS = (MaintenanceTask.id, MaintenanceTask.schedule_id, MaintenanceTask.kind, MaintenanceTask.frequency,
                MaintenanceTask.title, MaintenanceTask.description, MaintenanceTask.priority, MaintenanceTask.mall_id,
                MaintenanceTask.asset_id, MaintenanceTask.period_start, MaintenanceTask.due_date, MaintenanceTask.status,
                MaintenanceTask.assigned_user_id, MaintenanceTask.done_date, MaintenanceTask.performed_by,
                MaintenanceTask.result, MaintenanceTask.remarks, MaintenanceTask.completed_by_name,
                MaintenanceTask.completed_at, MaintenanceTask.created_by_name, MaintenanceTask.cancel_reason)


def _prime(memo, mall_ids, user_ids):
    """Fill the per-request memo with every asset of the projects and the given users (a few bulk queries)."""
    for a in db_session.scalars(select(Asset).where(Asset.mall_id.in_(list(mall_ids)))).unique():
        memo.setdefault(("a", a.id), a.brief())
    ids = [u for u in user_ids if u is not None]
    if ids:
        for u in db_session.scalars(select(User).where(User.id.in_(ids))).unique():
            memo.setdefault(("u", u.id), _user_brief(u))


def _stored_items(mall_ids, start, end, user, today_, memo, open_only=False):
    """Stored jobs due within [start, end] as job dicts (identical to task_dict) built from plain rows,
    with photos / assets / people / checklists fetched in bulk - fast for any amount of history.
    open_only: only jobs not done / cancelled (`taken` still covers every stored job)."""
    T = MaintenanceTask
    in_window = (T.mall_id.in_(list(mall_ids)), T.due_date.between(start, end))
    if open_only:
        taken_all = {(sid, d) for sid, d in db_session.execute(
            select(T.schedule_id, T.due_date).where(*in_window, T.schedule_id.is_not(None)))}
        in_window = (*in_window, T.status.not_in(("done", "cancelled")))
    rows = db_session.execute(select(*_STORED_COLS).where(*in_window)).all()
    if not rows:
        return [], (taken_all if open_only else set())
    photos = {}
    for tid, pid in db_session.execute(select(MaintenancePhoto.task_id, MaintenancePhoto.id)
                                       .join(T, MaintenancePhoto.task_id == T.id).where(*in_window)
                                       .order_by(MaintenancePhoto.id)):
        photos.setdefault(tid, []).append(pid)
    _prime(memo, mall_ids, {r.assigned_user_id for r in rows})
    sched = {sid: (cl, vd) for sid, cl, vd in db_session.execute(
        select(PPMSchedule.id, PPMSchedule.checklist, PPMSchedule.vendor).join(Asset, PPMSchedule.asset_id == Asset.id)
        .where(Asset.mall_id.in_(list(mall_ids))))}
    items = []
    for r in rows:
        st = task_status(r.status, r.period_start, r.due_date, today_)
        cl, vd = sched.get(r.schedule_id, ("", "")) if r.schedule_id else ("", "")
        ph = photos.get(r.id, [])
        asset = memo.get(("a", r.asset_id))
        if asset is None:  # an asset of another project (should not happen) - fall back to the database
            a = db_session.get(Asset, r.asset_id)
            asset = memo[("a", r.asset_id)] = a.brief()
        items.append({
            "key": f"t{r.id}", "id": r.id, "schedule_id": r.schedule_id, "kind": r.kind,
            "frequency": r.frequency, "frequency_label": FREQ_LABELS.get(r.frequency, ""),
            "title": r.title, "description": r.description, "priority": r.priority,
            "mall_id": r.mall_id, "asset": asset,
            "period_start": iso(r.period_start), "due_date": iso(r.due_date), "status": st,
            "alert_date": iso(alert_date(r.kind, r.period_start, r.due_date)),
            "assigned_user": memo.get(("u", r.assigned_user_id)) if r.assigned_user_id else None,
            "checklist": cl or "", "vendor": vd or "",
            "done_date": iso(r.done_date), "performed_by": r.performed_by, "result": r.result,
            "remarks": r.remarks, "completed_by": r.completed_by_name, "completed_at": iso(r.completed_at),
            "created_by": r.created_by_name, "cancel_reason": r.cancel_reason,
            "photo_count": len(ph), "photo_ids": ph,
            "can_complete": can_complete(user, r.assigned_user_id, st),
        })
    return items, (taken_all if open_only else {(r.schedule_id, r.due_date) for r in rows if r.schedule_id})


def _closed_periods(mall_ids, freq_of, start, end):
    """(schedule_id, period_start) of periods already closed by a stored job. Look a year either side so
    jobs just outside the window still count; the period is decided by the job's start."""
    if not freq_of:
        return set()
    rows = db_session.execute(select(MaintenanceTask.schedule_id, MaintenanceTask.period_start, MaintenanceTask.due_date)
                              .where(MaintenanceTask.mall_id.in_(list(mall_ids)), MaintenanceTask.schedule_id.is_not(None),
                                     MaintenanceTask.due_date.between(start - timedelta(days=366), end + timedelta(days=366))))
    return {(sid, period_of(freq_of[sid], ps or d)[0]) for sid, ps, d in rows if sid in freq_of}


def _window_fys(start, end):
    return range(fy_of(start), fy_of(end) + 1)


def collect_tasks(mall_ids, start: date, end: date, user, today_, open_only=False):
    """All maintenance jobs due within [start, end]: stored tasks + computed PPM occurrences.
    open_only=True leaves out stored jobs already done / cancelled (computed occurrences are always open)."""
    schedules = active_schedules(mall_ids)  # loaded first: the jobs below find their schedule in memory
    memo = {}  # asset / user details are built once per request, not once per job
    items, taken = _stored_items(mall_ids, start, end, user, today_, memo, open_only)
    if not memo:
        _prime(memo, mall_ids, {s.assigned_user_id for s in schedules})
    else:
        _prime(memo, [], {s.assigned_user_id for s in schedules if ("u", s.assigned_user_id) not in memo})
    plans = load_plans([s.id for s in schedules], fys=_window_fys(start, end), mall_ids=mall_ids)
    # A period already closed by a stored job (e.g. done before the year was re-planned) is not offered again.
    freq_of = {s.id: s.frequency for s in schedules}
    closed = _closed_periods(mall_ids, freq_of, start, end)
    for s in schedules:
        for ps, due in occurrences(s, start, end, plans):
            if (s.id, due) in taken or (s.id, period_of(s.frequency, ps)[0]) in closed:
                continue
            items.append(virtual_dict(s, ps, due, user, today_, memo))
    nk = {}
    items.sort(key=lambda i: (i["due_date"], i["asset"]["category"],
                              nk.get(i["asset"]["name"]) or nk.setdefault(i["asset"]["name"], natural_key(i["asset"]["name"]))))
    return items
