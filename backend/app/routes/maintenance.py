"""AMC / PPM maintenance: PPM units (from the equipment list), PPM schedules, calendar of jobs, completion with photos,
extra (ad-hoc) servicing and breakdown requests."""
import shutil
import uuid
from datetime import date, timedelta
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, request, send_file
from sqlalchemy import exists, func, select

from ..audit import audit
from ..auth import login_required
from ..db import db_session
from ..assets import ensure_assets
from ..models import (FREQ_LABELS, FREQUENCIES, Asset, MaintenancePhoto,
                      MaintenanceTask, Mall, PPMSchedule, User, iso, utcnow)
from ..ppm import collect_tasks, occurrence_at, occurrences, task_dict, task_status, can_complete
from ..utils import (ApiError, accessible_malls, clean_str, get_mall, json_body, natural_key, opt_date, parse_date,
                     to_int, today)

bp = Blueprint("maintenance", __name__, url_prefix="/api/maintenance")

ALLOWED_IMAGES = {"image/jpeg": ".jpg", "image/png": ".png", "image/webp": ".webp"}
MAX_PHOTO_BYTES = 8 * 1024 * 1024
MAX_PHOTOS = 6
RESULTS = ("ok", "issue_found", "partial")
PRIORITIES = ("low", "normal", "high", "critical")


# --------------------------------------------------------------------------- helpers
NEED_TEXT = {
    "maintenance.view": "You do not have access to maintenance",
    "maintenance.complete": "You cannot fill PPM forms",
    "maintenance.request": "You cannot report breakdowns or book servicing",
    "maintenance.skip": "You cannot skip, cancel or reopen jobs",
    "maintenance.schedules": "You cannot manage PPM schedules",
    "ppm_plan.submit": "You cannot submit the PPM plan",
}


def _need(perm="maintenance.view"):
    perm = {"view": "maintenance.view"}.get(perm, perm)
    if not g.user.has(perm):
        raise ApiError(NEED_TEXT.get(perm, "You do not have permission for this"), 403)


def _mall_of(obj_mall_id):
    if not g.user.can_access_mall(obj_mall_id):
        raise ApiError("You do not have access to this project", 403)


def _asset(asset_id):
    a = db_session.get(Asset, to_int(asset_id, "asset_id", minimum=1))
    if not a:
        raise ApiError("Asset not found", 404)
    _mall_of(a.mall_id)
    return a


def _schedule(sid):
    s = db_session.get(PPMSchedule, to_int(sid, "schedule_id", minimum=1))
    if not s:
        raise ApiError("Schedule not found", 404)
    _mall_of(s.asset.mall_id)
    return s


def _task(tid):
    t = db_session.get(MaintenanceTask, to_int(tid, "task_id", minimum=1))
    if not t:
        raise ApiError("Job not found", 404)
    _mall_of(t.mall_id)
    return t


def _assignee(user_id, mall_id):
    if user_id in (None, ""):
        return None
    u = db_session.get(User, to_int(user_id, "assigned_user_id", minimum=1))
    if not u or not u.is_active:
        raise ApiError("Assigned user not found")
    if not (u.can_access_mall(mall_id) and u.has("maintenance.complete")):
        raise ApiError(f"{u.display_name} cannot do maintenance at this project (check their role and projects)")
    return u


def _upload_dir():
    return Path(current_app.config["UPLOAD_DIR"]) / "maintenance"


def _range():
    end = opt_date(request.args.get("to"), "to") or today() + timedelta(days=30)
    start = opt_date(request.args.get("from"), "from") or end - timedelta(days=60)
    if start > end:
        raise ApiError("'from' must be on or before 'to'")
    if (end - start).days > 400:
        raise ApiError("Date range cannot exceed 400 days")
    return start, end


# --------------------------------------------------------------------------- lookups
@bp.get("/assignees")
@login_required
def assignees():
    _need()
    mall = get_mall(request.args.get("mall_id"))
    users = db_session.scalars(select(User).where(User.is_active).order_by(User.full_name, User.username)).unique().all()
    return jsonify([{"id": u.id, "name": u.display_name, "role": u.role.name} for u in users
                    if u.can_access_mall(mall.id) and u.has("maintenance.complete")])


