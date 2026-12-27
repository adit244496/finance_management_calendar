"""Aggregated data for the dashboard and register-style reports."""
from datetime import date, timedelta

from flask import Blueprint, g, jsonify, request
from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import selectinload

from ..auth import login_required
from ..assets import attach_units
from ..db import db_session
from ..models import (FOOTFALL_FIELDS, EquipmentEntry, EquipmentReport, FootfallReport,
                      ManpowerEntry, ManpowerReport, ServiceCategory, ServicePost, footfall_metrics, iso)
from ..utils import (ApiError, accessible_malls, date_range_args, edit_state, get_mall, opt_date,
                     require_footfall, require_view, today)
from .forms import footfall_sheet, mall_post_config

bp = Blueprint("reports", __name__, url_prefix="/api/reports")


def _pct(part, whole):
    return round(part * 100.0 / whole, 1) if whole else None


def _dates(start, end):
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


# =========================================================================== DASHBOARD
@bp.get("/dashboard")
@login_required
def dashboard():
    user = g.user
    if not user.has("dashboard.view"):
        raise ApiError("Your role does not have dashboard access", 403)
    mall_arg = request.args.get("mall_id")
    malls = accessible_malls(user) if mall_arg in (None, "", "all") else [get_mall(mall_arg)]
    start, end = date_range_args(default_days=30)
    ids = [m.id for m in malls]
    names = {m.id: m.name for m in malls}
    dates = _dates(start, end)
    elapsed_days = len([d for d in dates if d <= today()])

    out = {"from": iso(start), "to": iso(end), "dates": [iso(d) for d in dates],
           "malls": [m.to_dict() for m in malls]}
    if not ids:
        return jsonify(out)
    ff_ids = [m.id for m in malls if m.has_footfall]  # footfall & parking: malls only
    if user.can("footfall") and ff_ids:
        out["footfall"] = _footfall_section(ff_ids, names, start, end, dates, elapsed_days)
    if user.can("manpower"):
        out["manpower"] = _manpower_section(ids, names, start, end, dates, elapsed_days)
    if user.can("equipment"):
        out["equipment"] = _equipment_section(ids, names, start, end, dates)
    return jsonify(out)


def _footfall_section(ids, names, start, end, dates, elapsed_days):
    keys = list(FOOTFALL_FIELDS)
    rows = db_session.scalars(select(FootfallReport).where(
        FootfallReport.mall_id.in_(ids), FootfallReport.report_date.between(start, end))).all()
    by_date, by_mall = {}, {mid: dict.fromkeys(keys, 0) for mid in ids}
    total = dict.fromkeys(keys, 0)
    anomalies = []
    for r in rows:
        agg = by_date.setdefault(r.report_date, dict.fromkeys(keys, 0))
        for k in keys:
            v = getattr(r, k)
            agg[k] += v
            by_mall[r.mall_id][k] += v
            total[k] += v
        if r.anomaly_note.strip():
            anomalies.append({"date": iso(r.report_date), "mall": names[r.mall_id], "note": r.anomaly_note})

    series = {k: [] for k in keys + ["total_collection", "total_vehicles"]}
    for d in dates:
        a = by_date.get(d)
        for k in keys:
            series[k].append(round(a[k], 2) if a else None)
        series["total_collection"].append(round(a["tw_collection"] + a["fw_collection"], 2) if a else None)
        series["total_vehicles"].append(a["tw_nos"] + a["fw_nos"] if a else None)

    n = len(by_date)
    metrics = footfall_metrics(total)
    return {
        "series": series,
        "kpis": {
            "total_footfall": total["mall_ff"], "total_inox": total["inox_ff"],
            "avg_daily_footfall": round(total["mall_ff"] / n) if n else None,
            "total_collection": metrics["total_collection"],
            "avg_daily_collection": round(metrics["total_collection"] / n, 2) if n else None,
            "total_vehicles": metrics["total_vehicles"], "total_free": metrics["total_free"],
            "reports": len(rows), "expected_reports": elapsed_days * len(ids),
        },
        "ratios": metrics if rows else None,
        "totals": {**total, "tw_collection": round(total["tw_collection"], 2),
                   "fw_collection": round(total["fw_collection"], 2)},
        "by_mall": [{"mall": names[mid], "footfall": v["mall_ff"], "inox": v["inox_ff"],
                     "collection": round(v["tw_collection"] + v["fw_collection"], 2),
                     "vehicles": v["tw_nos"] + v["fw_nos"]} for mid, v in by_mall.items()],
        "anomalies": sorted(anomalies, key=lambda a: a["date"], reverse=True)[:30],
    }


