"""The PPM year planner as an Excel sheet - same layout as the planner page (the paper "PPM calendar"):
title, AmbujaNeotia block, MONTH & YEAR / WEEK / Monday … Sunday header rows, then per system a heading row and
one row per equipment: SL No | SYSTEM | EQUIPMENT DETAILS | FREQUENCY | ASSIGNED TO | one column per week of the FY
(SYSTEM repeats the system heading on every equipment row - information only). Done / skipped weeks show the
frequency letter on green / grey and cannot be changed from the sheet. Sheets downloaded before the SYSTEM column
(no layout version in _meta) still upload.

Filling it in (yellow boxes): pick the Frequency and Assigned-to from the drop-downs and type the frequency's first
letter (Y yearly, H half-yearly, Q quarterly, M monthly) in ONE week box of every period; planned weeks are shown with
that letter. A letter that does not match the row's frequency is an error; 0 or blank = not planned; other marks from
older sheets (1, x) still count. Weekly needs no marks.
A system heading's ASSIGNED TO box is that system's default person. Greyed boxes are information only: weeks before
a schedule starts, weeks of a period already closed by a recorded job (✓ done / – skipped) and the weekly "W" row.

On upload the sheet is compared with the current plan (new / changed / removed / unchanged per equipment), run
through exactly the same checks as Save plan (one week per period, every period planned, a person to do it …),
shown as a preview, and saved through the same code. A hidden "_meta" sheet says which project and FY it is for;
a hidden column holds each row's key.

The BLANK TEMPLATE (build_template / read_template) is one sheet for every project: only the title, the calendar
header (months, weeks, days of the FY) and the column titles - no project, equipment or plan in it. Users fill one row
per equipment: PROJECT CODE | SL No | SYSTEM | EQUIPMENT DETAILS | FREQUENCY | ASSIGNED TO | the frequency letter in
the planned weeks. On upload each row is matched to that project's existing equipment (template_plan) and goes
through the same preview, checks and save as the project sheet; equipment not in the file is left as it is.
"""
import difflib
import re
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
FIRST_WEEK_COL = 6            # F: SL No | SYSTEM | EQUIPMENT DETAILS | FREQUENCY | ASSIGNED TO | weeks
COL_SYS, COL_EQ, COL_FREQ, COL_PERSON = 2, 3, 4, 5
SHEET_VERSION = 2             # _meta A6; version 1 = no SYSTEM column
LAYOUTS = {1: (5, 3, 4), 2: (6, COL_FREQ, COL_PERSON)}  # version -> (first week column, frequency, assigned to)
HEAD_TOP, BODY_TOP = 2, 11    # header rows 2-10, first body row 11
CLOSED_MARKS = {"✓", "–", "W"}
EMPTY_MARKS = {"0", "0.0"}    # typed 0 = not planned (same as blank)
PLAN_LETTERS = {"Y", "H", "Q", "M"}  # what a planned week shows / what to type (weekly rows need no marks)
TEMPLATE_MARK = "fm-ppm-plan-template"
T_FIRST_WEEK_COL = 7          # G: PROJECT CODE | SL No | SYSTEM | EQUIPMENT DETAILS | FREQUENCY | ASSIGNED TO | weeks
T_TITLES, T_BODY_TOP, T_ROWS = 11, 12, 600
T_FREQ_CHOICES = ["No PPM"] + [FREQ_LABELS[f] for f in ("weekly", "monthly", "quarterly", "half_yearly", "yearly")]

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


