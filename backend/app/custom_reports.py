"""Custom reports (the assistant's "Build a report", also used by the online AI).

A report = sections (footfall, manpower, equipment, maintenance, compliance) x projects x a date range, each
section with its own grouping (time grain + extra dimensions) and columns; downloaded as Excel or PDF.
Everything follows the user's rights and the projects assigned to them on the Users page:
  footfall    'footfall.view'    and only projects whose segment keeps footfall & parking
  manpower    'manpower.view'
  equipment   'equipment.view'
  maintenance 'maintenance.view'
  compliance  legal compliance access (renewals.view / manage, or on the project's escalation matrix)

``build`` returns plain tables; ``to_xlsx`` / ``to_pdf`` turn them into files. ``private=True`` (the online AI)
leaves out names of people, free-text remarks, licence numbers and company names.
"""
import io
import json
from collections import OrderedDict
from datetime import date, datetime, timedelta

from sqlalchemy import func, select

from .db import db_session
from .models import (EquipmentCategory, EquipmentEntry, EquipmentItem, EquipmentReport, FootfallReport, ManpowerEntry,
                     ManpowerReport, ServiceCategory, ServicePost)
from .utils import ApiError, accessible_malls, natural_key, today

MAX_DAYS = 366
TIME_LABELS = {"list": "Each record", "day": "Day", "week": "Week", "month": "Month", "year": "Financial year",
               "all": "Whole period"}
FORMATS = ("xlsx", "pdf")


def _pct(a, b):
    return round(a * 100 / b, 1) if b else None


def _div(a, b, nd=1):
    return round(a / b, nd) if b else None


# --------------------------------------------------------------------------- the catalogue
# measures: key -> (label, kind, fn(sums, days, reports)); kinds: int, dec, money, pct, ratio
FOOTFALL_MEASURES = OrderedDict([
    ("mall_ff", ("Mall footfall", "int", lambda s, d, r: s["mall_ff"])),
    ("inox_ff", ("INOX footfall", "int", lambda s, d, r: s["inox_ff"])),
    ("avg_ff", ("Avg daily mall footfall", "int", lambda s, d, r: _div(s["mall_ff"], r, 0))),
    ("tw_nos", ("2W parked", "int", lambda s, d, r: s["tw_nos"])),
    ("fw_nos", ("4W parked", "int", lambda s, d, r: s["fw_nos"])),
    ("total_vehicles", ("Total vehicles", "int", lambda s, d, r: s["tw_nos"] + s["fw_nos"])),
    ("tw_collection", ("2W collection (Rs)", "money", lambda s, d, r: round(s["tw_collection"], 2))),
    ("fw_collection", ("4W collection (Rs)", "money", lambda s, d, r: round(s["fw_collection"], 2))),
    ("total_collection", ("Total collection (Rs)", "money", lambda s, d, r: round(s["tw_collection"] + s["fw_collection"], 2))),
    ("tw_free", ("2W free", "int", lambda s, d, r: s["tw_free"])),
    ("fw_free", ("4W free", "int", lambda s, d, r: s["fw_free"])),
    ("total_free", ("Total free", "int", lambda s, d, r: s["tw_free"] + s["fw_free"])),
    ("ff_per_vehicle", ("Footfall per vehicle", "ratio", lambda s, d, r: _div(s["mall_ff"], s["tw_nos"] + s["fw_nos"], 2))),
    ("ff_per_rupee", ("Footfall per Rs collected", "ratio",
                      lambda s, d, r: _div(s["mall_ff"], s["tw_collection"] + s["fw_collection"], 2))),
    ("days", ("Days reported", "int", lambda s, d, r: r)),
])
MANPOWER_MEASURES = OrderedDict([
    ("planned", ("Planned", "int", lambda s, d, r: s["planned"])),
    ("actual", ("Actual (contract)", "int", lambda s, d, r: s["actual"])),
    ("present", ("Present", "int", lambda s, d, r: s["present"])),
    ("absent", ("Absent", "int", lambda s, d, r: s["absent"])),
    ("shortfall", ("Shortfall", "int", lambda s, d, r: s["short"])),
    ("attendance_pct", ("Attendance %", "pct", lambda s, d, r: _pct(s["present"], s["planned"]))),
    ("avg_present", ("Avg present per day", "dec", lambda s, d, r: _div(s["present"], d))),
    ("shift_g", ("General shift", "int", lambda s, d, r: s["g"])),
    ("shift_a", ("Shift A", "int", lambda s, d, r: s["a"])),
    ("shift_b", ("Shift B", "int", lambda s, d, r: s["b"])),
    ("shift_c", ("Shift C", "int", lambda s, d, r: s["c"])),
    ("days", ("Days reported", "int", lambda s, d, r: r)),
])
EQUIPMENT_MEASURES = OrderedDict([
    ("avg_total", ("Total nos (avg per day)", "dec", lambda s, d, r: _div(s["total"], d))),
    ("avg_serviceable", ("Serviceable (avg per day)", "dec", lambda s, d, r: _div(s["serviceable"], d))),
    ("avg_unserviceable", ("Unserviceable (avg per day)", "dec", lambda s, d, r: _div(s["unserviceable"], d))),
    ("down_days", ("Unserviceable equipment-days", "int", lambda s, d, r: s["unserviceable"])),
    ("availability_pct", ("Availability %", "pct", lambda s, d, r: _pct(s["serviceable"], s["total"]))),
    ("days", ("Days reported", "int", lambda s, d, r: r)),
])
MAINT_MEASURES = OrderedDict([
    ("jobs", ("Jobs", "int", lambda s, d, r: s["jobs"])),
    ("done", ("Done", "int", lambda s, d, r: s["done"])),
    ("open", ("Open (due / upcoming)", "int", lambda s, d, r: s["open"])),
    ("overdue", ("Overdue", "int", lambda s, d, r: s["overdue"])),
    ("skipped", ("Skipped / cancelled", "int", lambda s, d, r: s["skipped"])),
    ("compliance_pct", ("Done on time so far %", "pct", lambda s, d, r: _pct(s["done"], s["due_so_far"]))),
])
COMPLIANCE_MEASURES = OrderedDict([
    ("records", ("Records", "int", lambda s, d, r: s["records"])),
    ("valid", ("Valid", "int", lambda s, d, r: s["valid"])),
    ("due", ("Due for renewal", "int", lambda s, d, r: s["due"])),
    ("expired", ("Expired", "int", lambda s, d, r: s["expired"])),
    ("applied", ("Renewal applied", "int", lambda s, d, r: s["applied"])),
    ("missing", ("Not obtained", "int", lambda s, d, r: s["missing"])),
    ("compliance_pct", ("Compliance %", "pct", lambda s, d, r: _pct(s["compliant"], s["applicable"]))),
])