def _manpower_section(ids, names, start, end, dates, elapsed_days):
    """Manpower totals for the dashboard, added up by the database (GROUP BY) - fast for any range and
    any number of projects, instead of loading every entry. Same figures as _manpower_section_rows."""
    E, R = ManpowerEntry, ManpowerReport
    present = E.shift_g + E.shift_a + E.shift_b + E.shift_c
    short = case((E.planned_mp > present, E.planned_mp - present), else_=0)
    in_range = (R.mall_id.in_(ids), R.report_date.between(start, end))
    joined = lambda *cols: select(*cols).select_from(E).join(R, E.report_id == R.id).where(*in_range)  # noqa: E731
    # pass 1: one row per (day, project) -> day totals, project totals and shift totals
    per_date, by_mall = {}, {mid: {"planned": 0, "present": 0, "absent": 0} for mid in ids}
    shifts = {"g": 0, "a": 0, "b": 0, "c": 0}
    for d, mid, p, q, a, sg, sa, sb, sc in db_session.execute(joined(
            R.report_date, R.mall_id, func.sum(E.planned_mp), func.sum(present), func.sum(E.absent),
            func.sum(E.shift_g), func.sum(E.shift_a), func.sum(E.shift_b), func.sum(E.shift_c)).group_by(R.report_date, R.mall_id)):
        p, q, a = int(p or 0), int(q or 0), int(a or 0)
        for bucket in (per_date.setdefault(d, {"planned": 0, "present": 0, "absent": 0}), by_mall[mid]):
            bucket["planned"] += p
            bucket["present"] += q
            bucket["absent"] += a
        for k, v in zip("gabc", (sg, sa, sb, sc)):
            shifts[k] += int(v or 0)
    # pass 2: one row per post -> category totals and the posts with the largest shortfall
    post_info = {pid: (pname, cid, cname, cso) for pid, pname, cid, cname, cso in db_session.execute(
        select(ServicePost.id, ServicePost.name, ServiceCategory.id, ServiceCategory.name, ServiceCategory.sort_order)
        .join(ServiceCategory, ServicePost.category_id == ServiceCategory.id))}
    cats, posts = {}, []
    for pid, p, q, sh in db_session.execute(joined(E.post_id, func.sum(E.planned_mp), func.sum(present), func.sum(short))
                                            .group_by(E.post_id)):
        pname, cid, cname, cso = post_info[pid]
        c = cats.setdefault(cid, {"category": cname, "_sort": (cso, cname), "planned": 0, "present": 0, "shortfall": 0})
        c["planned"] += int(p or 0)
        c["present"] += int(q or 0)
        c["shortfall"] += int(sh or 0)
        if sh and sh > 0:
            posts.append((cname, pname, int(sh)))
    by_category = sorted(cats.values(), key=lambda c: c["_sort"])
    for c in by_category:
        c.pop("_sort")
        c["attendance_pct"] = _pct(c["present"], c["planned"])
    top = sorted(posts, key=lambda x: (-x[2], x[0], x[1]))[:10]
    n_reports = db_session.scalar(select(func.count()).select_from(R).where(*in_range))

    series = {"planned": [], "present": [], "absent": [], "shortfall": []}
    for d in dates:
        p = per_date.get(d)
        series["planned"].append(p["planned"] if p else None)
        series["present"].append(p["present"] if p else None)
        series["absent"].append(p["absent"] if p else None)
        series["shortfall"].append(max(p["planned"] - p["present"], 0) if p else None)
    planned = sum(p["planned"] for p in per_date.values())
    present_total = sum(p["present"] for p in per_date.values())
    n = len(per_date)
    return {
        "series": series,
        "kpis": {"planned_man_days": planned, "present_man_days": present_total,
                 "attendance_pct": _pct(present_total, planned),
                 "shortfall_man_days": sum(c["shortfall"] for c in by_category),
                 "absent": sum(p["absent"] for p in per_date.values()),
                 "avg_present_per_day": round(present_total / n) if n else None,
                 "reports": n_reports, "expected_reports": elapsed_days * len(ids)},
        "by_category": by_category,
        "by_shift": shifts,
        "top_shortfall": [{"label": f"{cat} · {post}", "shortfall": int(s)} for cat, post, s in top],
        "by_mall": [{"mall": names[mid], **v, "attendance_pct": _pct(v["present"], v["planned"])}
                    for mid, v in by_mall.items()],
    }


def _manpower_section_rows(ids, names, start, end, dates, elapsed_days):
    """Previous row-by-row version (kept only to check the database totals against it in tests)."""
    reports = db_session.scalars(
        select(ManpowerReport)
        .options(selectinload(ManpowerReport.entries))
        .where(ManpowerReport.mall_id.in_(ids), ManpowerReport.report_date.between(start, end))).all()
    per_date, cats, posts = {}, {}, {}
    by_mall = {mid: {"planned": 0, "present": 0, "absent": 0} for mid in ids}
    shifts = {"g": 0, "a": 0, "b": 0, "c": 0}
    for r in reports:
        pd = per_date.setdefault(r.report_date, {"planned": 0, "present": 0, "absent": 0})
        for e in r.entries:
            present = e.present
            short = max(e.planned_mp - present, 0)
            for bucket in (pd, by_mall[r.mall_id]):
                bucket["planned"] += e.planned_mp
                bucket["present"] += present
                bucket["absent"] += e.absent
            shifts["g"] += e.shift_g
            shifts["a"] += e.shift_a
            shifts["b"] += e.shift_b
            shifts["c"] += e.shift_c
            c = e.post.category
            ca = cats.setdefault(c.id, {"category": c.name, "_sort": (c.sort_order, c.name),
                                        "planned": 0, "present": 0, "shortfall": 0})
            ca["planned"] += e.planned_mp
            ca["present"] += present
            ca["shortfall"] += short
            pa = posts.setdefault(e.post_id, {"label": f"{c.name} · {e.post.name}", "shortfall": 0})
            pa["shortfall"] += short

    series = {"planned": [], "present": [], "absent": [], "shortfall": []}
    for d in dates:
        p = per_date.get(d)
        series["planned"].append(p["planned"] if p else None)
        series["present"].append(p["present"] if p else None)
        series["absent"].append(p["absent"] if p else None)
        series["shortfall"].append(max(p["planned"] - p["present"], 0) if p else None)

    planned = sum(p["planned"] for p in per_date.values())
    present = sum(p["present"] for p in per_date.values())
    by_category = sorted(cats.values(), key=lambda c: c["_sort"])
    for c in by_category:
        c.pop("_sort")
        c["attendance_pct"] = _pct(c["present"], c["planned"])
    n = len(per_date)
    return {
        "series": series,
        "kpis": {"planned_man_days": planned, "present_man_days": present,
                 "attendance_pct": _pct(present, planned),
                 "shortfall_man_days": sum(c["shortfall"] for c in by_category),
                 "absent": sum(p["absent"] for p in per_date.values()),
                 "avg_present_per_day": round(present / n) if n else None,
                 "reports": len(reports), "expected_reports": elapsed_days * len(ids)},
        "by_category": by_category,
        "by_shift": shifts,
        "top_shortfall": sorted([p for p in posts.values() if p["shortfall"] > 0],
                                key=lambda p: p["shortfall"], reverse=True)[:10],
        "by_mall": [{"mall": names[mid], **v, "attendance_pct": _pct(v["present"], v["planned"])}
                    for mid, v in by_mall.items()],
    }


