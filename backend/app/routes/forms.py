"""The three daily status report (DSR) forms: footfall & parking, outsourced manpower, equipment status.

All values are entered manually for each date; nothing is carried forward from previous days.
"""
from calendar import monthrange
from datetime import date

from flask import Blueprint, g, jsonify, request
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from ..audit import audit, diff
from ..auth import login_required
from ..assets import attach_units
from ..db import db_session
from ..entry_alerts import day_states
from ..models import (FOOTFALL_FIELDS, EquipmentCategory, EquipmentEntry, EquipmentItem,
                      EquipmentReport, FootfallReport, MallEquipment, MallPost, ManpowerEntry,
                      ManpowerReport, ServiceCategory, ServicePost, footfall_metrics, iso)
from ..utils import (MAX_SHEET_DAYS, ApiError, clean_str, date_list, edit_state, get_mall, json_body, opt_date,
                     parse_date, require_edit, require_footfall, require_view, to_float, to_int)

bp = Blueprint("forms", __name__, url_prefix="/api/forms")

FORM_TITLES = {"footfall": "Footfall & Parking", "manpower": "Outsourced Manpower",
               "equipment": "Equipment Status"}


def _find(model, mall_id, day):
    return db_session.scalar(select(model).where(model.mall_id == mall_id, model.report_date == day))


def _meta(form, mall, day, report):
    editable, reason = edit_state(g.user, form, day)
    return {"mall": mall.to_dict(), "date": day.isoformat(), "exists": report is not None,
            "editable": editable, "lock_reason": reason,
            "audit": report.audit_dict() if report else None}


def _sort_rows(rows):
    rows.sort(key=lambda r: r.pop("_sort"))
    return rows


def _check_version(report, data):
    """Optimistic locking. Clients send the version they loaded (null for a new report)."""
    if "version" not in data or report is None:
        return
    sent = data.get("version")
    if sent is None or to_int(sent, "version") != report.version:
        raise ApiError(
            f"This report was saved by {report.updated_by_name or 'another user'} after you opened it. "
            "Reload to see the latest version, then re-apply your changes.", 409, code="conflict")


def _audit_save(form, mall, day, report, created, changes):
    if not created and not changes:
        return
    audit("report_created" if created else "report_updated",
          f"{FORM_TITLES[form]} report for {day.isoformat()} {'submitted' if created else 'updated'}",
          entity=form, entity_id=report.id, mall=mall,
          details={"date": day.isoformat(), "changes": changes} if changes else {"date": day.isoformat()})


# =========================================================================== FOOTFALL
def footfall_sheet(mall_id, start, end):
    """Date-wise register rows + totals (used by the form's month sheet and the register report)."""
    rows = db_session.scalars(
        select(FootfallReport).where(FootfallReport.mall_id == mall_id,
                                     FootfallReport.report_date.between(start, end))
        .order_by(FootfallReport.report_date)).all()
    total = {k: sum(getattr(r, k) for r in rows) for k in FOOTFALL_FIELDS}
    total["tw_collection"] = round(total["tw_collection"], 2)
    total["fw_collection"] = round(total["fw_collection"], 2)
    return {"from": iso(start), "to": iso(end), "rows": [r.to_dict() for r in rows],
            "totals": {**total, **footfall_metrics(total)} if rows else None}


def _footfall_payload(mall, day):
    report = _find(FootfallReport, mall.id, day)
    first = day.replace(day=1)
    last = date(day.year, day.month, monthrange(day.year, day.month)[1])
    return {**_meta("footfall", mall, day, report),
            "report": report.to_dict() if report else None,
            "sheet": footfall_sheet(mall.id, first, last)}


@bp.get("/footfall")
@login_required
def footfall_get():
    require_view("footfall")
    mall = get_mall(request.args.get("mall_id"))
    require_footfall(mall)
    return jsonify(_footfall_payload(mall, parse_date(request.args.get("date"))))


@bp.put("/footfall")
@login_required
def footfall_save():
    require_view("footfall")
    data = json_body()
    mall = get_mall(data.get("mall_id"))
    day = parse_date(data.get("date"))
    _apply_footfall(mall, day, data)
    db_session.commit()
    return jsonify(_footfall_payload(mall, day))


