"""Past data from Excel (Daily entry -> Past data): blank templates for any date range (default 1 April to
yesterday) that one administrator downloads, shares with every project and uploads back.

Four templates, each one sheet with a title, a header row and rows to type in - only Date (and Day) are filled in:
  footfall  : Date | Day | Project code | Mall FF | INOX FF | 2W No's | 2W Collection | 2W Free | 4W ... | Note
              one row per date
  manpower  : Date | Day | Project code | Service | Post | G | A | B | C | Abs | Actual MP
              per date as many rows as the project with the most posts has
  equipment : Date | Day | Project code | System | Equipment | Total No's | S | U/S | U/S from | Target date | Remarks
              per date as many rows as the project with the most equipment has
  ppm       : Date | Day | Project code | System | Equipment | Frequency | Performed by | Result | Remarks | Photo 1-6
              (Monthly PPM sheet: one row per PPM job done that day; Photo = the photo's file name or path - the
              photos folder is chosen in the browser when uploading and photos are matched by file name)
Rows without a typed value are ignored; a row whose Date is blank takes the date of the row above (rows can be
inserted). A hidden "_meta" sheet says which template it is.

Upload = check (a preview, nothing kept) and save. Rules (administrators only, any past date):
  * a project + date already saved (DSR) or a PPM job already done / skipped is left as it is ("skipped");
  * any mistake blocks the whole save: unknown or unassigned project code, footfall typed for a project whose
    segment keeps no footfall & parking, a post / equipment not set up for the project, wrong figures (the same
    checks as the Daily entry screens, e.g. G + A + B + C + Abs = Actual MP), a PPM job that cannot be found,
    a photo not in the chosen folder;
  * DSR days are saved in one go through the Daily entry save code (same checks, audit log);
  * PPM jobs are completed like the PPM form (done date, performed by, result, remarks, photos); the browser
    sends them in batches (photos are large), each batch re-checks the whole file first.
"""
import difflib
import io
import math
import re
from datetime import date, datetime, timedelta

import xlsxwriter
from flask import g
from openpyxl import load_workbook
from sqlalchemy import select

from .db import db_session
from .models import FREQ_LABELS, Asset, MaintenanceTask, PPMSchedule
from .utils import ApiError, today

MARK = "fm-past-data"
VERSION = 1
MAX_DAYS = 366
KINDS = {"footfall": "Footfall & parking", "manpower": "Outsourced manpower", "equipment": "Equipment status",
         "ppm": "Monthly PPM sheet"}
TITLE_ROW, HEAD, FIRST = 1, 5, 6          # 1-based rows: title, column titles, first row to type in
MAX_PHOTOS = 6
RESULTS = {"ok": "ok", "okay": "ok", "done": "ok", "issuefound": "issue_found", "issue": "issue_found",
           "partial": "partial", "partiallydone": "partial"}
RESULT_LABELS = ["OK", "Issue found", "Partial"]

# (key, title, width, kind): kind = date | day | text | num | when (a date typed by the user) | result | freq | photo
_LEAD = [("date", "Date", 12, "date"), ("day", "Day", 6, "day"), ("project", "Project code", 13, "text")]
COLUMNS = {
    "footfall": _LEAD + [("mall_ff", "Mall footfall", 13, "num"), ("inox_ff", "INOX footfall", 13, "num"),
                         ("tw_nos", "2W No's", 10, "num"), ("tw_collection", "2W Collection (₹)", 15, "num"),
                         ("tw_free", "2W Free", 9, "num"), ("fw_nos", "4W No's", 10, "num"),
                         ("fw_collection", "4W Collection (₹)", 15, "num"), ("fw_free", "4W Free", 9, "num"),
                         ("anomaly_note", "Note", 30, "text")],
    "manpower": _LEAD + [("service", "Service", 18, "text"), ("post", "Post", 22, "text"), ("g", "G", 6, "num"),
                         ("a", "A", 6, "num"), ("b", "B", 6, "num"), ("c", "C", 6, "num"), ("absent", "Abs", 6, "num"),
                         ("actual", "Actual MP", 10, "num")],
    "equipment": _LEAD + [("system", "System", 18, "text"), ("equipment", "Equipment", 26, "text"),
                          ("total_nos", "Total No's", 10, "num"), ("serviceable", "S", 7, "num"),
                          ("unserviceable", "U/S", 7, "num"), ("us_from", "U/S from", 12, "when"),
                          ("target_date", "Target date", 12, "when"), ("remarks", "Remarks", 30, "text")],
    "ppm": _LEAD + [("system", "System", 16, "text"), ("equipment", "Equipment", 24, "text"),
                    ("frequency", "Frequency", 12, "freq"), ("performed_by", "Performed by", 20, "text"),
                    ("result", "Result", 11, "result"), ("remarks", "Remarks", 28, "text")]
           + [(f"photo{i}", f"Photo {i}", 22, "photo") for i in range(1, MAX_PHOTOS + 1)],
}
FILLED_FROM = 2   # values from this column index on (after Date, Day) make a row "typed"