def _equipment_section(ids, names, start, end, dates):
    # Latest equipment report per mall on or before the end of the range.
    latest_sq = (select(EquipmentReport.mall_id, func.max(EquipmentReport.report_date).label("d"))
                 .where(EquipmentReport.mall_id.in_(ids), EquipmentReport.report_date <= end)
                 .group_by(EquipmentReport.mall_id).subquery())
    latest = db_session.scalars(
        select(EquipmentReport)
        .join(latest_sq, and_(EquipmentReport.mall_id == latest_sq.c.mall_id,
                              EquipmentReport.report_date == latest_sq.c.d))
        .options(selectinload(EquipmentReport.entries))).all()

    t = today()
    cats, us_items, by_mall = {}, [], []
    for r in latest:
        tot = s = us = 0
        for e in r.entries:
            c = e.item.category
            ca = cats.setdefault(c.id, {"category": c.name, "_sort": (c.sort_order, c.name),
                                        "total": 0, "serviceable": 0, "unserviceable": 0})
            ca["total"] += e.total_nos
            ca["serviceable"] += e.serviceable
            ca["unserviceable"] += e.unserviceable
            tot += e.total_nos
            s += e.serviceable
            us += e.unserviceable
            if e.unserviceable:
                us_items.append({
                    "mall": names[r.mall_id], "category": c.name, "item": e.item.name,
                    "unserviceable": e.unserviceable, "total_nos": e.total_nos,
                    "us_from": iso(e.us_from), "target_date": iso(e.target_date),
                    "days_down": (r.report_date - e.us_from).days if e.us_from else None,
                    "overdue": bool(e.target_date and e.target_date < t),
                    "remarks": e.remarks, "as_of": iso(r.report_date)})
        by_mall.append({"mall": names[r.mall_id], "as_of": iso(r.report_date), "total": tot,
                        "serviceable": s, "unserviceable": us, "availability_pct": _pct(s, tot)})

    trend_rows = db_session.execute(
        select(EquipmentReport.report_date, func.sum(EquipmentEntry.unserviceable))
        .join(EquipmentEntry, EquipmentEntry.report_id == EquipmentReport.id)
        .where(EquipmentReport.mall_id.in_(ids), EquipmentReport.report_date.between(start, end))
        .group_by(EquipmentReport.report_date)).all()
    trend = {d: int(v or 0) for d, v in trend_rows}

    by_category = sorted(cats.values(), key=lambda c: c["_sort"])
    for c in by_category:
        c.pop("_sort")
        c["availability_pct"] = _pct(c["serviceable"], c["total"])
    total = sum(m["total"] for m in by_mall)
    serviceable = sum(m["serviceable"] for m in by_mall)
    us_items.sort(key=lambda i: (not i["overdue"], -(i["days_down"] or 0)))
    return {
        "kpis": {"total": total, "serviceable": serviceable,
                 "unserviceable": sum(m["unserviceable"] for m in by_mall),
                 "availability_pct": _pct(serviceable, total),
                 "overdue": sum(1 for i in us_items if i["overdue"]),
                 "malls_reporting": len(latest)},
        "by_category": by_category,
        "by_mall": sorted(by_mall, key=lambda m: m["mall"]),
        "us_items": us_items,
        "us_trend": [trend.get(d) for d in dates],
    }


# =========================================================================== REGISTERS
@bp.get("/footfall-register")
@login_required
def footfall_register():
    require_view("footfall")
    mall = get_mall(request.args.get("mall_id"))
    require_footfall(mall)
    start, end = date_range_args(default_days=31)
    return jsonify({"mall": mall.to_dict(), **footfall_sheet(mall.id, start, end)})


@bp.get("/manpower-week")
@login_required
def manpower_week():
    """The paper 'DSR - Outsourced Manpower' sheet: posts x days (a week, or ?dates=a,b,c - any
    ticked days, up to 31) with the short fall over those days."""
    from ..utils import date_list
    require_view("manpower")
    mall = get_mall(request.args.get("mall_id"))
    if request.args.get("dates"):
        days = date_list(request.args.get("dates"))
    else:
        start = opt_date(request.args.get("start"), "start") or (today() - timedelta(days=today().weekday()))
        days = _dates(start, start + timedelta(days=6))
    config = mall_post_config(mall.id)
    reports = {r.report_date: r for r in db_session.scalars(
        select(ManpowerReport).options(selectinload(ManpowerReport.entries))
        .where(ManpowerReport.mall_id == mall.id, ManpowerReport.report_date.in_(days)))}

    rows = {}

    def row_for(post, cat, planned):
        return rows.setdefault(post.id, {
            "_sort": (cat.sort_order, cat.name.lower(), post.sort_order, post.name.lower()),
            "post_id": post.id, "post": post.name, "category": cat.name, "planned_mp": planned,
            "days": [None] * len(days), "week_shortfall": 0})

    for pid, (planned, post, cat) in config.items():
        row_for(post, cat, planned)
    for i, d in enumerate(days):
        r = reports.get(d)
        if not r:
            continue
        for e in r.entries:
            row = row_for(e.post, e.post.category, e.planned_mp)
            row["days"][i] = {"g": e.shift_g, "a": e.shift_a, "b": e.shift_b, "c": e.shift_c,
                              "absent": e.absent, "present": e.present, "planned": e.planned_mp, "actual": e.actual}
            row["week_shortfall"] += max(e.planned_mp - e.present, 0)

    out_rows = sorted(rows.values(), key=lambda r: r["_sort"])
    for r in out_rows:
        r.pop("_sort")
    day_totals = []
    for i, d in enumerate(days):
        cells = [r["days"][i] for r in out_rows if r["days"][i]]
        day_totals.append({k: sum(c[k] for c in cells) for k in ("g", "a", "b", "c", "absent", "present", "planned", "actual")}
                          if cells else None)
    from ..entry_alerts import day_states
    states = day_states(mall.id, "manpower", days[0], days[-1], need=set(config))  # fully entered = every configured post
    day_meta = []
    for d in days:
        ok, reason = edit_state(g.user, "manpower", d)
        r = reports.get(d)
        day_meta.append({"date": iso(d), "editable": ok, "lock_reason": reason,
                         "exists": r is not None, "version": r.version if r else None, "complete": states.get(d) == "complete",
                         "saved_by": r.updated_by_name if r else "", "saved_at": iso(r.updated_at) if r else None})
    return jsonify({"mall": mall.to_dict(), "days": [iso(d) for d in days], "day_meta": day_meta, "rows": out_rows,
                    "day_totals": day_totals, "planned_total": sum(r["planned_mp"] for r in out_rows),
                    "week_shortfall": sum(r["week_shortfall"] for r in out_rows)})


