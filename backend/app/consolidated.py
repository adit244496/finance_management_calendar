"""All-projects, date-wise DSR reports (screen data + Excel) in the organisation's "Sample DSR" layout.

  footfall  : DATE (merged over its projects) x UNIT rows - footfall, 2W, 4W, totals, ratios, anomaly note
  equipment : one block per date, the date merged down column A - service & equipment rows x projects
              (Total NO's / S / U/S / U/S Frm) grouped by segment, then a TOTAL row
  manpower  : one block per date, same layout - service & post rows x projects (G / A / B / C / Abs / Plan / Actual)

``collect`` feeds the screen (one page of dates at a time); ``build_xlsx`` streams the whole range
(up to a year) into a workbook with XlsxWriter, reading the data a month at a time.
"""
import io
from datetime import date, timedelta

import xlsxwriter
from sqlalchemy import select

from .db import db_session
from .models import (EquipmentEntry, EquipmentItem, EquipmentReport, FootfallReport, MallEquipment, MallPost,
                     ManpowerEntry, ManpowerReport, ServicePost, footfall_metrics, iso)
from .report_export import order_malls, period_label, segment_groups

MAX_DAYS = 366          # longest range that can be chosen / downloaded
MAX_SCREEN_DAYS = 62    # longest page the screen asks for at once
TITLES = {"footfall": "DSR - MALL FOOT FALL & PARKING COLLECTION", "equipment": "DSR - EQUIPMENTS STATUS",
          "manpower": "DSR - OUTSOURCED MANPOWER"}
FOOTFALL_BASE = ["mall_ff", "inox_ff", "tw_nos", "tw_collection", "tw_free", "fw_nos", "fw_collection", "fw_free"]
PARK_COLS = [("mall_ff", "MALL"), ("inox_ff", "INOX"), ("tw_nos", "NO's"), ("tw_collection", "Collection"),
             ("tw_free", "Free no"), ("fw_nos", "NO's"), ("fw_collection", "Collection"), ("fw_free", "Free no"),
             ("total_vehicles", "Vehicle"), ("total_collection", "Collection"), ("total_free", "Free no"),
             ("ff_to_collection", "FF to Clctn"), ("ff_to_vehicle", "FF to vehicle"), ("tw_to_fw", "2W to 4W"),
             ("ff_to_inox", "TFF to FFInx"), ("inox_collection_impact", "Inx Clctn impct")]


def _dates(start, end):
    return [start + timedelta(days=i) for i in range((end - start).days + 1)]


def _scope(malls):
    return {"malls": [{"id": m.id, "code": m.code, "name": m.name, "segment": m.segment or "Malls"} for m in malls],
            "groups": [{"segment": s, "mall_ids": [m.id for m in ms]} for s, ms in segment_groups(malls).items()]}


def collect(kind: str, malls, start: date, end: date, page=None) -> dict:
    """Data for the screen. ``page`` = (first, last) dates to return day-by-day (default: whole range);
    footfall period totals always cover the whole range."""
    malls = order_malls([m for m in malls if kind != "footfall" or m.has_footfall])  # footfall: malls only
    ids = [m.id for m in malls]
    pf, pt = page or (start, end)
    pf, pt = max(pf, start), min(pt, end)
    out = {"kind": kind, "from": iso(start), "to": iso(end), "page_from": iso(pf), "page_to": iso(pt),
           "dates": [iso(d) for d in _dates(pf, pt)], **_scope(malls)}
    if not ids or pf > pt:
        out["days"] = []
        return out
    if kind == "footfall":
        out.update(_footfall(ids, start, end, pf, pt))
    else:
        out.update(_grid(kind, ids, pf, pt, _row_items(kind, ids, start, end)))
    return out


