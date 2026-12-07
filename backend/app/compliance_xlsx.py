"""Legal compliance register as an Excel template (download) and reading it back (upload).

The template has an Instructions sheet, the 'Legal compliance register' sheet (one row per licence, dropdowns,
date / number checks, a calculated status preview) and a Lists sheet (dropdown values and the requirement names).
Record ID: filled for existing records (so a re-upload updates them); blank = a new record.
"""
import io
from datetime import date, datetime, timedelta

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .clock import local_now
from .utils import ApiError

SHEET = "Legal compliance register"
ROWS = 2000            # rows that carry dropdowns / checks in the template
MAX_ROWS = 5000        # rows read from an upload
FONT = "Arial"
BRAND = "1F66BE"
HEAD_FILL = PatternFill("solid", fgColor=BRAND)
REQ_FILL = PatternFill("solid", fgColor="184F95")
SYS_FILL = PatternFill("solid", fgColor="7A8599")
EX_FILL = PatternFill("solid", fgColor="FFF8E1")
CALC_FILL = PatternFill("solid", fgColor="F1F4F8")
THIN = Side(style="thin", color="D3D9E3")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
HEAD_FONT = Font(name=FONT, bold=True, color="FFFFFF", size=10)
BODY = Font(name=FONT, size=10)
MUTED = Font(name=FONT, size=10, color="6B778C")

STAGE_TEXT = {"obtained": "Licence in hand", "applied": "Renewal applied", "not_obtained": "Not obtained", "not_applicable": "Not applicable"}
VALIDITY_TEXT = {"one_time": "One time", "years": "Years", "months": "Months"}
EXAMPLE_MARK = "EXAMPLE"

# (header, key, required, width, kind, help)
COLS = [
    ("Record ID", "id", False, 10, "sys", "The record's number in the app (shown in the register's ID column). Filled in when you download existing records - keep it and that record is updated. Leave it blank for a new record. Do not change it."),
    ("Project code", "project", True, 13, "list:project", "Code of the project (one of your projects), e.g. RVM."),
    ("Company", "company", False, 26, "list:company", "Company / legal entity holding the licence - one of Masters → Companies (name or code). Unknown companies are rejected."),
    ("Category", "category", True, 20, "list:category", "Scope of work, e.g. Fire - one of Masters → Compliance requirements. Unknown categories are rejected."),
    ("Particulars", "particulars", True, 32, "text", "Name of the licence / approval / policy. Use a requirement name from the Lists sheet so authority, Act and validity are taken from it."),
    ("Location / block", "location", False, 18, "text", "Optional: block, tower, lift no., DG set no. …"),
    ("No. of units", "quantity", False, 9, "int", "Optional whole number."),
    ("Licence / registration no.", "licence_no", False, 22, "text", "As printed on the licence."),
    ("Issuing authority", "authority", False, 24, "text", "New records: blank = taken from the requirement."),
    ("Rules / Act", "act", False, 24, "text", "New records: blank = taken from the requirement."),
    ("Validity type", "validity", False, 12, "list:validity", "One time, Years or Months. New records: blank = taken from the requirement."),
    ("Validity period", "validity_n", False, 10, "int", "Number of years or months (blank for One time)."),
    ("Issue date", "issue_date", False, 13, "date", "dd-mmm-yyyy, e.g. 15-Apr-2026."),
    ("Expiry date", "expiry_date", False, 13, "date", "dd-mmm-yyyy. Blank = worked out from Issue date + validity (one day before the anniversary). Leave blank for One time."),
    ("Stage", "stage", True, 16, "list:stage", "Licence in hand, Renewal applied, Not obtained or Not applicable."),
    ("Renewal applied on", "applied_on", False, 13, "date", "Only when Stage = Renewal applied."),
    ("Application no.", "application_ref", False, 18, "text", "Only when Stage = Renewal applied."),
    ("Remarks", "remarks", False, 34, "text", "Required when Stage = Not applicable (the reason)."),
    ("Status today (calculated)", "status", False, 20, "calc", "A preview worked out from the dates - not uploaded. The app always works out the real status."),
]
KEY_OF_HEADER = {h.lower(): k for h, k, *_ in COLS}
REQUIRED_HEADERS = ("project", "category", "particulars", "stage")