# =========================================================================== EQUIPMENT REPORTS
def _eq_sort(e):
    c = e.item.category
    return (c.sort_order, c.name.lower(), e.item.sort_order, e.item.name.lower())


def _report_malls():
    """Projects for a report: ?mall_ids=1,2 (any of the user's projects), ?mall_id=1, or - with
    neither - every project the user can access. Ordered by segment, then name."""
    from ..report_export import order_malls
    raw = (request.args.get("mall_ids") or "").strip()
    if raw:
        wanted = {int(x) for x in raw.split(",") if x.strip().isdigit()}
        malls = [m for m in accessible_malls(g.user) if m.id in wanted]
        if not malls:
            raise ApiError("Choose at least one project you have access to")
        return order_malls(malls)
    if request.args.get("mall_id"):
        return [get_mall(request.args.get("mall_id"))]
    malls = accessible_malls(g.user)
    if not malls:
        raise ApiError("No projects are assigned to you", 404)
    return order_malls(malls)


def _scope(malls):
    """Common response fields describing the chosen projects."""
    one = len(malls) == 1
    return {"mall": malls[0].to_dict() if one else None, "malls": [m.to_dict() for m in malls], "single": one,
            "scope_label": malls[0].name if one else f"{len(malls)} projects"}


@bp.get("/equipment-status")
@login_required
def equipment_status():
    """Equipment status on one date for one or more projects: KPIs, service cards, project-wise
    status and the inventory sheet (summed over the chosen projects; one project = its own sheet)."""
    require_view("equipment")
    malls = _report_malls()
    ids = [m.id for m in malls]
    single = len(malls) == 1
    day = opt_date(request.args.get("date"), "date") or today()
    reports = {r.mall_id: r for r in db_session.scalars(
        select(EquipmentReport).options(selectinload(EquipmentReport.entries))
        .where(EquipmentReport.mall_id.in_(ids), EquipmentReport.report_date == day))}
    last = db_session.scalar(
        select(func.max(EquipmentReport.report_date))
        .where(EquipmentReport.mall_id.in_(ids), EquipmentReport.report_date < day))
    t = today()
    rows, cats, by_mall = {}, {}, []
    for m in malls:
        report = reports.get(m.id)
        mt = {"id": m.id, "code": m.code, "name": m.name, "segment": m.segment or "Malls", "exists": report is not None,
              "total": 0, "serviceable": 0, "unserviceable": 0, "items_down": 0, "overdue": 0}
        for e in sorted(report.entries, key=_eq_sort) if report else []:
            c = e.item.category
            overdue = bool(e.unserviceable and e.target_date and e.target_date < t)
            row = rows.get(e.item_id)
            if row is None:
                row = rows[e.item_id] = {
                    "_sort": _eq_sort(e), "item_id": e.item_id, "category": c.name, "item": e.item.name,
                    "total_nos": 0, "serviceable": 0, "unserviceable": 0, "us_from": None, "remarks": "",
                    "target_date": None, "days_down": None, "overdue": False, "down": []}
                if single:  # one project: exactly what was entered
                    row.update(us_from=iso(e.us_from), remarks=e.remarks, target_date=iso(e.target_date))
            row["total_nos"] += e.total_nos
            row["serviceable"] += e.serviceable
            row["unserviceable"] += e.unserviceable
            if e.unserviceable:
                dd = (day - e.us_from).days if e.us_from else None
                row["down"].append({"mall": m.code, "unserviceable": e.unserviceable, "us_from": iso(e.us_from),
                                    "days_down": dd, "remarks": e.remarks, "target_date": iso(e.target_date),
                                    "overdue": overdue})
                if dd is not None:
                    row["days_down"] = max(row["days_down"] or 0, dd)
                row["overdue"] = row["overdue"] or overdue
                if not single:
                    if e.us_from and (row["us_from"] is None or iso(e.us_from) < row["us_from"]):
                        row["us_from"] = iso(e.us_from)
                    if e.target_date and (row["target_date"] is None or iso(e.target_date) < row["target_date"]):
                        row["target_date"] = iso(e.target_date)
            ca = cats.setdefault(c.name, {"category": c.name, "_ids": set(), "total": 0, "serviceable": 0,
                                          "unserviceable": 0})
            ca["_ids"].add(e.item_id)
            ca["total"] += e.total_nos
            ca["serviceable"] += e.serviceable
            ca["unserviceable"] += e.unserviceable
            mt["total"] += e.total_nos
            mt["serviceable"] += e.serviceable
            mt["unserviceable"] += e.unserviceable
            mt["items_down"] += 1 if e.unserviceable else 0
            mt["overdue"] += 1 if overdue else 0
        mt["availability_pct"] = _pct(mt["serviceable"], mt["total"])
        by_mall.append(mt)
    out_rows = sorted(rows.values(), key=lambda r: r["_sort"])
    for r in out_rows:
        r.pop("_sort")
        if not single:
            r["remarks"] = "; ".join(f"{d['mall']}: {d['remarks']}" for d in r["down"] if d["remarks"])
    attach_units(out_rows, ids, None if single else {m.id: m.code for m in malls})
    for ca in cats.values():
        ca["items"] = len(ca.pop("_ids"))
        ca["availability_pct"] = _pct(ca["serviceable"], ca["total"])
    total = sum(r["total_nos"] for r in out_rows)
    sv = sum(r["serviceable"] for r in out_rows)
    one = reports.get(malls[0].id) if single else None
    notes = one.notes if one else "; ".join(f"{m.code}: {reports[m.id].notes}" for m in malls
                                            if m.id in reports and (reports[m.id].notes or "").strip())
    return jsonify({
        **_scope(malls), "date": iso(day), "exists": bool(reports),
        "reported": len(reports), "missing": [m.code for m in malls if m.id not in reports],
        "audit": one.audit_dict() if one else None, "notes": notes,
        "last_report_date": iso(last), "rows": out_rows, "categories": list(cats.values()), "by_mall": by_mall,
        "totals": {"items": len(out_rows), "total": total, "serviceable": sv,
                   "unserviceable": sum(r["unserviceable"] for r in out_rows),
                   "availability_pct": _pct(sv, total),
                   "items_down": sum(1 for r in out_rows if r["unserviceable"]),
                   "overdue": sum(m["overdue"] for m in by_mall)},
    })