# list-mode fields: key -> (label, kind, private) ; private fields never go to the online AI
EQUIPMENT_FIELDS = OrderedDict([
    ("date", ("Date", "date", False)), ("project", ("Project", "text", False)), ("category", ("Category", "text", False)),
    ("item", ("Equipment", "text", False)), ("total_nos", ("Total nos", "int", False)),
    ("serviceable", ("Serviceable", "int", False)), ("unserviceable", ("Unserviceable", "int", False)),
    ("us_from", ("Unserviceable since", "date", False)), ("target_date", ("Target date", "date", False)),
    ("remarks", ("Remarks", "text", True)),
])
MAINT_FIELDS = OrderedDict([
    ("due_date", ("Due date", "date", False)), ("project", ("Project", "text", False)),
    ("equipment", ("Equipment", "text", False)), ("item", ("Equipment type", "text", False)),
    ("category", ("Category", "text", False)), ("kind", ("Type", "text", False)), ("frequency", ("Frequency", "text", False)),
    ("status", ("Status", "text", False)), ("done_date", ("Done on", "date", False)), ("result", ("Result", "text", False)),
    ("assigned", ("Assigned to", "text", True)), ("performed_by", ("Performed by", "text", True)),
    ("remarks", ("Remarks", "text", True)),
])
COMPLIANCE_FIELDS = OrderedDict([
    ("project", ("Project", "text", False)), ("category", ("Category", "text", False)),
    ("particulars", ("Licence / approval", "text", False)), ("location", ("Location", "text", False)),
    ("licence_no", ("Licence no.", "text", True)), ("authority", ("Authority", "text", False)),
    ("company", ("Company", "text", True)), ("issue_date", ("Issue date", "date", False)),
    ("expiry_date", ("Expiry date", "date", False)), ("days_left", ("Days left", "int", False)),
    ("status", ("Status", "text", False)), ("stage", ("Stage", "text", False)), ("remarks", ("Remarks", "text", True)),
])

