"""Daily entry as an Excel sheet: download the sheet for the dates ticked in Daily entry, fill it in Excel,
upload it back. The upload is checked first (a preview per date: new / will replace / unchanged / empty /
locked / error) and then saved in one go through the very same save code as the screen - same rights,
back-dating window, checks (e.g. G + A + B + C + Abs = Actual MP), version check and audit log.

Layouts (one visible sheet + a hidden "_meta" sheet that says which form and project the file is for):
  footfall  : one row per date        - Date | Mall FF | INOX FF | 2W No's | 2W Collection | 2W Free | 4W ... | Note
  manpower  : one row per post        - Service | Post | MP, then per date: G | A | B | C | Abs | Planned | Actual
  equipment : one row per equipment   - Category | Equipment, then per date: Total | S | U/S | U/S from | Target | Remarks
Yellow boxes are typed; grey ones are for information only and ignored on upload. Hidden row 3 holds the
dates of the blocks, hidden column A the post / equipment ids.
"""
import io
from datetime import date, datetime

from flask import g
from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from .db import db_session
from .models import (FOOTFALL_FIELDS, AuditLog, EquipmentReport, FootfallReport, ManpowerReport, iso)
from .utils import ApiError, edit_state

MARK = "fm-entry-sheet"
TITLE = {"footfall": "Footfall & parking", "manpower": "Outsourced manpower", "equipment": "Equipment status"}
FF_COLS = [("mall_ff", "Mall footfall"), ("inox_ff", "INOX footfall"), ("tw_nos", "2W No's"),
           ("tw_collection", "2W Collection (₹)"), ("tw_free", "2W Free"), ("fw_nos", "4W No's"),
           ("fw_collection", "4W Collection (₹)"), ("fw_free", "4W Free")]
MP_KEYS = [("g", "G"), ("a", "A"), ("b", "B"), ("c", "C"), ("absent", "Abs"), ("planned", "Planned"), ("actual", "Actual")]
EQ_KEYS = [("total_nos", "Total No's"), ("serviceable", "S"), ("unserviceable", "U/S"), ("us_from", "U/S from"),
           ("target_date", "Target date"), ("remarks", "Remarks")]
MP_FIRST, EQ_FIRST, HEAD, FIRST_ROW = 5, 4, 5, 6   # first block column, header row, first data row

NAVY = PatternFill("solid", fgColor="1F3A68")
SUB = PatternFill("solid", fgColor="DCE6F2")
TYPE = PatternFill("solid", fgColor="FFF7D6")     # typed boxes
INFO = PatternFill("solid", fgColor="EEF1F5")     # information only
WHITE_B = Font(bold=True, color="FFFFFF")
BOLD = Font(bold=True)
THIN = Side(style="thin", color="C9D2DE")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)


def _short(d):
    return f"{d:%a} {d.day} {d:%b %Y}"


# =========================================================================== download
def build(form: str, mall, days: list) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = TITLE[form][:31].replace("&", "and")
    span = _short(days[0]) + ("" if len(days) == 1 else f" – {_short(days[-1])}")
    ws["A1"] = f"{mall.name} ({mall.code}) – {TITLE[form]} – {span}"
    ws["A1"].font = Font(bold=True, size=13)
    ws["A2"] = ("Type in the yellow boxes only (grey ones are for information). Do not add, remove or move rows or "
                "columns. Then upload this file in Daily entry → " + TITLE[form] + " → Upload sheet.")
    ws["A2"].font = Font(italic=True, color="555555")
    {"footfall": _build_footfall, "manpower": _build_manpower, "equipment": _build_equipment}[form](ws, mall, days)
    meta = wb.create_sheet("_meta")
    for i, v in enumerate([MARK, form, mall.id, mall.code, ",".join(d.isoformat() for d in days)], 1):
        meta.cell(row=i, column=1, value=v)
    meta.sheet_state = "veryHidden"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _head(ws, row, col, text, fill=NAVY, font=WHITE_B, span=1):
    c = ws.cell(row=row, column=col, value=text)
    c.fill, c.font, c.alignment, c.border = fill, font, CENTER, BOX
    if span > 1:
        ws.merge_cells(start_row=row, start_column=col, end_row=row, end_column=col + span - 1)
    return c