@bp.get("/equipment-history")
@login_required
def equipment_history():
    """Equipment x day matrix of unserviceable units (summed over the chosen projects) plus each
    project's availability per day."""
    require_view("equipment")
    malls = _report_malls()
    ids = [m.id for m in malls]
    start, end = date_range_args(default_days=14, max_days=366)
    days = _dates(start, end)
    idx = {d: i for i, d in enumerate(days)}
    reports = db_session.scalars(
        select(EquipmentReport).options(selectinload(EquipmentReport.entries))
        .where(EquipmentReport.mall_id.in_(ids), EquipmentReport.report_date.between(start, end))
        .order_by(EquipmentReport.report_date)).all()
    rows, summary = {}, [None] * len(days)
    per_mall = {m.id: [None] * len(days) for m in malls}
    latest_total = {}  # (mall, item) -> total_nos of the latest report seen
    for r in reports:
        i = idx[r.report_date]
        tot = s = us = 0
        for e in r.entries:
            row = rows.setdefault(e.item_id, {
                "_sort": _eq_sort(e), "item_id": e.item_id, "category": e.item.category.name,
                "item": e.item.name, "cells": [None] * len(days), "us_days": 0, "max_us": 0})
            row["cells"][i] = (row["cells"][i] or 0) + e.unserviceable
            latest_total[(r.mall_id, e.item_id)] = e.total_nos
            tot += e.total_nos
            s += e.serviceable
            us += e.unserviceable
        per_mall[r.mall_id][i] = {"availability_pct": _pct(s, tot), "unserviceable": us}
        cur = summary[i] or {"total": 0, "serviceable": 0, "unserviceable": 0, "projects": 0}
        cur["total"] += tot
        cur["serviceable"] += s
        cur["unserviceable"] += us
        cur["projects"] += 1
        summary[i] = cur
    for sm in summary:
        if sm:
            sm["availability_pct"] = _pct(sm["serviceable"], sm["total"])
    out = sorted(rows.values(), key=lambda r: r["_sort"])
    for r in out:
        r.pop("_sort")
        r["total_nos"] = sum(v for (mid, iid), v in latest_total.items() if iid == r["item_id"])
        r["us_days"] = sum(1 for c in r["cells"] if c)
        r["max_us"] = max([c for c in r["cells"] if c] or [0])
    attach_units(out, ids, None if len(malls) == 1 else {m.id: m.code for m in malls})
    return jsonify({**_scope(malls), "from": iso(start), "to": iso(end),
                    "days": [iso(d) for d in days], "rows": out, "day_summary": summary,
                    "reported_days": sum(1 for x in summary if x), "reports": len(reports),
                    "by_mall": [{"id": m.id, "code": m.code, "name": m.name, "cells": per_mall[m.id],
                                 "reported_days": sum(1 for c in per_mall[m.id] if c)} for m in malls]})


# =========================================================================== EQUIPMENT PERIOD REPORT
EQ_PERIODS = ("weekly", "monthly", "quarterly", "half_yearly", "yearly")
EQ_PERIOD_LABEL = {"weekly": "Weekly", "monthly": "Monthly", "quarterly": "Quarterly",
                   "half_yearly": "Half-yearly", "yearly": "Yearly"}


def _eq_buckets(period, start, end):
    """[(label, first, last)] columns: days for a week/month, weeks for a quarter, months beyond."""
    out = []
    if period in ("weekly", "monthly"):
        d = start
        while d <= end:
            out.append((d.strftime("%d %b"), d, d))
            d += timedelta(days=1)
    elif period == "quarterly":
        d = start
        while d <= end:
            e = min(d + timedelta(days=6 - d.weekday()), end)
            out.append((f"Wk {d:%d %b}", d, e))
            d = e + timedelta(days=1)
    else:
        d = start
        while d <= end:
            e = min(date(d.year + (d.month == 12), d.month % 12 + 1, 1) - timedelta(days=1), end)
            out.append((d.strftime("%b %y"), d, e))
            d = e + timedelta(days=1)
    return out