# --------------------------------------------------------------------------- assets (read-only)
@bp.get("/assets")
@login_required
def assets_list():
    """The mall's PPM units (created from its equipment list) for the job / schedule pickers."""
    _need()
    mall = get_mall(request.args.get("mall_id"))
    if ensure_assets(mall.id):
        db_session.commit()
    rows = db_session.scalars(select(Asset).where(Asset.mall_id == mall.id, Asset.is_active)).unique().all()
    counts = dict(db_session.execute(
        select(PPMSchedule.asset_id, func.count()).where(PPMSchedule.is_active)
        .group_by(PPMSchedule.asset_id)).all())
    rows.sort(key=lambda a: (a.item.category.sort_order, a.item.category.name, a.item.sort_order, natural_key(a.name)))
    return jsonify({"assets": [{**a.brief(), "is_active": a.is_active, "schedules": counts.get(a.id, 0)} for a in rows]})


# --------------------------------------------------------------------------- schedules
def _schedule_facts(ids, t):
    """Last service date and closed due dates per schedule, in two queries for any number of schedules."""
    from ..ppm import load_plans
    ids = list(ids)
    if not ids:
        return {}, {}, {}
    last = dict(db_session.execute(select(MaintenanceTask.schedule_id, func.max(MaintenanceTask.done_date)).where(
        MaintenanceTask.schedule_id.in_(ids), MaintenanceTask.status == "done").group_by(MaintenanceTask.schedule_id)).all())
    done = {}
    for sid, due in db_session.execute(select(MaintenanceTask.schedule_id, MaintenanceTask.due_date).where(
            MaintenanceTask.schedule_id.in_(ids), MaintenanceTask.status.in_(("done", "cancelled")),
            MaintenanceTask.due_date >= t - timedelta(days=400))):
        done.setdefault(sid, set()).add(due)
    return last, done, load_plans(ids)


def _schedule_dict(s, t, facts=None):
    last_map, done_map, plans = facts or _schedule_facts([s.id], t)
    last = last_map.get(s.id)
    done = done_map.get(s.id, set())
    nxt = None
    if s.is_active:
        for ps, due in occurrences(s, max(s.start_date, t - timedelta(days=400)), t + timedelta(days=400), plans):
            if due not in done:  # oldest outstanding occurrence
                nxt = {"due_date": iso(due), "period_start": iso(ps),
                       "status": task_status("pending", ps, due, t)}
                break
    return {"id": s.id, "asset": s.asset.brief(), "asset_active": s.asset.is_active,
            "frequency": s.frequency, "frequency_label": FREQ_LABELS[s.frequency],
            "title": s.title, "display_title": s.display_title, "checklist": s.checklist,
            "start_date": iso(s.start_date), "end_date": iso(s.end_date), "vendor": s.vendor,
            "assigned_user": {"id": s.assignee.id, "name": s.assignee.display_name} if s.assignee else None,
            "is_active": s.is_active, "last_done": iso(last), "next": nxt,
            "_sort": (s.asset.item.category.sort_order, s.asset.item.category.name, natural_key(s.asset.name))}


@bp.get("/schedules")
@login_required
def schedules_list():
    """PPM schedules of one project (?mall_id=), of several (?mall_ids=1,2) or - with neither - of every project
    the user has. Each row carries its project (code, name, segment) for the list's project filter."""
    _need()
    if request.args.get("mall_id"):
        malls = [get_mall(request.args.get("mall_id"))]
    elif request.args.get("mall_ids"):
        malls = [get_mall(x) for x in request.args.get("mall_ids").split(",") if x.strip()]
    else:
        malls = accessible_malls(g.user)
    by_id = {m.id: m for m in malls}
    t = today()
    rows = db_session.scalars(select(PPMSchedule).join(Asset, PPMSchedule.asset_id == Asset.id)
                              .where(Asset.mall_id.in_(list(by_id) or [0]), Asset.is_active)).unique().all()
    # (units switched off - above the project's allocated count - are left out; they come back with the count)
    facts = _schedule_facts([s.id for s in rows], t)
    out = []
    for s in rows:
        m = by_id[s.asset.mall_id]
        d = _schedule_dict(s, t, facts)
        d["mall"] = {"id": m.id, "code": m.code, "name": m.name, "segment": m.segment}
        d["_sort"] = (m.code or "", *d["_sort"])
        out.append(d)
    out.sort(key=lambda r: r["_sort"])
    for r in out:
        r.pop("_sort")
    return jsonify(out)