# --------------------------------------------------------------------------- data
def _footfall_totals(ids, start, end):
    """Per project: summed footfall / parking (and ratios) over the range, and days reported."""
    totals = {mid: dict.fromkeys(FOOTFALL_BASE, 0) for mid in ids}
    reported = dict.fromkeys(ids, 0)
    for r in db_session.scalars(select(FootfallReport).where(
            FootfallReport.mall_id.in_(ids), FootfallReport.report_date.between(start, end))):
        v = r.to_dict()
        for k in FOOTFALL_BASE:
            totals[r.mall_id][k] += v[k] or 0
        reported[r.mall_id] += 1
    return ({mid: ({**t, **footfall_metrics(t)} if reported[mid] else None) for mid, t in totals.items()}, reported)


def _footfall(ids, start, end, pf, pt, with_totals=True):
    by = {(r.report_date, r.mall_id): r for r in db_session.scalars(select(FootfallReport).where(
        FootfallReport.mall_id.in_(ids), FootfallReport.report_date.between(pf, pt)))}
    days = []
    for d in _dates(pf, pt):
        rows = {}
        for mid in ids:
            r = by.get((d, mid))
            if r is None:
                rows[mid] = None
                continue
            v = r.to_dict()
            rows[mid] = {**{k: v[k] for k in FOOTFALL_BASE}, **footfall_metrics(v), "note": r.anomaly_note or ""}
        days.append({"date": iso(d), "rows": rows})
    out = {"days": days, "days_in_range": (end - start).days + 1}
    if with_totals:
        out["totals"], out["reported_days"] = _footfall_totals(ids, start, end)
    return out


def _row_items(kind, ids, start, end):
    """Rows of the equipment / manpower sheet: everything configured at the chosen projects plus
    anything reported in the range, in form order. Returns (items, configured)."""
    equipment = kind == "equipment"
    Link, fk = (MallEquipment, "item_id") if equipment else (MallPost, "post_id")
    Report, Entry = (EquipmentReport, EquipmentEntry) if equipment else (ManpowerReport, ManpowerEntry)
    Item = EquipmentItem if equipment else ServicePost
    configured = {}
    for mid, iid in db_session.execute(select(Link.mall_id, getattr(Link, fk)).where(Link.mall_id.in_(ids))):
        configured.setdefault(mid, set()).add(iid)
    used = set(db_session.scalars(select(getattr(Entry, fk)).join(Report, Entry.report_id == Report.id).where(
        Report.mall_id.in_(ids), Report.report_date.between(start, end)).distinct()))
    item_ids = used.union(*configured.values()) if configured else used
    items = db_session.scalars(select(Item).where(Item.id.in_(item_ids))).all() if item_ids else []
    items.sort(key=lambda i: (i.category.sort_order, i.category.name.lower(), i.sort_order, i.name.lower()))
    return ([{"id": i.id, "name": i.name, "category": i.category.name} for i in items],
            {mid: sorted(v) for mid, v in configured.items()})


class _Rep:
    """A report and its entries read as plain rows (no ORM objects - much faster for many days x projects)."""
    __slots__ = ("entries",)

    def __init__(self):
        self.entries = []


def _grid_reports(equipment, ids, pf, pt):
    """{(date, mall_id): report with .entries} for the page, entries in item / post order."""
    Report, Entry = (EquipmentReport, EquipmentEntry) if equipment else (ManpowerReport, ManpowerEntry)
    in_page = (Report.mall_id.in_(ids), Report.report_date.between(pf, pt))
    by = {(d, mid): _Rep() for d, mid in db_session.execute(select(Report.report_date, Report.mall_id).where(*in_page))}
    if equipment:
        cols = (Entry.item_id, Entry.total_nos, Entry.serviceable, Entry.unserviceable, Entry.us_from, Entry.target_date, Entry.remarks)
        order = Entry.item_id
    else:
        cols = (Entry.post_id, Entry.shift_g, Entry.shift_a, Entry.shift_b, Entry.shift_c, Entry.absent, Entry.planned_mp, Entry.actual_mp)
        order = Entry.post_id
    for row in db_session.execute(select(Report.report_date, Report.mall_id, *cols).join(Report, Entry.report_id == Report.id)
                                  .where(*in_page).order_by(Report.id, order)):
        by[(row[0], row[1])].entries.append(row)
    return by


