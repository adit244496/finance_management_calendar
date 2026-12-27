"""Financial-year PPM planner (the week grid of the paper "PPM calendar") and the monthly PPM sheet.

Planner rules (enforced here, mirrored in the UI):
  * one row per asset schedule; the columns are the 52/53 Monday-Sunday weeks of the financial year
  * weekly schedules run every week (nothing to tick)
  * monthly / quarterly / half-yearly / yearly: exactly one ticked week in every period of the year
    from the schedule's start (periods already closed by a done / skipped job are satisfied)
  * a ticked week is dated its first day (Monday, or 1 April) and is overdue after its Sunday
"""
from calendar import monthrange
from datetime import date, timedelta

from flask import Blueprint, g, jsonify, request
from sqlalchemy import delete, exists, select

from ..audit import audit
from ..auth import login_required
from ..db import db_session
from ..assets import asset_titles, ensure_assets
from ..models import (FREQ_LABELS, FREQUENCIES, Asset, EquipmentCategory, MaintenanceTask, PPMCategoryDefault,
                      PPMPlanWeek, PPMSchedule, User, iso)
from ..models import utcnow
from ..ppm import collect_tasks, fy_bounds, fy_of, fy_periods, fy_weeks, load_plans, period_of, week_no
from ..ppm_plan import alerts_for, completeness, edit_check, sheet_upload_state, status_dict, status_row, window
from ..utils import ApiError, clean_str, get_mall, json_body, natural_key, to_int, today
from .maintenance import _assignee, _need

bp = Blueprint("ppm_planner", __name__, url_prefix="/api/maintenance")
FREQ_ORDER = {"yearly": 0, "half_yearly": 1, "quarterly": 2, "monthly": 3, "weekly": 4}
LETTER = {"weekly": "W", "monthly": "M", "quarterly": "Q", "half_yearly": "H", "yearly": "Y"}
ORDINAL = ["1st", "2nd", "3rd", "4th", "5th", "6th"]


def _fy_label(fy):
    return f"{fy}-{str(fy + 1)[-2:]}"


def _period_label(freq, ps, pe):
    return ps.strftime("%b %Y") if freq == "monthly" else f"{ps:%b}–{pe:%b %Y}"


def _maintainers(mall_id):
    users = db_session.scalars(select(User).where(User.is_active).order_by(User.full_name, User.username)).unique().all()
    return [u for u in users if u.can_access_mall(mall_id) and u.has("maintenance.complete")]


