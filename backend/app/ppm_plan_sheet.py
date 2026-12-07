"""The PPM year planner as an Excel sheet - same layout as the planner page (the paper "PPM calendar"):
title, AmbujaNeotia block, MONTH & YEAR / WEEK / Monday … Sunday header rows, then per system a heading row and
one row per equipment: SL No | EQUIPMENT DETAILS | FREQUENCY | ASSIGNED TO | one column per week of the FY.

Filling it in (yellow boxes): pick the Frequency and Assigned-to from the drop-downs and type the frequency letter
(or any mark, e.g. x) in ONE week box of every period (month / quarter / half-year / year). Weekly needs no marks.
A system heading's ASSIGNED TO box is that system's default person. Greyed boxes are information only: weeks before
a schedule starts, weeks of a period already closed by a recorded job (✓ done / – skipped) and the weekly "W" row.

On upload the sheet is compared with the current plan (new / changed / removed / unchanged per equipment), run
through exactly the same checks as Save plan (one week per period, every period planned, a person to do it …),
shown as a preview, and saved through the same code. A hidden "_meta" sheet says which project and FY it is for;
a hidden column holds each row's key.
"""
import io

from openpyxl import Workbook, load_workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .models import FREQ_LABELS
from .ppm import fy_weeks, period_of
from .utils import ApiError

MARK = "fm-ppm-plan"
LETTER = {"weekly": "W", "monthly": "M", "quarterly": "Q", "half_yearly": "H", "yearly": "Y"}
FREQ_CHOICES = ["—", "No PPM"] + [FREQ_LABELS[f] for f in ("weekly", "monthly", "quarterly", "half_yearly", "yearly")]
DOW = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
FIRST_WEEK_COL = 5            # E
HEAD_TOP, BODY_TOP = 2, 11    # header rows 2-10, first body row 11
CLOSED_MARKS = {"✓", "–", "W"}

NAVY = PatternFill("solid", fgColor="0B1730")
HEAD = PatternFill("solid", fgColor="E9EEF6")
MONTH_A = PatternFill("solid", fgColor="DCE6F2")
MONTH_B = PatternFill("solid", fgColor="EEF3F9")
CAT = PatternFill("solid", fgColor="F1F4F9")
TYPE = PatternFill("solid", fgColor="FFF7D6")      # typed boxes (yellow)
GREY = PatternFill("solid", fgColor="E7EAEE")      # information only
DONE = PatternFill("solid", fgColor="0CA30C")
SKIP = PatternFill("solid", fgColor="CBD2DC")
PLAN = PatternFill("solid", fgColor="2A78D6")
THIN = Side(style="thin", color="C9D2DE")
BOX = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT = Alignment(horizontal="left", vertical="center")


def _state(r):
    """Current plan of a planner row (mirrors the page's rowState): frequency, ticked weeks, assignee."""
    s = r["schedule"]
    if not s:
        return {"frequency": "none" if r["asset"].get("no_ppm") else "", "weeks": [], "assigned_user_id": None}
    closed = {c["w"] for c in r["cells"] if c.get("id") and c["s"] in ("done", "cancelled")}
    if s["planned"]:
        weeks = list(r["plan_weeks"])
    else:
        weeks = [] if s["frequency"] == "weekly" else [c["w"] for c in r["cells"] if c["w"] not in closed]
    return {"frequency": s["frequency"], "weeks": sorted(set(weeks)), "assigned_user_id": s["assigned_user_id"]}


def _closed(r, freq, week_start):
    """Weeks shown as closed (✓ / –) and the start dates of periods closed by a recorded job."""
    cells = [c for c in r["cells"] if c.get("id") and c["s"] in ("done", "cancelled")]
    weeks = {c["w"]: c["s"] for c in cells}
    periods = set()
    if freq in LETTER and freq != "weekly":
        from datetime import date
        for c in cells:
            periods.add(period_of(freq, date.fromisoformat(c["p"]))[0])
    return weeks, periods


def _cell(ws, row, col, value=None, fill=None, font=None, align=CENTER, border=BOX):
    c = ws.cell(row=row, column=col, value=value)
    if fill:
        c.fill = fill
    if font:
        c.font = font
    c.alignment, c.border = align, border
    return c