def _apply_schedule(s, data, mall_id):
    freq = str(data.get("frequency") or "")
    if freq not in FREQUENCIES:
        raise ApiError("Choose a frequency: weekly, monthly, quarterly, half-yearly or yearly")
    s.frequency = freq
    s.title = clean_str(data.get("title"), 128)
    s.checklist = clean_str(data.get("checklist"), 4000)
    s.vendor = clean_str(data.get("vendor"), 128)
    s.start_date = parse_date(data.get("start_date"), "start date")
    s.end_date = opt_date(data.get("end_date"), "end date")
    if s.end_date and s.end_date < s.start_date:
        raise ApiError("End date must be after the start date")
    u = _assignee(data.get("assigned_user_id"), mall_id)
    if u is None:
        raise ApiError("Assign the schedule to a user who will complete the PPM form")
    s.assigned_user_id = u.id
    if "is_active" in data:
        s.is_active = bool(data["is_active"])


def _plan_lock_check(what):
    """Creating schedules or changing frequency / dates changes the current year's PPM plan."""
    from ..ppm import fy_of
    from ..ppm_plan import edit_check
    allowed, _, message = edit_check(fy_of(today()), g.user, today())
    if not allowed:
        raise ApiError(f"{message} - {what} is not possible now", 403)


@bp.post("/schedules")
@login_required
def schedule_create():
    _need("maintenance.schedules")
    _plan_lock_check("adding a schedule")
    data = json_body()
    a = _asset(data.get("asset_id"))
    s = PPMSchedule(asset_id=a.id, created_by_id=g.user.id)
    _apply_schedule(s, data, a.mall_id)
    db_session.add(s)
    db_session.flush()
    audit("ppm_schedule_created", f"{FREQ_LABELS[s.frequency]} PPM scheduled for {a.name}",
          entity="ppm_schedule", entity_id=s.id)
    db_session.commit()
    return jsonify(_clean(_schedule_dict(s, today()))), 201


def _clean(d):
    d.pop("_sort", None)
    return d


@bp.put("/schedules/<int:sid>")
@login_required
def schedule_update(sid):
    _need("maintenance.schedules")
    s = _schedule(sid)
    data = json_body()
    if (str(data.get("frequency") or s.frequency) != s.frequency or str(data.get("start_date") or "")[:10] != iso(s.start_date)
            or str(data.get("end_date") or "")[:10] != (iso(s.end_date) or "")):
        _plan_lock_check("changing the frequency or dates")
    _apply_schedule(s, data, s.asset.mall_id)
    audit("ppm_schedule_updated", f"PPM schedule for {s.asset.name} updated", entity="ppm_schedule", entity_id=s.id)
    db_session.commit()
    return jsonify(_clean(_schedule_dict(s, today())))


@bp.delete("/schedules/<int:sid>")
@login_required
def schedule_delete(sid):
    _need("maintenance.schedules")
    s = _schedule(sid)
    if db_session.scalar(select(exists().where(MaintenanceTask.schedule_id == s.id))):
        s.is_active = False
        audit("ppm_schedule_deactivated", f"PPM schedule for {s.asset.name} deactivated", entity="ppm_schedule", entity_id=s.id)
        db_session.commit()
        return jsonify({"message": "Schedule has completed jobs, so it was deactivated.", "deactivated": True})
    audit("ppm_schedule_deleted", f"PPM schedule for {s.asset.name} deleted", entity="ppm_schedule", entity_id=s.id)
    db_session.delete(s)
    db_session.commit()
    return jsonify({"message": "Schedule deleted"})