def _calendar_head(ws, weeks, first_col, head_top, current_week=None):
    """MONTH & YEAR (merged over its weeks) / WEEK / Monday … Sunday rows - the planner page's header."""
    from datetime import timedelta
    col, prev, start_col = first_col, None, first_col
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
        _cell(ws, head_top, a, f"{MON[m - 1]}-{str(y)[-2:]}", MONTH_A if i % 2 == 0 else MONTH_B, Font(bold=True, size=9))
        if b > a:
            ws.merge_cells(start_row=head_top, start_column=a, end_row=head_top, end_column=b)
    for j, (n, s, e) in enumerate(weeks):
        c = first_col + j
        cur = n == current_week
        _cell(ws, head_top + 1, c, n, PLAN if cur else HEAD, Font(bold=True, size=8, color="FFFFFF" if cur else "333333"))
        monday = s - timedelta(days=s.weekday())
        for di in range(7):
            d = monday + timedelta(days=di)
            inside = s <= d <= e
            fill = (MONTH_A if (d.month - 4) % 2 == 0 else MONTH_B) if inside else GREY
            _cell(ws, head_top + 2 + di, c, d.day if inside else None, fill, Font(size=8))
        ws.column_dimensions[get_column_letter(c)].width = 3.6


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
    ws.merge_cells(start_row=HEAD_TOP, start_column=1, end_row=HEAD_TOP + 6, end_column=COL_EQ)
    for col, text in ((1, "SL No"), (COL_SYS, "SYSTEM"), (COL_EQ, "EQUIPMENT DETAILS")):
        _cell(ws, HEAD_TOP + 7, col, text, HEAD, Font(bold=True))
        ws.merge_cells(start_row=HEAD_TOP + 7, start_column=col, end_row=HEAD_TOP + 8, end_column=col)
    for i, label in enumerate(["MONTH & YEAR →", "WEEK →"] + DOW):
        _cell(ws, HEAD_TOP + i, COL_FREQ, label, HEAD, Font(bold=True, size=9), LEFT)
    _cell(ws, HEAD_TOP, COL_PERSON, "ASSIGNED TO", HEAD, Font(bold=True, size=9))
    ws.merge_cells(start_row=HEAD_TOP, start_column=COL_PERSON, end_row=HEAD_TOP + 8, end_column=COL_PERSON)

    _calendar_head(ws, weeks, FIRST_WEEK_COL, HEAD_TOP, data.get("current_week"))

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
    locked = wb.create_sheet("_closed")  # 1 = week box that is not typed in (done / skipped / weekly W): no blue
    locked.sheet_state = "veryHidden"
    users = {u["id"]: u["name"] for u in data.get("assignees") or []}
    cats = {c["id"]: c for c in data.get("categories") or []}
    week_start = {n: s for n, s, _ in weeks}

    row, sl, cat_id = BODY_TOP, 0, None
    for r in data["rows"]:
        if r["asset"]["category_id"] != cat_id:
            cat_id = r["asset"]["category_id"]
            cat = cats.get(cat_id, {"name": r["asset"]["category"], "default_user_id": None})
            _cell(ws, row, 1, f"{cat['name'].upper()} SYSTEM", CAT, Font(bold=True), LEFT)
            ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=COL_EQ)
            _cell(ws, row, COL_FREQ, "Frequency", CAT, Font(bold=True, size=9))
            d = _cell(ws, row, COL_PERSON, users.get(cat.get("default_user_id")) or None, TYPE, Font(size=9, italic=True), LEFT)
            dv_user.add(d)
            for c in range(FIRST_WEEK_COL, last_week_col + 1):
                _cell(ws, row, c, None, CAT)
            ws.cell(row=row, column=key_col, value=f"cat:{cat_id}")
            row += 1
        st = _state(r)
        freq = st["frequency"]
        sl += 1
        _cell(ws, row, 1, sl, GREY, Font(size=9))
        _cell(ws, row, COL_SYS, cat["name"], GREY, Font(size=9), LEFT)
        _cell(ws, row, COL_EQ, r["asset"]["name"], GREY, Font(bold=True, size=10), LEFT)
        f = _cell(ws, row, COL_FREQ, "No PPM" if freq == "none" else FREQ_LABELS.get(freq, "—") if freq else "—", TYPE, Font(size=9))
        dv_freq.add(f)
        u = _cell(ws, row, COL_PERSON, users.get(st["assigned_user_id"]) or (r["schedule"] or {}).get("assigned_name") or None,
                  TYPE, Font(size=9), LEFT)
        dv_user.add(u)
        closed_weeks, closed_periods = _closed(r, freq, week_start)
        start = (r["schedule"] or {}).get("start_date")
        ticked = set(st["weeks"])
        letter = LETTER.get(freq, "x")
        for j, (n, s, _) in enumerate(weeks):
            c = FIRST_WEEK_COL + j
            if freq == "weekly":
                _cell(ws, row, c, "W", GREY, Font(size=8, color="666666"))
                locked.cell(row=row, column=c, value=1)
            elif n in closed_weeks:  # done (green) / skipped (grey): the frequency letter, cannot be changed here
                done = closed_weeks[n] == "done"
                mark = LETTER.get(freq) or ("✓" if done else "–")
                _cell(ws, row, c, mark, DONE if done else SKIP, Font(bold=True, size=8, color="FFFFFF" if done else "333333"))
                locked.cell(row=row, column=c, value=1)
            elif freq in LETTER and (period_of(freq, s)[0] in closed_periods or (start and s.isoformat() < start
                                                                                 and period_of(freq, s)[1].isoformat() < start)):
                _cell(ws, row, c, None, GREY)
            else:
                _cell(ws, row, c, letter if n in ticked else None, TYPE, Font(bold=True, size=9))
        ws.cell(row=row, column=key_col, value=r["key"])
        row += 1
    last_row = row - 1

    # a typed letter turns blue like a planned week on the page (done / skipped weeks and weekly W keep their colour)
    first = f"{get_column_letter(FIRST_WEEK_COL)}{BODY_TOP}"
    ws.conditional_formatting.add(
        f"{first}:{get_column_letter(last_week_col)}{max(BODY_TOP, last_row)}",
        FormulaRule(formula=[f'AND(LEN(TRIM({first}))>0,TRIM({first})<>"0",_closed!{first}<>1)'],
                    fill=PLAN, font=Font(bold=True, color="FFFFFF"), stopIfTrue=True))

    for col, width in ((1, 6), (COL_SYS, 16), (COL_EQ, 26), (COL_FREQ, 13), (COL_PERSON, 20)):
        ws.column_dimensions[get_column_letter(col)].width = width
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
        "   SYSTEM shows which system (type of equipment) the row belongs to - information only.",
        "3. ASSIGNED TO: pick the person who does the PPM (blank = keep the current person / the system's default).",
        "   The ASSIGNED TO box on a system heading row is that system's default person.",
        "4. Weeks: type the frequency's first letter in ONE week of every period - Y yearly, H half-yearly, Q quarterly,",
        "   M monthly (it must match the row's FREQUENCY; 0 or blank = not planned):",
        "   Monthly = one week per month · Quarterly = one per quarter · Half-yearly = one per half · Yearly = one in the year.",
        "   Weekly needs no marks (it runs every week). Clear a box to remove that week.",
        "5. Green (done) and grey (skipped) weeks show the letter of a job already recorded - they cannot be changed here.",
        "   Plain grey boxes are information only too: weeks before a schedule starts and the weekly W.",
        "6. Upload the file in Maintenance → PPM schedules → Year planner → Upload sheet. You will see what changes",
        "   for each equipment (and any mistakes) before anything is saved.",
    ], 1):
        how.cell(row=i, column=1, value=line).font = Font(bold=(i == 1), size=12 if i == 1 else 11)
    how.column_dimensions["A"].width = 120

    meta = wb.create_sheet("_meta")
    for i, v in enumerate([MARK, mall.id, mall.code, fy, nw, SHEET_VERSION], 1):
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
    first_col, freq_col, person_col = LAYOUTS.get(int(meta["A6"].value or 1), LAYOUTS[SHEET_VERSION])
    key_col = first_col + nw
    out_rows, defaults = {}, {}
    for row in range(BODY_TOP, ws.max_row + 1):
        key = ws.cell(row=row, column=key_col).value
        if not key:
            continue
        key = str(key)
        if key.startswith("cat:"):
            defaults[key[4:]] = str(ws.cell(row=row, column=person_col).value or "").strip()
            continue
        marks, letter_at = [], {}
        for j in range(nw):
            v = ws.cell(row=row, column=first_col + j).value
            t = str(v).strip() if v is not None else ""
            if t and t not in CLOSED_MARKS and t not in EMPTY_MARKS:
                marks.append(j + 1)
                if t.upper() in PLAN_LETTERS:
                    letter_at[j + 1] = t.upper()
        out_rows[key] = {"freq": ws.cell(row=row, column=freq_col).value,
                         "person": str(ws.cell(row=row, column=person_col).value or "").strip(),
                         "weeks": marks, "letter_at": letter_at, "excel_row": row}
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
        letters = ({lt for n, lt in got["letter_at"].items() if not (n in weeks and is_closed(n))}
                   if "letter_at" in got else got.get("letters"))
        bad = letter_error(freq, letters)
        if bad:
            preview.append({**item, "status": "error", "message": bad})
            continue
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