@bp.get("/equipment-period")
@login_required
def equipment_period():
    """Date-wise equipment status for a week / month (every date side by side) or a quarter /
    half-year / financial year (one snapshot per week / month: each project's last report in that step).
    Values are as entered - one project is never summed over time; several projects are added up per column."""
    from ..ppm import period_of  # financial-year periods (Apr-Mar)
    require_view("equipment")
    malls = _report_malls()
    ids = [m.id for m in malls]
    single = len(malls) == 1
    codes = {m.id: m.code for m in malls}
    period = request.args.get("period") or "monthly"
    if period not in EQ_PERIODS:
        raise ApiError("period must be weekly, monthly, quarterly, half_yearly or yearly")
    anchor = opt_date(request.args.get("date"), "date") or today()
    start, end = period_of(period, anchor)
    t = today()
    reports = db_session.scalars(
        select(EquipmentReport).options(selectinload(EquipmentReport.entries))
        .where(EquipmentReport.mall_id.in_(ids), EquipmentReport.report_date.between(start, end))
        .order_by(EquipmentReport.report_date)).all()
    by_mall_reports = {}
    for r in reports:
        by_mall_reports.setdefault(r.mall_id, []).append(r)

    step = "day" if period in ("weekly", "monthly") else "week" if period == "quarterly" else "month"
    columns, rows, chosen = [], {}, []
    mall_cols = {m.id: [] for m in malls}
    for n, (label, a, b) in enumerate(_eq_buckets(period, start, end)):
        picks = {}
        for mid, reps in by_mall_reports.items():  # each project's last report inside the step
            for r in reps:
                if a <= r.report_date <= b:
                    picks[mid] = r
        chosen.append(picks)
        latest = max((r.report_date for r in picks.values()), default=None)
        col = {"label": label, "from": iso(a), "to": iso(b), "date": iso(latest) if latest else None,
               "weekday": a.strftime("%a") if step == "day" else None, "future": a > t,
               "projects": len(picks), "total": None, "serviceable": None, "unserviceable": None,
               "availability_pct": None, "items_down": None}
        for m in malls:
            rep = picks.get(m.id)
            if rep is None:
                mall_cols[m.id].append(None)
                continue
            mt = sum(e.total_nos for e in rep.entries)
            ms = sum(e.serviceable for e in rep.entries)
            mall_cols[m.id].append({"availability_pct": _pct(ms, mt), "unserviceable": mt - ms,
                                    "date": iso(rep.report_date)})
        if picks:
            for mid in ids:
                rep = picks.get(mid)
                if rep is None:
                    continue
                for e in rep.entries:
                    c = e.item.category
                    row = rows.setdefault(e.item_id, {"_sort": _eq_sort(e), "item_id": e.item_id, "category": c.name,
                                                      "item": e.item.name, "cells": {}})
                    cell = row["cells"].get(n)
                    o = bool(e.unserviceable and e.target_date and e.target_date < t)
                    rem = e.remarks if single else (f"{codes[mid]}: {e.remarks}" if e.remarks and e.unserviceable else "")
                    if cell is None:
                        row["cells"][n] = {"t": e.total_nos, "s": e.serviceable, "u": e.unserviceable, "r": rem,
                                           "f": iso(e.us_from) if (single or e.unserviceable) else None,
                                           "tg": iso(e.target_date) if (single or e.unserviceable) else None, "o": o}
                    else:
                        cell["t"] += e.total_nos
                        cell["s"] += e.serviceable
                        cell["u"] += e.unserviceable
                        cell["o"] = cell["o"] or o
                        if rem:
                            cell["r"] = f"{cell['r']}; {rem}" if cell["r"] else rem
                        if e.unserviceable and e.us_from and (cell["f"] is None or iso(e.us_from) < cell["f"]):
                            cell["f"] = iso(e.us_from)
                        if e.unserviceable and e.target_date and (cell["tg"] is None or iso(e.target_date) < cell["tg"]):
                            cell["tg"] = iso(e.target_date)
            tot = sum(e.total_nos for r in picks.values() for e in r.entries)
            s_ = sum(e.serviceable for r in picks.values() for e in r.entries)
            us = tot - s_
            down = sum(1 for row in rows.values() if row["cells"].get(n) and row["cells"][n]["u"])
            col.update(total=tot, serviceable=s_, unserviceable=us, availability_pct=_pct(s_, tot), items_down=down)
        columns.append(col)

    out = sorted(rows.values(), key=lambda r: r["_sort"])
    for r in out:
        r.pop("_sort")
        r["cells"] = [r["cells"].get(n) for n in range(len(columns))]
        r["ever_down"] = any(c and c["u"] for c in r["cells"])
    attach_units(out, ids, None if single else codes)
    reported = [c for c in columns if c["date"]]
    last = reported[-1] if reported else None
    lowest = min(reported, key=lambda c: (c["availability_pct"] if c["availability_pct"] is not None else 101)) if reported else None
    last_n = columns.index(last) if last else None
    down_end = []
    if last_n is not None:  # one line per project and equipment that is down in the last column
        for mid in ids:
            rep = chosen[last_n].get(mid)
            for e in sorted(rep.entries, key=_eq_sort) if rep else []:
                if e.unserviceable:
                    down_end.append({"mall": codes[mid], "category": e.item.category.name, "item": e.item.name,
                                     "unserviceable": e.unserviceable, "total": e.total_nos, "remarks": e.remarks,
                                     "us_from": iso(e.us_from), "target_date": iso(e.target_date),
                                     "overdue": bool(e.target_date and e.target_date < t)})
    cats = {}
    if last_n is not None:
        for r in out:
            c = r["cells"][last_n]
            if c:
                ca = cats.setdefault(r["category"], {"category": r["category"], "items": 0, "total": 0,
                                                     "serviceable": 0, "unserviceable": 0})
                ca["items"] += 1
                ca["total"] += c["t"]
                ca["serviceable"] += c["s"]
                ca["unserviceable"] += c["u"]
    for ca in cats.values():
        ca["availability_pct"] = _pct(ca["serviceable"], ca["total"])

    fy = start.year if start.month >= 4 else start.year - 1
    fyl = f"FY {fy}-{str(fy + 1)[-2:]}"
    label = {"weekly": f"Week {start:%d %b} – {end:%d %b %Y}", "monthly": start.strftime("%B %Y"),
             "quarterly": f"Q{(start.month - 4) % 12 // 3 + 1} {fyl} ({start:%b}–{end:%b %Y})",
             "half_yearly": f"H{1 if start.month == 4 else 2} {fyl} ({start:%b}–{end:%b %Y})",
             "yearly": f"{fyl} (Apr {fy} – Mar {fy + 1})"}[period]
    elapsed = [c for c in columns if not c["future"]]
    return jsonify({
        **_scope(malls), "period": period, "period_label": EQ_PERIOD_LABEL[period], "label": label,
        "step": step, "from": iso(start), "to": iso(end), "prev": iso(start - timedelta(days=1)),
        "next": iso(end + timedelta(days=1)), "is_current": start <= t <= end, "has_next": end < t,
        "columns": columns, "rows": out,
        "by_mall": [{"id": m.id, "code": m.code, "name": m.name, "cells": mall_cols[m.id]} for m in malls],
        "summary": {"reports": len(reports), "columns": len(columns), "columns_elapsed": len(elapsed),
                    "columns_reported": len(reported),
                    "end": {"label": last["label"], "date": last["date"], "availability_pct": last["availability_pct"],
                            "unserviceable": last["unserviceable"], "items_down": last["items_down"]} if last else None,
                    "lowest": {"label": lowest["label"], "date": lowest["date"],
                               "availability_pct": lowest["availability_pct"]} if lowest else None,
                    "changed": sum(1 for r in out if len({(c["u"] > 0) for c in r["cells"] if c}) > 1),
                    "overdue_end": sum(1 for d in down_end if d["overdue"])},
        "down_at_end": down_end, "categories_at_end": sorted(cats.values(), key=lambda c: c["category"]),
    })


