"""Escalation matrix (Legal compliance) as an Excel template, project-wise bulk upload.

Sheets
  * Instructions
  * Escalation matrix - one row per person: Project code | Level (1-4) | Category (Level 2 only; blank = all
    categories) | Username | Name (for reading only)
  * Who updates - Project code | Category (blank = the whole project) | Who updates (Level 1 / Level 2 / Both)
  * Lists - projects, levels, categories, who-updates values and the people with their projects

Upload rule (replace, per project and per sheet): every project listed on the 'Escalation matrix' sheet gets exactly
the people the sheet gives it; every project listed on the 'Who updates' sheet gets exactly those settings (no
project row = Both). Projects not listed on a sheet keep that part as it is. All rows or nothing.
"""
import io
import re

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from .clock import local_now
from .compliance_xlsx import BODY, BORDER, BRAND, FONT, HEAD_FILL, HEAD_FONT, MUTED
from .models import LEVEL_NAMES, LEVELS
from .utils import ApiError

MATRIX = "Escalation matrix"
WHO = "Who updates"
ROWS = 1000
MAX_ROWS = 10000
WHO_TEXT = {"both": "Both", "l1": "Level 1", "l2": "Level 2"}
MATRIX_COLS = [("Project code *", "project", 15), ("Level *", "level", 9), ("Category (Level 2 only)", "category", 26),
               ("Username *", "username", 18), ("Name (not read)", "name", 26)]
WHO_COLS = [("Project code *", "project", 15), ("Category (blank = whole project)", "category", 30),
            ("Who updates *", "who", 16)]


def _head(ws, cols):
    for c, (h, _k, w) in enumerate(cols, start=1):
        cell = ws.cell(1, c, h)
        cell.font, cell.fill, cell.border = HEAD_FONT, HEAD_FILL, BORDER
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(c)].width = w
    ws.row_dimensions[1].height = 30
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}1"


def _rows(ws, rows):
    for r, values in enumerate(rows, start=2):
        for c, v in enumerate(values, start=1):
            cell = ws.cell(r, c, v)
            cell.font, cell.border = BODY, BORDER