def letter_error(freq, letters):
    """A typed week letter must be the row's frequency letter (Y / H / Q / M); '' when fine."""
    if freq not in LETTER or freq == "weekly" or not letters:
        return ""
    wrong = sorted(set(letters) - {LETTER[freq]})
    if not wrong:
        return ""
    return (f"{FREQ_LABELS[freq]} is planned with “{LETTER[freq]}” in its weeks – the row has "
            + ", ".join(f"“{w}”" for w in wrong) + " (fix the letter or the frequency)")


def _label(freq):
    return "No PPM" if freq == "none" else FREQ_LABELS.get(freq, "not planned") if freq else "not planned"


# =========================================================================== blank template (all projects)
T_COLS = [("PROJECT CODE", 11), ("SL No", 6), ("SYSTEM", 16), ("EQUIPMENT DETAILS", 26), ("FREQUENCY", 13), ("ASSIGNED TO", 20)]


def build_template(fy, title) -> bytes:
    """The year planner's layout with nothing in it: title, calendar header, column titles and empty yellow rows."""
    weeks = fy_weeks(fy)
    nw = len(weeks)
    last_week_col = T_FIRST_WEEK_COL + nw - 1
    label = f"FY {fy}-{str(fy + 1)[-2:]}"
    wb = Workbook()
    ws = wb.active
    ws.title = f"PPM plan template FY {fy}-{str(fy + 1)[-2:]}"

    _cell(ws, 1, 1, f"{title} · BLANK TEMPLATE (any project)", NAVY, Font(bold=True, color="FFFFFF", size=13), LEFT)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last_week_col)
    ws.row_dimensions[1].height = 24
    _cell(ws, HEAD_TOP, 1, f"AmbujaNeotia\nPPM CALENDAR · {label}\nOne row per equipment - any project",
          None, Font(bold=True, size=12, color="0B1730"))
    ws.merge_cells(start_row=HEAD_TOP, start_column=1, end_row=HEAD_TOP + 8, end_column=5)
    for i, text in enumerate(["MONTH & YEAR →", "WEEK →"] + DOW):
        _cell(ws, HEAD_TOP + i, 6, text, HEAD, Font(bold=True, size=9), LEFT)
    _calendar_head(ws, weeks, T_FIRST_WEEK_COL, HEAD_TOP)
    for c, (text, width) in enumerate(T_COLS, 1):
        _cell(ws, T_TITLES, c, text, HEAD, Font(bold=True, size=9))
        ws.column_dimensions[get_column_letter(c)].width = width
    for c in range(T_FIRST_WEEK_COL, last_week_col + 1):
        _cell(ws, T_TITLES, c, None, HEAD)
    ws.row_dimensions[T_TITLES].height = 22

    last = T_BODY_TOP + T_ROWS - 1
    for r in range(T_BODY_TOP, last + 1):
        for c in range(1, last_week_col + 1):
            _cell(ws, r, c, None, TYPE, Font(size=9, bold=c >= T_FIRST_WEEK_COL), LEFT if 1 < c < T_FIRST_WEEK_COL else CENTER)

    first, wl = get_column_letter(T_FIRST_WEEK_COL), get_column_letter(last_week_col)
    dv_freq = DataValidation(type="list", formula1='"' + ",".join(T_FREQ_CHOICES) + '"', allow_blank=True)
    dv_freq.error, dv_freq.errorTitle = "Pick a frequency from the list", "Frequency"
    dv_freq.add(f"E{T_BODY_TOP}:E{last}")
    dv_week = DataValidation(type="list", formula1='"' + ",".join(["Y", "H", "Q", "M"]) + '"', allow_blank=True)
    dv_week.error = "Type the frequency's first letter: Y yearly, H half-yearly, Q quarterly, M monthly"
    dv_week.errorTitle = "Planned week"
    dv_week.add(f"{first}{T_BODY_TOP}:{wl}{last}")
    ws.add_data_validation(dv_freq)
    ws.add_data_validation(dv_week)
    # a letter that does not fit the row's frequency turns red, a right one blue
    tl = f"{first}{T_BODY_TOP}"
    want = (f'IF($E{T_BODY_TOP}="Yearly","Y",IF($E{T_BODY_TOP}="Half-yearly","H",'
            f'IF($E{T_BODY_TOP}="Quarterly","Q",IF($E{T_BODY_TOP}="Monthly","M","?"))))')
    area = f"{tl}:{wl}{last}"
    ws.conditional_formatting.add(area, FormulaRule(
        formula=[f'AND(LEN(TRIM({tl}))>0,TRIM({tl})<>"0",UPPER(TRIM({tl}))<>{want})'],
        fill=PatternFill("solid", fgColor="E5484D"), font=Font(bold=True, color="FFFFFF"), stopIfTrue=True))
    ws.conditional_formatting.add(area, FormulaRule(
        formula=[f'AND(LEN(TRIM({tl}))>0,TRIM({tl})<>"0")'], fill=PLAN, font=Font(bold=True, color="FFFFFF"), stopIfTrue=True))

    ws.freeze_panes = ws.cell(row=T_BODY_TOP, column=T_FIRST_WEEK_COL)
    ws.sheet_view.zoomScale = 90
    ws.page_setup.orientation = "landscape"
    ws.page_setup.fitToWidth, ws.page_setup.fitToHeight = 1, 0
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.print_title_rows = f"{HEAD_TOP}:{T_TITLES}"

    how = wb.create_sheet("How to fill in")
    for i, line in enumerate([
        "How to fill in this PPM plan template",
        f"This template is for {label} and works for every project. Fill one row per equipment, in the yellow boxes.",
        "1. PROJECT CODE: the project's short code, e.g. RVM (Masters → Projects). One file can hold several projects.",
        "2. SL No: optional, for your own numbering.",
        "3. SYSTEM: optional, e.g. Electrical, HVAC. If filled it must be the equipment's system.",
        "4. EQUIPMENT DETAILS: the equipment exactly as it is named in the app, e.g. DG #1 (Masters → Project configuration).",
        "5. FREQUENCY: pick from the drop-down - No PPM, Weekly, Monthly, Quarterly, Half-yearly or Yearly.",
        "6. ASSIGNED TO: the person who does the PPM (their name or username). Blank = the current person / system default.",
        "7. Weeks: type the frequency's first letter in ONE week of every period:",
        "   Yearly = Y once in the year · Half-yearly = H once in each half · Quarterly = Q once in each quarter ·",
        "   Monthly = M once in each month. Weekly needs no letters (it runs every week).",
        "   A letter that does not match the FREQUENCY turns red and is refused on upload.",
        "8. Upload it on Maintenance → PPM schedules → Year planner → Upload sheet. You see every change, project by",
        "   project, before anything is saved. Equipment that is not in the file keeps its current plan.",
        "   An equipment can have two rows with different frequencies (e.g. Monthly and Yearly).",
    ], 1):
        how.cell(row=i, column=1, value=line).font = Font(bold=(i == 1), size=12 if i == 1 else 11)
    how.column_dimensions["A"].width = 120

    meta = wb.create_sheet("_meta")
    for i, v in enumerate([TEMPLATE_MARK, fy, nw], 1):
        meta.cell(row=i, column=1, value=v)
    meta.sheet_state = "veryHidden"
    wb.active = 0
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def sheet_kind(raw: bytes) -> str:
    """'template' for the blank all-projects template, 'project' for anything else (read() checks it)."""
    try:
        wb = load_workbook(io.BytesIO(raw), read_only=True)
        kind = "template" if "_meta" in wb.sheetnames and wb["_meta"]["A1"].value == TEMPLATE_MARK else "project"
        wb.close()
        return kind
    except Exception:
        return "project"