def _put(ws, row, col, value, typed, fmt=None):
    c = ws.cell(row=row, column=col, value=value)
    c.fill, c.border = (TYPE if typed else INFO), BOX
    if fmt:
        c.number_format = fmt
    return c


def _build_footfall(ws, mall, days):
    reports = {r.report_date: r for r in db_session.scalars(select(FootfallReport).where(
        FootfallReport.mall_id == mall.id, FootfallReport.report_date.in_(days)))}
    _head(ws, HEAD, 1, "Date")
    for j, (_, label) in enumerate(FF_COLS, 2):
        _head(ws, HEAD, j, label)
    _head(ws, HEAD, len(FF_COLS) + 2, "Anomaly note")
    for i, d in enumerate(days):
        r, row = reports.get(d), FIRST_ROW + i
        _put(ws, row, 1, d, False, "ddd dd-mm-yyyy").font = BOLD
        for j, (k, _) in enumerate(FF_COLS, 2):
            _put(ws, row, j, getattr(r, k) if r else None, True, "#,##0.00" if "collection" in k else "#,##0")
        _put(ws, row, len(FF_COLS) + 2, r.anomaly_note if r else None, True)
    ws.column_dimensions["A"].width = 17
    for j in range(2, len(FF_COLS) + 2):
        ws.column_dimensions[get_column_letter(j)].width = 14
    ws.column_dimensions[get_column_letter(len(FF_COLS) + 2)].width = 44
    ws.freeze_panes = ws.cell(row=FIRST_ROW, column=2)


def _date_row(ws, days, first, width):
    """Hidden row 3: the ISO date of each block (read back on upload), and the visible date headers."""
    for i, d in enumerate(days):
        col = first + i * width
        ws.cell(row=3, column=col, value=d.isoformat())
        _head(ws, HEAD - 1, col, _short(d), span=width)
    ws.row_dimensions[3].hidden = True


def _build_manpower(ws, mall, days):
    from .routes.forms import mall_post_config
    config = mall_post_config(mall.id)
    reports = {r.report_date: r for r in db_session.scalars(
        select(ManpowerReport).options(selectinload(ManpowerReport.entries))
        .where(ManpowerReport.mall_id == mall.id, ManpowerReport.report_date.in_(days)))}
    rows = {pid: (post, cat, planned) for pid, (planned, post, cat) in config.items()}
    for r in reports.values():
        for e in r.entries:
            rows.setdefault(e.post_id, (e.post, e.post.category, e.planned_mp))
    order = sorted(rows.items(), key=lambda kv: (kv[1][1].sort_order, kv[1][1].name.lower(),
                                                 kv[1][0].sort_order, kv[1][0].name.lower()))
    w = len(MP_KEYS)
    for col, label in ((1, "id"), (2, "Service"), (3, "Post"), (4, "MP (master)")):
        _head(ws, HEAD, col, label)
    _date_row(ws, days, MP_FIRST, w)
    for i in range(len(days)):
        for j, (k, label) in enumerate(MP_KEYS):
            _head(ws, HEAD, MP_FIRST + i * w + j, label, fill=SUB if k not in ("planned", "actual") else NAVY,
                  font=BOLD if k not in ("planned", "actual") else WHITE_B)
    for n, (pid, (post, cat, planned)) in enumerate(order):
        row = FIRST_ROW + n
        ws.cell(row=row, column=1, value=pid)
        _put(ws, row, 2, cat.name, False)
        _put(ws, row, 3, post.name, False).font = BOLD
        _put(ws, row, 4, config[pid][0] if pid in config else planned, False)
        for i, d in enumerate(days):
            e = next((x for x in reports[d].entries if x.post_id == pid), None) if d in reports else None
            base = MP_FIRST + i * w
            vals = {"g": e.shift_g, "a": e.shift_a, "b": e.shift_b, "c": e.shift_c, "absent": e.absent,
                    "planned": e.planned_mp, "actual": e.actual} if e else \
                {"planned": config[pid][0] if pid in config else None}
            for j, (k, _) in enumerate(MP_KEYS):
                _put(ws, row, base + j, vals.get(k), k != "planned")
    ws.column_dimensions["A"].hidden = True
    ws.column_dimensions["B"].width, ws.column_dimensions["C"].width, ws.column_dimensions["D"].width = 18, 28, 9
    for i in range(len(days) * w):
        ws.column_dimensions[get_column_letter(MP_FIRST + i)].width = 7.5
    ws.freeze_panes = ws.cell(row=FIRST_ROW, column=MP_FIRST)


