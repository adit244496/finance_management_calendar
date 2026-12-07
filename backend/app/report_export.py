"""Consolidated multi-project DSR reports (Excel workbook + HTML email summary).

The workbook mirrors the organisation's "Sample DSR" layout:
  DSR-Equipment : equipment rows x projects (Total NO's / S / U/S / U/S Frm), grouped by segment
  DSR PARKING   : date x project rows with footfall, 2W / 4W, totals, ratios and anomaly note
  DSR OSMP      : post rows x projects (G / A / B / C / Abs) - actual for one day, daily average for a period
  PPM           : (optional) AMC / PPM maintenance status per project + overdue job list
"""
import html
import io
from collections import OrderedDict
from datetime import date, timedelta

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from sqlalchemy import and_, func, select
from sqlalchemy.orm import selectinload

from .db import db_session
from .models import (SEGMENTS, EquipmentReport, FootfallReport, Mall, ManpowerReport, footfall_metrics)
from .ppm import collect_tasks
from .utils import natural_key, today

REPORT_LABELS = {"footfall": "Mall Footfall & Parking", "manpower": "Outsourced Manpower",
                 "equipment": "Equipment Status", "maintenance": "AMC / PPM Maintenance",
                 "compliance": "Legal Requirement Matrix"}


class _SystemUser:
    """Used when the scheduler collects maintenance data (no interactive user)."""
    is_admin = True
    id = None

    def has(self, *perms):
        return True

    def can(self, form, action="view"):
        return True


# =========================================================================== data
def order_malls(malls):
    from .segments import segment_rank
    seg_rank = segment_rank()  # order set in Masters → Segments
    return sorted(malls, key=lambda m: (seg_rank.get(m.segment or "Malls", 99), natural_key(m.name)))


def segment_groups(malls):
    groups = OrderedDict()
    for m in order_malls(malls):
        groups.setdefault(m.segment or "Malls", []).append(m)
    return groups


def collect(malls, start: date, end: date, reports):
    ids = [m.id for m in malls]
    data = {"start": start, "end": end, "malls": order_malls(malls)}
    data["ff_malls"] = [m for m in data["malls"] if m.has_footfall]  # footfall & parking: malls only
    if "footfall" in reports:
        rows = db_session.scalars(select(FootfallReport).where(
            FootfallReport.mall_id.in_([m.id for m in data["ff_malls"]]),
            FootfallReport.report_date.between(start, end))).all()
        data["footfall"] = {(r.report_date, r.mall_id): r for r in rows}
    if "equipment" in reports:
        sq = (select(EquipmentReport.mall_id, func.max(EquipmentReport.report_date).label("d"))
              .where(EquipmentReport.mall_id.in_(ids), EquipmentReport.report_date <= end)
              .group_by(EquipmentReport.mall_id).subquery())
        latest = db_session.scalars(select(EquipmentReport).options(selectinload(EquipmentReport.entries))
                                    .join(sq, and_(EquipmentReport.mall_id == sq.c.mall_id,
                                                   EquipmentReport.report_date == sq.c.d))).all()
        data["equipment"] = {r.mall_id: r for r in latest}
    if "manpower" in reports:
        reps = db_session.scalars(select(ManpowerReport).options(selectinload(ManpowerReport.entries)).where(
            ManpowerReport.mall_id.in_(ids), ManpowerReport.report_date.between(start, end))).all()
        per = {}   # mall_id -> {"days": n, "posts": {post_id: [g,a,b,c,abs,planned]}, "notes": [...]}
        posts = {}
        for r in reps:
            m = per.setdefault(r.mall_id, {"days": 0, "posts": {}, "notes": []})
            m["days"] += 1
            for e in r.entries:
                posts[e.post_id] = e.post
                v = m["posts"].setdefault(e.post_id, [0, 0, 0, 0, 0, 0, 0])   # G A B C Abs Planned Actual
                for i, x in enumerate((e.shift_g, e.shift_a, e.shift_b, e.shift_c, e.absent, e.planned_mp, e.actual)):
                    v[i] += x
        data["manpower"] = {"per": per, "posts": posts}
    if "maintenance" in reports:
        items = collect_tasks(ids, start, end, _SystemUser(), today())
        t0 = today().isoformat()
        overdue_all = [i for i in collect_tasks(ids, end - timedelta(days=370), end, _SystemUser(), today())
                       if i["status"] == "overdue"]
        data["maintenance"] = {"items": items, "overdue": overdue_all, "today": t0}
    if "compliance" in reports:   # licences & approvals: status as on the day the report is made
        from .compliance import matrix_items, settings
        data["compliance"] = {"items": matrix_items(ids), "as_on": today(), "window": settings().due_window}
    return data