# --------------------------------------------------------------------------- jobs / calendar
@bp.get("/tasks")
@login_required
def tasks_list():
    _need()
    mall = get_mall(request.args.get("mall_id"))
    start, end = _range()
    # +6 days: a planned week shows on its Monday but is due on its Sunday.
    tasks = [i for i in collect_tasks([mall.id], start, end + timedelta(days=6), g.user, today())
             if i["alert_date"] <= iso(end)]
    return jsonify({"from": iso(start), "to": iso(end), "today": iso(today()), "tasks": tasks})


def _summary_charts(items, malls, t):
    """Chart data for the Dashboard's AMC / PPM module (from the same job list as the KPI cards)."""
    def month_key(d):
        return d[:7]
    months = _chart_months(t)  # this month and the five before it
    by_month = {k: {"on_time": 0, "late": 0, "not_done": 0, "breakdowns": 0} for k in months}
    for i in items:
        k = month_key(i["due_date"])
        if k not in by_month or i["status"] == "cancelled":
            continue
        b = by_month[k]
        if i["kind"] == "breakdown":
            b["breakdowns"] += 1
            continue
        if i["kind"] != "ppm" or i["due_date"] > iso(t):
            continue
        if i["status"] == "done":
            b["late" if (i["done_date"] or "") > i["due_date"] else "on_time"] += 1
        else:
            b["not_done"] += 1
    for b in by_month.values():
        due = b["on_time"] + b["late"] + b["not_done"]
        b["compliance"] = round((b["on_time"] + b["late"]) * 100 / due, 1) if due else None

    # by equipment system: PPM due in the last 90 days, done vs not done
    since = iso(t - timedelta(days=90))
    systems = {}
    for i in items:
        if i["kind"] != "ppm" or i["status"] == "cancelled" or not (since <= i["due_date"] <= iso(t)):
            continue
        s = systems.setdefault(i["asset"]["category"], {"done": 0, "not_done": 0})
        s["done" if i["status"] == "done" else "not_done"] += 1
    by_system = sorted(({"system": k, **v} for k, v in systems.items()), key=lambda x: -(x["done"] + x["not_done"]))

    # workload: jobs due in each of the next four weeks (from this Monday)
    monday = t - timedelta(days=t.weekday())
    weeks = []
    for w in range(4):
        a, b = monday + timedelta(days=7 * w), monday + timedelta(days=7 * w + 6)
        due = [i for i in items if i["status"] in ("due", "upcoming", "overdue") and iso(a) <= i["due_date"] <= iso(b)]
        weeks.append({"week": iso(a), "ppm": sum(1 for i in due if i["kind"] == "ppm"),
                      "other": sum(1 for i in due if i["kind"] != "ppm")})

    # per mall: 90-day compliance and open overdue jobs
    per_mall = []
    for mall in malls:
        mine = [i for i in items if i["mall_id"] == mall.id]
        due90 = [i for i in mine if i["kind"] == "ppm" and i["status"] != "cancelled" and since <= i["due_date"] <= iso(t)]
        done90 = sum(1 for i in due90 if i["status"] == "done")
        per_mall.append({"mall": mall.code, "compliance": round(done90 * 100 / len(due90), 1) if due90 else None,
                         "overdue": sum(1 for i in mine if i["status"] == "overdue")})
    # open overdue jobs: by equipment system and by how long they have been overdue
    overdue = [i for i in items if i["status"] == "overdue"]
    od_sys = {}
    for i in overdue:
        od_sys[i["asset"]["category"]] = od_sys.get(i["asset"]["category"], 0) + 1
    ages = [("1–7 days", 7), ("8–30 days", 30), ("31–90 days", 90), ("91–180 days", 180), ("Over 180 days", None)]
    age_n = {label: 0 for label, _ in ages}
    for i in overdue:
        late = (t - date.fromisoformat(i["due_date"])).days
        age_n[next(label for label, lim in ages if lim is None or late <= lim)] += 1
    # PPM due in the last 90 days: done / not done per frequency
    freq = {}
    for i in items:
        if i["kind"] != "ppm" or i["status"] == "cancelled" or not (since <= i["due_date"] <= iso(t)):
            continue
        f = freq.setdefault(i.get("frequency") or "", {"done": 0, "not_done": 0})
        f["done" if i["status"] == "done" else "not_done"] += 1
    from ..models import FREQUENCIES, FREQ_LABELS
    by_freq = [{"frequency": FREQ_LABELS.get(k, k), **freq[k]} for k in FREQUENCIES if k in freq]
    return {"months": [{"month": k, **by_month[k]} for k in months], "by_system": by_system, "weeks": weeks,
            "by_mall": per_mall,
            "overdue_by_system": sorted(({"system": k, "overdue": v} for k, v in od_sys.items()), key=lambda x: -x["overdue"])[:10],
            "overdue_age": [{"age": label, "jobs": age_n[label]} for label, _ in ages],
            "by_frequency": by_freq}


