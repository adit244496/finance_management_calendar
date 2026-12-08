from calendar import monthrange
from datetime import date, timedelta

from flask import Blueprint, g, jsonify, request
from sqlalchemy import select

from ..auth import login_required
from ..db import db_session
from ..entry_alerts import day_states
from ..models import FORMS
from ..ppm import collect_tasks, ppm_counts
from ..utils import ApiError, accessible_malls, get_mall, to_int, today

bp = Blueprint("common", __name__, url_prefix="/api")


@bp.get("/malls")
@login_required
def my_malls():
    return jsonify([m.to_dict() for m in accessible_malls(g.user)])


@bp.get("/status/today")
@login_required
def status_today():
    """The live status strip under the menu: today's entry state per mall and form (done / half / pending),
    plus overdue PPM jobs, open breakdowns and licences needing attention - each only with the right.
    Shown on every page and refreshed after every save, so the result is reused for a minute / until the next save."""
    from ..cache import remember
    t = today()
    return jsonify(remember(("status-today", g.user.id, t), lambda: _status_today(t)))


def _status_today(t):
    malls = accessible_malls(g.user)
    forms = [f for f in FORMS if g.user.can(f)]
    rows = []
    for m in malls:
        states = {}
        for f in forms:
            if f == "footfall" and not m.has_footfall:
                continue  # business parks, residentials …: manpower & equipment only
            s = day_states(m.id, f, t, t).get(t)
            states[f] = "done" if s == "complete" else "half" if s == "partial" else "pending"
        rows.append({"id": m.id, "code": m.code, "name": m.name, "segment": m.segment, "forms": states})
    out = {"date": t.isoformat(), "forms": forms, "malls": rows}
    ids = [m.id for m in malls]
    if ids and g.user.can("maintenance"):
        # counted without building every job's details (this strip is on every page and refreshes itself)
        counts = ppm_counts(ids, t - timedelta(days=370), t, t)
        out["ppm_overdue"], out["open_breakdowns"] = counts["overdue"], counts["open_breakdowns"]
    from ..compliance import Access, facts, settings
    acc = Access(g.user)
    seen = [m.id for m in acc.visible_malls()]
    if seen:
        from ..models import ComplianceItem
        window = settings().due_window
        out["compliance_due"] = sum(1 for it in db_session.scalars(select(ComplianceItem).where(
            ComplianceItem.mall_id.in_(seen), ComplianceItem.stage != "not_applicable")).unique()
            if facts(it, t, window)["attention"])  # expired, due for renewal or not obtained
    return out


@bp.get("/segments")
@login_required
def segment_order():
    """Segment names in the order set in Masters → Segments (used to group projects in filters)."""
    from ..segments import segment_names
    return jsonify(segment_names())


@bp.get("/calendar")
@login_required
def calendar_status():
    """Which forms have been submitted on each day of a month for one mall."""
    mall = get_mall(request.args.get("mall_id"))
    t = today()
    year = to_int(request.args.get("year"), "year", minimum=2000, default=t.year)
    month = to_int(request.args.get("month"), "month", minimum=1, default=t.month)
    if month > 12:
        raise ApiError("'month' must be 1-12")
    first = date(year, month, 1)
    last = date(year, month, monthrange(year, month)[1])

    forms = [f for f in FORMS if g.user.can(f, "view") and (f != "footfall" or mall.has_footfall)]
    days, partial = {}, {}
    for f in forms:  # saved days; half-filled ones (some posts / equipment without figures) are listed in `partial`
        for d, state in day_states(mall.id, f, first, last).items():
            days.setdefault(d.isoformat(), {})[f] = True
            if state == "partial":
                partial.setdefault(d.isoformat(), {})[f] = True

    # Maintenance due on each day (pending jobs are alerts; done jobs drop off the alert).
    maintenance = {}
    if g.user.can("maintenance", "view"):
        for item in collect_tasks([mall.id], first, last + timedelta(days=6), g.user, t):
            if item["alert_date"] > last.isoformat():
                continue
            m = maintenance.setdefault(item["alert_date"], {"pending": 0, "overdue": 0, "done": 0, "mine": 0})
            if item["status"] == "done":
                m["done"] += 1
            elif item["status"] != "cancelled":
                m["pending"] += 1
                m["overdue"] += item["status"] == "overdue"
                m["mine"] += bool(item["can_complete"])

    return jsonify({
        "mall": mall.to_dict(), "year": year, "month": month, "today": t.isoformat(),
        "maintenance": maintenance,
        "forms": forms, "days": days, "partial": partial,
        "can_edit": {f: g.user.can(f, "edit") for f in forms},
    })