def period_label(start, end):
    fmt = lambda d: d.strftime("%d %b %Y")  # noqa: E731
    return fmt(start) if start == end else f"{fmt(start)} – {fmt(end)}"


# =========================================================================== excel
THIN = Side(style="thin", color="9AA4B5")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
H_FILL = PatternFill("solid", fgColor="DCE6F2")
H2_FILL = PatternFill("solid", fgColor="EEF2F7")
SEG_FILL = PatternFill("solid", fgColor="1F4E79")
CAT_FILL = PatternFill("solid", fgColor="F6F8FB")
US_FILL = PatternFill("solid", fgColor="FDECEC")
TOTAL_FILL = PatternFill("solid", fgColor="E2E8F0")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center", wrap_text=True)
BOLD = Font(bold=True)
TITLE = Font(bold=True, size=14, color="1F4E79")
WHITE_BOLD = Font(bold=True, color="FFFFFF")


def _cell(ws, r, c, v=None, font=None, fill=None, align=CENTER, border=True, fmt=None):
    cell = ws.cell(row=r, column=c, value=v)
    if font:
        cell.font = font
    if fill:
        cell.fill = fill
    if align:
        cell.alignment = align
    if border:
        cell.border = BORDER
    if fmt:
        cell.number_format = fmt
    return cell


def _merge(ws, r1, c1, r2, c2, v=None, **kw):
    _cell(ws, r1, c1, v, **kw)
    for r in range(r1, r2 + 1):
        for c in range(c1, c2 + 1):
            if (r, c) != (r1, c1):
                _cell(ws, r, c, None, fill=kw.get("fill"), border=kw.get("border", True))
    if (r1, c1) != (r2, c2):
        ws.merge_cells(start_row=r1, start_column=c1, end_row=r2, end_column=c2)


def _title(ws, text, sub, width_cols):
    _merge(ws, 1, 1, 1, width_cols, text, font=TITLE, align=LEFT, border=False)
    _merge(ws, 2, 1, 2, width_cols, sub, font=Font(italic=True, color="52606D"), align=LEFT, border=False)
    ws.row_dimensions[1].height = 22


def _unit_header(ws, groups, first_col, per_unit, sub_labels, header_row):
    """Segment row, unit-code row and sub-column row; returns {mall_id: start_col}."""
    col, starts = first_col, {}
    for seg, malls in groups.items():
        _merge(ws, header_row, col, header_row, col + per_unit * len(malls) - 1, seg.upper(),
               font=WHITE_BOLD, fill=SEG_FILL)
        for m in malls:
            starts[m.id] = col
            _merge(ws, header_row + 1, col, header_row + 1, col + per_unit - 1, m.code, font=BOLD, fill=H_FILL)
            for i, lab in enumerate(sub_labels):
                _cell(ws, header_row + 2, col + i, lab, font=BOLD, fill=H2_FILL)
                ws.column_dimensions[get_column_letter(col + i)].width = 9 if i else 10
            col += per_unit
        col += 1  # spacer column between segments, as in the sample sheet
        ws.column_dimensions[get_column_letter(col - 1)].width = 2
    return starts