def _grid(kind, ids, pf, pt, items_conf):
    items, configured = items_conf
    equipment = kind == "equipment"
    by = _grid_reports(equipment, ids, pf, pt)
    days = []
    for d in _dates(pf, pt):
        cells, totals, notes = {}, {}, []
        for mid in ids:
            r = by.get((d, mid))
            if r is None:
                continue
            c = {}
            if equipment:
                t = [0, 0, 0]
                for e in r.entries:
                    c[e.item_id] = [e.total_nos, e.serviceable, e.unserviceable, iso(e.us_from) if e.us_from else None]
                    t[0] += e.total_nos
                    t[1] += e.serviceable
                    t[2] += e.unserviceable
                    if e.unserviceable:
                        notes.append({"mall_id": mid, "item_id": e.item_id, "us": e.unserviceable,
                                      "us_from": iso(e.us_from) if e.us_from else None,
                                      "target": iso(e.target_date) if e.target_date else None,
                                      "remarks": e.remarks or ""})
            else:
                t = [0, 0, 0, 0, 0, 0, 0]
                for e in r.entries:
                    actual = e.planned_mp if e.actual_mp is None else e.actual_mp  # days saved before Actual existed
                    v = [e.shift_g, e.shift_a, e.shift_b, e.shift_c, e.absent, e.planned_mp, actual]  # … Plan, Actual
                    c[e.post_id] = v
                    for i, x in enumerate(v):
                        t[i] += x or 0
            cells[mid], totals[mid] = c, t
        day = {"date": iso(d), "reported": [mid for mid in ids if mid in cells], "cells": cells, "totals": totals}
        if equipment:
            day["unserviceable"] = notes
        days.append(day)
    return {"items": items, "configured": configured, "days": days}


# --------------------------------------------------------------------------- Excel (XlsxWriter, streamed)
class _Fmt:
    """Cached XlsxWriter formats."""
    def __init__(self, wb):
        self.wb, self.cache = wb, {}
        base = {"border": 1, "border_color": "#9AA4B5", "valign": "vcenter", "font_size": 10}
        self.base = base

    def __call__(self, **kw):
        key = tuple(sorted(kw.items()))
        if key not in self.cache:
            self.cache[key] = self.wb.add_format({**self.base, "align": "center", **kw})
        return self.cache[key]


def _formats(wb):
    f = _Fmt(wb)
    return {
        "f": f,
        "title": wb.add_format({"bold": True, "font_size": 14, "font_color": "#1F4E79"}),
        "sub": wb.add_format({"italic": True, "font_color": "#52606D"}),
        "head": f(bold=True, bg_color="#DCE6F2", text_wrap=True),
        "head2": f(bold=True, bg_color="#EEF2F7", text_wrap=True),
        "seg": f(bold=True, bg_color="#1F4E79", font_color="#FFFFFF"),
        "nr": f(italic=True, font_color="#B42323", bg_color="#DCE6F2"),
        "cat": f(bold=True, bg_color="#F6F8FB", text_wrap=True),
        "item": f(align="left"),
        "num": f(),
        "int": f(num_format="#,##0"),
        "dec": f(num_format="0.00"),
        "na": f(font_color="#8A94A6"),
        "off": f(bg_color="#F1F4F8"),
        "us": f(bold=True, font_color="#B42323", bg_color="#FDECEC"),
        "us_date": f(font_color="#B42323", bg_color="#FDECEC", num_format="dd.mm.yyyy"),
        "abs": f(bold=True, font_color="#8A5A00", bg_color="#FFF5DD"),
        "total": f(bold=True, bg_color="#E2E8F0"),
        "total_l": f(bold=True, bg_color="#E2E8F0", align="left"),
        "total_nr": f(italic=True, font_color="#B42323", bg_color="#E2E8F0"),
        "vdate": f(bold=True, font_size=12, font_color="#1F4E79", bg_color="#EEF2F7", rotation=90,
                   num_format="dd.mm.yyyy"),
        "date": f(bold=True, num_format="dd.mm.yyyy"),
        "unit": f(bold=True),
        "note": f(align="left", text_wrap=True),
        "note_nr": f(align="left", italic=True, font_color="#B42323"),
        "cell_date": f(num_format="dd.mm.yyyy"),
        "label": wb.add_format({"bold": True, "font_size": 11}),
    }