# =========================================================================== planner grid
def _payload(mall, fy):
    t = today()
    fy_start, fy_end = fy_bounds(fy)
    if ensure_assets(mall.id):  # new equipment units get a planner row straight away
        db_session.commit()
    assets = db_session.scalars(select(Asset).where(Asset.mall_id == mall.id, Asset.is_active)).unique().all()
    scheds = db_session.scalars(select(PPMSchedule).join(Asset, PPMSchedule.asset_id == Asset.id)
                                .where(Asset.mall_id == mall.id, PPMSchedule.is_active, Asset.is_active)).unique().all()
    sids = [s.id for s in scheds]
    plans = load_plans(sids)
    history = set(db_session.scalars(select(MaintenanceTask.schedule_id).where(
        MaintenanceTask.schedule_id.in_(sids)).distinct())) if sids else set()

    cells = {}
    for i in collect_tasks([mall.id], fy_start, fy_end, g.user, t):
        if i["kind"] != "ppm" or not i["schedule_id"]:
            continue
        a = date.fromisoformat(i["alert_date"])
        col = a if fy_start <= a <= fy_end else date.fromisoformat(i["due_date"])
        cells.setdefault(i["schedule_id"], []).append({
            "w": week_no(fy, col), "s": i["status"], "d": i["due_date"], "p": i["period_start"],
            "a": i["alert_date"], "id": i["id"], "c": i["can_complete"], "photos": i["photo_count"]})

    by_asset = {}
    for s in scheds:
        by_asset.setdefault(s.asset_id, []).append(s)
    rows, cats = [], {}
    titles = asset_titles(a.id for a in assets)  # actual asset names (PPM schedule Title) for the "i" icon
    for a in assets:
        cat = a.item.category
        cats[cat.id] = cat
        brief = {**a.brief(), "category_id": cat.id, "title": titles.get(a.id, "")}
        for s in sorted(by_asset.get(a.id, []), key=lambda s: FREQ_ORDER[s.frequency]) or [None]:
            sched = None
            if s is not None:
                sched = {"id": s.id, "frequency": s.frequency, "letter": LETTER[s.frequency],
                         "frequency_label": FREQ_LABELS[s.frequency], "title": s.display_title,
                         "assigned_user_id": s.assigned_user_id,
                         "assigned_name": s.assignee.display_name if s.assignee else "",
                         "vendor": s.vendor, "checklist": s.checklist, "has_history": s.id in history,
                         "start_date": iso(s.start_date), "end_date": iso(s.end_date),
                         "planned": fy in plans.get(s.id, {})}
            rows.append({
                "key": f"s{s.id}" if s else f"a{a.id}", "asset": brief, "schedule": sched,
                "plan_weeks": [week_no(fy, d) for d in plans.get(s.id, {}).get(fy, [])] if s else [],
                "cells": sorted(cells.get(s.id, []), key=lambda c: c["w"]) if s else [],
                "_sort": (cat.sort_order, cat.name.lower(), FREQ_ORDER.get(s.frequency, 9) if s else 9,
                          natural_key(a.name))})
    rows.sort(key=lambda r: r["_sort"])
    for r in rows:
        r.pop("_sort")
    defaults = {d.category_id: d.assigned_user_id for d in db_session.scalars(
        select(PPMCategoryDefault).where(PPMCategoryDefault.mall_id == mall.id))}
    categories = [{"id": c.id, "name": c.name, "default_user_id": defaults.get(c.id)}
                  for c in sorted(cats.values(), key=lambda c: (c.sort_order, c.name.lower()))]
    manage = g.user.has("maintenance.schedules")
    can_edit, needs_reason, lock_message = edit_check(fy, g.user, t)
    w = window(fy, t)
    up_ok, up_note = sheet_upload_state(fy, t, g.user)
    return {
        # Excel plan sheet: download any time; upload only for the next FY's plan from 1 Jan (see sheet_upload_state)
        # - administrators any time, for the current FY or a later one
        "sheet_upload": up_ok and _sheet_edit_check(fy, g.user, t)[0] and manage, "sheet_upload_note": up_note,
        "window": w, "status": status_dict(status_row(mall.id, fy)),
        "completeness": completeness(mall.id, fy),
        "can_edit": can_edit, "needs_reason": needs_reason, "lock_message": lock_message,
        "can_submit": g.user.has("ppm_plan.submit") and w["state"] != "not_open"
                      and (w["state"] == "open" or g.user.has("ppm_plan.override")),
        "fy": fy, "label": f"FY {_fy_label(fy)}", "mall": mall.to_dict(),
        "title": f"PERIODIC PREVENTIVE MAINTENANCE CALENDAR - FISCAL YEAR {_fy_label(fy)}",
        "today": iso(t), "current_week": week_no(fy, t) if fy_start <= t <= fy_end else None,
        "weeks": [{"n": n, "start": iso(s), "end": iso(e)} for n, s, e in fy_weeks(fy)],
        "categories": categories, "rows": rows, "can_manage": manage,
        "assignees": [{"id": u.id, "name": u.display_name} for u in _maintainers(mall.id)] if manage else [],
    }


def _sheet_edit_check(fy, user, t):
    """edit_check for the Excel upload: administrators may also upload a future FY before its planning opens."""
    allowed, needs_reason, message = edit_check(fy, user, t)
    if not allowed and user.is_admin and window(fy, t)["state"] == "not_open":
        return True, False, ""
    return allowed, needs_reason, message