# =========================================================================== MALL COMPARISON
MAX_COMPARE = 8  # projects from different segments; all projects of ONE segment may be compared, however many


@bp.get("/compare")
@login_required
def compare_malls():
    """Side-by-side metrics over a date range for 2-8 projects, or for any number of projects of one segment."""
    user = g.user
    if not user.has("compare.view"):
        raise ApiError("Your role does not have dashboard access", 403)
    raw = [x.strip() for x in (request.args.get("mall_ids") or "").split(",") if x.strip()]
    ids = list(dict.fromkeys(int(x) for x in raw if x.isdigit()))
    if len(ids) < 2:
        raise ApiError("Select at least two projects to compare")
    malls = [get_mall(i) for i in ids]
    if len(ids) > MAX_COMPARE and len({m.segment or "Malls" for m in malls}) > 1:
        raise ApiError(f"You can compare up to {MAX_COMPARE} projects at a time, or all the projects of one segment")
    start, end = date_range_args(default_days=30)
    dates = _dates(start, end)
    idx = {d: i for i, d in enumerate(dates)}
    elapsed = len([d for d in dates if d <= today()]) or 1
    n = len(dates)
    data = {m.id: {"mall": m.to_dict()} for m in malls}
    mp_categories, eq_categories = [], []

    ff_malls = [m for m in malls if m.has_footfall]  # footfall & parking: malls only
    if user.can("footfall") and ff_malls:
        for m in ff_malls:
            data[m.id]["footfall"] = {
                "series": {k: [None] * n for k in ("mall_ff", "inox_ff", "collection", "vehicles")},
                "_t": dict.fromkeys(FOOTFALL_FIELDS, 0), "_wd": [[0, 0] for _ in range(7)], "_n": 0}
        for r in db_session.scalars(select(FootfallReport).where(
                FootfallReport.mall_id.in_([m.id for m in ff_malls]), FootfallReport.report_date.between(start, end))):
            f = data[r.mall_id]["footfall"]
            i = idx[r.report_date]
            f["series"]["mall_ff"][i] = r.mall_ff
            f["series"]["inox_ff"][i] = r.inox_ff
            f["series"]["collection"][i] = round(r.tw_collection + r.fw_collection, 2)
            f["series"]["vehicles"][i] = r.tw_nos + r.fw_nos
            for k in FOOTFALL_FIELDS:
                f["_t"][k] += getattr(r, k)
            wd = f["_wd"][r.report_date.weekday()]
            wd[0] += r.mall_ff
            wd[1] += 1
            f["_n"] += 1
        for m in ff_malls:
            f = data[m.id]["footfall"]
            t, days = f.pop("_t"), f.pop("_n")
            met = footfall_metrics(t)
            f["weekday_avg"] = [round(s / c) if c else None for s, c in f.pop("_wd")]
            f["kpis"] = {
                "total_footfall": t["mall_ff"],
                "avg_daily_footfall": round(t["mall_ff"] / days) if days else None,
                "total_inox": t["inox_ff"], "inox_share_pct": _pct(t["inox_ff"], t["mall_ff"]),
                "total_collection": met["total_collection"],
                "avg_daily_collection": round(met["total_collection"] / days, 2) if days else None,
                "collection_per_1000_ff": round(met["total_collection"] * 1000 / t["mall_ff"], 2) if t["mall_ff"] else None,
                "total_vehicles": met["total_vehicles"], "ff_per_vehicle": met["ff_to_vehicle"],
                "tw_to_fw": met["tw_to_fw"], "free_pct": _pct(met["total_free"], met["total_vehicles"]),
                "reports": days, "compliance_pct": _pct(days, elapsed),
            }

    if user.can("manpower"):
        cats = {}
        for m in malls:
            data[m.id]["manpower"] = {
                "series": {k: [None] * n for k in ("planned", "present", "attendance_pct")},
                "by_category": {}, "_t": {"planned": 0, "present": 0, "absent": 0, "short": 0}, "_n": 0}
        for r in db_session.scalars(select(ManpowerReport).options(selectinload(ManpowerReport.entries)).where(
                ManpowerReport.mall_id.in_(ids), ManpowerReport.report_date.between(start, end))):
            mp = data[r.mall_id]["manpower"]
            planned = present = 0
            for e in r.entries:
                c = e.post.category
                cats.setdefault(c.name, (c.sort_order, c.name))
                bc = mp["by_category"].setdefault(c.name, [0, 0])
                bc[0] += e.planned_mp
                bc[1] += e.present
                planned += e.planned_mp
                present += e.present
                mp["_t"]["absent"] += e.absent
                mp["_t"]["short"] += max(e.planned_mp - e.present, 0)
            i = idx[r.report_date]
            mp["series"]["planned"][i] = planned
            mp["series"]["present"][i] = present
            mp["series"]["attendance_pct"][i] = _pct(present, planned)
            mp["_t"]["planned"] += planned
            mp["_t"]["present"] += present
            mp["_n"] += 1
        for m in malls:
            mp = data[m.id]["manpower"]
            t, days = mp.pop("_t"), mp.pop("_n")
            mp["by_category"] = {k: _pct(v[1], v[0]) for k, v in mp["by_category"].items()}
            mp["kpis"] = {
                "attendance_pct": _pct(t["present"], t["planned"]), "shortfall_man_days": t["short"],
                "absent": t["absent"], "avg_planned_per_day": round(t["planned"] / days) if days else None,
                "avg_present_per_day": round(t["present"] / days) if days else None,
                "reports": days, "compliance_pct": _pct(days, elapsed),
            }
        mp_categories = [c[1] for c in sorted(cats.values())]

    if user.can("equipment"):
        for m in malls:
            data[m.id]["equipment"] = {
                "series": {k: [None] * n for k in ("availability_pct", "unserviceable")}, "_n": 0}
        for r in db_session.scalars(select(EquipmentReport).options(selectinload(EquipmentReport.entries)).where(
                EquipmentReport.mall_id.in_(ids), EquipmentReport.report_date.between(start, end))):
            eq = data[r.mall_id]["equipment"]
            i = idx[r.report_date]
            tot = sum(e.total_nos for e in r.entries)
            eq["series"]["availability_pct"][i] = _pct(sum(e.serviceable for e in r.entries), tot)
            eq["series"]["unserviceable"][i] = sum(e.unserviceable for e in r.entries)
            eq["_n"] += 1
        # Category status uses each mall's latest report on or before the end date.
        latest_sq = (select(EquipmentReport.mall_id, func.max(EquipmentReport.report_date).label("d"))
                     .where(EquipmentReport.mall_id.in_(ids), EquipmentReport.report_date <= end)
                     .group_by(EquipmentReport.mall_id).subquery())
        latest_by = {r.mall_id: r for r in db_session.scalars(
            select(EquipmentReport).options(selectinload(EquipmentReport.entries))
            .join(latest_sq, and_(EquipmentReport.mall_id == latest_sq.c.mall_id,
                                  EquipmentReport.report_date == latest_sq.c.d)))}
        ecats, t0 = {}, today()
        for m in malls:
            eq = data[m.id]["equipment"]
            r = latest_by.get(m.id)
            by_cat, tot = {}, {"total": 0, "s": 0, "us": 0, "overdue": 0, "down": 0}
            for e in (r.entries if r else []):
                c = e.item.category
                ecats.setdefault(c.name, (c.sort_order, c.name))
                bc = by_cat.setdefault(c.name, [0, 0, 0])
                bc[0] += e.total_nos
                bc[1] += e.serviceable
                bc[2] += e.unserviceable
                tot["total"] += e.total_nos
                tot["s"] += e.serviceable
                tot["us"] += e.unserviceable
                if e.unserviceable:
                    tot["down"] += 1
                    if e.target_date and e.target_date < t0:
                        tot["overdue"] += 1
            eq["by_category"] = {k: {"availability_pct": _pct(v[1], v[0]), "unserviceable": v[2], "total": v[0]}
                                 for k, v in by_cat.items()}
            days = eq.pop("_n")
            eq["kpis"] = {"availability_pct": _pct(tot["s"], tot["total"]), "total_units": tot["total"],
                          "unserviceable": tot["us"], "items_down": tot["down"], "overdue": tot["overdue"],
                          "as_of": iso(r.report_date) if r else None,
                          "reports": days, "compliance_pct": _pct(days, elapsed)}
        eq_categories = [c[1] for c in sorted(ecats.values())]

    return jsonify({"from": iso(start), "to": iso(end), "dates": [iso(d) for d in dates],
                    "elapsed_days": elapsed, "mp_categories": mp_categories,
                    "eq_categories": eq_categories, "malls": [data[m.id] for m in malls]})