def _footfall_days_payload(mall, days):
    reports = {r.report_date: r for r in db_session.scalars(select(FootfallReport).where(
        FootfallReport.mall_id == mall.id, FootfallReport.report_date.in_(days)))}
    rows = []
    for d in days:
        r = reports.get(d)
        ok, reason = edit_state(g.user, "footfall", d)
        row = {"date": iso(d), "exists": r is not None, "editable": ok, "lock_reason": reason,
               "version": r.version if r else None,
               "saved_by": r.updated_by_name if r else "", "saved_at": iso(r.updated_at) if r else None}
        if r:
            row.update({k: v for k, v in r.to_dict().items() if k not in ("id", "mall_id", "date")})
        rows.append(row)
    saved = [reports[d] for d in days if d in reports]
    totals = None
    if saved:
        totals = {k: sum(getattr(r, k) for r in saved) for k in FOOTFALL_FIELDS}
        totals["tw_collection"] = round(totals["tw_collection"], 2)
        totals["fw_collection"] = round(totals["fw_collection"], 2)
        totals.update(footfall_metrics(totals))
    return {"mall": mall.to_dict(), "dates": [iso(d) for d in days], "rows": rows, "totals": totals}


@bp.get("/footfall-days")
@login_required
def footfall_days_get():
    """Footfall & parking for a list of dates (the multi-date entry sheet)."""
    require_view("footfall")
    mall = get_mall(request.args.get("mall_id"))
    require_footfall(mall)
    return jsonify(_footfall_days_payload(mall, date_list(request.args.get("dates"))))


@bp.put("/footfall-days")
@login_required
def footfall_days_save():
    """Save several dates of footfall & parking in one go (all-or-nothing). Each date is a normal
    daily report: same permissions, back-dating window, version check and audit."""
    require_view("footfall")
    data = json_body()
    mall = get_mall(data.get("mall_id"))
    days = data.get("days") or []
    if not isinstance(days, list) or not days:
        raise ApiError("Nothing to save")
    if len(days) > MAX_SHEET_DAYS:
        raise ApiError(f"At most {MAX_SHEET_DAYS} dates can be saved at once")
    saved = []
    for d in days:
        if not isinstance(d, dict):
            raise ApiError("Invalid date row")
        day = parse_date(d.get("date"))
        try:
            _apply_footfall(mall, day, d)
        except ApiError as e:
            db_session.rollback()
            raise ApiError(f"{day:%a %d %b}: {e.message}", e.status, **e.extra)
        saved.append(day.isoformat())
    db_session.commit()
    return jsonify({"saved": saved})


def _apply_footfall(mall, day, data):
    require_footfall(mall)
    require_edit("footfall", day)
    report = _find(FootfallReport, mall.id, day)
    _check_version(report, data)
    created = report is None
    before = {} if created else {**report.values(), "anomaly_note": report.anomaly_note}
    if created:
        report = FootfallReport(mall_id=mall.id, report_date=day)
        db_session.add(report)
    for key, typ in FOOTFALL_FIELDS.items():
        conv = to_int if typ is int else to_float
        setattr(report, key, conv(data.get(key), key))
    if report.tw_free > report.tw_nos or report.fw_free > report.fw_nos:
        raise ApiError("Free vehicles cannot exceed the number of vehicles")
    report.anomaly_note = clean_str(data.get("anomaly_note"))
    report.touch(g.user)
    db_session.flush()
    _audit_save("footfall", mall, day, report, created,
                diff(before, {**report.values(), "anomaly_note": report.anomaly_note}) if not created else None)


# =========================================================================== MANPOWER
def mall_post_config(mall_id):
    """{post_id: (planned_mp, post, category)} for active posts assigned to the mall."""
    stmt = (select(MallPost, ServicePost, ServiceCategory)
            .join(ServicePost, MallPost.post_id == ServicePost.id)
            .join(ServiceCategory, ServicePost.category_id == ServiceCategory.id)
            .where(MallPost.mall_id == mall_id, ServicePost.is_active, ServiceCategory.is_active))
    return {post.id: (link.planned_mp, post, cat) for link, post, cat in db_session.execute(stmt)}