def _fy_param(value):
    fy = to_int(value, "fy", minimum=2000, default=fy_of(today()))
    if fy > fy_of(today()) + 2:
        raise ApiError("You can plan at most two financial years ahead")
    return fy


@bp.get("/ppm-plan")
@login_required
def plan_get():
    _need()
    mall = get_mall(request.args.get("mall_id"))
    return jsonify(_payload(mall, _fy_param(request.args.get("fy"))))


def _save_row(mall, fy, r, defaults, counts):
    weeks = {n: d for n, d, _ in fy_weeks(fy)}
    fy_start, fy_end = fy_bounds(fy)
    asset = db_session.get(Asset, to_int(r.get("asset_id"), "asset_id", minimum=1))
    if asset is None or asset.mall_id != mall.id:
        raise ApiError("Asset not found at this project")
    freq = r.get("frequency") or None
    no_ppm = freq == "none"
    if no_ppm:
        freq = None
    if freq is not None and freq not in FREQUENCIES:
        raise ApiError("Unknown frequency")
    asset.no_ppm = no_ppm
    s = None
    if r.get("schedule_id"):
        s = db_session.get(PPMSchedule, to_int(r.get("schedule_id"), "schedule_id", minimum=1))
        if s is None or s.asset_id != asset.id:
            raise ApiError("Schedule not found")
    has_history = s is not None and db_session.scalar(select(exists().where(MaintenanceTask.schedule_id == s.id)))

    if freq is None:  # frequency cleared -> stop planning this asset
        if s is not None:
            if has_history:
                s.is_active = False
            else:
                db_session.delete(s)
            counts["removed"] += 1
        return

    uid = r.get("assigned_user_id") or (s.assigned_user_id if s else None) or defaults.get(asset.item.category_id)
    user = _assignee(uid, mall.id)
    if user is None:
        raise ApiError("Choose who does this PPM (set a default for the system, or pick a person on the row)")
    t = today()
    if s is None:
        start = fy_start if t <= fy_start or fy_end < t else max(fy_start, period_of(freq, t)[0])
        # a new schedule keeps the asset's actual name (Title) from its other schedules
        s = PPMSchedule(asset_id=asset.id, frequency=freq, start_date=start,
                        title=asset_titles([asset.id]).get(asset.id, "")[:128], checklist="", vendor="",
                        created_by_id=g.user.id, is_active=True)
        db_session.add(s)
        db_session.flush()
        counts["created"] += 1
    else:
        if freq != s.frequency:
            if has_history:
                raise ApiError(f"Already has {FREQ_LABELS[s.frequency].lower()} jobs on record - change its frequency "
                               "on the schedules list instead (that keeps the history)")
            s.frequency = freq
        counts["updated"] += 1
    s.assigned_user_id = user.id

    db_session.execute(delete(PPMPlanWeek).where(PPMPlanWeek.schedule_id == s.id, PPMPlanWeek.fy == fy))
    if freq == "weekly":
        return
    nums = sorted({to_int(n, "week", minimum=1) for n in (r.get("weeks") or [])})
    unknown = [n for n in nums if n not in weeks]
    if unknown:
        raise ApiError(f"Week {unknown[0]} is not in FY {_fy_label(fy)}")
    first_period = period_of(freq, max(s.start_date, fy_start))[0]
    # periods closed by a done / skipped job keep that job; they need no ticked week
    closed = {period_of(freq, d)[0] for d in db_session.scalars(select(MaintenanceTask.period_start).where(
        MaintenanceTask.schedule_id == s.id, MaintenanceTask.period_start.between(fy_start, fy_end)))}
    by_period = {}
    for n in nums:
        d = weeks[n]
        if d < first_period and s.start_date > fy_start:
            raise ApiError(f"Week {n} is before this schedule starts ({s.start_date:%d %b %Y})")
        by_period.setdefault(period_of(freq, d), []).append(n)
    for (ps, pe), ns in by_period.items():
        if len(ns) > 1 and ps not in closed:
            raise ApiError(f"Only one {FREQ_LABELS[freq].lower()} service per period - "
                           f"{_period_label(freq, ps, pe)} has weeks {', '.join(map(str, ns))} ticked")
    planned = {ps for ps, _ in by_period}
    missing = [_period_label(freq, ps, pe) for ps, pe in fy_periods(freq, fy)
               if pe >= s.start_date and not (s.end_date and ps > s.end_date)
               and ps not in planned and ps not in closed]
    if missing:
        raise ApiError("Tick one week in every period - missing " + ", ".join(missing[:4])
                       + (f" and {len(missing) - 4} more" if len(missing) > 4 else ""))
    for n in nums:
        db_session.add(PPMPlanWeek(schedule_id=s.id, fy=fy, plan_date=weeks[n]))