def build_template(projects, categories, people, matrices):
    """projects: [Mall]; categories: [ComplianceCategory]; people: [(User, [codes])];
    matrices: {mall_id: {"people": [(level, category name, username, name)], "who": [(category name, code)]}} -
    empty for a blank template."""
    wb = Workbook()
    ins = wb.active
    ins.title = "Instructions"
    ins.sheet_view.showGridLines = False
    ins.column_dimensions["A"].width = 3
    ins.column_dimensions["B"].width = 110
    ins["B2"] = "Escalation matrix – Excel upload (project-wise)"
    ins["B2"].font = Font(name=FONT, bold=True, size=16, color="0F172A")
    ins["B3"] = (f"Downloaded {local_now():%d %b %Y %H:%M}. Upload it on Legal compliance → Escalation matrix → "
                 "Upload matrix.")
    ins["B3"].font = MUTED
    lines = [
        ("How it works", True),
        ("Escalation matrix sheet: one row per person – Project code, Level (1 – 4), Username.", False),
        ("   Level 1 = unit head, Level 2 = compliance team, Level 3 = segment head, Level 4 = business head.", False),
        ("   Category: only for Level 2 – the person handles that category only. Blank = all categories.", False),
        ("   The same person may be on several levels. The Name column is only for reading.", False),
        ("Who updates sheet: who keeps the project's register up to date – Level 1, Level 2 or Both.", False),
        ("   Category blank = the whole project; a category row overrides it for that category.", False),
        ("Each sheet REPLACES its part of every project listed on it:", True),
        ("   a project on the Escalation matrix sheet gets exactly the people listed for it (people not listed are removed);", False),
        ("   a project on the Who updates sheet gets exactly those settings (no row for the whole project = Both).", False),
        ("   Projects not on a sheet keep that part as it is. To empty a project's matrix, use the Escalation matrix page.", False),
        ("People must be active users who have the project (Users page). Use the Lists sheet for usernames and categories.", False),
        ("The upload is checked first and shows what changes per project; nothing is saved if any row has a problem.", False),
    ]
    for r, (text, bold) in enumerate(lines, start=5):
        ins.cell(r, 2, text).font = Font(name=FONT, bold=bold, size=11 if bold else 10, color=BRAND if bold else "0F172A")

    ws = wb.create_sheet(MATRIX)
    _head(ws, MATRIX_COLS)
    code_of = {m.id: m.code for m in projects}
    prow = []
    for m in projects:
        for lv, cat, uname, name in (matrices.get(m.id) or {}).get("people", []):
            prow.append([m.code, lv, cat or None, uname, name])
    _rows(ws, prow)
    wsw = wb.create_sheet(WHO)
    _head(wsw, WHO_COLS)
    wrow = []
    for mid, mx in matrices.items():
        for cat, code in mx.get("who", []):
            wrow.append([code_of.get(mid), cat or None, WHO_TEXT.get(code, code)])
    _rows(wsw, wrow)

    lists = wb.create_sheet("Lists")
    cols = {"Project code": [m.code for m in projects], "Project name": [m.name for m in projects],
            "Level": list(LEVELS), "Level name": [LEVEL_NAMES[lv] for lv in LEVELS],
            "Category": [c.name for c in categories], "Who updates": list(WHO_TEXT.values()),
            "Username": [u.username for u, _ in people], "Person": [u.display_name for u, _ in people],
            "Role": [u.role.name if u.role else "" for u, _ in people], "Has projects": [", ".join(c) for _, c in people]}
    ref = {}
    for c, (h, values) in enumerate(cols.items(), start=1):
        cell = lists.cell(1, c, h)
        cell.font, cell.fill = HEAD_FONT, HEAD_FILL
        lists.column_dimensions[get_column_letter(c)].width = max(12, min(40, max([len(str(v)) for v in values] + [len(h)]) + 2))
        for r, v in enumerate(values, start=2):
            lists.cell(r, c, v).font = BODY
        letter = get_column_letter(c)
        ref[h] = f"=Lists!${letter}$2:${letter}${max(len(values), 1) + 1}"
    lists.freeze_panes = "A2"

    def dv(sheet, col, formula, title):
        v = DataValidation(type="list", formula1=formula, allow_blank=True, showErrorMessage=True,
                           errorTitle=title, error=f"Choose a {title.lower()} from the list (Lists sheet).")
        sheet.add_data_validation(v)
        v.add(f"{col}2:{col}{ROWS + 1}")

    dv(ws, "A", ref["Project code"], "Project")
    dv(ws, "B", '"1,2,3,4"', "Level")
    dv(ws, "C", ref["Category"], "Category")
    dv(ws, "D", ref["Username"], "Username")
    dv(wsw, "A", ref["Project code"], "Project")
    dv(wsw, "B", ref["Category"], "Category")
    dv(wsw, "C", '"Level 1,Level 2,Both"', "Who updates")
    wb.active = 1
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _read_sheet(wb, title, cols, required):
    if title not in wb.sheetnames:
        return None
    rows = wb[title].iter_rows(values_only=True)
    header = next(rows, None) or ()
    by_name = {h.replace("*", "").strip().lower(): k for h, k, _w in cols}
    keys = [by_name.get(str(h or "").replace("*", "").strip().lower()) for h in header]
    missing = [h for h, k, _w in cols if k in required and k not in keys]
    if missing:
        raise ApiError(f"'{title}' sheet: columns missing or renamed: {', '.join(missing)} – download a fresh template")
    out = []
    for n, values in enumerate(rows, start=2):
        if n > MAX_ROWS:
            raise ApiError(f"'{title}' sheet has more than {MAX_ROWS} rows")
        rec = {}
        for k, v in zip(keys, values):
            if k:
                if isinstance(v, float) and v.is_integer():
                    v = int(v)
                rec[k] = str(v).strip() if v is not None and str(v).strip() != "" else None
        if any(rec.get(k) for _h, k, _w in cols if k != "name"):
            out.append((n, rec))
    return out


def read_upload(data: bytes):
    """(matrix rows or None, who rows or None): [(row number, {key: text})]; None = the sheet is not in the file."""
    try:
        wb = load_workbook(io.BytesIO(data), data_only=True, read_only=True)
    except Exception:  # noqa: BLE001 - any unreadable file
        raise ApiError("This is not an Excel (.xlsx) file the app can read – download the template and fill that in.")
    try:
        m = _read_sheet(wb, MATRIX, MATRIX_COLS, ("project", "level", "username"))
        w = _read_sheet(wb, WHO, WHO_COLS, ("project", "who"))
    finally:
        wb.close()
    if m is None and w is None:
        raise ApiError(f"The file has no '{MATRIX}' or '{WHO}' sheet – download the template from the Escalation matrix page.")
    if not (m or w):
        raise ApiError("The file has no rows to upload")
    return m, w


_LEVEL_RE = re.compile(r"^\s*(?:level|l)?\s*([1-4])(?:\D.*)?$", re.I)


def as_level(v):
    """'1', 1, 'L2', 'Level 3', 'Level 4 – Business head' -> 1..4."""
    m = _LEVEL_RE.match(str(v or ""))
    if not m:
        raise ApiError("Level must be 1, 2, 3 or 4")
    return int(m.group(1))


def as_who(v):
    s = (v or "").strip().lower().replace(" ", "")
    if s in ("both", "level1and2", "l1andl2", "l1+l2", "1and2"):
        return "both"
    if s in ("level1", "l1", "1"):
        return "l1"
    if s in ("level2", "l2", "2"):
        return "l2"
    raise ApiError("Who updates must be Level 1, Level 2 or Both")