HOW_TO = {
    "footfall": [
        "One row per date. Type your PROJECT CODE (e.g. RVM) and the day's figures; leave a date blank if there is nothing.",
        "Only projects whose segment keeps footfall & parking (e.g. malls) - a row for any other project is refused.",
        "Blank figures count as 0. Free vehicles cannot be more than the vehicles parked.",
    ],
    "manpower": [
        "Each date has several rows: one row per post. Type PROJECT CODE, Service and Post as in Masters (e.g. Security / Guard).",
        "G, A, B, C = present in each shift, Abs = absent. G + A + B + C + Abs must equal Actual MP (the manpower deployed).",
        "Planned MP comes from the project's setup - it is not typed here.",
    ],
    "equipment": [
        "Each date has several rows: one row per equipment. Type PROJECT CODE, System (e.g. HVAC) and Equipment as in Masters.",
        "S = serviceable, U/S = unserviceable. Total No's blank = the number set up for the project. S + U/S cannot exceed Total No's.",
        "When some units are not serviceable, type U/S from (the date they went down). Target date = expected repair date.",
    ],
    "ppm": [
        "One row per PPM job done: Date = the day it was done. Type PROJECT CODE, Equipment (as on the year planner, e.g. DG #1),",
        "   System if two equipment have the same name, and Frequency when the equipment has more than one PPM schedule.",
        "The row completes that equipment's PPM job of the same week / month / quarter / half-year / year as the Date.",
        "Performed by = technician or vendor (required). Result: OK, Issue found or Partial (blank = OK). Remarks optional.",
        "Photo 1 - Photo 6: the photo's file name or full path, e.g. D:\\PPM\\April\\DG1.jpg (JPEG, PNG or WEBP, at most 8 MB).",
        "   When uploading, choose the folder that holds the photos - they are matched by file name.",
    ],
}
COMMON_HOW = [
    "Fill the yellow boxes only; do not move, add or remove columns. Rows with nothing typed are ignored.",
    "Need more rows for a date? Insert rows below it - a row with a blank Date takes the date of the row above.",
    "One file can hold several projects. Days already saved (or PPM jobs already done) are left as they are.",
    "If any row has a mistake nothing is saved: the upload lists every mistake with its Excel row.",
]


# =========================================================================== helpers
def _norm(text):
    return re.sub(r"[\s#._\-/]+", "", str(text or "").lower())


def _norm_system(text):
    return _norm(re.sub(r"\bsystems?\b", "", str(text or ""), flags=re.I))


def _blank(v):
    return v is None or (isinstance(v, str) and not v.strip())


def _text(v):
    if _blank(v):
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def _num(v):
    if _blank(v):
        return ""
    if isinstance(v, str):
        return v.strip().replace(",", "").replace("₹", "")
    return v