# =========================================================================== ALL PROJECTS, DATE-WISE
def _consolidated_args():
    """?kind=footfall|manpower|equipment&from=&to=&segment=&mall_ids=1,2 -> (kind, malls, start, end)."""
    from ..consolidated import MAX_DAYS, TITLES
    kind = (request.args.get("kind") or "").strip()
    if kind not in TITLES:
        raise ApiError("kind must be footfall, manpower or equipment")
    require_view(kind)
    yesterday = today() - timedelta(days=1)
    end = opt_date(request.args.get("to"), "to") or yesterday
    start = opt_date(request.args.get("from"), "from") or (end.replace(day=1) if kind == "footfall" else end)
    if start > end:
        raise ApiError("'From' must be on or before 'To'")
    if (end - start).days >= MAX_DAYS:
        raise ApiError(f"Choose at most {MAX_DAYS} days (one year) for this report")
    malls = accessible_malls(g.user)
    if kind == "footfall":  # footfall & parking is kept only for malls
        malls = [m for m in malls if m.has_footfall]
    seg = (request.args.get("segment") or "").strip()
    if seg:
        malls = [m for m in malls if (m.segment or "Malls") == seg]
    raw = (request.args.get("mall_ids") or "").strip()
    if raw:
        wanted = {int(x) for x in raw.split(",") if x.strip().isdigit()}
        malls = [m for m in malls if m.id in wanted]
    return kind, malls, start, end


@bp.get("/consolidated")
@login_required
def consolidated():
    """Screen data. ?page_from=&page_to= limit the day-by-day part to one page of the range."""
    from ..consolidated import MAX_DAYS, MAX_SCREEN_DAYS, collect
    kind, malls, start, end = _consolidated_args()
    pf = opt_date(request.args.get("page_from"), "page_from") or start
    pt = opt_date(request.args.get("page_to"), "page_to") or min(end, pf + timedelta(days=MAX_SCREEN_DAYS - 1))
    if (pt - pf).days >= MAX_SCREEN_DAYS:
        pt = pf + timedelta(days=MAX_SCREEN_DAYS - 1)
    out = collect(kind, malls, start, end, page=(pf, pt))
    out["max_days"] = MAX_DAYS
    out["segments"] = sorted({m.segment or "Malls" for m in accessible_malls(g.user)
                              if kind != "footfall" or m.has_footfall},
                             key=lambda s: _segment_order().get(s, 99))
    return jsonify(out)


def _segment_order():
    from ..segments import segment_rank
    return segment_rank()


@bp.get("/consolidated.xlsx")
@login_required
def consolidated_xlsx():
    from flask import Response
    from ..consolidated import build_xlsx
    kind, malls, start, end = _consolidated_args()
    if not malls:
        raise ApiError("No projects to export")
    name = {"footfall": "Footfall_Parking", "manpower": "Outsourced_Manpower", "equipment": "Equipment_Status"}[kind]
    span = start.strftime("%d-%m-%Y") + ("" if start == end else "_to_" + end.strftime("%d-%m-%Y"))
    return Response(build_xlsx(kind, malls, start, end),
                    mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="DSR_{name}_All_Projects_{span}.xlsx"'})