def _build_equipment(ws, mall, days):
    from .routes.forms import mall_equipment_config
    config = mall_equipment_config(mall.id)
    reports = {r.report_date: r for r in db_session.scalars(
        select(EquipmentReport).options(selectinload(EquipmentReport.entries))
        .where(EquipmentReport.mall_id == mall.id, EquipmentReport.report_date.in_(days)))}
    rows = {iid: (item, cat) for iid, (_, item, cat) in config.items()}
    for r in reports.values():
        for e in r.entries:
            rows.setdefault(e.item_id, (e.item, e.item.category))
    order = sorted(rows.items(), key=lambda kv: (kv[1][1].sort_order, kv[1][1].name.lower(),
                                                 kv[1][0].sort_order, kv[1][0].name.lower()))
    w = len(EQ_KEYS)
    for col, label in ((1, "id"), (2, "Category"), (3, "Equipment")):
        _head(ws, HEAD, col, label)
    _date_row(ws, days, EQ_FIRST, w)
    for i in range(len(days)):
        for j, (_, label) in enumerate(EQ_KEYS):
            _head(ws, HEAD, EQ_FIRST + i * w + j, label, fill=SUB, font=BOLD)
    for n, (iid, (item, cat)) in enumerate(order):
        row = FIRST_ROW + n
        ws.cell(row=row, column=1, value=iid)
        _put(ws, row, 2, cat.name, False)
        _put(ws, row, 3, item.name, False).font = BOLD
        for i, d in enumerate(days):
            e = next((x for x in reports[d].entries if x.item_id == iid), None) if d in reports else None
            base = EQ_FIRST + i * w
            open_ = iid in config or e is not None   # equipment not at the project that day: NA
            vals = {"total_nos": e.total_nos, "serviceable": e.serviceable, "unserviceable": e.unserviceable,
                    "us_from": e.us_from, "target_date": e.target_date, "remarks": e.remarks or None} if e else \
                {"total_nos": config[iid][0] if iid in config else "NA"}
            for j, (k, _) in enumerate(EQ_KEYS):
                _put(ws, row, base + j, vals.get(k), open_, "dd-mm-yyyy" if k in ("us_from", "target_date") else None)
    ws.column_dimensions["A"].hidden = True
    ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 20, 28
    for i in range(len(days)):
        for j, (k, _) in enumerate(EQ_KEYS):
            ws.column_dimensions[get_column_letter(EQ_FIRST + i * w + j)].width = \
                {"remarks": 28, "us_from": 12, "target_date": 12}.get(k, 8)
    ws.freeze_panes = ws.cell(row=FIRST_ROW, column=EQ_FIRST)


# =========================================================================== upload
def _blank(v):
    return v is None or (isinstance(v, str) and not v.strip())


def _num(v):
    """A typed number as the save code expects it ('' for blank; '1,234' → '1234')."""
    if _blank(v):
        return ""
    if isinstance(v, str):
        return v.strip().replace(",", "").replace("₹", "")
    return v


def _date(v, what):
    if _blank(v):
        return None
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%m-%y", "%d/%m/%y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            pass
    raise ApiError(f"{what}: '{s}' is not a date (use dd-mm-yyyy)")


def _text(v):
    return "" if _blank(v) else str(v).strip()