@bp.get("/summary")
@login_required
def summary():
    """PPM KPIs (overdue, due this week, waiting for me, done this month, 90-day compliance) and the
    overdue jobs - for one mall (?mall_id=1) or all the user's malls (?mall_id=all, the Dashboard)."""
    _need()
    arg = request.args.get("mall_id")
    malls = accessible_malls(g.user) if arg in (None, "", "all") else [get_mall(arg)]
    t = today()
    from ..cache import remember  # reused for a minute / until the next save (see app/cache.py)
    data = remember(("ppm-summary", g.user.id, tuple(m.id for m in malls), t),
                    lambda: _summary_from(summary_items([m.id for m in malls], g.user, t) if malls else [], malls, t))
    return jsonify(data)


def summary_items(ids, user, t):
    """The jobs the summary needs (same figures as collect_tasks(ids, t-370, t+30)), built cheaply:
    open jobs (overdue / due / upcoming - the ones listed) with full details, and the done / cancelled ones
    only as the few fields the charts and counts read (date, status, type, done date, project, system) -
    so a year of completed history is not turned into full job details on every Dashboard load."""
    start, end = t - timedelta(days=370), t + timedelta(days=30)
    items = collect_tasks(ids, start, end, user, t, open_only=True)
    T = MaintenanceTask
    from ..models import EquipmentCategory, EquipmentItem
    for due, status, kind, done, mid, cat, freq in db_session.execute(
            select(T.due_date, T.status, T.kind, T.done_date, T.mall_id, EquipmentCategory.name, T.frequency)
            .join(Asset, T.asset_id == Asset.id).join(EquipmentItem, Asset.item_id == EquipmentItem.id)
            .join(EquipmentCategory, EquipmentItem.category_id == EquipmentCategory.id)
            .where(T.mall_id.in_(ids), T.due_date.between(start, end), T.status.in_(("done", "cancelled")))):
        items.append({"due_date": iso(due), "status": status, "kind": kind, "done_date": iso(done),
                      "mall_id": mid, "asset": {"category": cat}, "frequency": freq or "", "can_complete": False})
    return items


def _chart_months(t):
    """This month and the five before it, as 'YYYY-MM' (the summary chart months)."""
    months = []
    m = t.replace(day=1)
    for _ in range(6):
        months.insert(0, m.isoformat()[:7])
        m = (m - timedelta(days=1)).replace(day=1)
    return months


def _summary_from(items, malls, t):
    week_end = t + timedelta(days=6 - t.weekday())
    month_start = t.replace(day=1)
    due_90 = [i for i in items if i["due_date"] <= iso(t) and i["due_date"] >= iso(t - timedelta(days=90)) and i["status"] != "cancelled"]
    done_90 = [i for i in due_90 if i["status"] == "done"]
    return {
        "malls": {m.id: m.code for m in malls},
        "charts": _summary_charts(items, malls, t),
        "overdue": [i for i in items if i["status"] == "overdue"][:200],
        "due_this_week": [i for i in items if i["status"] in ("due", "upcoming") and i["due_date"] <= iso(week_end)],
        "counts": {
            "overdue": sum(1 for i in items if i["status"] == "overdue"),
            "due_this_week": sum(1 for i in items if i["status"] in ("due", "upcoming") and i["due_date"] <= iso(week_end)),
            "done_this_month": sum(1 for i in items if i["status"] == "done" and (i["done_date"] or "") >= iso(month_start)),
            "open_breakdowns": sum(1 for i in items if i["kind"] == "breakdown" and i["status"] not in ("done", "cancelled")),
            "mine": sum(1 for i in items if i["can_complete"] and i["status"] in ("due", "overdue")),
            "compliance_90d": round(len(done_90) * 100 / len(due_90), 1) if due_90 else None,
        },
    }