# =========================================================================== download
def build(mall, fy, data) -> bytes:
    weeks = fy_weeks(fy)
    nw = len(weeks)
    last_week_col = FIRST_WEEK_COL + nw - 1
    key_col = last_week_col + 1
    wb = Workbook()
    ws = wb.active
    ws.title = f"PPM plan FY {fy}-{str(fy + 1)[-2:]}"

    # ---- title row
    _cell(ws, 1, 1, f"{data['title']} · {mall.name}", NAVY, Font(bold=True, color="FFFFFF", size=13), LEFT)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_week_col)
    ws.row_dimensions[1].height = 24

    # ---- logo block, axis labels, ASSIGNED TO
    _cell(ws, HEAD_TOP, 1, f"AmbujaNeotia\n{mall.name}\nPPM CALENDAR · {data['label']}", None,
          Font(bold=True, size=12, color="0B1730"))
    ws.merge_cells(start_row=HEAD_TOP, start_column=1, end_row=HEAD_TOP + 6, end_column=2)
    _cell(ws, HEAD_TOP + 7, 1, "SL No", HEAD, Font(bold=True))
    ws.merge_cells(start_row=HEAD_TOP + 7, start_column=1, end_row=HEAD_TOP + 8, end_column=1)
    _cell(ws, HEAD_TOP + 7, 2, "EQUIPMENT DETAILS", HEAD, Font(bold=True))
    ws.merge_cells(start_row=HEAD_TOP + 7, start_column=2, end_row=HEAD_TOP + 8, end_column=2)
    for i, label in enumerate(["MONTH & YEAR →", "WEEK →"] + DOW):
        _cell(ws, HEAD_TOP + i, 3, label, HEAD, Font(bold=True, size=9), LEFT)
    _cell(ws, HEAD_TOP, 4, "ASSIGNED TO", HEAD, Font(bold=True, size=9))
    ws.merge_cells(start_row=HEAD_TOP, start_column=4, end_row=HEAD_TOP + 8, end_column=4)

    # ---- months (merged over their weeks), week numbers, day numbers
    col, prev, start_col, k = FIRST_WEEK_COL, None, FIRST_WEEK_COL, 0
    spans = []
    for n, ws_date, we_date in weeks:
        key = (ws_date.year, ws_date.month)
        if key != prev:
            if prev is not None:
                spans.append((start_col, col - 1, prev))
            prev, start_col = key, col
        col += 1
    spans.append((start_col, col - 1, prev))
    for i, (a, b, (y, m)) in enumerate(spans):
        _cell(ws, HEAD_TOP, a, f"{MON[m - 1]}-{str(y)[-2:]}", MONTH_A if i % 2 == 0 else MONTH_B, Font(bold=True, size=9))
        if b > a:
            ws.merge_cells(start_row=HEAD_TOP, start_column=a, end_row=HEAD_TOP, end_column=b)
    from datetime import timedelta
    for j, (n, s, e) in enumerate(weeks):
        c = FIRST_WEEK_COL + j
        cur = n == data.get("current_week")
        _cell(ws, HEAD_TOP + 1, c, n, PLAN if cur else HEAD, Font(bold=True, size=8, color="FFFFFF" if cur else "333333"))
        monday = s - timedelta(days=s.weekday())
        for di in range(7):
            d = monday + timedelta(days=di)
            inside = s <= d <= e
            fill = (MONTH_A if (d.month - 4) % 2 == 0 else MONTH_B) if inside else GREY
            _cell(ws, HEAD_TOP + 2 + di, c, d.day if inside else None, fill, Font(size=8))
        ws.column_dimensions[get_column_letter(c)].width = 3.6

    # ---- body
    names = [u["name"] for u in data.get("assignees") or []]
    lists = wb.create_sheet("_lists")
    for i, nm in enumerate(names, 1):
        lists.cell(row=i, column=1, value=nm)
    lists.sheet_state = "veryHidden"
    dv_freq = DataValidation(type="list", formula1='"' + ",".join(FREQ_CHOICES) + '"', allow_blank=True)
    dv_freq.error, dv_freq.errorTitle = "Pick a frequency from the list", "Frequency"
    dv_user = DataValidation(type="list", formula1=f"=_lists!$A$1:$A${max(1, len(names))}", allow_blank=True)
    dv_user.error, dv_user.errorTitle = "Pick a person from the list (or leave it blank)", "Assigned to"
    ws.add_data_validation(dv_freq)
    ws.add_data_validation(dv_user)
    users = {u["id"]: u["name"] for u in data.get("assignees") or []}
    cats = {c["id"]: c for c in data.get("categories") or []}
    week_start = {n: s for n, s, _ in weeks}

    row, sl, cat_id = BODY_TOP, 0, None
    for r in data["rows"]:
        if r["asset"]["category_id"] != cat_id:
            cat_id = r["asset"]["category_id"]
            cat = cats.get(cat_id, {"name": r["asset"]["category"], "default_user_id": None})
            _cell(ws, row, 1, f"{cat['name'].upper()} SYSTEM", CAT, Font(bold=True), LEFT)
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=2)
            _cell(ws, row, 3, "Frequency", CAT, Font(bold=True, size=9))
            d = _cell(ws, row, 4, users.get(cat.get("default_user_id")) or None, TYPE, Font(size=9, italic=True), LEFT)
            dv_user.add(d)
            for c in range(FIRST_WEEK_COL, last_week_col + 1):
                _cell(ws, row, c, None, CAT)
            ws.cell(row=row, column=key_col, value=f"cat:{cat_id}")
            row += 1
        st = _state(r)
        freq = st["frequency"]
        sl += 1
        _cell(ws, row, 1, sl, GREY, Font(size=9))
        _cell(ws, row, 2, r["asset"]["name"], GREY, Font(bold=True, size=10), LEFT)
        f = _cell(ws, row, 3, "No PPM" if freq == "none" else FREQ_LABELS.get(freq, "—") if freq else "—", TYPE, Font(size=9))
        dv_freq.add(f)
        u = _cell(ws, row, 4, users.get(st["assigned_user_id"]) or (r["schedule"] or {}).get("assigned_name") or None,
                  TYPE, Font(size=9), LEFT)
        dv_user.add(u)
        closed_weeks, closed_periods = _closed(r, freq, week_start)
        start = (r["schedule"] or {}).get("start_date")
        letter = LETTER.get(freq, "x")
        ticked = set(st["weeks"])
        for j, (n, s, _) in enumerate(weeks):
            c = FIRST_WEEK_COL + j
            if freq == "weekly":
                _cell(ws, row, c, "W", GREY, Font(size=8, color="666666"))
            elif n in closed_weeks:
                done = closed_weeks[n] == "done"
                _cell(ws, row, c, "✓" if done else "–", DONE if done else SKIP, Font(bold=True, size=8, color="FFFFFF" if done else "333333"))
            elif freq in LETTER and (period_of(freq, s)[0] in closed_periods or (start and s.isoformat() < start
                                                                                 and period_of(freq, s)[1].isoformat() < start)):
                _cell(ws, row, c, None, GREY)
            else:
                _cell(ws, row, c, letter if n in ticked else None, TYPE, Font(bold=True, size=9))
        ws.cell(row=row, column=key_col, value=r["key"])
        row += 1
    last_row = row - 1

    # a typed mark turns blue like a planned week on the page (closed ✓ / – and weekly W stay as they are)
    first = f"{get_column_letter(FIRST_WEEK_COL)}{BODY_TOP}"
    ws.conditional_formatting.add(
        f"{first}:{get_column_letter(last_week_col)}{max(BODY_TOP, last_row)}",
        FormulaRule(formula=[f'AND(LEN(TRIM({first}))>0,{first}<>"✓",{first}<>"–",{first}<>"W")'],
                    fill=PLAN, font=Font(bold=True, color="FFFFFF"), stopIfTrue=True))

    ws.column_dimensions["A"].width = 6
    ws.column_dimensions["B"].width = 26
    ws.column_dimensions["C"].width = 13
    ws.column_dimensions["D"].width = 20
    ws.column_dimensions[get_column_letter(key_col)].hidden = True
    ws.freeze_panes = ws.cell(row=BODY_TOP, column=FIRST_WEEK_COL)
    ws.sheet_view.zoomScale = 90
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{HEAD_TOP}:{HEAD_TOP + 8}"

    how = wb.create_sheet("How to fill in")
    for i, line in enumerate([
        "How to fill in this PPM plan",
        "1. Type only in the yellow boxes. Do not add, remove or move rows or columns.",
        "2. FREQUENCY: pick one from the drop-down (— = not planned, No PPM = this equipment needs no PPM).",
        "3. ASSIGNED TO: pick the person who does the PPM (blank = keep the current person / the system's default).",
        "   The ASSIGNED TO box on a system heading row is that system's default person.",
        "4. Weeks: type the frequency letter (Y, H, Q, M) or any mark such as x in ONE week of every period:",
        "   Monthly = one week per month · Quarterly = one per quarter · Half-yearly = one per half · Yearly = one in the year.",
        "   Weekly needs no marks (it runs every week). Clear a box to remove that week.",
        "5. Grey boxes are information only: ✓ done / – skipped jobs, weeks before a schedule starts, weekly W.",
        "6. Upload the file in Maintenance → PPM schedules → Year planner → Upload sheet. You will see what changes",
        "   for each equipment (and any mistakes) before anything is saved.",
    ], 1):
        how.cell(row=i, column=1, value=line).font = Font(bold=(i == 1), size=12 if i == 1 else 11)
    how.column_dimensions["A"].width = 120

    meta = wb.create_sheet("_meta")
    for i, v in enumerate([MARK, mall.id, mall.code, fy, nw], 1):
        meta.cell(row=i, column=1, value=v)
    meta.sheet_state = "veryHidden"
    wb.active = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# =========================================================================== upload