def _equipment_sheet(wb, data):
    ws = wb.create_sheet("DSR-Equipment")
    groups = segment_groups(data["malls"])
    reps = data["equipment"]
    items = OrderedDict()
    for r in reps.values():
        for e in r.entries:
            c = e.item.category
            items[e.item_id] = (c.sort_order, c.name, e.item.sort_order, e.item.name)
    order = sorted(items.items(), key=lambda kv: (kv[1][0], kv[1][1], kv[1][2], kv[1][3]))
    ncols = 2 + sum(len(v) * 4 + 1 for v in groups.values())
    as_of = ", ".join(f"{m.code}: {reps[m.id].report_date:%d.%m.%Y}" if m.id in reps else f"{m.code}: no report"
                      for m in data["malls"])
    _title(ws, "DSR - EQUIPMENTS STATUS", f"Status as on {data['end']:%d %b %Y} (latest report per unit – {as_of})", ncols)
    _merge(ws, 3, 1, 3, 2, "UNIT:", font=BOLD, fill=H_FILL)
    _merge(ws, 4, 1, 4, 2, "INVENTORY", font=BOLD, fill=H_FILL)
    _merge(ws, 5, 1, 5, 2, "SERVICE & EQUIPMENT", font=BOLD, fill=H2_FILL)
    starts = _unit_header(ws, groups, 3, 4, ["Total NO's", "S", "U/S", "U/S Frm"], 3)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 16, 28
    entries = {m_id: {e.item_id: e for e in r.entries} for m_id, r in reps.items()}
    row, cat_start, last_cat = 6, 6, None
    totals = {m.id: [0, 0, 0] for m in data["malls"]}
    for item_id, (_, cat, _, name) in order:
        if cat != last_cat:
            if last_cat is not None and row - 1 > cat_start:
                ws.merge_cells(start_row=cat_start, start_column=1, end_row=row - 1, end_column=1)
            cat_start, last_cat = row, cat
            _cell(ws, row, 1, cat.upper(), font=BOLD, fill=CAT_FILL)
        else:
            _cell(ws, row, 1, None, fill=CAT_FILL)
        _cell(ws, row, 2, name, align=LEFT)
        for m in data["malls"]:
            c0, e = starts[m.id], entries.get(m.id, {}).get(item_id)
            vals = [e.total_nos, e.serviceable, e.unserviceable or None, e.us_from] if e else ["NA", None, None, None]
            for i, v in enumerate(vals):
                cell = _cell(ws, row, c0 + i, v, fmt="dd.mm.yyyy" if i == 3 and v else None,
                             fill=US_FILL if e and e.unserviceable and i in (2, 3) else None)
                if i == 2 and e and e.unserviceable:
                    cell.font = Font(bold=True, color="B42323")
            if e:
                t = totals[m.id]
                t[0] += e.total_nos
                t[1] += e.serviceable
                t[2] += e.unserviceable
        row += 1
    if last_cat is not None and row - 1 > cat_start:
        ws.merge_cells(start_row=cat_start, start_column=1, end_row=row - 1, end_column=1)
    _merge(ws, row, 1, row, 2, "TOTAL", font=BOLD, fill=TOTAL_FILL)
    for m in data["malls"]:
        c0 = starts[m.id]
        for i, v in enumerate(totals[m.id] + [None]):
            _cell(ws, row, c0 + i, v if m.id in reps else None, font=BOLD, fill=TOTAL_FILL)
    # Remarks for unserviceable equipment (reason / target date) below the grid
    row += 2
    _cell(ws, row, 1, "UNSERVICEABLE EQUIPMENT – REMARKS", font=BOLD, align=LEFT, border=False)
    row += 1
    for i, h in enumerate(["Unit", "Equipment", "U/S", "U/S from", "Target date", "Reason / remarks"]):
        _cell(ws, row, 1 + i, h, font=BOLD, fill=H2_FILL)
    any_us = False
    for m in data["malls"]:
        for e in sorted(entries.get(m.id, {}).values(), key=lambda x: (x.item.category.sort_order, x.item.sort_order)):
            if e.unserviceable:
                any_us = True
                row += 1
                for i, v in enumerate([m.code, e.item.name, e.unserviceable, e.us_from, e.target_date, e.remarks]):
                    _cell(ws, row, 1 + i, v, align=LEFT if i in (1, 5) else CENTER,
                          fmt="dd.mm.yyyy" if i in (3, 4) and v else None)
    if not any_us:
        row += 1
        _merge(ws, row, 1, row, 6, "All equipment serviceable.", align=LEFT)
    ws.freeze_panes = "C6"


PARK_COLS = [("mall_ff", "MALL"), ("inox_ff", "INOX"), ("tw_nos", "NO's"), ("tw_collection", "Collection"),
             ("tw_free", "Free no"), ("fw_nos", "NO's"), ("fw_collection", "Collection"), ("fw_free", "Free no"),
             ("total_vehicles", "Vehicle"), ("total_collection", "Collection"), ("total_free", "Free no"),
             ("ff_to_collection", "FF to Clctn"), ("ff_to_vehicle", "FF to vehicle"), ("tw_to_fw", "2W to 4W"),
             ("ff_to_inox", "TFF to FFInx"), ("inox_collection_impact", "Inx Clctn impct")]