@bp.put("/ppm-plan")
@login_required
def plan_save():
    _need("maintenance.schedules")
    data = json_body()
    mall = get_mall(data.get("mall_id"))
    fy = _fy_param(data.get("fy"))
    allowed, needs_reason, message = edit_check(fy, g.user, today())
    if not allowed:
        raise ApiError(message or "You cannot change this plan", 403)
    reason = clean_str(data.get("reason"), 500)
    if needs_reason and len(reason) < 5:
        raise ApiError("The plan is locked - give a reason for this change (it is recorded in the audit log)",
                       code="reason_required")
    counts = apply_plan(mall, fy, data.get("rows") or [], data.get("category_defaults") or {})
    audit("ppm_plan_saved" if not needs_reason else "ppm_plan_changed_after_lock",
          f"PPM plan FY {_fy_label(fy)} saved{' after lock' if needs_reason else ''}: {counts['created']} new, "
          f"{counts['updated']} updated, {counts['removed']} removed", entity="ppm_plan", mall=mall,
          details={**counts, **({"reason": reason} if needs_reason else {})})
    db_session.commit()
    return jsonify({**_payload(mall, fy), "saved": counts})


def apply_plan(mall, fy, rows, category_defaults):
    """Write system defaults and plan rows (no commit). Any row error rolls everything back and raises
    ApiError with row_errors={key: message}. Shared by the planner's Save and the Excel upload."""
    for cid, uid in (category_defaults or {}).items():
        cat = db_session.get(EquipmentCategory, to_int(cid, "category", minimum=1))
        if cat is None:
            raise ApiError("Unknown system")
        user = _assignee(uid, mall.id) if uid else None
        row = db_session.scalar(select(PPMCategoryDefault).where(
            PPMCategoryDefault.mall_id == mall.id, PPMCategoryDefault.category_id == cat.id))
        if row is None:
            row = PPMCategoryDefault(mall_id=mall.id, category_id=cat.id)
            db_session.add(row)
        row.assigned_user_id = user.id if user else None
    db_session.flush()
    defaults = {d.category_id: d.assigned_user_id for d in db_session.scalars(
        select(PPMCategoryDefault).where(PPMCategoryDefault.mall_id == mall.id))}

    counts, errors = {"created": 0, "updated": 0, "removed": 0}, {}
    for r in rows:
        try:
            with db_session.no_autoflush:
                _save_row(mall, fy, r, defaults, counts)
            db_session.flush()
        except ApiError as e:
            errors[str(r.get("key") or "")] = e.message
    if errors:
        db_session.rollback()
        raise ApiError(f"{len(errors)} row(s) need attention - nothing was saved", row_errors=errors)
    return counts