def _status_formula(r, col):
    stg, exp, iss, vt, vn = (f"{col[k]}{r}" for k in ("stage", "expiry_date", "issue_date", "validity", "validity_n"))
    eff = (f'IF({exp}<>"",{exp},IF(AND({iss}<>"",{vt}="Years",{vn}<>""),EDATE({iss},12*{vn})-1,'
           f'IF(AND({iss}<>"",{vt}="Months",{vn}<>""),EDATE({iss},{vn})-1,"")))')
    return (f'=IF({col["project"]}{r}="","",IF({stg}="Not applicable","Not applicable",IF({stg}="Not obtained","Not obtained",'
            f'IF({stg}="Renewal applied","Renewal applied",IF({eff}="",IF({vt}="One time","Valid (one time)","Valid"),'
            f'IF({eff}<TODAY(),"Expired",IF({eff}-TODAY()<=__WIN__,"Due for renewal","Valid")))))))')


def _instructions(ws, window):
    ws.sheet_view.showGridLines = False
    for col, w in (("A", 3), ("B", 26), ("C", 12), ("D", 62), ("E", 30)):
        ws.column_dimensions[col].width = w
    ws["B2"] = "Legal compliance register – Excel upload"
    ws["B2"].font = Font(name=FONT, bold=True, size=16, color="0F172A")
    ws["B3"] = f"Downloaded {local_now():%d %b %Y %H:%M}. Upload it on Compliance → Compliance register → Upload register."
    ws["B3"].font = MUTED
    r = 5
    ws.cell(r, 2, "How it works").font = Font(name=FONT, bold=True, size=12, color=BRAND)
    for text in [
        "One row per licence / approval / policy (per lift, DG set or block where they are licensed separately).",
        "Columns marked * are required for new records. Pick values from the dropdowns; dates as dd-mmm-yyyy (15-Apr-2026).",
        "Record ID blank = a NEW record. Record ID filled = that existing record is updated (the ID is shown in the register's ID column).",
        "Do not change Record IDs. When you copy a row to make a new record, clear its Record ID – otherwise the upload stops with an error.",
        "On an existing record, a blank cell keeps its current value. Nothing is ever deleted – rows you remove from the sheet stay in the app.",
        "Unknown projects, companies or categories are rejected – add companies and categories under Masters first.",
        "Expiry date left blank is worked out from Issue date + Validity. The status (valid / due / expired) is always worked out by the app.",
        "Every upload is checked first: New / Will update / Unchanged / Error per row. If any row has an error, nothing is saved.",
        "Licence copies / documents, earlier licences and the escalation matrix are not part of this sheet – add them in the app.",
        "Delete the yellow EXAMPLE row before uploading.",
    ]:
        r += 1
        ws.cell(r, 2, "•").alignment = Alignment(horizontal="right", vertical="top")
        c = ws.cell(r, 3, text)
        c.font, c.alignment = BODY, Alignment(wrap_text=True, vertical="top")
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=5)
        ws.row_dimensions[r].height = 15 if len(text) < 115 else 28
    r += 2
    ws.cell(r, 2, "Colour key").font = Font(name=FONT, bold=True, size=12, color=BRAND)
    for fill, ink, label, text in [
        (REQ_FILL, "FFFFFF", "Heading *", "Required column"), (HEAD_FILL, "FFFFFF", "Heading", "Optional column"),
        (SYS_FILL, "FFFFFF", "Record ID", "The app's record number – do not change"), (CALC_FILL, "3F4B5F", "Status today", "Calculated preview – not uploaded"),
        (EX_FILL, "3F4B5F", "Example row", "Shows the expected format – delete before uploading")]:
        r += 1
        c = ws.cell(r, 2, label)
        c.fill, c.font, c.border = fill, Font(name=FONT, bold=True, size=10, color=ink), BORDER
        ws.cell(r, 3, text).font = BODY
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
    r += 2
    ws.cell(r, 2, "Columns").font = Font(name=FONT, bold=True, size=12, color=BRAND)
    r += 1
    for j, h in enumerate(("Column", "Required", "What to enter"), 2):
        c = ws.cell(r, j, h)
        c.font, c.fill, c.border = HEAD_FONT, HEAD_FILL, BORDER
    ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=5)
    for header, _key, req, _w, kind, help_ in COLS:
        r += 1
        for j, val in enumerate((header, "Yes" if req else ("—" if kind in ("sys", "calc") else "No"), help_), 2):
            c = ws.cell(r, j, val)
            c.font, c.border, c.alignment = BODY, BORDER, Alignment(wrap_text=True, vertical="top")
        ws.cell(r, 2).font = Font(name=FONT, bold=True, size=10)
        ws.merge_cells(start_row=r, start_column=4, end_row=r, end_column=5)
        ws.row_dimensions[r].height = 15 if len(help_) < 95 else 28 if len(help_) < 190 else 40
    r += 2
    ws.cell(r, 2, f"'Due for renewal' window: {window} days before the expiry date.").font = MUTED