def _text(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    return str(v).strip()


def read_template(fy, stream):
    """Rows typed into the blank template → [{excel_row, project, system, equipment, freq, person, weeks, letters}]."""
    try:
        wb = load_workbook(stream, data_only=True)
    except Exception:
        raise ApiError("This is not an Excel (.xlsx) file")
    meta = wb["_meta"]
    if str(meta["A2"].value) != str(fy):
        raise ApiError(f"This template is for FY {meta['A2'].value}-{str(int(meta['A2'].value) + 1)[-2:]} – "
                       "open that year on the planner to upload it")
    nw = len(fy_weeks(fy))
    if int(meta["A3"].value or 0) != nw:
        raise ApiError("The template's weeks do not match this financial year – download a fresh template")
    ws = wb.worksheets[0]
    out = []
    for row in range(T_BODY_TOP, ws.max_row + 1):
        vals = [_text(ws.cell(row=row, column=c).value) for c in range(1, T_FIRST_WEEK_COL)]
        marks, letters, other = [], set(), False
        for j in range(nw):
            t = _text(ws.cell(row=row, column=T_FIRST_WEEK_COL + j).value)
            if t and t not in EMPTY_MARKS:
                marks.append(j + 1)
                if t.upper() in PLAN_LETTERS:
                    letters.add(t.upper())
                else:
                    other = True
        project, _sl, system, equipment, freq, person = vals
        if not (project or system or equipment or freq or person or marks):
            continue
        out.append({"excel_row": row, "project": project, "system": system, "equipment": equipment, "freq": freq,
                    "person": person, "weeks": marks, "letters": letters, "other_marks": other})
    if not out:
        raise ApiError("The template has no rows filled in – one row per equipment: project code, equipment, "
                       "frequency and the letter in the planned weeks")
    return out


def _norm(text):
    return re.sub(r"[\s#._\-/]+", "", str(text or "").lower())


def _norm_system(text):
    return _norm(re.sub(r"\bsystems?\b", "", str(text or ""), flags=re.I))


def template_plan(trows, resolve_mall, payload_of, people_of):
    """Match template rows to each project's planner rows and compare them with the current plan.

    resolve_mall(code) -> (mall, "") or (None, reason); payload_of(mall) -> the planner payload;
    people_of(mall) -> [(username, display name)] of people who can do PPM there.
    Returns ([(mall, rows to save, preview)], [preview items of rows that could not be matched])."""
    general, groups, malls = [], {}, {}
    for t in trows:
        base = {"key": f"x{t['excel_row']}", "project": t["project"], "asset": t["equipment"] or "(no equipment)",
                "category": t["system"], "excel_row": t["excel_row"]}
        if not t["project"]:
            general.append({**base, "status": "error", "message": "Type the project code (e.g. RVM)"})
            continue
        mall, why = resolve_mall(t["project"])
        if mall is None:
            general.append({**base, "status": "error", "message": why})
            continue
        malls[mall.id] = mall
        groups.setdefault(mall.id, []).append((t, base))

    results = []
    for mid, items in groups.items():
        mall = malls[mid]
        data = payload_of(mall)
        people = {u.lower(): name for u, name in people_of(mall)}
        assets = {}
        for r in data["rows"]:
            a = assets.setdefault(r["asset"]["id"], {"brief": r["asset"], "rows": []})
            a["rows"].append(r)
        by_name = {}
        for a in assets.values():
            by_name.setdefault(_norm(a["brief"]["name"]), []).append(a)
        names = sorted({a["brief"]["name"] for a in assets.values()})
        errors, ok = [], {}
        for t, base in items:
            bad = lambda msg: errors.append({**base, "project": mall.code, "status": "error", "message": msg})  # noqa: E731
            if not t["equipment"]:
                bad("Type the equipment, e.g. DG #1")
                continue
            found = by_name.get(_norm(t["equipment"]), [])
            if not found:
                close = difflib.get_close_matches(t["equipment"], names, n=3, cutoff=0.6)
                bad(f"“{t['equipment']}” is not equipment of {mall.code}"
                    + (f" – did you mean {', '.join(close)}?" if close else " – check Masters → Project configuration"))
                continue
            if len(found) > 1:
                bad(f"“{t['equipment']}” matches several equipment at {mall.code} – use the exact name")
                continue
            a = found[0]
            if t["system"] and _norm_system(t["system"]) != _norm_system(a["brief"]["category"]):
                bad(f"{a['brief']['name']} is in {a['brief']['category']}, not “{t['system']}”")
                continue
            if not t["freq"]:
                bad("Pick a frequency")
                continue
            try:
                freq = _freq(t["freq"])
            except ValueError as e:
                bad(str(e))
                continue
            if not freq:
                bad("Pick a frequency (to stop a PPM, change it on the planner)")
                continue
            msg = letter_error(freq, t["letters"])
            if msg:
                bad(msg)
                continue
            if freq in LETTER and freq != "weekly" and t["other_marks"]:
                bad(f"Type “{LETTER[freq]}” in the planned weeks (other marks are not used in the template)")
                continue
            person = t["person"]
            if person and person.lower() in people:
                person = people[person.lower()]
            base = {**base, "asset": a["brief"]["name"], "category": a["brief"]["category"], "project": mall.code}
            ok.setdefault(a["brief"]["id"], []).append((t, base, freq, person))

        sheet = {"rows": {}, "defaults": {}}
        extra_rows, previews_for = [], {}
        for aid, entries in ok.items():
            a = assets[aid]
            freqs = [f for _, _, f, _ in entries]
            dup = {f for f in freqs if freqs.count(f) > 1}
            if dup or ("none" in freqs and len(freqs) > 1):
                for t, base, f, _ in entries:
                    errors.append({**base, "status": "error", "message": (
                        f"{a['brief']['name']} is listed twice as {_label(next(iter(dup)))}" if dup
                        else f"{a['brief']['name']} cannot be No PPM and also have a frequency")})
                continue
            sched_rows = [r for r in a["rows"] if r["schedule"]]
            plain = [r for r in a["rows"] if not r["schedule"]]
            used, pairs, rest = set(), [], []
            for e in entries:
                m = next((r for r in sched_rows if r["schedule"]["frequency"] == e[2] and r["key"] not in used), None)
                if m:
                    used.add(m["key"])
                    pairs.append((e, m["key"]))
                else:
                    rest.append(e)
            free = [r for r in sched_rows if r["key"] not in used]
            if rest and free and not (len(rest) == 1 and len(free) == 1):
                have = ", ".join(_label(r["schedule"]["frequency"]) for r in sched_rows)
                for t, base, f, _ in rest:
                    errors.append({**base, "status": "error", "message": (
                        f"{a['brief']['name']} already has {have} PPM – use that frequency in the template, "
                        "or change it on the planner")})
                continue
            if rest and free:
                pairs.append((rest[0], free[0]["key"]))
            elif rest:
                for i, e in enumerate(rest):
                    if i == 0 and plain:
                        pairs.append((e, plain[0]["key"]))
                    else:
                        key = f"n{aid}-{e[2]}"
                        extra_rows.append({"key": key, "asset": a["brief"], "schedule": None, "plan_weeks": [], "cells": []})
                        pairs.append((e, key))
            for (t, base, f, person), key in pairs:
                sheet["rows"][key] = {"freq": t["freq"], "person": person, "weeks": t["weeks"], "letters": t["letters"],
                                      "excel_row": t["excel_row"]}
                previews_for[key] = base

        rows, _defaults, preview = diff({**data, "rows": data["rows"] + extra_rows}, sheet) if sheet["rows"] else ([], {}, [])
        for p in preview:
            p["project"] = mall.code
        results.append((mall, rows, errors + preview))
    return results, general