def _parking_sheet(wb, data):
    ws = wb.create_sheet("DSR PARKING")
    n = 2 + len(PARK_COLS) + 1
    _title(ws, "DSR - MALL FOOT FALL & PARKING", period_label(data["start"], data["end"]), n)
    for c, (lab, span) in enumerate([("FOOT FALL", 2), ("2 WHEELER", 3), ("4 WHEELER", 3), ("TOTAL", 3),
                                     ("DATA RATIO WITH", 5)]):
        pass
    _merge(ws, 3, 1, 4, 1, "DATE", font=BOLD, fill=H_FILL)
    _merge(ws, 3, 2, 4, 2, "UNIT :", font=BOLD, fill=H_FILL)
    col = 3
    for lab, span in [("FOOT FALL", 2), ("2 WHEELER", 3), ("4 WHEELER", 3), ("TOTAL", 3), ("DATA RATIO WITH", 5)]:
        _merge(ws, 3, col, 3, col + span - 1, lab, font=BOLD, fill=H_FILL)
        col += span
    _merge(ws, 3, col, 4, col, "ANALYSIS NOTE OF ANOMALY", font=BOLD, fill=H_FILL)
    for i, (_, lab) in enumerate(PARK_COLS):
        _cell(ws, 4, 3 + i, lab, font=BOLD, fill=H2_FILL)
        ws.column_dimensions[get_column_letter(3 + i)].width = 11
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 12, 10
    ws.column_dimensions[get_column_letter(col)].width = 40
    ff, malls, row = data["footfall"], data["ff_malls"], 5
    totals = {m.id: dict.fromkeys([k for k, _ in PARK_COLS[:8]], 0) for m in malls}
    d = data["start"]
    while d <= data["end"]:
        _merge(ws, row, 1, row + len(malls) - 1, 1, d, fmt="dd.mm.yyyy", font=BOLD)
        for m in malls:
            r = ff.get((d, m.id))
            _cell(ws, row, 2, m.code, font=BOLD)
            if r:
                vals = r.to_dict()
                for k in totals[m.id]:
                    totals[m.id][k] += vals[k]
            for i, (k, _) in enumerate(PARK_COLS):
                v = vals.get(k) if r else None
                _cell(ws, row, 3 + i, v, fmt="0.00" if i >= 11 and v is not None else "#,##0")
            _cell(ws, row, 3 + len(PARK_COLS), (r.anomaly_note if r else "Not reported"), align=LEFT,
                  font=None if r else Font(italic=True, color="B42323"))
            row += 1
        d += timedelta(days=1)
    if data["start"] != data["end"]:  # period totals per unit
        row += 1
        _cell(ws, row, 1, "PERIOD TOTAL", font=BOLD, align=LEFT, border=False)
        row += 1
        for m in malls:
            t = totals[m.id]
            met = footfall_metrics(t)
            _cell(ws, row, 1, "TOTAL", font=BOLD, fill=TOTAL_FILL)
            _cell(ws, row, 2, m.code, font=BOLD, fill=TOTAL_FILL)
            vals = {**t, **met}
            for i, (k, _) in enumerate(PARK_COLS):
                _cell(ws, row, 3 + i, vals.get(k), font=BOLD, fill=TOTAL_FILL,
                      fmt="0.00" if i >= 11 else "#,##0")
            _cell(ws, row, 3 + len(PARK_COLS), None, fill=TOTAL_FILL)
            row += 1
    ws.freeze_panes = "C5"