@bp.get("/tasks/<int:tid>")
@login_required
def task_get(tid):
    _need()
    t = _task(tid)
    return jsonify({**task_dict(t, g.user, today()), "photos": [p.to_dict() for p in t.photos],
                    "can_add_photos": _can_add_photos(t)})


@bp.post("/tasks")
@login_required
def task_create():
    """Schedule an extra servicing (adhoc, future date) or report a breakdown."""
    _need("maintenance.request")
    data = json_body()
    a = _asset(data.get("asset_id"))
    kind = data.get("kind")
    if kind not in ("adhoc", "breakdown"):
        raise ApiError("kind must be 'adhoc' or 'breakdown'")
    t0 = today()
    due = parse_date(data.get("due_date"), "date")
    if kind == "adhoc" and due < t0:
        raise ApiError("Extra servicing must be scheduled for today or a future date")
    priority = data.get("priority") or "normal"
    if priority not in PRIORITIES:
        raise ApiError("Invalid priority")
    title = clean_str(data.get("title"), 160) or ("Breakdown repair" if kind == "breakdown" else "Extra servicing")
    u = _assignee(data.get("assigned_user_id"), a.mall_id)
    t = MaintenanceTask(mall_id=a.mall_id, asset_id=a.id, kind=kind, title=title,
                        description=clean_str(data.get("description"), 4000), priority=priority,
                        # extra servicing is due on its own date; a breakdown is due from today
                        period_start=due if kind == "adhoc" else t0, due_date=due,
                        assigned_user_id=u.id if u else None,
                        created_by_id=g.user.id, created_by_name=g.user.display_name)
    db_session.add(t)
    db_session.flush()
    audit("maintenance_raised", f"{'Breakdown reported' if kind == 'breakdown' else 'Extra servicing scheduled'}: "
          f"{a.name} - {title}", entity="maintenance", entity_id=t.id, mall=db_session.get(Mall, a.mall_id),
          details={"due_date": iso(due), "priority": priority})
    db_session.commit()
    return jsonify(task_dict(t, g.user, t0)), 201


def _resolve_task_for_completion(form):
    """Existing task by id, or materialise a computed PPM occurrence (schedule_id + due_date)."""
    if form.get("task_id"):
        return _task(form.get("task_id")), False
    s = _schedule(form.get("schedule_id"))
    due = parse_date(form.get("due_date"), "due date")
    ps = occurrence_at(s, due)
    if ps is None:
        raise ApiError("That date is not a due date for this schedule")
    existing = db_session.scalar(select(MaintenanceTask).where(
        MaintenanceTask.schedule_id == s.id, MaintenanceTask.due_date == due))
    if existing:
        return existing, False
    t = MaintenanceTask(mall_id=s.asset.mall_id, asset_id=s.asset_id, schedule_id=s.id, kind="ppm",
                        frequency=s.frequency, title=s.display_title, period_start=ps, due_date=due,
                        assigned_user_id=s.assigned_user_id, created_by_id=g.user.id,
                        created_by_name=g.user.display_name)
    db_session.add(t)
    db_session.flush()
    return t, True


def _sniff(head: bytes):
    if head.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp"
    return None