def build_template(projects, companies, categories, requirements, records, window):
    """projects: [(code, name)], companies: [name], categories: [(id, name)], requirements: [(category_name, name)],
    records: list of dicts keyed like COLS (empty list = blank template with one example row)."""
    wb = Workbook()
    _instructions(wb.active, window)
    wb.active.title = "Instructions"
    ws = wb.create_sheet(SHEET)
    lists = wb.create_sheet("Lists")

    src = {"project": [p[0] for p in projects] or ["—"], "company": companies or ["—"], "category": [c[1] for c in categories] or ["—"],
           "stage": list(STAGE_TEXT.values()), "validity": list(VALIDITY_TEXT.values())}
    ref = {}
    heads = [("Project code", "project"), ("Company", "company"), ("Category", "category"), ("Stage", "stage"), ("Validity type", "validity")]
    for j, (h, k) in enumerate(heads, 1):
        c = lists.cell(1, j, h)
        c.font, c.fill, c.border = HEAD_FONT, HEAD_FILL, BORDER
        for i, v in enumerate(src[k], 2):
            lists.cell(i, j, v).font = BODY
        col = get_column_letter(j)
        ref[k] = f"=Lists!${col}$2:${col}${len(src[k]) + 1}"
        lists.column_dimensions[col].width = 28 if k == "company" else 18
    j0 = len(heads) + 2
    for j, h in enumerate(("Requirement category", "Requirement (use as Particulars)"), j0):
        c = lists.cell(1, j, h)
        c.font, c.fill, c.border = HEAD_FONT, HEAD_FILL, BORDER
    for i, (cat, name) in enumerate(requirements, 2):
        lists.cell(i, j0, cat).font = BODY
        lists.cell(i, j0 + 1, name).font = BODY
    lists.column_dimensions[get_column_letter(j0)].width = 22
    lists.column_dimensions[get_column_letter(j0 + 1)].width = 34
    lists.freeze_panes = "A2"

    col = {k: get_column_letter(i) for i, (_h, k, *_r) in enumerate(COLS, 1)}
    ws.freeze_panes = "C2"
    for j, (header, key, req, width, kind, help_) in enumerate(COLS, 1):
        c = ws.cell(1, j, f"{header} *" if req else header)
        c.font, c.border = HEAD_FONT, BORDER
        c.fill = SYS_FILL if kind in ("sys", "calc") else REQ_FILL if req else HEAD_FILL
        c.alignment = Alignment(vertical="center", wrap_text=True)
        c.comment = Comment(help_, "Facility DSR", width=280, height=110)
        ws.column_dimensions[get_column_letter(j)].width = width
        rng = f"{get_column_letter(j)}2:{get_column_letter(j)}{ROWS + 1}"
        dv = None
        if kind.startswith("list:"):
            dv = DataValidation(type="list", formula1=ref[kind[5:]], allow_blank=True, showErrorMessage=True,
                                errorTitle=header, error=f"Choose a value from the list for {header}.")
        elif kind == "date":
            dv = DataValidation(type="date", operator="greaterThan", formula1="DATE(1950,1,1)", allow_blank=True,
                                showErrorMessage=True, errorTitle=header, error="Enter a date, e.g. 15-Apr-2026.")
        elif kind == "int":
            dv = DataValidation(type="whole", operator="between", formula1="0", formula2="9999", allow_blank=True,
                                showErrorMessage=True, errorTitle=header, error="Enter a whole number.")
        if dv:
            dv.add(rng)
            ws.add_data_validation(dv)
    ws.row_dimensions[1].height = 32
    ws.auto_filter.ref = f"A1:{get_column_letter(len(COLS))}1"

    example = not records
    data = records or [{
        "project": projects[0][0] if projects else "", "company": companies[0] if companies else None,
        "category": categories[0][1] if categories else "", "particulars": requirements[0][1] if requirements else "Fire licence",
        "location": "Tower B", "quantity": 1, "licence_no": "ABC/2026/04518", "validity": "Years", "validity_n": 1,
        "issue_date": date(local_now().year, 4, 15), "stage": "Licence in hand",
        "remarks": f"{EXAMPLE_MARK} – delete this row before uploading"}]
    last = max(len(data) + 1, 501)
    for i in range(2, last + 1):
        row = data[i - 2] if i - 2 < len(data) else None
        for j, (_h, key, _req, _w, kind, _help) in enumerate(COLS, 1):
            c = ws.cell(i, j)
            if kind == "calc":
                c.value = _status_formula(i, col).replace("__WIN__", str(int(window)))
                c.fill, c.font = CALC_FILL, Font(name=FONT, size=10, color="3F4B5F", italic=True)
            else:
                if row is not None:
                    c.value = row.get(key)
                c.font = MUTED if kind == "sys" else BODY
            if kind == "date":
                c.number_format = "dd-mmm-yyyy"
            if row is not None or kind == "calc":
                c.border = BORDER
            if example and i == 2 and kind != "calc":
                c.fill = EX_FILL
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# --------------------------------------------------------------------------- reading an upload
def _cell(v):
    if isinstance(v, str):
        v = v.strip()
        return v or None
    return v