def _mp_row(post, cat, planned, e=None):
    return {
        "_sort": (cat.sort_order, cat.name.lower(), post.sort_order, post.name.lower()),
        "post_id": post.id, "post": post.name, "category_id": cat.id, "category": cat.name,
        "planned_mp": planned,
        "g": e.shift_g if e else None, "a": e.shift_a if e else None,
        "b": e.shift_b if e else None, "c": e.shift_c if e else None,
        "absent": e.absent if e else None, "actual": e.actual if e else None,
    }


def _mp_snapshot(report):
    return {f"{e.post.category.name} / {e.post.name}":
            [e.shift_g, e.shift_a, e.shift_b, e.shift_c, e.absent, e.actual] for e in report.entries}


def _manpower_payload(mall, day):
    report = _find(ManpowerReport, mall.id, day)
    config = mall_post_config(mall.id)
    rows, seen = [], set()
    if report:
        for e in report.entries:
            seen.add(e.post_id)
            rows.append(_mp_row(e.post, e.post.category, e.planned_mp, e))
    for pid, (planned, post, cat) in config.items():
        if pid not in seen:
            rows.append(_mp_row(post, cat, planned))
    return {**_meta("manpower", mall, day, report), "rows": _sort_rows(rows)}


@bp.get("/manpower")
@login_required
def manpower_get():
    require_view("manpower")
    mall = get_mall(request.args.get("mall_id"))
    return jsonify(_manpower_payload(mall, parse_date(request.args.get("date"))))


@bp.put("/manpower")
@login_required
def manpower_save():
    require_view("manpower")
    data = json_body()
    mall = get_mall(data.get("mall_id"))
    day = parse_date(data.get("date"))
    _apply_manpower(mall, day, data, mall_post_config(mall.id))
    db_session.commit()
    return jsonify(_manpower_payload(mall, day))


@bp.put("/manpower-week")
@login_required
def manpower_week_save():
    """Save several days of the weekly manpower sheet in one go (all-or-nothing).
    Each day is a normal daily report: same permissions, back-dating window, version check and audit."""
    require_view("manpower")
    data = json_body()
    mall = get_mall(data.get("mall_id"))
    days = data.get("days") or []
    if not isinstance(days, list) or not days:
        raise ApiError("Nothing to save")
    if len(days) > MAX_SHEET_DAYS:
        raise ApiError(f"At most {MAX_SHEET_DAYS} days can be saved at once")
    config = mall_post_config(mall.id)
    saved = []
    for d in days:
        if not isinstance(d, dict):
            raise ApiError("Invalid day")
        day = parse_date(d.get("date"))
        try:
            _apply_manpower(mall, day, d, config)
        except ApiError as e:
            db_session.rollback()
            raise ApiError(f"{day:%a %d %b}: {e.message}", e.status, **e.extra)
        saved.append(day.isoformat())
    db_session.commit()
    return jsonify({"saved": saved})


def _apply_manpower(mall, day, data, config):
    require_edit("manpower", day)
    report = _find(ManpowerReport, mall.id, day)
    _check_version(report, data)
    created = report is None
    before = {} if created else _mp_snapshot(report)
    if created:
        report = ManpowerReport(mall_id=mall.id, report_date=day)
        db_session.add(report)
    existing = {e.post_id: e for e in report.entries}
    seen = set()
    for row in data.get("rows") or []:
        if not isinstance(row, dict):
            raise ApiError("Invalid manpower row")
        pid = to_int(row.get("post_id"), "post_id", minimum=1)
        if pid in seen:
            continue
        if pid not in config and pid not in existing:
            raise ApiError(f"Post #{pid} is not configured for this project")
        seen.add(pid)
        entry = existing.get(pid)
        if entry is None:
            # Planned MP is snapshotted when the entry is first created, so later
            # changes to the mall master never rewrite history.
            entry = ManpowerEntry(post_id=pid, planned_mp=config[pid][0])
            report.entries.append(entry)
        label = config[pid][1].name if pid in config else entry.post.name
        entry.shift_g = to_int(row.get("g"), f"{label} G")
        entry.shift_a = to_int(row.get("a"), f"{label} A")
        entry.shift_b = to_int(row.get("b"), f"{label} B")
        entry.shift_c = to_int(row.get("c"), f"{label} C")
        entry.absent = to_int(row.get("absent"), f"{label} Absent")
        # Actual MP: the manpower deployed that day (typed each day; Planned MP comes from the master).
        # Older clients that do not send it are treated as Actual = Planned.
        if "actual" in row:
            if row.get("actual") in (None, ""):
                raise ApiError(f"{label}: type the Actual MP for the day")
            entry.actual_mp = to_int(row.get("actual"), f"{label} Actual MP")
        elif entry.actual_mp is None:
            entry.actual_mp = entry.planned_mp
        counted = entry.shift_g + entry.shift_a + entry.shift_b + entry.shift_c + entry.absent
        if counted != entry.actual_mp:  # every person on duty that day is either present in a shift or absent
            raise ApiError(f"{label}: G + A + B + C + Abs must equal Actual MP ({entry.actual_mp}), "
                           f"not {counted} ({'more' if counted > entry.actual_mp else 'fewer'} than Actual MP)")
    for pid, entry in existing.items():
        if pid not in seen:
            report.entries.remove(entry)
    report.touch(g.user)
    db_session.flush()
    db_session.refresh(report)
    after = _mp_snapshot(report)
    _audit_save("manpower", mall, day, report, created, None if created else diff(before, after))