def _store_photos(t, files):
    """Validate and save uploaded photos for a job. Returns the paths written (for clean-up on failure)."""
    if len(t.photos) + len(files) > MAX_PHOTOS:
        raise ApiError(f"A job can have at most {MAX_PHOTOS} photos")
    folder = _upload_dir() / str(t.id)
    saved = []
    try:
        for f in files:
            data = f.read(MAX_PHOTO_BYTES + 1)
            if len(data) > MAX_PHOTO_BYTES:
                raise ApiError(f"{f.filename}: photo is larger than 8 MB")
            ctype = _sniff(data[:16])
            if ctype not in ALLOWED_IMAGES:
                raise ApiError(f"{f.filename}: only JPEG, PNG or WEBP photos are allowed")
            folder.mkdir(parents=True, exist_ok=True)
            name = uuid.uuid4().hex + ALLOWED_IMAGES[ctype]
            (folder / name).write_bytes(data)
            saved.append(folder / name)
            t.photos.append(MaintenancePhoto(stored_name=name, original_name=clean_str(f.filename, 255),
                                             content_type=ctype, size=len(data), uploaded_by_id=g.user.id))
    except Exception:
        for p in saved:
            p.unlink(missing_ok=True)
        raise
    return saved


def _can_add_photos(t):
    """Photos can be added to a recorded job by its assignee, whoever completed it, supervisors and admins."""
    u = g.user
    return u.has("maintenance.complete") and (u.is_admin or u.has("maintenance.skip")
                                               or u.id in (t.assigned_user_id, t.completed_by_id, t.created_by_id))


@bp.post("/complete")
@login_required
def complete():
    """Fill the PPM / service form: marks the job done (green). Photos are optional (up to 6)."""
    _need("maintenance.complete")
    form = request.form
    t, _ = _resolve_task_for_completion(form)
    t0 = today()
    st = task_status(t.status, t.period_start, t.due_date, t0)
    if not can_complete(g.user, t.assigned_user_id, st):
        raise ApiError("Only the assigned user or an administrator can complete this job"
                       if st not in ("done", "cancelled") else "This job is already closed", 403)
    if t.kind == "ppm" and t.period_start and t.period_start > t0:
        raise ApiError("This PPM period has not started yet")
    done_date = parse_date(form.get("done_date"), "date of service")
    if done_date > t0:
        raise ApiError("Date of service cannot be in the future")
    result = form.get("result") or "ok"
    if result not in RESULTS:
        raise ApiError("Invalid result")
    performed_by = clean_str(form.get("performed_by"), 128)
    if not performed_by:
        raise ApiError("Enter who performed the service (technician / vendor)")

    files = [f for f in request.files.getlist("photos") if f and f.filename]
    saved = []
    try:
        saved = _store_photos(t, files)
        t.status = "done"
        t.done_date = done_date
        t.performed_by = performed_by
        t.result = result
        t.remarks = clean_str(form.get("remarks"), 4000)
        t.completed_by_id = g.user.id
        t.completed_by_name = g.user.display_name
        t.completed_at = utcnow()
        audit("maintenance_completed", f"{t.title} completed for {t.asset.name} (due {iso(t.due_date)})",
              entity="maintenance", entity_id=t.id,
              details={"result": result, "done_date": iso(done_date), "photos": len(t.photos)})
        db_session.commit()
    except Exception:
        db_session.rollback()
        for p in saved:
            p.unlink(missing_ok=True)
        raise
    return jsonify({**task_dict(t, g.user, t0), "photos": [p.to_dict() for p in t.photos],
                    "can_add_photos": _can_add_photos(t)})


@bp.post("/tasks/<int:tid>/photos")
@login_required
def task_add_photos(tid):
    """Add photos to a job afterwards (photos are optional when the PPM form is filled)."""
    t = _task(tid)
    if not _can_add_photos(t):
        raise ApiError("You cannot add photos to this job", 403)
    files = [f for f in request.files.getlist("photos") if f and f.filename]
    if not files:
        raise ApiError("Choose at least one photo to add")
    saved = []
    try:
        saved = _store_photos(t, files)
        audit("maintenance_photos_added", f"{len(files)} photo(s) added to {t.title} for {t.asset.name}",
              entity="maintenance", entity_id=t.id, details={"photos": len(t.photos)})
        db_session.commit()
    except Exception:
        db_session.rollback()
        for p in saved:
            p.unlink(missing_ok=True)
        raise
    return jsonify({**task_dict(t, g.user, today()), "photos": [p.to_dict() for p in t.photos],
                    "can_add_photos": _can_add_photos(t)})