def _freq(text):
    t = str(text or "").strip().lower().replace("-", " ").replace("_", " ")
    if t in ("", "—", "–", "none planned", "not planned"):
        return ""
    if t in ("no ppm", "noppm", "none", "na", "n/a"):
        return "none"
    table = {"weekly": "weekly", "w": "weekly", "monthly": "monthly", "m": "monthly", "quarterly": "quarterly",
             "q": "quarterly", "half yearly": "half_yearly", "halfyearly": "half_yearly", "h": "half_yearly",
             "yearly": "yearly", "annual": "yearly", "y": "yearly"}
    if t in table:
        return table[t]
    raise ValueError(f"Unknown frequency “{text}” – pick one from the drop-down")


def read(mall, fy, data, stream):
    """Parse an uploaded planner sheet → {"rows": {key: {...}}, "defaults": {cat_id: name}} (raises ApiError)."""
    try:
        wb = load_workbook(stream, data_only=True)
    except Exception:
        raise ApiError("This is not an Excel (.xlsx) file")
    if "_meta" not in wb.sheetnames or wb["_meta"]["A1"].value != MARK:
        raise ApiError("This is not a PPM plan sheet from this app – use Download sheet on the Year planner")
    meta = wb["_meta"]
    if str(meta["A2"].value) != str(mall.id):
        raise ApiError(f"This sheet is for project {meta['A3'].value}, not {mall.code}")
    if str(meta["A4"].value) != str(fy):
        raise ApiError(f"This sheet is for FY {meta['A4'].value}-{str(int(meta['A4'].value) + 1)[-2:]} – open that year on the planner to upload it")
    nw = len(fy_weeks(fy))
    if int(meta["A5"].value or 0) != nw:
        raise ApiError("The sheet's weeks do not match this financial year – download a fresh sheet")
    ws = wb.worksheets[0]
    key_col = FIRST_WEEK_COL + nw
    out_rows, defaults = {}, {}
    for row in range(BODY_TOP, ws.max_row + 1):
        key = ws.cell(row=row, column=key_col).value
        if not key:
            continue
        key = str(key)
        if key.startswith("cat:"):
            defaults[key[4:]] = str(ws.cell(row=row, column=4).value or "").strip()
            continue
        marks = []
        for j in range(nw):
            v = ws.cell(row=row, column=FIRST_WEEK_COL + j).value
            if v is not None and str(v).strip() and str(v).strip() not in CLOSED_MARKS:
                marks.append(j + 1)
        out_rows[key] = {"freq": ws.cell(row=row, column=3).value, "person": str(ws.cell(row=row, column=4).value or "").strip(),
                         "weeks": marks, "excel_row": row}
    if not out_rows:
        raise ApiError("The sheet has no equipment rows – download a fresh sheet and keep its layout")
    return {"rows": out_rows, "defaults": defaults}