def read(form: str, mall, file) -> list:
    """Parse an uploaded sheet → [{"date": date, "payload": dict | None (empty day)}] in date order."""
    try:
        wb = load_workbook(file, data_only=True)
    except Exception:  # noqa: BLE001 - any unreadable file
        raise ApiError("This is not an Excel (.xlsx) file. Download the sheet from this page, fill it and upload it back.")
    if "_meta" not in wb.sheetnames or wb["_meta"]["A1"].value != MARK:
        raise ApiError("This file is not a Daily entry sheet. Use 'Download sheet' on this page, fill it in and upload it back.")
    meta = wb["_meta"]
    if meta["A2"].value != form:
        raise ApiError(f"This is a {TITLE.get(meta['A2'].value, meta['A2'].value)} sheet – upload it on that page.")
    if str(meta["A3"].value) != str(mall.id):
        raise ApiError(f"This sheet is for project {meta['A4'].value}. Switch to {meta['A4'].value} first, "
                       f"or download the sheet for {mall.code}.")
    ws = next(s for s in wb.worksheets if s.title != "_meta")
    return {"footfall": _read_footfall, "manpower": _read_manpower, "equipment": _read_equipment}[form](ws)


def _read_footfall(ws):
    out = []
    for row in range(FIRST_ROW, ws.max_row + 1):
        raw = ws.cell(row=row, column=1).value
        if _blank(raw):
            continue
        d = date.fromisoformat(_date(raw, f"Row {row} date"))
        vals = {k: ws.cell(row=row, column=j).value for j, (k, _) in enumerate(FF_COLS, 2)}
        note = _text(ws.cell(row=row, column=len(FF_COLS) + 2).value)
        if all(_blank(v) for v in vals.values()) and not note:
            out.append({"date": d, "payload": None})
            continue
        out.append({"date": d, "payload": {**{k: _num(v) for k, v in vals.items()}, "anomaly_note": note}})
    return out


def _block_dates(ws, first, width):
    out, col = [], first
    while not _blank(ws.cell(row=3, column=col).value):
        out.append((col, date.fromisoformat(_date(ws.cell(row=3, column=col).value, "Date row"))))
        col += width
    if not out:
        raise ApiError("The dates row of this sheet is missing – download a fresh sheet and fill that in.")
    return out


def _ids(ws):
    rows = []
    for row in range(FIRST_ROW, ws.max_row + 1):
        v = ws.cell(row=row, column=1).value
        if _blank(v):
            continue
        try:
            rows.append((row, int(v)))
        except (TypeError, ValueError):
            raise ApiError(f"Row {row}: the hidden id column was changed – download a fresh sheet.")
    return rows


def _read_manpower(ws):
    keys = [k for k, _ in MP_KEYS]
    out = []
    for col, d in _block_dates(ws, MP_FIRST, len(MP_KEYS)):
        if [ws.cell(row=HEAD, column=col + j).value for j in range(len(MP_KEYS))] != [l for _, l in MP_KEYS]:
            raise ApiError(f"{_short(d)}: the columns were moved – download a fresh sheet and fill that in.")
        rows, typed = [], False
        for row, pid in _ids(ws):
            cell = {k: ws.cell(row=row, column=col + j).value for j, k in enumerate(keys)}
            typed = typed or any(not _blank(cell[k]) for k in keys if k != "planned")
            rows.append({"post_id": pid, **{k: _num(cell[k]) for k in keys if k != "planned"}})
        out.append({"date": d, "payload": {"rows": rows} if typed else None})
    return out


def _read_equipment(ws):
    keys = [k for k, _ in EQ_KEYS]
    out = []
    for col, d in _block_dates(ws, EQ_FIRST, len(EQ_KEYS)):
        if [ws.cell(row=HEAD, column=col + j).value for j in range(len(EQ_KEYS))] != [l for _, l in EQ_KEYS]:
            raise ApiError(f"{_short(d)}: the columns were moved – download a fresh sheet and fill that in.")
        rows, typed = [], False
        for row, iid in _ids(ws):
            cell = {k: ws.cell(row=row, column=col + j).value for j, k in enumerate(keys)}
            if _text(cell["total_nos"]).upper() == "NA":   # not at the project that day
                continue
            filled = any(not _blank(cell[k]) for k in keys if k != "total_nos")
            typed = typed or filled
            name = ws.cell(row=row, column=3).value or f"#{iid}"
            rows.append({"item_id": iid, "total_nos": _num(cell["total_nos"]), "serviceable": _num(cell["serviceable"]),
                         "unserviceable": _num(cell["unserviceable"]),
                         "us_from": _date(cell["us_from"], f"{name} U/S from"),
                         "target_date": _date(cell["target_date"], f"{name} target date"),
                         "remarks": _text(cell["remarks"])})
        out.append({"date": d, "payload": {"rows": rows} if typed else None})
    return out