@bp.post("/tasks/<int:tid>/cancel")
@login_required
def task_cancel(tid):
    _need("maintenance.request")
    t = _task(tid)
    if t.status != "pending":
        raise ApiError("Only open jobs can be cancelled")
    if not (g.user.has("maintenance.skip") or t.created_by_id == g.user.id):
        raise ApiError("Only the person who raised it or a maintenance manager can cancel this job", 403)
    t.status = "cancelled"
    t.cancel_reason = clean_str(json_body().get("reason"), 1000)
    audit("maintenance_cancelled", f"{t.title} for {t.asset.name} cancelled", entity="maintenance", entity_id=t.id)
    db_session.commit()
    return jsonify(task_dict(t, g.user, today()))


@bp.post("/skip")
@login_required
def skip_occurrence():
    """Mark a PPM occurrence as not required (e.g. equipment shut down) - managers only."""
    _need("maintenance.skip")
    data = json_body()
    t, _ = _resolve_task_for_completion(data)
    if t.status != "pending":
        raise ApiError("This job is already closed")
    reason = clean_str(data.get("reason"), 1000)
    if not reason:
        raise ApiError("Give a reason for skipping this service")
    t.status = "cancelled"
    t.cancel_reason = reason
    audit("maintenance_skipped", f"{t.title} for {t.asset.name} (due {iso(t.due_date)}) skipped",
          entity="maintenance", entity_id=t.id, details={"reason": reason})
    db_session.commit()
    return jsonify(task_dict(t, g.user, today()))


@bp.post("/tasks/<int:tid>/reopen")
@login_required
def task_reopen(tid):
    _need("maintenance.skip")
    t = _task(tid)
    if t.status == "pending":
        raise ApiError("Job is already open")
    t.status = "pending"
    t.done_date, t.completed_at, t.completed_by_id, t.completed_by_name = None, None, None, ""
    t.result, t.cancel_reason = "", ""
    audit("maintenance_reopened", f"{t.title} for {t.asset.name} reopened", entity="maintenance", entity_id=t.id)
    db_session.commit()
    return jsonify(task_dict(t, g.user, today()))


@bp.get("/requests")
@login_required
def requests_list():
    """Breakdowns and extra servicing (non-PPM jobs)."""
    _need()
    mall = get_mall(request.args.get("mall_id"))
    q = select(MaintenanceTask).where(MaintenanceTask.mall_id == mall.id, MaintenanceTask.kind != "ppm")
    status = request.args.get("status")
    if status == "open":
        q = q.where(MaintenanceTask.status == "pending")
    elif status in ("done", "cancelled"):
        q = q.where(MaintenanceTask.status == status)
    rows = db_session.scalars(q.order_by(MaintenanceTask.due_date.desc(), MaintenanceTask.id.desc()).limit(500)).unique().all()
    t0 = today()
    return jsonify([task_dict(t, g.user, t0) for t in rows])


@bp.get("/photos/<int:pid>")
@login_required
def photo(pid):
    _need()
    p = db_session.get(MaintenancePhoto, pid)
    if not p:
        raise ApiError("Photo not found", 404)
    _mall_of(p.task.mall_id)
    path = _upload_dir() / str(p.task_id) / p.stored_name
    if not path.is_file():
        raise ApiError("Photo file is missing on the server", 404)
    return send_file(path, mimetype=p.content_type, max_age=3600)


def remove_all_photos(task_ids=None):
    """Delete photo files (used by data clear / reset)."""
    base = Path(current_app.config["UPLOAD_DIR"]) / "maintenance"
    if task_ids is None:
        shutil.rmtree(base, ignore_errors=True)
        return
    for tid in task_ids:
        shutil.rmtree(base / str(tid), ignore_errors=True)