# =========================================================================== EQUIPMENT
def mall_equipment_config(mall_id):
    """{item_id: (total_nos, item, category)} for active equipment assigned to the mall."""
    stmt = (select(MallEquipment, EquipmentItem, EquipmentCategory)
            .join(EquipmentItem, MallEquipment.item_id == EquipmentItem.id)
            .join(EquipmentCategory, EquipmentItem.category_id == EquipmentCategory.id)
            .where(MallEquipment.mall_id == mall_id, EquipmentItem.is_active,
                   EquipmentCategory.is_active))
    return {item.id: (link.total_nos, item, cat) for link, item, cat in db_session.execute(stmt)}


def _eq_row(item, cat, default_total, e=None):
    """A saved entry shows exactly what was entered; an unsaved row is blank except the
    configured Total No's, which is only a starting value and may be changed."""
    return {
        "_sort": (cat.sort_order, cat.name.lower(), item.sort_order, item.name.lower()),
        "item_id": item.id, "item": item.name, "category_id": cat.id, "category": cat.name,
        "total_nos": e.total_nos if e else default_total,
        "serviceable": e.serviceable if e else None,
        "unserviceable": e.unserviceable if e else None,
        "us_from": iso(e.us_from) if e else None,
        "remarks": e.remarks if e else "",
        "target_date": iso(e.target_date) if e else None,
    }


def _eq_snapshot(report):
    return {f"{e.item.category.name} / {e.item.name}":
            [e.total_nos, e.serviceable, e.unserviceable, iso(e.us_from), e.remarks, iso(e.target_date)]
            for e in report.entries}


def _equipment_payload(mall, day):
    report = _find(EquipmentReport, mall.id, day)
    config = mall_equipment_config(mall.id)
    rows, seen = [], set()
    if report:
        for e in report.entries:
            seen.add(e.item_id)
            rows.append(_eq_row(e.item, e.item.category, e.total_nos, e))
    for iid, (total, item, cat) in config.items():
        if iid not in seen:
            rows.append(_eq_row(item, cat, total))
    return {**_meta("equipment", mall, day, report), "rows": _sort_rows(rows),
            "notes": report.notes if report else ""}


@bp.get("/equipment")
@login_required
def equipment_get():
    require_view("equipment")
    mall = get_mall(request.args.get("mall_id"))
    return jsonify(_equipment_payload(mall, parse_date(request.args.get("date"))))


@bp.put("/equipment")
@login_required
def equipment_save():
    require_view("equipment")
    data = json_body()
    mall = get_mall(data.get("mall_id"))
    day = parse_date(data.get("date"))
    _apply_equipment(mall, day, data, mall_equipment_config(mall.id))
    db_session.commit()
    return jsonify(_equipment_payload(mall, day))


def _eq_cell(e):
    return {"total_nos": e.total_nos, "serviceable": e.serviceable, "unserviceable": e.unserviceable,
            "us_from": iso(e.us_from), "remarks": e.remarks or "", "target_date": iso(e.target_date)}