SECTIONS = OrderedDict([
    ("footfall", {"title": "Footfall & parking", "time": ["day", "week", "month", "year", "all"],
                  "by": OrderedDict([("project", "Project")]), "measures": FOOTFALL_MEASURES, "fields": None,
                  "default": {"time": "day", "by": ["project"], "columns": ["mall_ff", "inox_ff", "total_vehicles", "total_collection"]}}),
    ("manpower", {"title": "Outsourced manpower", "time": ["day", "week", "month", "year", "all"],
                  "by": OrderedDict([("project", "Project"), ("category", "Category"), ("post", "Post")]),
                  "measures": MANPOWER_MEASURES, "fields": None,
                  "default": {"time": "day", "by": ["project"], "columns": ["planned", "present", "absent", "shortfall", "attendance_pct"]}}),
    ("equipment", {"title": "Equipment status", "time": ["list", "day", "week", "month", "year", "all"],
                   "by": OrderedDict([("project", "Project"), ("category", "Category"), ("item", "Equipment")]),
                   "measures": EQUIPMENT_MEASURES, "fields": EQUIPMENT_FIELDS,
                   "default": {"time": "all", "by": ["project", "category"], "columns": ["avg_total", "avg_unserviceable", "availability_pct"]},
                   "list_default": ["date", "project", "category", "item", "total_nos", "unserviceable", "us_from", "target_date", "remarks"]}),
    ("maintenance", {"title": "AMC / PPM maintenance", "time": ["list", "day", "week", "month", "year", "all"],
                     "by": OrderedDict([("project", "Project"), ("category", "Category"), ("item", "Equipment type"),
                                        ("kind", "Type"), ("status", "Status"), ("assigned", "Assigned to")]),
                     "measures": MAINT_MEASURES, "fields": MAINT_FIELDS,
                     "default": {"time": "month", "by": ["project"], "columns": ["jobs", "done", "open", "overdue", "compliance_pct"]},
                     "list_default": ["due_date", "project", "equipment", "category", "kind", "frequency", "status", "done_date", "assigned"]}),
    ("compliance", {"title": "Legal compliance", "time": ["list", "all"],
                    "by": OrderedDict([("project", "Project"), ("category", "Category"), ("status", "Status")]),
                    "measures": COMPLIANCE_MEASURES, "fields": COMPLIANCE_FIELDS,
                    "default": {"time": "list", "by": [], "columns": ["project", "category", "particulars", "location",
                                                                      "expiry_date", "days_left", "status"]},
                    "group_default": ["records", "valid", "due", "expired", "compliance_pct"]}),
])
PRIVATE_DIMS = {"assigned"}
KIND_LABEL = {"ppm": "PPM", "adhoc": "Extra servicing", "breakdown": "Breakdown"}
STATUS_LABEL = {"done": "Done", "overdue": "Overdue", "due": "Due", "upcoming": "Upcoming", "cancelled": "Skipped"}


# --------------------------------------------------------------------------- access
def section_malls(user, key, malls):
    """The chosen projects this user may see for a section ([] = not allowed)."""
    if key == "footfall":
        return [m for m in malls if m.has_footfall] if user.has("footfall.view") else []
    if key in ("manpower", "equipment"):
        return malls if user.has(f"{key}.view") else []
    if key == "maintenance":
        return malls if user.has("maintenance.view") else []
    if key == "compliance":
        from .compliance import Access
        a = Access(user)
        return [m for m in malls if a.sees(m.id)]
    return []


def allowed_sections(user):
    malls = accessible_malls(user)
    return [k for k in SECTIONS if section_malls(user, k, malls)]


def catalog(user, private=False):
    """What this user can build: sections (with grouping / columns) and projects."""
    malls = sorted(accessible_malls(user), key=lambda m: natural_key(m.code))
    out = []
    for k in allowed_sections(user):
        sec = SECTIONS[k]
        out.append({
            "key": k, "title": sec["title"],
            "time": [{"key": t, "label": TIME_LABELS[t]} for t in sec["time"]],
            "by": [{"key": d, "label": lbl} for d, lbl in sec["by"].items() if not (private and d in PRIVATE_DIMS)],
            "measures": [{"key": m, "label": v[0]} for m, v in sec["measures"].items()],
            "fields": [{"key": f, "label": v[0]} for f, v in (sec["fields"] or {}).items() if not (private and v[2])],
            "default": sec["default"], "list_default": sec.get("list_default") or sec["default"]["columns"],
            "group_default": sec.get("group_default") or sec["default"]["columns"],
            "projects": [m.id for m in section_malls(user, k, malls)],
        })
    return {"sections": out, "max_days": MAX_DAYS, "formats": list(FORMATS),
            "projects": [{"id": m.id, "code": m.code, "name": m.name, "segment": m.segment} for m in malls]}


# --------------------------------------------------------------------------- spec
def _date(v, what):
    try:
        return date.fromisoformat(str(v))
    except (TypeError, ValueError):
        raise ApiError(f"{what} must be a date (YYYY-MM-DD)")