def _chunks(start, end, days=31):
    d = start
    while d <= end:
        e = min(d + timedelta(days=days - 1), end)
        yield d, e
        d = e + timedelta(days=1)


def _grid_xlsx(wb, F, kind, malls, start, end):
    equipment = kind == "equipment"
    ws = wb.add_worksheet("DSR-Equipment" if equipment else "DSR OSMP")
    per = 4 if equipment else 7
    subs = ["Total NO's", "S", "U/S", "U/S Frm"] if equipment else ["G", "A", "B", "C", "Abs", "Plan", "Actual"]
    scope = _scope(malls)
    groups, codes = scope["groups"], {m["id"]: m["code"] for m in scope["malls"]}
    ids = [m.id for m in malls]
    items, configured = _row_items(kind, ids, start, end)
    conf = {mid: set(v) for mid, v in configured.items()}
    # columns: A date, B service, C item, then per segment: per project `per` columns + 1 spacer
    starts, col, seg_spans = {}, 3, []
    for g in groups:
        seg_spans.append((g["segment"], col, col + per * len(g["mall_ids"]) - 1))
        for mid in g["mall_ids"]:
            starts[mid] = col
            col += per
        col += 1
    last_col = col - 2
    ws.set_column(0, 0, 7)
    ws.set_column(1, 1, 14)
    ws.set_column(2, 2, 26)
    ws.set_column(3, max(3, last_col), 9)
    for _, a, b in seg_spans:
        ws.set_column(b + 1, b + 1, 2)
    ws.freeze_panes(3, 3)
    ws.write(0, 0, TITLES[kind], F["title"])
    ws.write(1, 0, f"{period_label(start, end)} · one block per date · "
             f"{'NA = not installed at the unit' if equipment else '- = post not deployed at the unit'}", F["sub"])
    row = 3
    notes = []
    for a, b in _chunks(start, end):
        data = _grid(kind, ids, a, b, (items, configured))
        for day in data["days"]:
            d = date.fromisoformat(day["date"])
            reported = set(day["reported"])
            top = row
            # header rows of the block
            ws.write(row, 0, d, F["vdate"])
            ws.write(row, 1, "UNIT:", F["head"])
            ws.write_blank(row, 2, None, F["head"])
            for seg, c1, c2 in seg_spans:
                if c2 > c1:
                    ws.merge_range(row, c1, row, c2, seg.upper(), F["seg"])
                else:
                    ws.write(row, c1, seg.upper(), F["seg"])
            row += 1
            ws.write_blank(row, 0, None, F["vdate"])
            ws.write_blank(row, 1, None, F["head"])
            ws.write_blank(row, 2, None, F["head"])
            for mid, c0 in starts.items():
                label = codes[mid] if mid in reported else f"{codes[mid]} – not reported"
                ws.merge_range(row, c0, row, c0 + per - 1, label, F["head"] if mid in reported else F["nr"])
            ws.merge_range(row - 1, 1, row, 2, "UNIT:", F["head"])  # rows above are already written
            row += 1
            ws.write_blank(row, 0, None, F["vdate"])
            ws.merge_range(row, 1, row, 2, "SERVICE & EQUIPMENT" if equipment else "SERVICE & POST", F["head2"])
            for mid, c0 in starts.items():
                for i, lab in enumerate(subs):
                    ws.write(row, c0 + i, lab, F["head2"])
            row += 1
            cat_start, last_cat = row, None
            for it in items:
                if it["category"] != last_cat:
                    if last_cat is not None and row - 1 > cat_start:
                        ws.merge_range(cat_start, 1, row - 1, 1, last_cat.upper(), F["cat"])
                    cat_start, last_cat = row, it["category"]
                    ws.write(row, 1, it["category"].upper(), F["cat"])
                else:
                    ws.write_blank(row, 1, None, F["cat"])
                ws.write_blank(row, 0, None, F["vdate"])
                ws.write(row, 2, it["name"], F["item"])
                for mid, c0 in starts.items():
                    if mid not in reported:
                        for i in range(per):
                            ws.write_blank(row, c0 + i, None, F["off"])
                        continue
                    v = day["cells"].get(mid, {}).get(it["id"])
                    if v is None:
                        na = "" if it["id"] in conf.get(mid, ()) else ("NA" if equipment else "-")
                        ws.write(row, c0, na, F["na"])
                        for i in range(1, per):
                            ws.write_blank(row, c0 + i, None, F["na"])
                        continue
                    if equipment:
                        ws.write_number(row, c0, v[0], F["num"])
                        ws.write_number(row, c0 + 1, v[1], F["num"])
                        if v[2]:
                            ws.write_number(row, c0 + 2, v[2], F["us"])
                            if v[3]:
                                ws.write_datetime(row, c0 + 3, date.fromisoformat(v[3]), F["us_date"])
                            else:
                                ws.write_blank(row, c0 + 3, None, F["us"])
                        else:
                            ws.write_blank(row, c0 + 2, None, F["num"])
                            ws.write_blank(row, c0 + 3, None, F["num"])
                    else:
                        for i in range(7):
                            ws.write_number(row, c0 + i, v[i] or 0, F["abs"] if i == 4 and v[i] else F["num"])
                row += 1
            if last_cat is not None and row - 1 > cat_start:
                ws.merge_range(cat_start, 1, row - 1, 1, last_cat.upper(), F["cat"])
            # total row
            ws.write_blank(row, 0, None, F["vdate"])
            ws.merge_range(row, 1, row, 2, "TOTAL", F["total_l"])
            for mid, c0 in starts.items():
                t = day["totals"].get(mid)
                if t is None:
                    ws.merge_range(row, c0, row, c0 + per - 1, "Not reported", F["total_nr"])
                    continue
                vals = [t[0], t[1], t[2], None] if equipment else t[:7]
                for i, x in enumerate(vals):
                    if x is None:
                        ws.write_blank(row, c0 + i, None, F["total"])
                    else:
                        ws.write_number(row, c0 + i, x, F["total"])
            # the date merged down the whole block, written vertically (rows already written stay as they are)
            ws.merge_range(top, 0, row, 0, d, F["vdate"])
            row += 1
            for n in day.get("unserviceable", []):
                notes.append((d, n))
    if not ids:
        ws.write(row, 1, "No projects to show.")
        row += 1

    # equipment: unserviceable remarks below all blocks (the manpower sheet has no notes section)
    if equipment:
        row += 1
        names = {i["id"]: i["name"] for i in items}
        ws.write(row, 1, "UNSERVICEABLE EQUIPMENT – REMARKS", F["label"])
        heads = ["Date", "Unit", "Equipment", "U/S", "U/S from", "Target date", "Reason / remarks"]
        row += 1
        for i, h in enumerate(heads):
            ws.write(row, 1 + i, h, F["head2"])
        for d, n in notes:
            row += 1
            ws.write_datetime(row, 1, d, F["cell_date"])
            ws.write(row, 2, codes.get(n["mall_id"], ""), F["unit"])
            ws.write(row, 3, names.get(n["item_id"], ""), F["item"])
            ws.write_number(row, 4, n["us"], F["us"])
            for k, c in (("us_from", 5), ("target", 6)):
                if n[k]:
                    ws.write_datetime(row, c, date.fromisoformat(n[k]), F["cell_date"])
                else:
                    ws.write_blank(row, c, None, F["num"])
            ws.write(row, 7, n["remarks"], F["note"])
        if not notes:
            row += 1
            ws.merge_range(row, 1, row, len(heads), "All equipment serviceable.", F["note"])
    ws.set_landscape()
    ws.fit_to_pages(1, 0)
    ws.set_zoom(90)