# =========================================================================== check / save
def _report(form, mall_id, d):
    from .models import REPORT_MODELS
    M = REPORT_MODELS[form]
    return db_session.scalar(select(M).where(M.mall_id == mall_id, M.report_date == d))


def _apply(form, mall, d, payload):
    from .routes import forms as F
    if form == "footfall":
        F._apply_footfall(mall, d, payload)
        return
    config = F.mall_post_config(mall.id) if form == "manpower" else F.mall_equipment_config(mall.id)
    key, rep = ("post_id", "item_id")[form == "equipment"], _report(form, mall.id, d)
    have = {getattr(e, key) for e in rep.entries} if rep else set()
    # rows of posts / equipment no longer at the project that this day never had: left out unless typed in
    rows = [r for r in payload["rows"] if r[key] in config or r[key] in have
            or any(not _blank(v) for k, v in r.items() if k not in (key, "total_nos"))]
    if form == "manpower":
        F._apply_manpower(mall, d, {**payload, "rows": rows}, config)
    else:
        F._apply_equipment(mall, d, {**payload, "rows": rows}, config)


def check(form: str, mall, items: list) -> list:
    """Preview: what saving the sheet would do for each date. Nothing is kept (rolled back)."""
    out = []
    try:
        for it in items:
            d, payload = it["date"], it["payload"]
            rep = _report(form, mall.id, d)
            row = {"date": d.isoformat(), "version": rep.version if rep else None,
                   "saved_by": rep.updated_by_name if rep else "", "saved_at": iso(rep.updated_at) if rep else None}
            if payload is None:
                out.append({**row, "status": "empty", "message": "Nothing typed – not saved"})
                continue
            ok, reason = edit_state(g.user, form, d)
            if not ok:
                out.append({**row, "status": "locked", "message": reason})
                continue
            try:
                db_session.flush()  # earlier dates' audit rows leave the pending list, so only this date's count
            except Exception:  # noqa: BLE001 - leftovers of a date that failed: start clean
                db_session.rollback()
            try:
                _apply(form, mall, d, {**payload, "version": row["version"]})
            except ApiError as e:
                out.append({**row, "status": "error", "message": e.message})
                continue
            except Exception:  # noqa: BLE001 - e.g. a database check; the dates before keep their result
                db_session.rollback()
                out.append({**row, "status": "error", "message": "This date could not be checked – check its figures"})
                continue
            changed = any(isinstance(o, AuditLog) for o in db_session.new)  # an audit entry = a real change
            if rep is None:
                out.append({**row, "status": "new", "message": "New entry"})
            elif changed:
                out.append({**row, "status": "replace",
                            "message": f"Replaces the entry saved by {rep.updated_by_name or 'another user'}"})
            else:
                out.append({**row, "status": "unchanged", "message": "Same as saved – nothing to change"})
    finally:
        db_session.rollback()
    return out


def save(form: str, mall, items: list, versions: dict) -> list:
    """Save the dates confirmed in the preview (all-or-nothing), with the versions the preview saw."""
    saved = []
    for it in items:
        key = it["date"].isoformat()
        if key not in versions or it["payload"] is None:
            continue
        try:
            _apply(form, mall, it["date"], {**it["payload"], "version": versions[key]})
        except ApiError as e:
            db_session.rollback()
            raise ApiError(f"{it['date']:%a %d %b}: {e.message}", e.status, **e.extra)
        saved.append(key)
    if not saved:
        raise ApiError("Nothing to save")
    db_session.commit()
    return saved