def _osmp_sheet(wb, data):
    ws = wb.create_sheet("DSR OSMP")
    mp, groups = data["manpower"], segment_groups(data["malls"])
    single = data["start"] == data["end"]
    MP_COLS = ["G", "A", "B", "C", "Abs", "Plan", "Actual"]   # Plan = planned MP (master), Actual = on duty that day
    W = len(MP_COLS)
    ncols = 2 + sum(len(v) * W + 1 for v in groups.values())
    sub = ("Daily deployment" if single else "Average deployment per reported day") + \
        f" – {period_label(data['start'], data['end'])}"
    _title(ws, "DSR - OUTSOURCED MANPOWER", sub, ncols)
    _merge(ws, 3, 1, 3, 2, "UNIT:", font=BOLD, fill=H_FILL)
    _merge(ws, 4, 1, 4, 2, "", fill=H_FILL)
    _merge(ws, 5, 1, 5, 2, "SERVICE & POST", font=BOLD, fill=H2_FILL)
    starts = _unit_header(ws, groups, 3, W, MP_COLS, 3)
    ws.column_dimensions["A"].width, ws.column_dimensions["B"].width = 16, 20
    posts = sorted(mp["posts"].values(), key=lambda p: (p.category.sort_order, p.category.name, p.sort_order, p.name))
    row, cat_start, last_cat = 6, 6, None
    totals = {m.id: [0.0] * W for m in data["malls"]}
    for p in posts:
        cat = p.category.name
        if cat != last_cat:
            if last_cat is not None and row - 1 > cat_start:
                ws.merge_cells(start_row=cat_start, start_column=1, end_row=row - 1, end_column=1)
            cat_start, last_cat = row, cat
            _cell(ws, row, 1, cat.upper(), font=BOLD, fill=CAT_FILL)
        else:
            _cell(ws, row, 1, None, fill=CAT_FILL)
        _cell(ws, row, 2, p.name, align=LEFT)
        for m in data["malls"]:
            info = mp["per"].get(m.id)
            v = info["posts"].get(p.id) if info else None
            for i in range(W):
                val = None
                if v is not None:
                    val = round(v[i] / info["days"], 2)
                    totals[m.id][i] += val
                _cell(ws, row, starts[m.id] + i, val if v is not None else (None if info else "-"),
                      fmt="0" if single else "0.##")
        row += 1
    if last_cat is not None and row - 1 > cat_start:
        ws.merge_cells(start_row=cat_start, start_column=1, end_row=row - 1, end_column=1)
    _merge(ws, row, 1, row, 2, "TOTAL", font=BOLD, fill=TOTAL_FILL)
    for m in data["malls"]:
        for i in range(W):
            has = m.id in mp["per"]
            _cell(ws, row, starts[m.id] + i, round(totals[m.id][i], 2) if has else None, font=BOLD,
                  fill=TOTAL_FILL, fmt="0.##")
    row += 1
    _merge(ws, row, 1, row, 2, "DAYS REPORTED", font=Font(italic=True), fill=H2_FILL)
    for m in data["malls"]:
        days = mp["per"].get(m.id, {}).get("days", 0)
        _merge(ws, row, starts[m.id], row, starts[m.id] + W - 1, days, fill=H2_FILL)
    ws.column_dimensions["C"].width = max(ws.column_dimensions["C"].width or 0, 10)
    ws.freeze_panes = "C6"


def _ppm_sheet(wb, data):
    ws = wb.create_sheet("PPM")
    m = data["maintenance"]
    _title(ws, "AMC / PPM MAINTENANCE", period_label(data["start"], data["end"]), 8)
    heads = ["Unit", "Due in period", "Done", "Skipped", "Open / overdue", "Compliance %", "Open breakdowns",
             "Overdue (all, as of today)"]
    for i, h in enumerate(heads):
        _cell(ws, 3, 1 + i, h, font=BOLD, fill=H_FILL)
        ws.column_dimensions[get_column_letter(1 + i)].width = 16
    row = 4
    for mall in data["malls"]:
        items = [i for i in m["items"] if i["mall_id"] == mall.id]
        ppm = [i for i in items if i["kind"] == "ppm" and i["due_date"] <= m["today"]]
        done = sum(1 for i in ppm if i["status"] == "done")
        skipped = sum(1 for i in ppm if i["status"] == "cancelled")
        base = len(ppm) - skipped
        brk = sum(1 for i in items if i["kind"] == "breakdown" and i["status"] not in ("done", "cancelled"))
        over = sum(1 for i in m["overdue"] if i["mall_id"] == mall.id)
        for i, v in enumerate([mall.code, len(ppm), done, skipped, base - done,
                               round(done * 100 / base, 1) if base else None, brk, over]):
            _cell(ws, row, 1 + i, v, fill=US_FILL if i == 7 and over else None)
        row += 1
    row += 1
    _cell(ws, row, 1, "OVERDUE JOBS", font=BOLD, align=LEFT, border=False)
    row += 1
    for i, h in enumerate(["Unit", "Asset", "Job", "Frequency", "Due date", "Assigned to", "Type", ""]):
        if h:
            _cell(ws, row, 1 + i, h, font=BOLD, fill=H2_FILL)
    codes = {mm.id: mm.code for mm in data["malls"]}
    for it in sorted(m["overdue"], key=lambda x: (codes.get(x["mall_id"], ""), x["due_date"])):
        row += 1
        vals = [codes.get(it["mall_id"]), it["asset"]["name"], it["title"], it["frequency_label"] or "-",
                date.fromisoformat(it["due_date"]), (it["assigned_user"] or {}).get("name", ""), it["kind"].upper()]
        for i, v in enumerate(vals):
            _cell(ws, row, 1 + i, v, align=LEFT if i in (1, 2, 5) else CENTER, fmt="dd.mm.yyyy" if i == 4 else None)
    if not m["overdue"]:
        row += 1
        _merge(ws, row, 1, row, 7, "No overdue maintenance.", align=LEFT)
    ws.column_dimensions["B"].width, ws.column_dimensions["C"].width = 24, 32