# =========================================================================== plan as an Excel sheet
@bp.get("/ppm-plan/sheet.xlsx")
@login_required
def plan_sheet_download():
    """The year planner as an Excel file in the planner's own layout, filled with the current plan."""
    from flask import Response
    from ..ppm_plan_sheet import build
    _need()
    mall = get_mall(request.args.get("mall_id"))
    fy = _fy_param(request.args.get("fy"))
    data = _payload(mall, fy)
    return Response(build(mall, fy, data),
                    mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{mall.code}_PPM_plan_FY_{_fy_label(fy)}.xlsx"'})


@bp.get("/ppm-plan/template.xlsx")
@login_required
def plan_template_download():
    """Blank year-planner template for any project: the planner's header and column titles only - no project,
    equipment or plan. Users type project code, equipment, frequency, person and the frequency letter in the weeks."""
    from flask import Response
    from ..ppm_plan_sheet import build_template
    _need()
    fy = _fy_param(request.args.get("fy"))
    return Response(build_template(fy, f"PERIODIC PREVENTIVE MAINTENANCE CALENDAR - FISCAL YEAR {_fy_label(fy)}"),
                    mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="PPM_plan_template_FY_{_fy_label(fy)}.xlsx"'})


@bp.post("/ppm-plan/sheet")
@login_required
def plan_sheet_upload():
    """Upload a filled-in planner sheet. mode=check (default): what would change per equipment, nothing saved
    (the rows are run through the same checks as Save and rolled back). mode=save (+ reason when locked):
    save the changed rows exactly like the planner's Save plan. A filled-in blank template (any project, one row per
    equipment with its project code) goes through the same checks for every project in it (_template_upload)."""
    import io
    from ..ppm_plan_sheet import diff, read, sheet_kind
    _need("maintenance.schedules")
    mall = get_mall(request.form.get("mall_id"))
    fy = _fy_param(request.form.get("fy"))
    up_ok, up_note = sheet_upload_state(fy, today(), g.user)
    if not up_ok:
        raise ApiError(up_note, 403)
    allowed, needs_reason, message = _sheet_edit_check(fy, g.user, today())
    if not allowed:
        raise ApiError(message or "You cannot change this plan", 403)
    f = request.files.get("file")
    if f is None or not f.filename:
        raise ApiError("Choose the filled-in PPM plan sheet to upload")
    raw = f.read()
    if sheet_kind(raw) == "template":
        return _template_upload(mall, fy, raw, needs_reason)
    data = _payload(mall, fy)
    sheet = read(mall, fy, data, io.BytesIO(raw))
    rows, defaults, preview = diff(data, sheet)
    if request.form.get("mode") != "save":
        errors = {}
        if rows or defaults:
            try:
                apply_plan(mall, fy, rows, defaults)  # dry run with the real checks
            except ApiError as e:
                errors = e.extra.get("row_errors", {}) if getattr(e, "extra", None) else {}
                if not errors:
                    errors = {"_": e.message}
            db_session.rollback()
        for p in preview:
            if p["key"] in errors:
                p["status"], p["message"] = "error", errors[p["key"]]
        return jsonify({"rows": preview, "defaults": len(defaults), "needs_reason": needs_reason,
                        "general_error": errors.get("_", ""),
                        "summary": {k: sum(1 for p in preview if p["status"] == k) for k in ("new", "changed", "removed", "error")}})
    reason = clean_str(request.form.get("reason"), 500)
    if needs_reason and len(reason) < 5:
        raise ApiError("The plan is locked - give a reason for this change (it is recorded in the audit log)",
                       code="reason_required")
    if not rows and not defaults:
        raise ApiError("Nothing to save - the sheet matches the current plan")
    counts = apply_plan(mall, fy, rows, defaults)
    audit("ppm_plan_uploaded" if not needs_reason else "ppm_plan_changed_after_lock",
          f"PPM plan FY {_fy_label(fy)} uploaded from Excel{' after lock' if needs_reason else ''}: {counts['created']} new, "
          f"{counts['updated']} updated, {counts['removed']} removed", entity="ppm_plan", mall=mall,
          details={**counts, "source": "excel", **({"reason": reason} if needs_reason else {})})
    db_session.commit()
    return jsonify({**_payload(mall, fy), "saved": counts})


def _template_upload(current_mall, fy, raw, needs_reason):
    """The blank template: rows for any of the user's projects (by project code), all-or-nothing across projects."""
    import io
    from ..models import Mall
    from ..ppm_plan_sheet import read_template, template_plan
    trows = read_template(fy, io.BytesIO(raw))
    by_code = {m.code.strip().lower(): m for m in db_session.scalars(select(Mall)).unique().all()}

    def resolve(code):
        m = by_code.get(code.strip().lower())
        if m is None or (not m.is_active and not g.user.is_admin):
            return None, f"Unknown project code “{code}” – see Masters → Projects"
        if not g.user.can_access_mall(m.id):
            return None, f"You do not have access to project {m.code}"
        return m, ""

    cache = {}

    def payload_of(m):
        if m.id not in cache:
            cache[m.id] = _payload(m, fy)
        return cache[m.id]

    results, general = template_plan(trows, resolve, payload_of,
                                     lambda m: [(u.username, u.display_name) for u in _maintainers(m.id)])
    preview = list(general) + [p for _, _, pv in results for p in pv]
    if request.form.get("mode") != "save":
        errors = {}
        for m, rows, _pv in results:
            if not rows:
                continue
            try:
                apply_plan(m, fy, rows, {})  # dry run with the real checks
            except ApiError as e:
                errs = e.extra.get("row_errors", {}) if getattr(e, "extra", None) else {}
                errors.update(errs or {f"_{m.code}": f"{m.code}: {e.message}"})
            db_session.rollback()
        for p in preview:
            if p["key"] in errors:
                p["status"], p["message"] = "error", errors[p["key"]]
        general_error = " ".join(v for k, v in errors.items() if k.startswith("_"))
        return jsonify({"rows": preview, "defaults": 0, "needs_reason": needs_reason, "general_error": general_error,
                        "template": True, "projects": sorted({p.get("project") for p in preview if p.get("project")}),
                        "summary": {k: sum(1 for p in preview if p["status"] == k) for k in ("new", "changed", "removed", "error")}})
    bad = [p for p in preview if p["status"] == "error"]
    if bad:
        raise ApiError(f"{len(bad)} row(s) of the template need attention - nothing was saved")
    reason = clean_str(request.form.get("reason"), 500)
    if needs_reason and len(reason) < 5:
        raise ApiError("The plan is locked - give a reason for this change (it is recorded in the audit log)",
                       code="reason_required")
    todo = [(m, rows) for m, rows, _ in results if rows]
    if not todo:
        raise ApiError("Nothing to save - the template matches the current plan")
    totals = {"created": 0, "updated": 0, "removed": 0}
    done = []
    for m, rows in todo:  # any project failing rolls back all of them (nothing is committed before the end)
        counts = apply_plan(m, fy, rows, {})
        done.append((m, counts))
        for k in totals:
            totals[k] += counts[k]
    for m, counts in done:
        audit("ppm_plan_uploaded" if not needs_reason else "ppm_plan_changed_after_lock",
              f"PPM plan FY {_fy_label(fy)} uploaded from the blank template{' after lock' if needs_reason else ''}: "
              f"{counts['created']} new, {counts['updated']} updated, {counts['removed']} removed", entity="ppm_plan", mall=m,
              details={**counts, "source": "excel_template", **({"reason": reason} if needs_reason else {})})
    db_session.commit()
    return jsonify({**_payload(current_mall, fy), "saved": totals, "projects": [m.code for m, _ in done]})


@bp.post("/ppm-plan/submit")
@login_required
def plan_submit():
    """Mark a project's plan for a financial year as set (only when it is complete)."""
    _need("ppm_plan.submit")
    data = json_body()
    mall = get_mall(data.get("mall_id"))
    fy = _fy_param(data.get("fy"))
    w = window(fy, today())
    if w["state"] == "not_open":
        raise ApiError(f"Planning for {w['label']} has not opened yet", 403)
    if w["state"] == "locked" and not g.user.has("ppm_plan.override"):
        raise ApiError(f"The {w['label']} plan is locked", 403)
    comp = completeness(mall.id, fy)
    if not comp["complete"]:
        raise ApiError(f"The plan is not complete: {len(comp['missing'])} asset(s) still need a frequency or planned "
                       "weeks", missing=comp["missing"][:50])
    st = status_row(mall.id, fy, create=True)
    first = st.submitted_at is None
    st.submitted_at, st.submitted_by_id, st.submitted_by_name = utcnow(), g.user.id, g.user.display_name
    audit("ppm_plan_submitted", f"PPM plan {w['label']} {'submitted' if first else 're-submitted'}",
          entity="ppm_plan", mall=mall, details={"assets": comp["assets"], "late": w["overdue"]})
    db_session.commit()
    return jsonify(_payload(mall, fy))


@bp.get("/ppm-plan/alerts")
@login_required
def plan_alerts():
    """Plans the signed-in user is responsible for that are overdue (current FY) or open for planning (next FY)."""
    return jsonify(alerts_for(g.user, today()))


# =========================================================================== monthly PPM sheet
@bp.get("/month-sheet")
@login_required
def month_sheet():
    """PPM jobs of one month grouped by week (1st Week, 2nd Week ...) like the monthly PPM form."""
    _need()
    mall = get_mall(request.args.get("mall_id"))
    return jsonify(month_sheet_data(mall, *_month_args()))


def _month_args():
    t = today()
    year = to_int(request.args.get("year"), "year", minimum=2000, default=t.year)
    month = to_int(request.args.get("month"), "month", minimum=1, default=t.month)
    if month > 12:
        raise ApiError("'month' must be 1-12")
    return year, month


def month_sheet_data(mall, year, month):
    """The monthly PPM sheet of one project (the screen and the Excel export)."""
    t = today()
    first, last = date(year, month, 1), date(year, month, monthrange(year, month)[1])
    items = [i for i in collect_tasks([mall.id], first, last + timedelta(days=6), g.user, t)
             if i["kind"] == "ppm" and first.isoformat() <= i["alert_date"] <= last.isoformat()]
    items.sort(key=lambda i: (i["alert_date"], i["asset"]["category"], natural_key(i["asset"]["name"])))
    spans, d = [], first
    while d <= last:
        e = min(d + timedelta(days=6 - d.weekday()), last)
        spans.append([d, e])
        d = e + timedelta(days=1)
    # Like the paper sheet: a part-week of under 4 days at either end joins its neighbour.
    # (pop first, then extend the neighbour: `spans[1][0] = spans.pop(0)[0]` would extend the week AFTER it,
    # making two blocks overlap and list the same jobs twice)
    if len(spans) > 1 and (spans[0][1] - spans[0][0]).days < 3:
        head = spans.pop(0)
        spans[0][0] = head[0]
    if len(spans) > 1 and (spans[-1][1] - spans[-1][0]).days < 3:
        tail = spans.pop()
        spans[-1][1] = tail[1]
    weeks = [{"label": f"{ORDINAL[n]} Week", "start": iso(a), "end": iso(b),
              "items": [i for i in items if iso(a) <= i["alert_date"] <= iso(b)]} for n, (a, b) in enumerate(spans)]
    fy = fy_of(first)
    total = len(items)
    done = sum(1 for i in items if i["status"] == "done")
    return {"mall": mall.to_dict(), "year": year, "month": month, "today": iso(t),
            "title": f"PPM- {first:%B}".upper() + f" {fy}-{fy + 1}",
            "weeks": weeks, "total": total, "done": done,
            "overdue": sum(1 for i in items if i["status"] == "overdue")}


@bp.get("/month-sheet.xlsx")
@login_required
def month_sheet_xlsx():
    """The monthly PPM sheet as Excel, every job photo placed inside its own cell (Photo 1, Photo 2 ...)."""
    import io
    from flask import current_app, send_file
    from pathlib import Path
    from ..ppm_month_xlsx import build
    _need()
    mall = get_mall(request.args.get("mall_id"))
    year, month = _month_args()
    data = month_sheet_data(mall, year, month)
    content = build(data, Path(current_app.config["UPLOAD_DIR"]) / "maintenance")
    return send_file(io.BytesIO(content), as_attachment=True,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     download_name=f"PPM_{mall.code}_{year}-{month:02d}.xlsx")