@bp.get("/equipment-days")
@login_required
def equipment_days_get():
    """Equipment status for a list of dates of one mall (the multi-date entry sheet): equipment x dates."""
    require_view("equipment")
    mall = get_mall(request.args.get("mall_id"))
    days = date_list(request.args.get("dates"))
    config = mall_equipment_config(mall.id)
    reports = {r.report_date: r for r in db_session.scalars(
        select(EquipmentReport).options(selectinload(EquipmentReport.entries))
        .where(EquipmentReport.mall_id == mall.id, EquipmentReport.report_date.in_(days)))}
    rows = {}

    def row_for(item, cat, default_total):
        return rows.setdefault(item.id, {
            "_sort": (cat.sort_order, cat.name.lower(), item.sort_order, item.name.lower()),
            "item_id": item.id, "item": item.name, "category": cat.name,
            "default_total": default_total, "configured": False, "days": [None] * len(days)})

    for iid, (total, item, cat) in config.items():
        row_for(item, cat, total)["configured"] = True
    for i, d in enumerate(days):
        r = reports.get(d)
        for e in (r.entries if r else []):
            row_for(e.item, e.item.category, e.total_nos)["days"][i] = _eq_cell(e)
    out = sorted(rows.values(), key=lambda r: r.pop("_sort"))
    attach_units(out, [mall.id])
    states = day_states(mall.id, "equipment", days[0], days[-1], need=set(config))  # fully entered = every configured item
    day_meta = []
    for i, d in enumerate(days):
        ok, reason = edit_state(g.user, "equipment", d)
        r = reports.get(d)
        day_meta.append({"date": iso(d), "editable": ok, "lock_reason": reason, "exists": r is not None,
                         "version": r.version if r else None,
                         "saved_by": r.updated_by_name if r else "", "saved_at": iso(r.updated_at) if r else None,
                         "complete": states.get(d) == "complete"})
    return jsonify({"mall": mall.to_dict(), "days": [iso(d) for d in days], "day_meta": day_meta, "rows": out})


@bp.put("/equipment-days")
@login_required
def equipment_days_save():
    """Save several dates of equipment status in one go (all-or-nothing). Each date is a normal daily
    report: same permissions, back-dating window, version check and audit. Report notes are kept."""
    require_view("equipment")
    data = json_body()
    mall = get_mall(data.get("mall_id"))
    days = data.get("days") or []
    if not isinstance(days, list) or not days:
        raise ApiError("Nothing to save")
    if len(days) > MAX_SHEET_DAYS:
        raise ApiError(f"At most {MAX_SHEET_DAYS} dates can be saved at once")
    config = mall_equipment_config(mall.id)
    saved = []
    for d in days:
        if not isinstance(d, dict):
            raise ApiError("Invalid date row")
        day = parse_date(d.get("date"))
        try:
            _apply_equipment(mall, day, d, config)
        except ApiError as e:
            db_session.rollback()
            raise ApiError(f"{day:%a %d %b}: {e.message}", e.status, **e.extra)
        saved.append(day.isoformat())
    db_session.commit()
    return jsonify({"saved": saved})


def _eq_blank(v):
    return v is None or (isinstance(v, str) and not v.strip())