def read_upload(data: bytes):
    """[(row number, {key: value})] from the 'Legal compliance register' sheet (blank rows skipped)."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    except Exception:  # noqa: BLE001 - any unreadable file
        raise ApiError("This is not an Excel (.xlsx) file the app can read – download the template and fill that in.")
    if SHEET not in wb.sheetnames:
        raise ApiError(f"The file has no '{SHEET}' sheet – download the template from the Compliance register page and fill that in.")
    ws = wb[SHEET]
    rows = ws.iter_rows(values_only=True)
    try:
        header = next(rows)
    except StopIteration:
        raise ApiError("The register sheet is empty.")
    keys = []
    for h in header:
        name = str(h or "").replace("*", "").strip().lower()
        keys.append(KEY_OF_HEADER.get(name))
    missing = [h for h, k, *_ in COLS if k in REQUIRED_HEADERS and k not in keys]
    if missing:
        raise ApiError(f"Columns missing or renamed: {', '.join(missing)} – download a fresh template and fill that in.")
    out = []
    for n, values in enumerate(rows, start=2):
        rec = {}
        for k, v in zip(keys, values):
            if k and k != "status":
                rec[k] = _cell(v)
        if not any(v is not None for v in rec.values()):
            continue
        out.append((n, rec))
        if len(out) > MAX_ROWS:
            raise ApiError(f"At most {MAX_ROWS} rows per upload – split the file.")
    wb.close()
    return out


def as_date(v, label):
    """A date from an Excel cell: a real date, or text such as 15-Apr-2026, 15/04/2026, 2026-04-15."""
    if v is None:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    text = str(v).strip()
    for fmt in ("%d-%b-%Y", "%d-%b-%y", "%d/%m/%Y", "%d-%m-%Y", "%Y-%m-%d", "%d.%m.%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ApiError(f"{label}: '{text}' is not a date – use dd-mmm-yyyy, e.g. 15-Apr-2026")


def as_int(v, label):
    if v is None:
        return None
    try:
        f = float(str(v).strip())
    except ValueError:
        raise ApiError(f"{label}: '{v}' is not a whole number")
    if f != int(f) or f < 0:
        raise ApiError(f"{label}: '{v}' is not a whole number")
    return int(f)


def as_text(v):
    if v is None:
        return None
    if isinstance(v, float) and v == int(v):
        v = int(v)
    if isinstance(v, (datetime, date)):
        v = v.strftime("%d-%b-%Y")
    return str(v).strip() or None


def expiry_from(issue, kind, n):
    """Issue date + N years / months - 1 day (as the register's form does; a day past the month's end rolls over)."""
    if not issue or not n or kind not in ("years", "months"):
        return None
    months = n * 12 if kind == "years" else n
    y, m = divmod(issue.month - 1 + months, 12)
    first = date(issue.year + y, m + 1, 1)
    return first + timedelta(days=issue.day - 1) - timedelta(days=1)