def parse_spec(user, raw, private=False):
    """Check a report request against the catalogue and the user's rights; returns a clean spec."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise ApiError("The report request could not be read")
    if not isinstance(raw, dict):
        raise ApiError("The report request could not be read")
    start, end = _date(raw.get("from"), "From"), _date(raw.get("to"), "To")
    if end < start:
        raise ApiError("'To' must be on or after 'From'")
    if (end - start).days + 1 > MAX_DAYS:
        raise ApiError("Choose at most one year (366 days)")
    mine = {m.id: m for m in accessible_malls(user)}
    ids = raw.get("mall_ids")
    if ids in (None, "all", []):
        ids = list(mine)
    try:
        ids = [int(i) for i in ids]
    except (TypeError, ValueError):
        raise ApiError("Choose the projects")
    if any(i not in mine for i in ids):
        raise ApiError("You can only report on projects assigned to you", 403)
    if not ids:
        raise ApiError("No project is assigned to you")
    fmt = raw.get("format") or "xlsx"
    if fmt not in FORMATS:
        raise ApiError("Format must be Excel or PDF")
    allowed = set(allowed_sections(user))
    sections = []
    for s in raw.get("sections") or []:
        key = (s or {}).get("key")
        if key not in SECTIONS:
            raise ApiError(f"Unknown report section: {key}")
        if key not in allowed:
            raise ApiError(f"You do not have access to {SECTIONS[key]['title']}", 403)
        sec = SECTIONS[key]
        time = s.get("time") or sec["default"]["time"]
        if time not in sec["time"]:
            raise ApiError(f"{sec['title']}: choose one of {', '.join(TIME_LABELS[t] for t in sec['time'])}")
        by = [] if time == "list" else [d for d in sec["by"] if d in (s.get("by") or [])]
        if private and PRIVATE_DIMS & set(by):
            raise ApiError("Grouping by person is not available here")
        catalogue = sec["fields"] if time == "list" else sec["measures"]
        cols = [c for c in (s.get("columns") or []) if c in catalogue]
        if private and time == "list":
            cols = [c for c in cols if not sec["fields"][c][2]]
        if not cols:
            cols = (sec.get("list_default") or sec["default"]["columns"]) if time == "list" else \
                (sec.get("group_default") if key == "compliance" else sec["default"]["columns"])
            if private and time == "list":
                cols = [c for c in cols if not sec["fields"][c][2]]
        sections.append({"key": key, "time": time, "by": by, "columns": cols,
                         "only_issues": bool(s.get("only_issues")) if key == "equipment" else False})
    if not sections:
        raise ApiError("Choose at least one report section")
    title = str(raw.get("title") or "").strip()[:120] or "Custom report"
    return {"from": start, "to": end, "mall_ids": ids, "format": fmt, "sections": sections, "title": title}


def spec_json(spec):
    """JSON-safe copy of a clean spec (sent to the browser for the download button)."""
    return {**spec, "from": spec["from"].isoformat(), "to": spec["to"].isoformat()}


# --------------------------------------------------------------------------- grouping
def _fy(d):
    return d.year if d.month >= 4 else d.year - 1


def _bucket(d, time):
    if time == "day":
        return d, d
    if time == "week":
        mon = d - timedelta(days=d.weekday())
        return mon, f"w/c {mon.day} {mon:%b %Y}"
    if time == "month":
        return d.replace(day=1), f"{d:%b %Y}"
    if time == "year":
        y = _fy(d)
        return date(y, 4, 1), f"FY {y}-{str(y + 1)[-2:]}"
    return None, None


def _grouped(rows, sec_key, s, bases, label_of_dim):
    """rows: dicts with 'date', 'mall', dim values and base numbers -> (columns, rows, total)."""
    sec = SECTIONS[sec_key]
    time, by = s["time"], s["by"]
    groups = OrderedDict()
    tot = {"sums": dict.fromkeys(bases, 0), "dates": set(), "reports": set()}
    for r in rows:
        tk, tl = _bucket(r["date"], time) if (time in ("day", "week", "month", "year") and r.get("date")) else (None, None)
        key = (tk,) + tuple(r.get(d) for d in by)
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"tl": tl, "sums": dict.fromkeys(bases, 0), "dates": set(), "reports": set()}
        for acc in (g, tot):
            for b in bases:
                acc["sums"][b] += r.get(b) or 0
            if r.get("date"):
                acc["dates"].add(r["date"])
                acc["reports"].add((r["date"], r.get("mall")))
    measures = sec["measures"]
    cols = []
    if time in ("day", "week", "month", "year"):
        cols.append({"key": "time", "label": TIME_LABELS[time], "kind": "date" if time == "day" else "text"})
    cols += [{"key": d, "label": sec["by"][d], "kind": "text"} for d in by]
    cols += [{"key": c, "label": measures[c][0], "kind": measures[c][1]} for c in s["columns"]]

    def values(g):
        return [measures[c][2](g["sums"], len(g["dates"]), g.get("n") if g.get("n") is not None else len(g["reports"]))
                for c in s["columns"]]

    def sort_key(item):
        (tk, *dims), _ = item
        return (tk or date.min,) + tuple(natural_key(label_of_dim(d, v)) for d, v in zip(by, dims))

    out = []
    for (tk, *dims), g in sorted(groups.items(), key=sort_key):
        row = []
        if time in ("day", "week", "month", "year"):
            row.append(tk if time == "day" else g["tl"])
        row += [label_of_dim(d, v) for d, v in zip(by, dims)]
        out.append(row + values(g))
    total = None
    if len(out) > 1:
        lead = (1 if time in ("day", "week", "month", "year") else 0) + len(by)
        if lead:
            total = ["Total"] + [""] * (lead - 1) + values(tot)
    return cols, out, total


# --------------------------------------------------------------------------- data per section
def _footfall_rows(ids, start, end):
    F = FootfallReport
    return [{"date": d, "mall": mid, "project": mid, "mall_ff": a or 0, "inox_ff": b or 0, "tw_nos": c or 0, "fw_nos": e or 0,
             "tw_collection": f or 0, "fw_collection": h or 0, "tw_free": i or 0, "fw_free": j or 0}
            for d, mid, a, b, c, e, f, h, i, j in db_session.execute(
                select(F.report_date, F.mall_id, F.mall_ff, F.inox_ff, F.tw_nos, F.fw_nos, F.tw_collection,
                       F.fw_collection, F.tw_free, F.fw_free).where(F.mall_id.in_(ids), F.report_date.between(start, end)))]


def _post_info():
    return {pid: (pname, cname) for pid, pname, cname in db_session.execute(
        select(ServicePost.id, ServicePost.name, ServiceCategory.name).join(ServiceCategory, ServicePost.category_id == ServiceCategory.id))}


def _item_info():
    return {iid: (iname, cname) for iid, iname, cname in db_session.execute(
        select(EquipmentItem.id, EquipmentItem.name, EquipmentCategory.name)
        .join(EquipmentCategory, EquipmentItem.category_id == EquipmentCategory.id))}


def _manpower_rows(ids, start, end, by):
    R, E = ManpowerReport, ManpowerEntry
    present = E.shift_g + E.shift_a + E.shift_b + E.shift_c
    from sqlalchemy import case
    short = case((E.planned_mp > present, E.planned_mp - present), else_=0)
    per_post = "category" in by or "post" in by
    keys = [R.report_date, R.mall_id] + ([E.post_id] if per_post else [])
    sums = [func.sum(E.planned_mp), func.sum(func.coalesce(E.actual_mp, E.planned_mp)), func.sum(present), func.sum(E.absent),
            func.sum(short), func.sum(E.shift_g), func.sum(E.shift_a), func.sum(E.shift_b), func.sum(E.shift_c)]
    info = _post_info() if per_post else {}
    out = []
    for row in db_session.execute(select(*keys, *sums).join(R, E.report_id == R.id)
                                  .where(R.mall_id.in_(ids), R.report_date.between(start, end)).group_by(*keys)):
        d, mid = row[0], row[1]
        rest = row[3:] if per_post else row[2:]
        r = {"date": d, "mall": mid, "project": mid}
        if per_post:
            pname, cname = info.get(row[2], ("?", "?"))
            r["post"], r["category"] = pname, cname
        for k, v in zip(("planned", "actual", "present", "absent", "short", "g", "a", "b", "c"), rest):
            r[k] = int(v or 0)
        out.append(r)
    return out


def _equipment_rows(ids, start, end, by):
    R, E = EquipmentReport, EquipmentEntry
    per_item = "category" in by or "item" in by
    keys = [R.report_date, R.mall_id] + ([E.item_id] if per_item else [])
    info = _item_info() if per_item else {}
    out = []
    for row in db_session.execute(select(*keys, func.sum(E.total_nos), func.sum(E.serviceable), func.sum(E.unserviceable))
                                  .join(R, E.report_id == R.id)
                                  .where(R.mall_id.in_(ids), R.report_date.between(start, end)).group_by(*keys)):
        r = {"date": row[0], "mall": row[1], "project": row[1]}
        if per_item:
            r["item"], r["category"] = info.get(row[2], ("?", "?"))
        t, sv, us = row[-3:]
        r.update(total=int(t or 0), serviceable=int(sv or 0), unserviceable=int(us or 0))
        out.append(r)
    return out


def _equipment_list(ids, start, end, only_issues, label):
    R, E = EquipmentReport, EquipmentEntry
    info = _item_info()
    q = (select(R.report_date, R.mall_id, E.item_id, E.total_nos, E.serviceable, E.unserviceable, E.us_from, E.target_date, E.remarks)
         .join(R, E.report_id == R.id).where(R.mall_id.in_(ids), R.report_date.between(start, end)))
    if only_issues:
        q = q.where(E.unserviceable > 0)
    out = []
    for d, mid, iid, t, sv, us, since, target, remarks in db_session.execute(q):
        iname, cname = info.get(iid, ("?", "?"))
        out.append({"date": d, "project": label(mid), "category": cname, "item": iname, "total_nos": t, "serviceable": sv,
                    "unserviceable": us, "us_from": since, "target_date": target, "remarks": remarks or ""})
    out.sort(key=lambda r: (r["date"], natural_key(r["project"]), r["category"], natural_key(r["item"])))
    return out


def _maint_rows(user, ids, start, end):
    from .ppm import collect_tasks
    t = today()
    out = []
    for j in collect_tasks(ids, start, end, user, t):
        due = date.fromisoformat(j["due_date"])
        st = j["status"]
        a = j.get("asset") or {}
        out.append({"date": due, "mall": j["mall_id"], "project": j["mall_id"], "due_date": due,
                    "equipment": a.get("name", ""), "item": a.get("item", ""), "category": a.get("category", ""),
                    "kind": KIND_LABEL.get(j["kind"], j["kind"]), "frequency": j.get("frequency_label") or "",
                    "status": STATUS_LABEL.get(st, st),
                    "done_date": date.fromisoformat(j["done_date"]) if j.get("done_date") else None,
                    "result": j.get("result") or "", "assigned": (j.get("assigned_user") or {}).get("name", "") or "Not assigned",
                    "performed_by": j.get("performed_by") or "", "remarks": j.get("remarks") or "",
                    "jobs": 1, "done": st == "done", "open": st in ("due", "upcoming"), "overdue": st == "overdue",
                    "skipped": st == "cancelled", "due_so_far": st != "cancelled" and due <= t})
    return out


def _compliance_rows(ids):
    from .compliance import STAGE_LABEL, facts, matrix_items, settings
    t, window = today(), settings().due_window
    out = []
    for it in matrix_items(ids):
        f = facts(it, t, window)
        out.append({"mall": it.mall_id, "project": it.mall_id, "category": it.category.name, "particulars": it.particulars,
                    "location": it.location or "", "licence_no": it.licence_no or "", "authority": it.authority or "",
                    "company": it.company.name if it.company else "", "issue_date": it.issue_date, "expiry_date": it.expiry_date,
                    "days_left": f["days_left"], "status": f["state_label"], "stage": STAGE_LABEL.get(it.stage, it.stage),
                    "remarks": it.remarks or "",
                    "records": 1, "valid": f["state"] == "valid", "due": f["state"] == "due", "expired": f["state"] == "expired",
                    "applied": f["state"] == "applied", "missing": f["state"] == "missing",
                    "compliant": bool(f["compliant"]), "applicable": f["state"] != "na"})
    return out


# --------------------------------------------------------------------------- build
def build(user, spec, project_label=None):
    """Tables for a clean spec: [{key, title, settings, columns, rows, total, notes}]."""
    mine = {m.id: m for m in accessible_malls(user)}
    malls = [mine[i] for i in spec["mall_ids"] if i in mine]
    label = project_label or (lambda mid: f"{mine[mid].code} · {mine[mid].name}" if mid in mine else str(mid))
    start, end = spec["from"], spec["to"]
    tables = []
    for s in spec["sections"]:
        key, sec = s["key"], SECTIONS[s["key"]]
        allowed = section_malls(user, key, malls)
        ids = [m.id for m in allowed]
        notes = []
        if len(allowed) < len(malls):
            left_out = [label(m.id) for m in malls if m not in allowed]
            notes.append(("Not included (footfall & parking is not kept there): " if key == "footfall"
                          else "Not included (no access): ") + ", ".join(left_out))
        if key == "compliance":
            notes.append(f"Status as on {today():%d %b %Y} (the register's current state; the date range does not apply).")
        if key in ("manpower",) and s["time"] != "day":
            notes.append("Planned, present, absent and shortfall are added up over the days in each row (man-days).")

        def dim_label(d, v):
            return label(v) if d == "project" else (v if v is not None else "")

        if not ids:
            cols, rows, total = [], [], None
        elif s["time"] == "list":
            fields = sec["fields"]
            if key == "equipment":
                data = _equipment_list(ids, start, end, s.get("only_issues"), label)
            elif key == "maintenance":
                data = [{**r, "project": label(r["mall"])} for r in _maint_rows(user, ids, start, end)]
                data.sort(key=lambda r: (r["due_date"], natural_key(r["project"]), natural_key(r["equipment"])))
            else:
                data = [{**r, "project": label(r["mall"])} for r in _compliance_rows(ids)]
                data.sort(key=lambda r: (natural_key(r["project"]), r["category"], natural_key(r["particulars"])))
            cols = [{"key": c, "label": fields[c][0], "kind": fields[c][1]} for c in s["columns"]]
            rows = [[r.get(c) for c in s["columns"]] for r in data]
            total = None
        else:
            if key == "footfall":
                data, bases = _footfall_rows(ids, start, end), ["mall_ff", "inox_ff", "tw_nos", "fw_nos", "tw_collection",
                                                                "fw_collection", "tw_free", "fw_free"]
            elif key == "manpower":
                data, bases = _manpower_rows(ids, start, end, s["by"]), ["planned", "actual", "present", "absent", "short",
                                                                         "g", "a", "b", "c"]
            elif key == "equipment":
                data, bases = _equipment_rows(ids, start, end, s["by"]), ["total", "serviceable", "unserviceable"]
            elif key == "maintenance":
                data, bases = _maint_rows(user, ids, start, end), ["jobs", "done", "open", "overdue", "skipped", "due_so_far"]
            else:
                data, bases = _compliance_rows(ids), ["records", "valid", "due", "expired", "applied", "missing",
                                                      "compliant", "applicable"]
            cols, rows, total = _grouped(data, key, s, bases, dim_label)
        settings_text = TIME_LABELS[s["time"]] + (" · by " + ", ".join(sec["by"][d].lower() for d in s["by"]) if s["by"] else "")
        if s.get("only_issues"):
            settings_text += " · only equipment not serviceable"
        tables.append({"key": key, "title": sec["title"], "settings": settings_text, "columns": cols, "rows": rows,
                       "total": total, "notes": notes, "projects": [label(m.id) for m in allowed]})
    return tables


def meta(user, spec, tables, project_label=None):
    mine = {m.id: m for m in accessible_malls(user)}
    label = project_label or (lambda mid: f"{mine[mid].code} · {mine[mid].name}")
    return {"title": spec["title"], "period": f"{spec['from']:%d %b %Y} – {spec['to']:%d %b %Y}",
            "projects": [label(i) for i in spec["mall_ids"] if i in mine], "by": user.display_name,
            "at": datetime.now().strftime("%d %b %Y %H:%M")}


def filename(spec):
    stamp = f"{spec['from']:%Y%m%d}" + ("" if spec["from"] == spec["to"] else f"_{spec['to']:%Y%m%d}")
    base = "".join(ch if ch.isalnum() else "_" for ch in spec["title"]).strip("_") or "Report"
    return f"{base}_{stamp}.{spec['format']}"


# --------------------------------------------------------------------------- Excel
def to_xlsx(tables, info) -> bytes:
    import xlsxwriter
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True, "remove_timezone": True})
    wb.set_properties({"title": info["title"], "author": info["by"], "company": "", "comments": "Confidential"})
    h1 = wb.add_format({"bold": True, "font_size": 15, "font_color": "#0f2344"})
    lab = wb.add_format({"bold": True, "font_color": "#5b6577"})
    head = wb.add_format({"bold": True, "bg_color": "#0f2344", "font_color": "#ffffff", "border": 1, "text_wrap": True,
                          "valign": "vcenter"})
    nums = {"int": "#,##0", "dec": "#,##0.0", "money": "#,##0.00", "pct": "0.0", "ratio": "0.00", "date": "dd mmm yyyy", "text": None}
    fmts = {k: wb.add_format({"border": 1, **({"num_format": f} if f else {})}) for k, f in nums.items()}
    tfmts = {k: wb.add_format({"bold": True, "top": 2, "bg_color": "#eef2f8", **({"num_format": f} if f else {})})
             for k, f in nums.items()}
    about = wb.add_worksheet("About")
    about.set_column(0, 0, 18)
    about.set_column(1, 1, 90)
    about.write(0, 0, info["title"], h1)
    r = 2
    for k, v in (("Period", info["period"]), ("Projects", ", ".join(info["projects"])), ("Prepared by", info["by"]),
                 ("Prepared at", info["at"]), ("Classification", "Confidential – for internal use only")):
        about.write(r, 0, k, lab)
        about.write(r, 1, v)
        r += 1
    r += 1
    about.write(r, 0, "Sections", lab)
    for t in tables:
        about.write(r, 1, f"{t['title']} – {t['settings']} – {len(t['rows'])} row(s)")
        r += 1
    used = set()
    for t in tables:
        name = t["title"].replace("/", "-")[:28]
        n = 2
        while name in used:
            name = f"{t['title'][:25]} {n}"
            n += 1
        used.add(name)
        ws = wb.add_worksheet(name)
        ws.write(0, 0, f"{t['title']} – {t['settings']}", h1)
        ws.write(1, 0, info["period"])
        row0 = 3
        for note in t["notes"]:
            ws.write(row0 - 1, 0, note)
            row0 += 1
        if not t["columns"]:
            ws.write(row0, 0, "No data – none of the chosen projects can be shown in this section.")
            continue
        ws.set_row(row0, 30)
        for c, col in enumerate(t["columns"]):
            ws.write(row0, c, col["label"], head)
            width = max(len(col["label"]) + 2, 12 if col["kind"] != "text" else 16)
            for rv in t["rows"][:300]:
                v = rv[c]
                if col["kind"] == "text" and v is not None:
                    width = max(width, min(len(str(v)) + 2, 60))
            ws.set_column(c, c, width)
        for i, rv in enumerate(t["rows"], start=row0 + 1):
            for c, col in enumerate(t["columns"]):
                v = rv[c]
                if v is None or v == "":
                    ws.write_blank(i, c, None, fmts["text"])
                elif col["kind"] == "date" and isinstance(v, date):
                    ws.write_datetime(i, c, datetime(v.year, v.month, v.day), fmts["date"])
                elif isinstance(v, bool):
                    ws.write(i, c, "Yes" if v else "No", fmts["text"])
                elif isinstance(v, (int, float)):
                    ws.write_number(i, c, v, fmts.get(col["kind"], fmts["text"]))
                else:
                    ws.write_string(i, c, str(v), fmts["text"])
        last = row0 + len(t["rows"])
        if t["total"]:
            last += 1
            for c, col in enumerate(t["columns"]):
                v = t["total"][c]
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    ws.write_number(last, c, v, tfmts.get(col["kind"], tfmts["text"]))
                else:
                    ws.write(last, c, v if v is not None else "", tfmts["text"])
        ws.freeze_panes(row0 + 1, 0)
        if t["rows"]:
            ws.autofilter(row0, 0, row0 + len(t["rows"]), len(t["columns"]) - 1)
        ws.set_landscape()
        ws.fit_to_pages(1, 0)
        ws.repeat_rows(row0)
        ws.set_footer("&LConfidential&RPage &P of &N")
    wb.close()
    return buf.getvalue()


# --------------------------------------------------------------------------- PDF
def _cell(v, kind):
    if v is None or v == "":
        return ""
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, date):
        return f"{v:%d %b %Y}"
    if kind == "int" and isinstance(v, (int, float)):
        return f"{v:,.0f}"
    if kind in ("dec", "pct") and isinstance(v, (int, float)):
        return f"{v:,.1f}"
    if kind in ("money", "ratio") and isinstance(v, (int, float)):
        return f"{v:,.2f}"
    return str(v)


PDF_ROW_CAP = 4000


def to_pdf(tables, info) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_RIGHT
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.platypus import LongTable, PageBreak, Paragraph, SimpleDocTemplate, Spacer, TableStyle

    buf = io.BytesIO()
    page = landscape(A4)
    doc = SimpleDocTemplate(buf, pagesize=page, leftMargin=12 * mm, rightMargin=12 * mm, topMargin=14 * mm,
                            bottomMargin=14 * mm, title=info["title"], author=info["by"], subject="Confidential")
    ss = getSampleStyleSheet()
    h1 = ParagraphStyle("h1", parent=ss["Title"], fontSize=17, alignment=0, textColor=colors.HexColor("#0f2344"), spaceAfter=4)
    h2 = ParagraphStyle("h2", parent=ss["Heading2"], fontSize=13, textColor=colors.HexColor("#0f2344"), spaceBefore=6, spaceAfter=2)
    small = ParagraphStyle("small", parent=ss["Normal"], fontSize=8.5, textColor=colors.HexColor("#5b6577"), leading=11)
    body = ParagraphStyle("body", parent=ss["Normal"], fontSize=9.5, leading=12.5)

    def esc(t):
        return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    story = [Paragraph(esc(info["title"]), h1),
             Paragraph(f"<b>Period:</b> {esc(info['period'])} &nbsp;&nbsp; <b>Prepared by:</b> {esc(info['by'])} on {esc(info['at'])}", body),
             Paragraph(f"<b>Projects:</b> {esc(', '.join(info['projects']))}", body), Spacer(1, 6)]
    width = page[0] - doc.leftMargin - doc.rightMargin
    for n, t in enumerate(tables):
        if n:
            story.append(PageBreak())
        story.append(Paragraph(f"{esc(t['title'])} <font size=9 color='#5b6577'>– {esc(t['settings'])}</font>", h2))
        for note in t["notes"]:
            story.append(Paragraph(esc(note), small))
        if not t["columns"] or not t["rows"]:
            story.append(Paragraph("No data for the chosen projects and dates.", body))
            continue
        cols = t["columns"]
        ncol = len(cols)
        fs = 8.5 if ncol <= 8 else 7.5 if ncol <= 11 else 6.5
        cell = ParagraphStyle("c", parent=ss["Normal"], fontSize=fs, leading=fs + 2)
        cell_r = ParagraphStyle("cr", parent=cell, alignment=TA_RIGHT)
        headp = ParagraphStyle("hd", parent=cell, textColor=colors.white, fontName="Helvetica-Bold")
        rows = t["rows"][:PDF_ROW_CAP]
        data = [[Paragraph(esc(c["label"]), headp) for c in cols]]
        for rv in rows:
            data.append([Paragraph(esc(_cell(v, c["kind"])), cell if c["kind"] in ("text", "date") else cell_r)
                         for v, c in zip(rv, cols)])
        if t["total"]:
            data.append([Paragraph(f"<b>{esc(_cell(v, c['kind']))}</b>", cell if c["kind"] in ("text", "date") else cell_r)
                         for v, c in zip(t["total"], cols)])
        # text columns get more room
        weights = [2.2 if c["kind"] == "text" else 1.2 if c["kind"] == "date" else 1 for c in cols]
        colw = [width * w / sum(weights) for w in weights]
        tbl = LongTable(data, colWidths=colw, repeatRows=1)
        style = [("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#0f2344")),
                 ("VALIGN", (0, 0), (-1, -1), "TOP"),
                 ("GRID", (0, 0), (-1, -1), 0.25, colors.HexColor("#d5dbe6")),
                 ("TOPPADDING", (0, 0), (-1, -1), 2.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5)]
        for i in range(2, len(data), 2):
            style.append(("BACKGROUND", (0, i), (-1, i), colors.HexColor("#f4f6fa")))
        if t["total"]:
            style.append(("BACKGROUND", (0, len(data) - 1), (-1, len(data) - 1), colors.HexColor("#e6ecf5")))
        tbl.setStyle(TableStyle(style))
        story.append(tbl)
        if len(t["rows"]) > PDF_ROW_CAP:
            story.append(Paragraph(f"Only the first {PDF_ROW_CAP:,} of {len(t['rows']):,} rows are in the PDF – "
                                   "download Excel for all of them.", small))

    def decorate(canvas, d):
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(colors.HexColor("#7a8599"))
        canvas.drawString(doc.leftMargin, 8 * mm, f"Confidential – {info['title']} – {info['period']}")
        canvas.drawRightString(page[0] - doc.rightMargin, 8 * mm, f"Page {d.page}")
        canvas.restoreState()

    doc.build(story, onFirstPage=decorate, onLaterPages=decorate)
    return buf.getvalue()