def diff(data, sheet):
    """Compare the sheet with the current plan → (rows to save, system defaults to save, preview list)."""
    by_name = {}
    for u in data.get("assignees") or []:
        by_name.setdefault(u["name"].strip().lower(), u["id"])
    weeks = {n: s for n, s, _ in fy_weeks(data["fy"])}
    cats = {str(c["id"]): c for c in data.get("categories") or []}
    users = {u["id"]: u["name"] for u in data.get("assignees") or []}

    defaults = {}
    for cid, name in sheet["defaults"].items():
        if cid not in cats:
            continue
        uid = by_name.get(name.lower()) if name else None
        if name and uid is None:
            continue  # unknown default person: reported on the rows that would need it
        if uid != cats[cid].get("default_user_id"):
            defaults[cid] = uid

    rows, preview = [], []
    for r in data["rows"]:
        got = sheet["rows"].get(r["key"])
        if got is None:
            continue
        cur = _state(r)
        name = r["asset"]["name"]
        item = {"key": r["key"], "asset": name, "category": r["asset"]["category"], "excel_row": got["excel_row"]}
        try:
            freq = _freq(got["freq"])
        except ValueError as e:
            preview.append({**item, "status": "error", "message": str(e)})
            continue
        uid = None
        if got["person"]:
            uid = by_name.get(got["person"].lower())
            if uid is None:
                preview.append({**item, "status": "error", "message": f"“{got['person']}” is not someone who can do PPM at this project"})
                continue
        closed_weeks, closed_periods = _closed(r, freq, weeks)
        is_closed = lambda n: n in closed_weeks or (  # noqa: E731 - week shown grey: closed by a recorded job
            freq in LETTER and freq != "weekly" and period_of(freq, weeks[n])[0] in closed_periods)
        cur_weeks = [] if cur["frequency"] in ("", "none", "weekly") else cur["weeks"]
        # marks in closed periods cannot be changed on the sheet (grey); keep the plan's own weeks there
        kept = [n for n in cur_weeks if n in weeks and is_closed(n)] if freq == cur["frequency"] else []
        marks = sorted({n for n in got["weeks"] if n in weeks and not is_closed(n)} | set(kept))
        if freq in ("", "none", "weekly"):
            marks = []
        same_person = uid is None or uid == cur["assigned_user_id"]
        if freq == cur["frequency"] and marks == cur_weeks and same_person:
            continue  # unchanged
        if not r["schedule"] and freq in ("", "none") and cur["frequency"] in ("", "none") and freq == cur["frequency"]:
            continue
        status = "new" if not r["schedule"] and freq not in ("", "none") else "removed" if r["schedule"] and freq in ("", "none") else "changed"
        bits = []
        if freq != cur["frequency"]:
            bits.append(f"{_label(cur['frequency'])} → {_label(freq)}")
        if marks != cur_weeks and freq not in ("", "none", "weekly"):
            open_marks = [n for n in marks if not is_closed(n)]
            bits.append(f"planned weeks {', '.join(map(str, open_marks)) or 'none'}"
                        + (f" (+{len(marks) - len(open_marks)} already done)" if len(marks) > len(open_marks) else ""))
        if not same_person:
            bits.append(f"assigned to {users.get(uid, '?')}")
        preview.append({**item, "status": status, "message": "; ".join(bits)})
        rows.append({"key": r["key"], "asset_id": r["asset"]["id"], "schedule_id": (r["schedule"] or {}).get("id"),
                     "frequency": freq or None, "weeks": marks, "assigned_user_id": uid or cur["assigned_user_id"]})
    return rows, defaults, preview


def _label(freq):
    return "No PPM" if freq == "none" else FREQ_LABELS.get(freq, "not planned") if freq else "not planned"