def _as_date(v, what):
    """A typed date (Excel date, or dd-mm-yyyy / yyyy-mm-dd text) -> date | None; ApiError when not a date."""
    if _blank(v):
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    for fmt in ("%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%y", "%d/%m/%y", "%d-%b-%Y", "%d %b %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            pass
    raise ApiError(f"{what}: '{s}' is not a date (use dd-mm-yyyy)")


def _rows_label(rows):
    rows = sorted(rows)
    return f"row {rows[0]}" if len(rows) == 1 else f"rows {rows[0]}–{rows[-1]}"


def _suggest(name, options):
    best = difflib.get_close_matches(_norm(name), list(options), n=1, cutoff=0.6)
    return f" – did you mean '{options[best[0]]}'?" if best else ""


def check_range(start, end):
    if start > end:
        raise ApiError("'From' must be on or before 'To'")
    if end > today():
        raise ApiError("Dates after today cannot be filled")
    if (end - start).days + 1 > MAX_DAYS:
        raise ApiError(f"Choose at most {MAX_DAYS} days")


# =========================================================================== template
def _rows_per_day(kind, malls):
    from .routes import forms as F
    if kind == "footfall":
        return 1
    if kind == "manpower":
        return max([len(F.mall_post_config(m.id)) for m in malls] + [1])
    if kind == "equipment":
        return max([len(F.mall_equipment_config(m.id)) for m in malls] + [1])
    return _ppm_rows_per_day(malls)


def _ppm_rows_per_day(malls, start=None, end=None):
    """Rows per date for PPM: the busiest project-week of the last year spread over 6 working days (+1 spare)."""
    from .ppm import load_plans, occurrences
    end = end or today()
    start = start or end - timedelta(days=364)
    busiest = 0
    for m in malls:
        scheds = list(db_session.scalars(select(PPMSchedule).join(Asset, PPMSchedule.asset_id == Asset.id).where(
            Asset.mall_id == m.id, Asset.is_active, PPMSchedule.is_active)))
        plans = load_plans([s.id for s in scheds], mall_ids=[m.id])
        per_week = {}
        for s in scheds:
            for _ps, due in occurrences(s, start, end, plans):
                wk = due - timedelta(days=due.weekday())
                per_week[wk] = per_week.get(wk, 0) + 1
        busiest = max([busiest] + list(per_week.values()))
    return min(60, max(3, math.ceil(busiest / 6) + 1))


def build(kind, start, end, malls, rows_per_day=None):
    """The blank template for `kind` with the dates start..end filled in."""
    cols = COLUMNS[kind]
    per_day = rows_per_day or _rows_per_day(kind, malls)
    buf = io.BytesIO()
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    title = wb.add_format({"bold": True, "font_size": 14, "font_color": "#1F3A68"})
    sub = wb.add_format({"font_color": "#555555", "italic": True})
    head = wb.add_format({"bold": True, "font_color": "#FFFFFF", "bg_color": "#1F3A68", "border": 1, "border_color": "#9AA9BE",
                          "text_wrap": True, "valign": "vcenter", "align": "center"})
    fills = ("#FFF7D6", "#FFFBEA")   # dates alternate between two yellows so each date's block stands out
    typed = [wb.add_format({"bg_color": f, "border": 1, "border_color": "#D9DEE6"}) for f in fills]
    typed_date = [wb.add_format({"bg_color": f, "border": 1, "border_color": "#D9DEE6", "num_format": "dd-mm-yyyy"}) for f in fills]
    info_date = [wb.add_format({"bg_color": "#EEF1F5", "border": 1, "border_color": "#D9DEE6", "num_format": "dd-mm-yyyy",
                                "bold": i == 0}) for i in range(2)]
    info = wb.add_format({"bg_color": "#EEF1F5", "border": 1, "border_color": "#D9DEE6", "font_color": "#666666"})

    ws = wb.add_worksheet(KINDS[kind][:31])
    ws.write(TITLE_ROW - 1, 0, f"{KINDS[kind]} – past data template", title)
    ws.write(TITLE_ROW, 0, f"{start:%d %b %Y} – {end:%d %b %Y} · one file for any project: type your PROJECT CODE on every row you fill", sub)
    ws.write(TITLE_ROW + 1, 0, "Fill the yellow boxes · rows left empty are ignored · see the 'How to fill in' sheet", sub)
    for c, (_k, label, width, _kind) in enumerate(cols):
        ws.set_column(c, c, width)
        ws.write(HEAD - 1, c, label, head)
    ws.set_row(HEAD - 1, 30)

    r = FIRST - 1
    d, band = start, 0
    while d <= end:
        for i in range(per_day):
            ws.write_datetime(r, 0, datetime(d.year, d.month, d.day), info_date[0 if i == 0 else 1])
            ws.write(r, 1, f"{d:%a}", info)
            for c, (_k, _l, _w, ckind) in enumerate(cols[2:], 2):
                ws.write_blank(r, c, None, typed_date[band] if ckind == "when" else typed[band])
            r += 1
        d += timedelta(days=1)
        band ^= 1
    last = max(r - 1, FIRST - 1)
    for c, (_k, _l, _w, ckind) in enumerate(cols):
        if ckind == "result":
            ws.data_validation(FIRST - 1, c, last + 500, c, {"validate": "list", "source": RESULT_LABELS,
                                                              "error_message": "Choose OK, Issue found or Partial"})
        elif ckind == "freq":
            ws.data_validation(FIRST - 1, c, last + 500, c, {"validate": "list", "source": [FREQ_LABELS[f] for f in FREQ_LABELS],
                                                              "error_message": "Choose the PPM frequency from the list"})
    ws.freeze_panes(FIRST - 1, 3)
    ws.autofilter(HEAD - 1, 0, last, len(cols) - 1)

    how = wb.add_worksheet("How to fill in")
    how.set_column(0, 0, 130)
    how.write(0, 0, f"How to fill in – {KINDS[kind]} (past data)", title)
    for i, line in enumerate(HOW_TO[kind] + [""] + COMMON_HOW, 2):
        how.write(i, 0, line)

    meta = wb.add_worksheet("_meta")
    for i, v in enumerate([MARK, kind, start.isoformat(), end.isoformat(), VERSION]):
        meta.write(i, 0, v)
    meta.hide()
    wb.close()
    return buf.getvalue()


# =========================================================================== read
def read(kind, raw: bytes):
    """[{"excel_row", "date", "values": {key: value}, "error"}] for every row with something typed."""
    try:
        wb = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception:  # noqa: BLE001 - any unreadable file
        raise ApiError("This is not an Excel (.xlsx) file. Download the template on this page, fill it and upload it back.")
    try:
        if "_meta" not in wb.sheetnames:
            raise ApiError("This file is not a past data template. Download the template on this page and fill that in.")
        meta = [r[0] for r in wb["_meta"].iter_rows(min_row=1, max_row=5, max_col=1, values_only=True)]
        if not meta or meta[0] != MARK:
            raise ApiError("This file is not a past data template. Download the template on this page and fill that in.")
        if meta[1] != kind:
            raise ApiError(f"This is the {KINDS.get(meta[1], meta[1])} template – upload it under {KINDS.get(meta[1], meta[1])}.")
        ws = wb.worksheets[0]
        cols = COLUMNS[kind]
        keys = [k for k, *_ in cols]
        out, current = [], None
        for i, values in enumerate(ws.iter_rows(min_row=HEAD, max_col=len(cols), values_only=True), HEAD):
            values = list(values) + [None] * (len(cols) - len(values))
            if i == HEAD:
                got = [_text(v) for v in values]
                if got != [label for _k, label, *_ in cols]:
                    raise ApiError("The columns of this sheet were moved or renamed – download a fresh template and fill that in.")
                continue
            vals = dict(zip(keys, values))
            typed = any(not _blank(v) for v in values[FILLED_FROM:])
            try:
                d = _as_date(vals["date"], f"Row {i} Date")
            except ApiError as e:
                if typed:
                    out.append({"excel_row": i, "date": None, "values": vals, "error": e.message})
                continue
            if d:
                current = d
            if not typed:
                continue
            out.append({"excel_row": i, "date": d or current, "values": vals,
                        "error": None if (d or current) else "Type the date of this row"})
        return out
    finally:
        wb.close()


# =========================================================================== check / save (DSR)
class _Projects:
    """Project codes -> the administrator's projects (only projects assigned on the Users page)."""

    def __init__(self, malls):
        self.by_code = {m.code.strip().lower(): m for m in malls}
        self.names = {m.code.strip().lower(): m.code for m in malls}

    def get(self, code):
        code = _text(code)
        if not code:
            raise ApiError("Type the project code")
        m = self.by_code.get(code.lower())
        if m is None:
            raise ApiError(f"Unknown project code '{code}' (or the project is not assigned to you on the Users page)"
                           + _suggest(code, {k.replace(" ", ""): v for k, v in self.names.items()}))
        return m


def _item(row, status, message, project="", d=None, rows=None, **extra):
    rows = rows or [row["excel_row"]]
    return {"key": f"{project}-{d}-{rows[0]}", "project": project, "date": d.isoformat() if d else None,
            "rows": _rows_label(rows), "first_row": min(rows), "status": status, "message": message, **extra}


def _dsr_groups(kind, rows, projects):
    """Validate rows one by one and group them by project + date. -> (groups, row_errors)."""
    from .routes import forms as F
    groups, errors, configs = {}, [], {}
    t = today()
    for row in rows:
        vals, d = row["values"], row["date"]
        code = _text(vals.get("project"))
        try:
            if row["error"]:
                raise ApiError(row["error"])
            m = projects.get(code)
            code = m.code
            if d > t:
                raise ApiError(f"{d:%d %b %Y} is in the future")
            if kind == "footfall":
                if not m.has_footfall:
                    raise ApiError(f"Footfall & parking is not kept for {m.code} ({m.segment or 'no segment'} projects have "
                                   "only manpower and equipment) – remove this row")
                key = (m.id, d)
                if key in groups:
                    raise ApiError(f"{m.code} {d:%d %b %Y} is already filled in row {groups[key]['rows'][0]}")
                groups[key] = {"mall": m, "date": d, "rows": [row["excel_row"]],
                               "payload": {**{k: _num(vals.get(k)) for k, *_ in COLUMNS["footfall"][3:-1]},
                                           "anomaly_note": _text(vals.get("anomaly_note"))}}
                continue
            if kind == "manpower":
                cfg = configs.get(m.id)
                if cfg is None:
                    cfg = configs[m.id] = _name_index(F.mall_post_config(m.id))
                ident = _find(cfg, vals.get("service"), vals.get("post"), m.code, "Service", "Post", "post")
                entry = {"post_id": ident, **{k: _num(vals.get(k)) for k in ("g", "a", "b", "c", "absent", "actual")}}
            else:
                cfg = configs.get(m.id)
                if cfg is None:
                    cfg = configs[m.id] = _name_index(F.mall_equipment_config(m.id))
                ident = _find(cfg, vals.get("system"), vals.get("equipment"), m.code, "System", "Equipment", "equipment")
                total = _num(vals.get("total_nos"))
                entry = {"item_id": ident, "total_nos": total if total != "" else cfg["total"][ident],
                         "serviceable": _num(vals.get("serviceable")), "unserviceable": _num(vals.get("unserviceable")),
                         "us_from": _iso(_as_date(vals.get("us_from"), "U/S from")),
                         "target_date": _iso(_as_date(vals.get("target_date"), "Target date")),
                         "remarks": _text(vals.get("remarks"))}
            grp = groups.setdefault((m.id, d), {"mall": m, "date": d, "rows": [], "payload": {"rows": []}, "seen": {}})
            if ident in grp["seen"]:
                raise ApiError(f"{cfg['label'][ident]} for {m.code} on {d:%d %b %Y} is already in row {grp['seen'][ident]}")
            grp["seen"][ident] = row["excel_row"]
            grp["rows"].append(row["excel_row"])
            grp["payload"]["rows"].append(entry)
        except ApiError as e:
            errors.append(_item(row, "error", e.message, code, d))
    return groups, errors


def _iso(d):
    return d.isoformat() if d else None


def _name_index(config):
    """{id: (qty, item, category)} -> lookups by (category, name) and by name alone (normalised)."""
    pair, by_name, label, total = {}, {}, {}, {}
    for ident, (qty, item, cat) in config.items():
        pair[(_norm_system(cat.name), _norm(item.name))] = ident
        by_name.setdefault(_norm(item.name), []).append(ident)
        label[ident] = f"{cat.name} / {item.name}"
        total[ident] = qty
    return {"pair": pair, "by_name": by_name, "label": label, "total": total,
            "names": {_norm(item.name): item.name for _q, item, _c in config.values()}}


def _find(cfg, group_name, name, code, group_word, word, noun):
    name_t, group_t = _text(name), _text(group_name)
    if not name_t:
        raise ApiError(f"Type the {word}")
    if group_t:
        ident = cfg["pair"].get((_norm_system(group_t), _norm(name_t)))
        if ident:
            return ident
        if _norm(name_t) in cfg["by_name"]:
            raise ApiError(f"{word} '{name_t}' is not under {group_word} '{group_t}' at {code}")
    ids = cfg["by_name"].get(_norm(name_t), [])
    if len(ids) == 1:
        return ids[0]
    if len(ids) > 1:
        raise ApiError(f"'{name_t}' is under several {group_word.lower()}s at {code} – fill the {group_word} column")
    raise ApiError(f"{word} '{name_t}' is not set up for {code} (Masters → Project configuration)" + _suggest(name_t, cfg["names"]))


def _existing(kind, mall_id, d):
    from .models import REPORT_MODELS
    M = REPORT_MODELS[kind]
    return db_session.scalar(select(M).where(M.mall_id == mall_id, M.report_date == d))


def _apply(kind, grp):
    from .routes import forms as F
    m, d = grp["mall"], grp["date"]
    if kind == "footfall":
        F._apply_footfall(m, d, grp["payload"])
    elif kind == "manpower":
        F._apply_manpower(m, d, grp["payload"], F.mall_post_config(m.id))
    else:
        F._apply_equipment(m, d, grp["payload"], F.mall_equipment_config(m.id))


def dsr_run(kind, rows, malls, save=False):
    """Check (save=False: everything rolled back) or save the DSR rows. -> preview dict."""
    projects = _Projects(malls)
    groups, items = _dsr_groups(kind, rows, projects)
    to_save = []
    try:
        for grp in sorted(groups.values(), key=lambda x: (x["date"], x["mall"].code)):
            m, d, code = grp["mall"], grp["date"], grp["mall"].code
            rep = _existing(kind, m.id, d)
            if rep is not None:
                items.append(_item(None, "skipped", f"Already saved by {rep.updated_by_name or 'another user'} – left as it is",
                                   code, d, grp["rows"]))
                continue
            try:
                db_session.flush()
            except Exception:  # noqa: BLE001 - leftovers of a failed group: start clean
                db_session.rollback()
            try:
                _apply(kind, grp)
            except ApiError as e:
                db_session.rollback()
                items.append(_item(None, "error", e.message, code, d, grp["rows"]))
                continue
            n = len(grp["rows"])
            what = "New day" if kind == "footfall" else (f"New day – {n} post{'s' if n > 1 else ''}" if kind == "manpower"
                                                          else f"New day – {n} equipment row{'s' if n > 1 else ''}")
            items.append(_item(None, "new", what, code, d, grp["rows"]))
            to_save.append(grp)
        errors = sum(1 for i in items if i["status"] == "error")
        if save:
            if errors or not to_save:
                db_session.rollback()
                raise ApiError(f"{errors} row(s) have mistakes – nothing was saved. Fix them and upload the file again." if errors
                               else "Nothing to save – every day in the file is already saved or empty")
            from .audit import audit
            audit("past_data_uploaded", f"{KINDS[kind]}: {len(to_save)} day(s) uploaded from the past data template",
                  entity=kind, details={"days": len(to_save), "projects": sorted({g_["mall"].code for g_ in to_save}),
                                        "from": min(g_["date"] for g_ in to_save).isoformat(),
                                        "to": max(g_["date"] for g_ in to_save).isoformat(), "source": "excel_past_data"})
            db_session.commit()
    finally:
        if not save:
            db_session.rollback()
    return _summary(kind, items)


def _summary(kind, items, **extra):
    items.sort(key=lambda i: (i["status"] != "error", i["first_row"]))
    counts = {}
    for i in items:
        counts[i["status"]] = counts.get(i["status"], 0) + 1
    return {"kind": kind, "counts": counts, "errors": counts.get("error", 0), "items": items, **extra}


# =========================================================================== check / save (PPM)
def _photo_matcher(names):
    """names: relative paths of the photos chosen in the browser (e.g. 'PPM/April/DG1.jpg')."""
    by_base = {}
    for n in names:
        by_base.setdefault(n.replace("\\", "/").split("/")[-1].lower(), []).append(n)

    def match(path):
        parts = [p for p in str(path).replace("\\", "/").lower().split("/") if p]
        if not parts:
            return None
        cands = by_base.get(parts[-1], [])
        k = 2
        while len(cands) > 1 and k <= len(parts):
            tail = parts[-k:]
            cands = [c for c in cands if [p for p in c.replace("\\", "/").lower().split("/") if p][-k:] == tail]
            k += 1
        if len(cands) > 1:
            raise ApiError(f"Several photos named '{parts[-1]}' are in the chosen folder – write more of the path")
        return cands[0] if cands else None
    return match


_FREQ_BY_TEXT = {**{_norm(v): k for k, v in FREQ_LABELS.items()}, **{_norm(k): k for k in FREQ_LABELS},
                 "w": "weekly", "m": "monthly", "q": "quarterly", "h": "half_yearly", "y": "yearly", "halfyear": "half_yearly"}


class _MallPpm:
    """One project's assets, schedules, plans and stored jobs (loaded once per upload)."""

    def __init__(self, mall):
        from .ppm import load_plans
        self.mall = mall
        assets = list(db_session.scalars(select(Asset).where(Asset.mall_id == mall.id, Asset.is_active)))
        self.by_name = {}
        for a in assets:
            self.by_name.setdefault(_norm(a.name), []).append(a)
        self.names = {_norm(a.name): a.name for a in assets}
        self.scheds = {}
        for s in db_session.scalars(select(PPMSchedule).where(PPMSchedule.asset_id.in_([a.id for a in assets] or [0]),
                                                              PPMSchedule.is_active)):
            self.scheds.setdefault(s.asset_id, []).append(s)
        ids = [s.id for ss in self.scheds.values() for s in ss]
        self.plans = load_plans(ids, mall_ids=[mall.id])
        self.tasks = {}
        if ids:
            for t in db_session.scalars(select(MaintenanceTask).where(MaintenanceTask.schedule_id.in_(ids))):
                self.tasks[(t.schedule_id, t.due_date)] = t


def ppm_run(rows, malls, photo_names, save_rows=None, files=None):
    """Check every row; with save_rows (a set of Excel rows) complete those jobs. -> preview dict."""
    from .ppm import occurrences, period_of
    projects = _Projects(malls)
    match = _photo_matcher(photo_names or [])
    t0 = today()
    loaded, used, items, plan = {}, {}, [], []
    for row in rows:
        vals, d = row["values"], row["date"]
        code = _text(vals.get("project"))
        try:
            if row["error"]:
                raise ApiError(row["error"])
            m = projects.get(code)
            code = m.code
            if d > t0:
                raise ApiError(f"{d:%d %b %Y} is in the future")
            mp = loaded.get(m.id) or loaded.setdefault(m.id, _MallPpm(m))
            name = _text(vals.get("equipment"))
            if not name:
                raise ApiError("Type the equipment (as on the year planner, e.g. DG #1)")
            assets = mp.by_name.get(_norm(name), [])
            system = _text(vals.get("system"))
            if system and assets:
                assets = [a for a in assets if _norm_system(a.item.category.name) == _norm_system(system)] or None
                if assets is None:
                    raise ApiError(f"'{name}' at {m.code} is not under the system '{system}'")
            if not assets:
                raise ApiError(f"Equipment '{name}' is not at {m.code}" + _suggest(name, mp.names))
            if len(assets) > 1:
                raise ApiError(f"Several equipment are called '{name}' at {m.code} – fill the System column")
            asset = assets[0]
            ftext = _text(vals.get("frequency"))
            freq = None
            if ftext:
                freq = _FREQ_BY_TEXT.get(_norm(ftext))
                if not freq:
                    raise ApiError(f"Unknown frequency '{ftext}' – use Weekly, Monthly, Quarterly, Half-yearly or Yearly")
            scheds = [s for s in mp.scheds.get(asset.id, []) if not freq or s.frequency == freq]
            if not scheds:
                raise ApiError(f"{asset.name} has no active {FREQ_LABELS.get(freq, '') + ' ' if freq else ''}PPM schedule "
                               "(Maintenance → PPM schedules)")
            # the job of the same period as the date (planned week / week / month / quarter / half-year / year)
            open_, closed = [], []
            for s in scheds:
                ps_p, pe_p = period_of(s.frequency, d)
                for ps, due in occurrences(s, ps_p - timedelta(days=7), pe_p + timedelta(days=7), mp.plans):
                    if not (ps_p <= ps <= pe_p) or due < s.start_date:
                        continue
                    t = mp.tasks.get((s.id, due))
                    (closed if t is not None and t.status in ("done", "cancelled") else open_).append((s, ps, due, t))
            if not open_:
                if closed:
                    s, ps, due, t = closed[0]
                    word = "done" if t.status == "done" else "skipped"
                    items.append(_item(row, "skipped", f"{FREQ_LABELS[s.frequency]} job due {due:%d %b %Y} is already {word}"
                                       + (f" ({t.done_date:%d %b %Y})" if t.done_date else "") + " – left as it is",
                                       code, d, equipment=asset.name))
                    continue
                fl = FREQ_LABELS.get(freq) or " / ".join(sorted({FREQ_LABELS[s.frequency] for s in scheds}))
                raise ApiError(f"No {fl} PPM job of {asset.name} falls in the same period as {d:%d %b %Y}")
            if len({s.id for s, *_ in open_}) > 1:
                raise ApiError(f"{asset.name} has several PPM schedules open then ("
                               + ", ".join(sorted({FREQ_LABELS[s.frequency] for s, *_ in open_})) + ") – fill the Frequency column")
            s, ps, due, t = sorted(open_, key=lambda x: x[2])[0]
            if ps > t0:
                raise ApiError(f"The job's planned week ({ps:%d %b %Y}) has not started yet")
            key = (s.id, due)
            if key in used:
                raise ApiError(f"Row {used[key]} already records this {FREQ_LABELS[s.frequency].lower()} job (due {due:%d %b %Y})")
            performed_by = _text(vals.get("performed_by"))[:128]
            if not performed_by:
                raise ApiError("Type who performed the service (technician / vendor) in Performed by")
            rtext = _text(vals.get("result"))
            result = RESULTS.get(_norm(rtext), None) if rtext else "ok"
            if result is None:
                raise ApiError(f"Result '{rtext}' – use OK, Issue found or Partial")
            photos = []
            for i in range(1, MAX_PHOTOS + 1):
                p = _text(vals.get(f"photo{i}"))
                if not p:
                    continue
                found = match(p)
                if not found:
                    raise ApiError(f"Photo {i} '{p}' is not in the chosen photos folder"
                                   + ("" if photo_names else " – choose the folder that holds the photos"))
                if not re.search(r"\.(jpe?g|png|webp)$", found, re.I):
                    raise ApiError(f"Photo {i} '{p}': only JPEG, PNG or WEBP photos are allowed")
                photos.append(found)
            used[key] = row["excel_row"]
            items.append(_item(row, "new", f"{FREQ_LABELS[s.frequency]} job due {due:%d %b %Y} → done on {d:%d %b %Y}"
                               + (f" · {len(photos)} photo{'s' if len(photos) > 1 else ''}" if photos else ""),
                               code, d, equipment=asset.name, photos=photos))
            plan.append({"row": row["excel_row"], "schedule": s, "ps": ps, "due": due, "task": t, "date": d,
                         "performed_by": performed_by, "result": result, "remarks": _text(vals.get("remarks"))[:4000],
                         "photos": photos})
        except ApiError as e:
            items.append(_item(row, "error", e.message, code, d, equipment=_text(vals.get("equipment"))))
    out = _summary("ppm", items, plan=[{"row": p["row"], "photos": p["photos"]} for p in plan])
    if save_rows is not None:
        out["saved"] = _ppm_save(plan, out["errors"], save_rows, files or {})
    return out


def _ppm_save(plan, errors, save_rows, files):
    """Complete the planned jobs of the rows in save_rows (one batch), with their photos. -> jobs saved."""
    from werkzeug.datastructures import FileStorage
    from .audit import audit
    from .routes.maintenance import _store_photos
    from .models import Mall, utcnow
    if errors:
        raise ApiError(f"{errors} row(s) have mistakes – nothing was saved. Fix them and upload the file again.")
    batch = [p for p in plan if p["row"] in save_rows]
    if not batch:
        return 0
    missing = sorted({n for p in batch for n in p["photos"] if n not in files})
    if missing:
        raise ApiError(f"Photo '{missing[0]}' was not sent – choose the photos folder again")
    written = []
    mall_of = {m.id: m for m in db_session.scalars(select(Mall).where(Mall.id.in_({p["schedule"].asset.mall_id for p in batch})))}
    try:
        for p in batch:
            s, t = p["schedule"], p["task"]
            if t is None:
                t = MaintenanceTask(mall_id=s.asset.mall_id, asset_id=s.asset_id, schedule_id=s.id, kind="ppm",
                                    frequency=s.frequency, title=s.display_title, period_start=p["ps"], due_date=p["due"],
                                    assigned_user_id=s.assigned_user_id, created_by_id=g.user.id,
                                    created_by_name=g.user.display_name)
                db_session.add(t)
                db_session.flush()
            streams = [FileStorage(io.BytesIO(files[n]), filename=n.replace("\\", "/").split("/")[-1]) for n in p["photos"]]
            written += _store_photos(t, streams)
            t.status, t.done_date, t.performed_by, t.result, t.remarks = "done", p["date"], p["performed_by"], p["result"], p["remarks"]
            t.completed_by_id, t.completed_by_name, t.completed_at = g.user.id, g.user.display_name, utcnow()
            audit("maintenance_completed", f"{t.title} completed for {t.asset.name} (due {p['due'].isoformat()}) – past data upload",
                  entity="maintenance", entity_id=t.id, mall=mall_of.get(s.asset.mall_id),
                  details={"result": p["result"], "done_date": p["date"].isoformat(), "photos": len(t.photos),
                           "source": "excel_past_data", "excel_row": p["row"]})
        db_session.commit()
    except Exception:
        db_session.rollback()
        for w in written:
            w.unlink(missing_ok=True)
        raise
    return len(batch)