def _apply_equipment(mall, day, data, config):
    require_edit("equipment", day)
    report = _find(EquipmentReport, mall.id, day)
    _check_version(report, data)
    created = report is None
    before = {} if created else {**_eq_snapshot(report), "Notes": report.notes}
    if created:
        report = EquipmentReport(mall_id=mall.id, report_date=day)
        db_session.add(report)
    existing = {e.item_id: e for e in report.entries}
    seen = set()
    for row in data.get("rows") or []:
        if not isinstance(row, dict):
            raise ApiError("Invalid equipment row")
        iid = to_int(row.get("item_id"), "item_id", minimum=1)
        if iid in seen:
            continue
        if iid not in config and iid not in existing:
            raise ApiError(f"Equipment #{iid} is not configured for this project")
        # a row with nothing typed (only the pre-filled Total No's) stays blank: not saved as zeros,
        # so the day counts as half filled until every equipment is entered
        if all(_eq_blank(row.get(k)) for k in ("serviceable", "unserviceable", "us_from", "target_date", "remarks")):
            continue
        seen.add(iid)
        entry = existing.get(iid)
        name = config[iid][1].name if iid in config else entry.item.name
        missing = [label for k, label in (("total_nos", "Total No's"), ("serviceable", "S"), ("unserviceable", "U/S"))
                   if _eq_blank(row.get(k))]
        if missing:
            raise ApiError(f"{name}: fill {', '.join(missing)} – or leave the whole row blank")
        if entry is None:
            entry = EquipmentEntry(item_id=iid)
            report.entries.append(entry)
        total = to_int(row.get("total_nos"), f"{name} total No's")
        s = to_int(row.get("serviceable"), f"{name} S")
        us = to_int(row.get("unserviceable"), f"{name} U/S")
        if s + us > total:
            raise ApiError(f"{name}: S + U/S ({s + us}) cannot exceed Total No's ({total})")
        us_from = opt_date(row.get("us_from"), f"{name} U/S from") if total > s else None  # only when some are not serviceable
        if total > s and not us_from:
            raise ApiError(f"{name}: fill 'U/S from' – Total No's ({total}) is more than S ({s})")
        if us_from and us_from > day:
            raise ApiError(f"{name}: 'U/S from' cannot be after the report date")
        entry.total_nos, entry.serviceable, entry.unserviceable = total, s, us
        entry.us_from = us_from
        entry.remarks = clean_str(row.get("remarks"), 1000)
        entry.target_date = opt_date(row.get("target_date"), f"{name} target date")
    for iid, entry in existing.items():
        if iid not in seen:
            report.entries.remove(entry)
    if "notes" in data or created:  # the multi-date sheet does not send notes: keep them
        report.notes = clean_str(data.get("notes"))
    report.touch(g.user)
    db_session.flush()
    db_session.refresh(report)
    after = {**_eq_snapshot(report), "Notes": report.notes}
    _audit_save("equipment", mall, day, report, created, None if created else diff(before, after))


# =========================================================================== EXCEL SHEETS (download / upload)
ENTRY_FORMS = ("footfall", "manpower", "equipment")


def _sheet_form(form):
    if form not in ENTRY_FORMS:
        raise ApiError("Unknown form", 404)
    require_view(form)


@bp.get("/<form>/sheet.xlsx")
@login_required
def entry_sheet_download(form):
    """The Daily entry sheet for the ticked dates as an Excel file, filled with what is saved so far."""
    from flask import Response
    from ..entry_sheets import build
    _sheet_form(form)
    mall = get_mall(request.args.get("mall_id"))
    if form == "footfall":
        require_footfall(mall)
    days = date_list(request.args.get("dates"))
    span = days[0].strftime("%d-%m-%Y") + ("" if len(days) == 1 else "_to_" + days[-1].strftime("%d-%m-%Y"))
    name = {"footfall": "Footfall_Parking", "manpower": "Manpower", "equipment": "Equipment"}[form]
    return Response(build(form, mall, days),
                    mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{mall.code}_{name}_{span}.xlsx"'})


@bp.post("/<form>/sheet")
@login_required
def entry_sheet_upload(form):
    """Upload a filled-in sheet. mode=check (default): preview per date, nothing saved.
    mode=save + versions={date: version} (from the preview): save those dates in one go."""
    import json
    from ..entry_sheets import check, read, save
    _sheet_form(form)
    mall = get_mall(request.form.get("mall_id"))
    if form == "footfall":
        require_footfall(mall)
    f = request.files.get("file")
    if f is None or not f.filename:
        raise ApiError("Choose the filled-in Excel sheet to upload")
    items = read(form, mall, f.stream)
    if not items:
        raise ApiError("The sheet has no dates")
    if len(items) > MAX_SHEET_DAYS:
        raise ApiError(f"At most {MAX_SHEET_DAYS} dates can be uploaded at once")
    if request.form.get("mode") != "save":
        return jsonify({"mall": mall.to_dict(), "days": check(form, mall, items)})
    try:
        versions = json.loads(request.form.get("versions") or "{}")
    except ValueError:
        raise ApiError("Invalid versions")
    if not isinstance(versions, dict):
        raise ApiError("Invalid versions")
    return jsonify({"saved": save(form, mall, items, versions)})