def build_workbook(data, reports) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    if "equipment" in reports:
        _equipment_sheet(wb, data)
    if "footfall" in reports and data["ff_malls"]:
        _parking_sheet(wb, data)
    if "manpower" in reports:
        _osmp_sheet(wb, data)
    if "maintenance" in reports:
        _ppm_sheet(wb, data)
    if "compliance" in reports:
        from .compliance import add_matrix_sheets
        c = data["compliance"]
        add_matrix_sheets(wb, data["malls"], c["as_on"], c["window"], c["items"])
    if not wb.worksheets:  # e.g. only footfall chosen, for projects that do not keep it
        wb.create_sheet("Report")["A1"] = "Nothing to report for the chosen projects."
    for ws in wb.worksheets:
        ws.sheet_view.zoomScale = 90
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# =========================================================================== email body (HTML)
def _esc(v):
    return html.escape("" if v is None else str(v))


def _num(v, d=0):
    if v is None:
        return "—"
    return f"{v:,.{d}f}"


def _table(headers, rows, first_left=True):
    th = "".join(f'<th style="background:#1f4e79;color:#fff;padding:7px 10px;font-size:12px;text-align:'
                 f'{"left" if i == 0 and first_left else "right"};white-space:nowrap">{_esc(h)}</th>'
                 for i, h in enumerate(headers))
    trs = []
    for k, r in enumerate(rows):
        bg = "#ffffff" if k % 2 == 0 else "#f6f8fb"
        tds = "".join(f'<td style="padding:6px 10px;border-bottom:1px solid #e5e9f0;font-size:13px;text-align:'
                      f'{"left" if i == 0 and first_left else "right"};{c[1] if isinstance(c, tuple) else ""}">'
                      f'{c[0] if isinstance(c, tuple) else _esc(c)}</td>' for i, c in enumerate(r))
        trs.append(f'<tr style="background:{bg}">{tds}</tr>')
    return (f'<table cellpadding="0" cellspacing="0" style="border-collapse:collapse;width:100%;'
            f'border:1px solid #d3d9e3;margin:6px 0 18px">{"<tr>" + th + "</tr>"}{"".join(trs)}</table>')


def report_links(reports, start, end):
    """[(label, app path)] - the page of each included report, opened on the same period."""
    rng = f"from={start.isoformat()}&to={end.isoformat()}"
    paths = {"footfall": f"/reports/footfall?{rng}", "manpower": f"/reports/manpower-week?{rng}",
             "equipment": f"/reports/equipment?{rng}", "maintenance": "/dashboard?module=maintenance",
             "compliance": "/compliance"}
    return [(REPORT_LABELS[r], paths[r]) for r in reports if r in paths]