def _footfall_xlsx(wb, F, malls, start, end):
    ws = wb.add_worksheet("DSR PARKING")
    scope = _scope(malls)
    ms = scope["malls"]
    ids = [m["id"] for m in ms]
    n = len(PARK_COLS)
    note_col = 2 + n
    ws.set_column(0, 0, 12)
    ws.set_column(1, 1, 10)
    ws.set_column(2, note_col - 1, 11)
    ws.set_column(note_col, note_col, 40)
    ws.write(0, 0, TITLES["footfall"], F["title"])
    ws.write(1, 0, period_label(start, end), F["sub"])
    ws.merge_range(2, 0, 3, 0, "DATE", F["head"])
    ws.merge_range(2, 1, 3, 1, "UNIT :", F["head"])
    col = 2
    for lab, span in [("FOOT FALL", 2), ("2 WHEELER", 3), ("4 WHEELER", 3), ("TOTAL", 3), ("DATA RATIO WITH", 5)]:
        ws.merge_range(2, col, 2, col + span - 1, lab, F["head"])
        col += span
    ws.merge_range(2, note_col, 3, note_col, "ANALYSIS NOTE OF ANOMALY", F["head"])
    for i, (_, lab) in enumerate(PARK_COLS):
        ws.write(3, 2 + i, lab, F["head2"])
    ws.freeze_panes(4, 2)
    row = 4
    totals, reported = _footfall_totals(ids, start, end) if ids else ({}, {})
    for a, b in _chunks(start, end):
        data = _footfall(ids, start, end, a, b, with_totals=False) if ids else {"days": []}
        for day in data["days"]:
            d = date.fromisoformat(day["date"])
            top = row
            for k, m in enumerate(ms):
                r = day["rows"].get(m["id"])
                if k == 0:
                    ws.write_datetime(row, 0, d, F["date"])
                else:
                    ws.write_blank(row, 0, None, F["date"])
                ws.write(row, 1, m["code"], F["unit"])
                for i, (key, _) in enumerate(PARK_COLS):
                    v = r.get(key) if r else None
                    if v is None:
                        ws.write_blank(row, 2 + i, None, F["num"])
                    else:
                        ws.write_number(row, 2 + i, v, F["dec"] if i >= 11 else F["int"])
                if r:
                    ws.write(row, note_col, r["note"], F["note"])
                else:
                    ws.write(row, note_col, "Not reported", F["note_nr"])
                row += 1
            if len(ms) > 1:
                ws.merge_range(top, 0, row - 1, 0, d, F["date"])
    if start != end and totals:
        row += 1
        ws.write(row, 0, "PERIOD TOTAL", F["label"])
        row += 1
        for m in ms:
            t = totals.get(m["id"])
            ws.write(row, 0, "TOTAL", F["total"])
            ws.write(row, 1, m["code"], F["total"])
            for i, (key, _) in enumerate(PARK_COLS):
                v = t.get(key) if t else None
                if v is None:
                    ws.write_blank(row, 2 + i, None, F["total"])
                else:
                    ws.write_number(row, 2 + i, v, F["total"])
            ws.write(row, note_col, f"{reported.get(m['id'], 0)} of {(end - start).days + 1} days reported", F["total_l"])
            row += 1
    ws.set_landscape()
    ws.fit_to_pages(1, 0)


def build_xlsx(kind: str, malls, start: date, end: date) -> bytes:
    malls = order_malls([m for m in malls if kind != "footfall" or m.has_footfall])  # footfall: malls only
    buf = io.BytesIO()
    # In-memory mode: fastest, and merges are kept. (XlsxWriter's constant_memory mode was tried: it is
    # several times slower here and drops the vertical date merges.) ~120 MB for a year of 6 projects.
    wb = xlsxwriter.Workbook(buf, {"in_memory": True})
    F = _formats(wb)
    if kind == "footfall":
        _footfall_xlsx(wb, F, malls, start, end)
    else:
        _grid_xlsx(wb, F, kind, malls, start, end)
    wb.close()
    return buf.getvalue()