def build_html(data, reports, title, schedule_name, base_url):
    malls, start, end = data["malls"], data["start"], data["end"]
    days = (end - start).days + 1
    parts = [f'''<div style="font-family:Segoe UI,Arial,sans-serif;color:#0f172a;max-width:900px">
<div style="background:#0f2344;color:#fff;padding:18px 22px;border-radius:10px 10px 0 0">
  <div style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:#9cc8fa">Facility DSR</div>
  <div style="font-size:21px;font-weight:700;margin-top:4px">{_esc(title)}</div>
  <div style="font-size:13px;color:#c3cee0;margin-top:4px">{_esc(period_label(start, end))} · {len(malls)} project(s):
  {_esc(", ".join(m.code for m in malls))}</div>
</div><div style="border:1px solid #e5e9f0;border-top:0;padding:18px 22px;border-radius:0 0 10px 10px">''']

    if "footfall" in reports and data["ff_malls"]:
        rows = []
        for m in data["ff_malls"]:
            recs = [r for (d, mid), r in data["footfall"].items() if mid == m.id]
            t = {k: sum(getattr(r, k) for r in recs) for k in ("mall_ff", "inox_ff", "tw_nos", "fw_nos",
                                                                  "tw_collection", "fw_collection", "tw_free", "fw_free")}
            met = footfall_metrics(t)
            missing = days - len(recs)
            rows.append([m.code, _num(t["mall_ff"]) if recs else "—", _num(t["inox_ff"]) if recs else "—",
                         _num(met["total_vehicles"]) if recs else "—",
                         _num(met["total_collection"]) if recs else "—",
                         _num(met["ff_to_vehicle"], 2) if recs and met["ff_to_vehicle"] else "—",
                         (f"{len(recs)}/{days}", "color:#b42323;font-weight:600" if missing else "")])
        parts.append('<h3 style="margin:4px 0 2px;font-size:15px;color:#1f4e79">Mall footfall &amp; parking</h3>')
        parts.append(_table(["Unit", "Mall footfall", "INOX", "Vehicles", "Collection (₹)", "FF / vehicle",
                             "Days reported"], rows))

    if "manpower" in reports:
        rows = []
        for m in malls:
            info = data["manpower"]["per"].get(m.id)
            if not info:
                rows.append([m.code, "—", "—", "—", "—", "—", ("0/%d" % days, "color:#b42323;font-weight:600")])
                continue
            tot = [sum(v[i] for v in info["posts"].values()) for i in range(7)]
            present, planned, actual = sum(tot[:4]), tot[5], tot[6]
            pct = present * 100 / planned if planned else None
            rows.append([m.code, _num(planned / info["days"], 1), _num(actual / info["days"], 1), _num(present / info["days"], 1),
                         (f"{pct:.1f}%" if pct is not None else "—",
                          "color:#b42323;font-weight:600" if pct is not None and pct < 90 else ""),
                         _num(max(planned - present, 0)),
                         (f'{info["days"]}/{days}', "color:#b42323;font-weight:600" if info["days"] < days else "")])
        parts.append('<h3 style="margin:4px 0 2px;font-size:15px;color:#1f4e79">Outsourced manpower</h3>')
        parts.append(_table(["Unit", "Planned / day", "Actual / day", "Present / day", "Attendance", "Short fall (man-days)",
                             "Days reported"], rows))

    if "equipment" in reports:
        rows, us_rows = [], []
        for m in malls:
            r = data["equipment"].get(m.id)
            if not r:
                rows.append([m.code, "—", "—", "—", "—", ("no report", "color:#b42323")])
                continue
            tot = sum(e.total_nos for e in r.entries)
            s = sum(e.serviceable for e in r.entries)
            us = sum(e.unserviceable for e in r.entries)
            rows.append([m.code, _num(tot), _num(s), (_num(us), "color:#b42323;font-weight:600" if us else ""),
                         f"{s * 100 / tot:.1f}%" if tot else "—", r.report_date.strftime("%d %b")])
            for e in r.entries:
                if e.unserviceable:
                    us_rows.append([m.code, _esc(e.item.name), e.unserviceable,
                                    e.us_from.strftime("%d %b %Y") if e.us_from else "—",
                                    e.target_date.strftime("%d %b %Y") if e.target_date else "—", _esc(e.remarks or "")])
        parts.append('<h3 style="margin:4px 0 2px;font-size:15px;color:#1f4e79">Equipment status</h3>')
        parts.append(_table(["Unit", "Total", "Serviceable", "Unserviceable", "Availability", "As of"], rows))
        if us_rows:
            parts.append('<div style="font-size:13px;font-weight:600;margin:-8px 0 2px">Unserviceable equipment</div>')
            parts.append(_table(["Unit", "Equipment", "U/S", "Since", "Target", "Remarks"],
                                [[r[0], (r[1], "text-align:left"), r[2], r[3], r[4], (r[5], "text-align:left")]
                                 for r in us_rows]))

    if "maintenance" in reports:
        m_ = data["maintenance"]
        rows = []
        for mall in malls:
            items = [i for i in m_["items"] if i["mall_id"] == mall.id]
            ppm = [i for i in items if i["kind"] == "ppm" and i["due_date"] <= m_["today"]]
            done = sum(1 for i in ppm if i["status"] == "done")
            skipped = sum(1 for i in ppm if i["status"] == "cancelled")
            base = len(ppm) - skipped
            over = sum(1 for i in m_["overdue"] if i["mall_id"] == mall.id)
            brk = sum(1 for i in items if i["kind"] == "breakdown" and i["status"] not in ("done", "cancelled"))
            rows.append([mall.code, len(ppm), done, f"{done * 100 / base:.0f}%" if base else "—",
                         (over, "color:#b42323;font-weight:600" if over else ""), brk])
        parts.append('<h3 style="margin:4px 0 2px;font-size:15px;color:#1f4e79">AMC / PPM maintenance</h3>')
        parts.append(_table(["Unit", "PPM due", "Done", "Compliance", "Overdue (total)", "Open breakdowns"], rows))

    if "compliance" in reports:
        from .compliance import facts, summarize
        c = data["compliance"]
        per, _ = summarize(c["items"], malls, c["as_on"], c["window"])
        rows = []
        for mall in malls:
            p, k = per[mall.id], per[mall.id]["counts"]
            bad = k["expired"] + k["missing"]
            rows.append([mall.code, p["applicable"], k["valid"], k["due"], k["applied"],
                         (bad, "color:#b42323;font-weight:600" if bad else ""),
                         f"{p['pct']:.0f}%" if p["pct"] is not None else "—"])
        parts.append(f'<h3 style="margin:4px 0 2px;font-size:15px;color:#1f4e79">Legal requirement matrix – status as on '
                     f'{c["as_on"]:%d %b %Y}</h3>')
        parts.append(_table(["Unit", "Applicable", "Valid", "Due for renewal", "Renewal applied", "Expired / not obtained",
                             "Compliance"], rows))
        codes = {mm.id: mm.code for mm in malls}
        urgent = []
        for it in c["items"]:
            f = facts(it, c["as_on"], c["window"])
            if f["attention"]:
                urgent.append((f["days_left"] if f["days_left"] is not None else -99999, it, f))
        urgent.sort(key=lambda x: x[0])
        if urgent:
            parts.append('<div style="font-size:13px;font-weight:600;margin:-8px 0 2px">Expired, due for renewal or not obtained</div>')
            parts.append(_table(["Unit", "Licence / approval", "Location", "Expiry", "Status"],
                                [[codes.get(it.mall_id, ""), (_esc(it.particulars), "text-align:left"),
                                  (_esc(it.location or "—"), "text-align:left"),
                                  it.expiry_date.strftime("%d %b %Y") if it.expiry_date else "—",
                                  (_esc(f["state_label"]), "color:#b42323" if f["expired"] or f["state"] == "missing" else "")]
                                 for _, it, f in urgent[:40]]))

    from .mailer import button_html
    links = report_links(reports, start, end)
    if links:
        parts.append('<div style="font-size:13px;font-weight:600;margin:14px 0 0">Open in Facility DSR</div>'
                     '<table role="presentation" cellspacing="0" cellpadding="0" border="0"><tr>'
                     + "".join(f'<td style="padding-right:8px">{button_html(lbl, path, small=True)}</td>' for lbl, path in links)
                     + "</tr></table>")
    parts.append(f'''<p style="font-size:13px;color:#3f4b5f;margin:4px 0 0">The full consolidated report is attached as an Excel
workbook. <a href="{_esc(base_url)}" style="color:#1f66be">Open Facility DSR</a></p>
<p style="font-size:11.5px;color:#7a8599;margin-top:14px;border-top:1px solid #e5e9f0;padding-top:10px">
Automated email from Facility DSR{(" – schedule “" + _esc(schedule_name) + "”") if schedule_name else ""}.
Please do not reply to this message.</p></div></div>''')
    return "".join(parts)


def build_text(data, reports, title):
    lines = [title, period_label(data["start"], data["end"]),
             "Projects: " + ", ".join(m.code for m in data["malls"]), "",
             "Reports included: " + ", ".join(REPORT_LABELS[r] for r in reports),
             "The full consolidated report is attached as an Excel workbook."]
    from .mailer import link
    lines += [""] + [f"{lbl}: {link(path)}" for lbl, path in report_links(reports, data["start"], data["end"])]
    return "\n".join(lines)
