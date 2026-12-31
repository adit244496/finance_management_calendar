"""Bulk Excel upload / download for all masters and users.

One workbook, one sheet per master, processed in dependency order inside a single transaction:

    Segments -> Projects -> Manpower master -> Equipment master -> Companies -> Compliance requirements
    -> Manpower allocation -> Equipment allocation -> Roles -> Users -> Assets -> PPM schedules

so a project, post, equipment or role added on one sheet can be used on the sheets after it.

Rights: the 'Bulk upload' right covers every master sheet; Users also needs 'Users' (and people with only the
'Users' right can bulk upload the Users sheet on its own); Roles needs 'Roles & permissions' (also on its own);
PPM schedules also needs the PPM schedules right.

Rows are matched on a natural key (project code, service + post, username, project + asset name …):
  * no match            -> the row is added;
  * match, same values  -> warning, the row is skipped (cells left blank are not compared);
  * match, other values -> warning listing the differences; the app keeps its values unless the uploader chose
                           Update for that row (`updates`), which applies the row with the same rules as the
                           entry's own page (admin protections, rights, plan lock …).
A row that refers to a master row which itself has an error says so ("fix row N of sheet X first").

Every upload is validated as a dry run first. The real import is all-or-nothing: if any row has an
error, nothing is saved.
"""
from __future__ import annotations

import io
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation
from sqlalchemy import func, select

from .db import db_session
from .segments import default_segment, segment_names, segment_rank
from .assets import ensure_assets
from .models import (ADMIN_ONLY_PERMS, FREQ_LABELS, FREQUENCIES, IMPLIES, OLD_PERM_LABELS, PERMISSION_GROUPS, PERMISSION_LABELS, PERMISSIONS, Asset, Company,
                     ComplianceCategory, ComplianceRequirement, EquipmentCategory, EquipmentItem, Mall, MallEquipment, MallPost,
                     PPMSchedule, Role, Segment, ServiceCategory, ServicePost, User, expand_perms, join_perms,
                     segment_has_footfall)
from .utils import ApiError, natural_key, validate_password
from .clock import local_now

MAX_ROWS_PER_SHEET = 10000
MAX_FILE_BYTES = 10 * 1024 * 1024
TEMPLATE_ROWS = 2000  # rows that carry dropdown validation in the template
EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9._@-]{1,63}$")
FREQ_BY_LABEL = {**{v.lower(): k for k, v in FREQ_LABELS.items()}, **{k: k for k in FREQUENCIES},
                 "half yearly": "half_yearly", "halfyearly": "half_yearly", "annual": "yearly", "annually": "yearly"}
YES = {"yes", "y", "true", "1", "active", "assigned"}
NO = {"no", "n", "false", "0", "inactive", "removed", "remove"}


# =========================================================================== sheet definitions
@dataclass
class Col:
    header: str
    key: str
    required: bool = False
    kind: str = "text"          # text | int | bool | date | choice
    width: int = 18
    help: str = ""
    maxlen: int = 128
    choices: tuple = ()
    aliases: tuple = ()          # earlier headers still read on upload


@dataclass
class Sheet:
    key: str
    title: str
    purpose: str
    match: str
    cols: list = field(default_factory=list)


def _active(help_="Yes / No. Blank = Yes for new rows."):
    return Col("Active", "active", kind="bool", width=10, help=help_)


VALIDITY_LABELS = {"one_time": "One time", "years": "Years", "months": "Months"}
ROLE_BACKDATE_DEFAULT = 3   # same as a new role on Roles & permissions


def _right_cols():
    """Roles sheet: one Yes / No column per right, headed with the right's name as on Roles & permissions."""
    cols = []
    for group, items in PERMISSION_GROUPS:
        for key, label in items:
            needs = [PERMISSION_LABELS[i] for i in IMPLIES.get(key, ())]
            cols.append(Col(label, f"perm:{key}", kind="bool", width=15, aliases=OLD_PERM_LABELS.get(key, ()),
                            help=f"{group}. Yes = the role has this right; blank / No = it has not."
                                 + (f" Yes also gives: {', '.join(needs)}." if needs else "")))
    return cols

SHEETS = [
    Sheet("segments", "Segments", "Project segments (Malls, Business Parks, Residentials …) and whether they keep footfall & parking.",
          "Segment", [
        Col("Segment", "name", True, width=22, maxlen=32, help="Segment name, e.g. Warehousing. An existing segment is compared with the row (skipped if the same; you may choose to update it)."),
        Col("Footfall & parking", "footfall", kind="bool", width=12,
            help="Yes if projects in this segment fill the footfall & parking DSR. Blank on a new segment = the usual default (Malls only)."),
        Col("Order", "order", kind="int", width=9, help="Report order (optional)."),
        _active(),
    ]),
    Sheet("projects", "Projects", "Malls, business parks and residential projects.", "Code", [
        Col("Code", "code", True, width=12, maxlen=32, help="Short unique code, e.g. CCSL. Used everywhere else in this file."),
        Col("Name", "name", True, width=34),
        Col("City", "city", width=16, maxlen=64),
        Col("Segment", "segment", kind="choice", width=16, choices=lambda: tuple(segment_names()),
            help="Segment name as in Masters → Segments (e.g. Malls, Business Parks). Groups projects in email / Excel reports."),
        _active(),
    ]),
    Sheet("manpower_master", "Manpower master", "Services and the posts under them (DSR – Outsourced Manpower).",
          "Service + Post", [
        Col("Service", "service", True, width=22, maxlen=64, help="e.g. Security, Housekeeping, MEP. A new service is created; an existing one can take new posts."),
        Col("Post", "post", width=24, maxlen=64, help="e.g. Guard, Supervisor. Must be new under its service. Leave blank to add only a new service."),
        Col("Service order", "service_order", kind="int", width=13, help="Display order of a NEW service (optional; lower first). Leave blank for an existing service."),
        Col("Post order", "post_order", kind="int", width=11, help="Display order of the post within its service (optional; blank = last)."),
        _active("Yes / No for the new post (or the new service when Post is blank). Blank = Yes."),
    ]),
    Sheet("equipment_master", "Equipment master", "Equipment categories and equipment (DSR – Equipment Status).",
          "Category + Equipment", [
        Col("Category", "category", True, width=22, maxlen=64, help="e.g. Electrical, HVAC, Fire. A new category is created; an existing one can take new equipment."),
        Col("Equipment", "item", width=30, maxlen=96, help="e.g. DG Set, Chiller. Must be new under its category. Leave blank to add only a new category."),
        Col("Category order", "category_order", kind="int", width=14),
        Col("Equipment order", "item_order", kind="int", width=15),
        _active("Yes / No for the new equipment (or the new category when Equipment is blank). Blank = Yes."),
    ]),
    Sheet("companies", "Companies", "Companies / legal entities that hold licences (legal compliance).", "Company", [
        Col("Company", "name", True, width=34, maxlen=160, help="Full name of the company / legal entity. An existing company is compared with the row (skipped if the same; you may choose to update it)."),
        Col("Code", "code", width=12, maxlen=20, help="Short code shown in the register, e.g. ERPL (optional)."),
        Col("Order", "order", kind="int", width=9, help="Display order (optional)."),
        _active(),
    ]),
    Sheet("compliance_requirements", "Compliance requirements",
          "Legal compliance categories (Fire, Lifts …) and the licences / approvals under them.", "Category + Requirement", [
        Col("Category", "category", True, width=22, maxlen=96, help="Scope of work, e.g. Fire. A new category is created; an existing one can take new requirements."),
        Col("Requirement", "item", width=32, maxlen=200, help="Licence / approval / policy, e.g. Fire licence. Must be new under its category. Leave blank to add only a new category."),
        Col("Issuing authority", "authority", width=24, maxlen=160),
        Col("Rules / Act", "act", width=26, maxlen=255),
        Col("Validity", "validity", kind="choice", width=12, choices=tuple(VALIDITY_LABELS.values()),
            help="One time, Years or Months (optional)."),
        Col("Validity period", "validity_n", kind="int", width=10, help="Number of years / months (1 – 600) for Years or Months."),
        Col("Category order", "category_order", kind="int", width=14),
        Col("Requirement order", "item_order", kind="int", width=16),
        _active("Yes / No for the new requirement (or the new category when Requirement is blank). Blank = Yes."),
    ]),
    Sheet("manpower_alloc", "Manpower allocation", "Which posts each project uses, with planned manpower.",
          "Project code + Service + Post", [
        Col("Project code", "project", True, width=13, maxlen=32),
        Col("Service", "service", True, width=22, maxlen=64),
        Col("Post", "post", True, width=24, maxlen=64),
        Col("Planned MP", "qty", kind="int", width=12, help="Planned manpower. Required for new allocations."),
        Col("Assigned", "assigned", kind="bool", width=10, help="Yes (default). Removing an allocation is not possible in bulk upload."),
    ]),
    Sheet("equipment_alloc", "Equipment allocation", "Which equipment each project has, with total numbers.",
          "Project code + Category + Equipment", [
        Col("Project code", "project", True, width=13, maxlen=32),
        Col("Category", "category", True, width=22, maxlen=64),
        Col("Equipment", "item", True, width=30, maxlen=96),
        Col("Total Nos", "qty", kind="int", width=11, help="Installed quantity. Required for new allocations."),
        Col("Assigned", "assigned", kind="bool", width=10, help="Yes (default). Removing an allocation is not possible in bulk upload."),
    ]),
    Sheet("roles", "Roles", "Roles and the rights they give (Roles & permissions). New roles can be used on the Users sheet below.",
          "Role", [
        Col("Role", "name", True, width=22, maxlen=64, help="Role name, e.g. Site engineer. An existing role is compared with the row (skipped if the same; you may choose to update it)."),
        Col("Description", "description", width=28, maxlen=255),
        Col("Administrator", "is_admin", kind="bool", width=13,
            help="Yes = every right, on every page (only an administrator can create such a role). The right columns are then ignored. Blank = No."),
        Col("Backdate days", "backdate", width=12, maxlen=16,
            help=f"How many days back its users may enter / edit DSR entries: a number (0 = today only) or Unlimited. "
                 f"Blank = {ROLE_BACKDATE_DEFAULT}."),
        *_right_cols(),
    ]),
    Sheet("users", "Users", "User accounts, their role and the projects they can access.", "Username", [
        Col("Username", "username", True, width=18, maxlen=64, help="Lower-case login name, e.g. jsmith."),
        Col("Full name", "full_name", width=24),
        Col("Email", "email", width=28),
        Col("Role", "role", True, kind="choice", width=20, help="An existing role name (see Roles & permissions)."),
        Col("Projects", "projects", width=26, maxlen=2000,
            help="Project codes separated by commas, e.g. CCSL, CCNT. Administrators see all projects anyway."),
        _active(),
        Col("Password", "password", width=16, maxlen=128,
            help="Required for a new user. 8+ characters, letters and numbers, not containing the username. For an existing user it resets the password only if you choose Update."),
        Col("Must change password", "must_change", kind="bool", width=12,
            help="Yes (default): the user must choose a new password at first sign-in."),
    ]),
    Sheet("ppm", "PPM schedules", "Planned preventive maintenance for each asset.",
          "Project code + Asset name + Frequency", [
        Col("Project code", "project", True, width=13, maxlen=32),
        Col("Asset name", "asset", True, width=22, maxlen=96,
            help="Unit name made from the equipment allocation: equipment name + #number, e.g. 'DG #1'."),
        Col("Frequency", "frequency", True, kind="choice", width=13, choices=tuple(FREQ_LABELS.values()),
            help="Weekly, Monthly, Quarterly, Half-yearly or Yearly."),
        Col("Title", "title", width=24, help="Optional: the actual name of the asset, e.g. 'Cummins 500 kVA'. Shown behind the i icon on the PPM year planner, PPM schedules, equipment entry sheet and equipment report. Jobs are named by frequency, e.g. 'Monthly PPM'."),
        Col("Start date", "start_date", kind="date", width=12, help="Required for new schedules."),
        Col("End date", "end_date", kind="date", width=12),
        Col("Assigned to", "assignee", kind="text", width=16, maxlen=64,
            help="Username of the person who fills the PPM form. Required for new schedules. Must have maintenance rights at the project."),
        Col("Vendor", "vendor", width=20),
        Col("Checklist", "checklist", width=34, maxlen=4000, help="One check per line."),
        _active(),
    ]),
]
SHEET_BY_KEY = {s.key: s for s in SHEETS}


# =========================================================================== value parsing
class CellError(Exception):
    pass


def _norm(text) -> str:
    return re.sub(r"\s+", " ", str(text or "").replace("*", "")).strip().lower()


def _blank(v) -> bool:
    return v is None or (isinstance(v, str) and not v.strip())


def _text(v, col: Col) -> str:
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, (datetime, date)):
        v = v.strftime("%d-%m-%Y")
    s = str(v).strip()
    if len(s) > col.maxlen:
        raise CellError(f"{col.header} is longer than {col.maxlen} characters")
    return s


def _int(v, col: Col) -> int:
    if isinstance(v, bool):
        raise CellError(f"{col.header} must be a whole number")
    try:
        f = float(str(v).replace(",", "").strip()) if not isinstance(v, (int, float)) else float(v)
    except ValueError:
        raise CellError(f"{col.header} must be a whole number (got '{v}')")
    if not f.is_integer() or f < 0:
        raise CellError(f"{col.header} must be a whole number of 0 or more (got '{v}')")
    if f > 1_000_000:
        raise CellError(f"{col.header} is too large")
    return int(f)


def _bool(v, col: Col) -> bool:
    if isinstance(v, bool):
        return v
    s = str(v).strip().lower()
    if isinstance(v, (int, float)) and v in (0, 1):
        return bool(v)
    if s in YES:
        return True
    if s in NO:
        return False
    raise CellError(f"{col.header} must be Yes or No (got '{v}')")


DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%d.%m.%Y", "%d-%b-%Y", "%d %b %Y", "%d-%b-%y", "%d/%m/%y")


def _date(v, col: Col) -> date:
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    s = str(v).strip()
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise CellError(f"{col.header} must be a date such as 31-03-2027 (got '{v}')")


def _choice(v, col: Col) -> str:
    s = str(v).strip()
    choices = col.choices() if callable(col.choices) else col.choices  # callable = read from a master table
    if not choices:
        return s
    for c in choices:
        if c.lower() == s.lower():
            return c
    raise CellError(f"{col.header} must be one of: {', '.join(choices)} (got '{v}')")


PARSERS = {"text": _text, "int": _int, "bool": _bool, "date": _date, "choice": _choice}


def read_workbook(data: bytes):
    """Return {sheet_key: {"rows": [(row_no, values)], "columns": set, "errors": [...]}} for sheets present."""
    if len(data) > MAX_FILE_BYTES:
        raise ApiError("The file is larger than 10 MB")
    if data[:4] != b"PK\x03\x04":
        raise ApiError("Upload an Excel .xlsx file (old .xls files are not supported - use File > Save As > .xlsx)")
    try:
        wb = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    except Exception:
        raise ApiError("This file could not be read as an Excel workbook")
    by_title = {_norm(ws.title): ws for ws in wb.worksheets}
    out = {}
    for spec in SHEETS:
        ws = by_title.get(_norm(spec.title))
        if ws is None:
            continue
        rows = list(ws.iter_rows(values_only=True))
        header_idx = None
        first_required = _norm(spec.cols[0].header)
        for i, r in enumerate(rows[:6]):
            if any(_norm(c) == first_required for c in r if c is not None):
                header_idx = i
                break
        entry = {"rows": [], "columns": set(), "errors": []}
        out[spec.key] = entry
        if header_idx is None:
            if any(any(not _blank(c) for c in r) for r in rows):
                entry["errors"].append(f"Header row not found - the first column must be '{spec.cols[0].header}'")
            continue
        wanted = {_norm(a): c for c in spec.cols for a in c.aliases}
        wanted.update({_norm(c.header): c for c in spec.cols})
        colmap = {}
        for j, h in enumerate(rows[header_idx]):
            c = wanted.get(_norm(h))
            if c is not None and c.key not in colmap.values():
                colmap[j] = c.key
        entry["columns"] = set(colmap.values())
        missing = [c.header for c in spec.cols if c.required and c.key not in entry["columns"]]
        if missing:
            entry["errors"].append("Missing column(s): " + ", ".join(missing))
            continue
        data_rows = rows[header_idx + 1:]
        if sum(1 for r in data_rows if any(not _blank(c) for c in r)) > MAX_ROWS_PER_SHEET:
            entry["errors"].append(f"More than {MAX_ROWS_PER_SHEET} rows - split the file")
            continue
        for k, r in enumerate(data_rows):
            if not any(not _blank(c) for c in r):
                continue
            raw = {colmap[j]: r[j] for j in colmap if j < len(r)}
            entry["rows"].append((header_idx + k + 2, raw))
    wb.close()
    return out


# =========================================================================== import engine
class Ctx:
    def __init__(self, user, updates=()):
        self.user = user
        self.sheets = []
        self.created = set()   # (table, id) of groups (services, categories) created by this upload
        self.updates = set(updates)   # (sheet key, excel row) the uploader chose to update
        self.failed = {}       # sheet key -> [(excel row, values)] of rows with an error (for later sheets' hints)
        self.alloc_malls = set()   # projects whose equipment allocation this upload touches (PPM units re-synced)

    def failed_row(self, sheet_key, match):
        """' – it is on row N of the X sheet, which has an error: fix that row first' when a row with an error on an
        earlier sheet would have supplied what this row needs; '' otherwise."""
        for row_no, vals in self.failed.get(sheet_key, []):
            try:
                if match(vals):
                    return (f" – it is on row {row_no} of the {SHEET_BY_KEY[sheet_key].title} sheet, which has an error: "
                            "fix that row first")
            except (AttributeError, TypeError, KeyError):
                continue
        return ""

    @property
    def my_ids(self):
        return {m.id for m in self.user.malls}

    def lookup_mall(self, code, any_mall=False):
        """A project by code - only one of the user's projects (`any_mall` also finds others, e.g. to report a clash)."""
        m = db_session.scalar(select(Mall).where(func.upper(Mall.code) == code.upper()))
        if m is not None and not any_mall and m.id not in self.my_ids:
            raise CellError(f"Project {m.code} is not one of your projects")
        return m


def _ilike_eq(column, value):
    return func.lower(column) == value.lower()


def _find_cat(Cat, name):
    return db_session.scalar(select(Cat).where(_ilike_eq(Cat.name, name)))


def _find_item(Item, cat_id, name):
    return db_session.scalar(select(Item).where(Item.category_id == cat_id, _ilike_eq(Item.name, name)))


def _put(obj, attr, value, label, changes, creating):
    """Set obj.attr = value, recording a change (updates only)."""
    if getattr(obj, attr) != value:
        if not creating:
            changes.append(label)
        setattr(obj, attr, value)


class RowResult:
    def __init__(self, row):
        self.row = row
        self.action = "unchanged"
        self.label = ""
        self.changes = []
        self.errors = []
        self.warnings = []
        self.diffs = []          # [{"field", "app", "excel"}] when the row matches an entry with other values
        self.can_update = False  # the differences may be applied (Update button)
        self.selected = False    # the uploader chose Update for this row

    def as_dict(self):
        return {"row": self.row, "action": self.action, "label": self.label,
                "changes": self.changes, "errors": self.errors, "warnings": self.warnings,
                "diffs": self.diffs, "can_update": self.can_update, "selected": self.selected}


# ---------------------------------------------------------------- existing entries: compare, skip or update
def _show(v) -> str:
    if v is None or v == "":
        return "(blank)"
    if isinstance(v, bool):
        return "Yes" if v else "No"
    if isinstance(v, (datetime, date)):
        return v.strftime("%d-%m-%Y")
    return str(v)


def _cmp(diffs, label, excel, app, same=None, show=_show):
    """Record a difference between the Excel value and the app's value. A blank Excel cell (None) is not compared."""
    if excel is None:
        return
    if not (same(excel, app) if same else excel == app):
        diffs.append({"field": label, "app": show(app), "excel": show(excel)})


def _same_text(a, b):
    return (a or "").strip() == (b or "").strip()


def _same_ci(a, b):
    return (a or "").strip().lower() == (b or "").strip().lower()


def _message(e) -> str:
    return e.message if isinstance(e, ApiError) else "; ".join(str(a) for a in e.args)


def _offer(ctx, res, sheet_key, diffs, apply, objs, creating=False):
    """A row that matches an existing entry. No differences: warning, skipped. Differences: the app keeps its values
    unless the uploader chose Update for this row; `apply()` makes the change with the page's own rules - it is tried
    either way (so the Update button is only offered when it would work) and undone again when not chosen.
    `creating`: the row also adds something (e.g. a new post under an existing service whose order differs)."""
    if not diffs:
        if not creating:
            res.action = "unchanged"
            res.warnings.append("Already in the app with the same values – skipped")
        return
    res.diffs = diffs
    res.selected = (sheet_key, res.row) in ctx.updates

    def undo():
        for o in objs:
            if o is not None and o in db_session:
                db_session.expire(o)   # nothing was flushed yet: forget the trial changes

    try:
        apply()
    except (CellError, ApiError) as e:
        undo()
        if res.selected:
            raise CellError(f"Cannot update: {_message(e)}")
        res.action = res.action if creating else "differs"
        res.warnings.append(f"Differs from the app – the app's values are kept (it cannot be updated: {_message(e)})")
        return
    res.can_update = True
    if res.selected:
        if not creating:
            res.action = "update"
        res.changes += ["password reset" if d["field"] == "Password" else f"{d['field']}: {d['app']} → {d['excel']}"
                        for d in diffs]
    else:
        undo()
        if not creating:
            res.action = "differs"
        res.warnings.append("Differs from the app – the app's values are kept unless you choose Update")


def _parse_row(spec: Sheet, raw: dict, res: RowResult):
    vals = {}
    for c in spec.cols:
        if c.key not in raw or _blank(raw[c.key]):
            vals[c.key] = None
            continue
        try:
            vals[c.key] = PARSERS[c.kind](raw[c.key], c)
        except CellError as e:
            res.errors.append(str(e))
            vals[c.key] = None
    for c in spec.cols:
        if c.required and vals.get(c.key) in (None, "") and not any(c.header in e for e in res.errors):
            res.errors.append(f"{c.header} is required")
    return vals


# ---------------------------------------------------------------- per-sheet processors
def _p_projects(ctx, v, res, seen):
    code = v["code"].upper()
    res.label = code
    if (dup := seen.get(code)):
        raise CellError(f"Project {code} appears twice (also row {dup})")
    if (m := ctx.lookup_mall(code, any_mall=True)) is not None:
        if m.id not in ctx.my_ids:
            res.action = "unchanged"
            res.warnings.append(f"Project {m.code} already exists and is not one of your projects – skipped")
            return code
        diffs = []
        _cmp(diffs, "Name", v["name"], m.name, _same_text)
        _cmp(diffs, "City", v["city"], m.city, _same_text)
        _cmp(diffs, "Segment", v["segment"], m.segment or default_segment(), _same_ci)
        _cmp(diffs, "Active", v["active"], m.is_active)

        def apply():
            from .routes.admin import _apply_mall
            _apply_mall(m, {"code": m.code, "name": v["name"] or m.name,
                            "city": m.city if v["city"] is None else v["city"],
                            "segment": v["segment"] or m.segment or default_segment(),
                            "is_active": m.is_active if v["active"] is None else v["active"]})
        _offer(ctx, res, "projects", diffs, apply, [m])
        return code
    m = Mall(code=code, name=v["name"], city=v["city"] or "", segment=v["segment"] or default_segment(),
             is_active=True if v["active"] is None else v["active"])
    db_session.add(m)
    ctx.user.malls.append(m)  # the uploader gets the new project
    res.action = "create"
    return code


def _group(ctx, Cat, name, order):
    """The service / category of a master row -> (category, created now, already in the app before this upload).
    New: created. Made earlier in this file: its later rows may set the order. Already in the app: left as it is here
    (the caller compares it with the row)."""
    cat = _find_cat(Cat, name)
    if cat is None:
        if order is None:
            order = (db_session.scalar(select(func.max(Cat.sort_order))) or 0) + 1
        cat = Cat(name=name, sort_order=order, is_active=True)
        db_session.add(cat)
        db_session.flush()
        ctx.created.add((Cat.__tablename__, cat.id))
        return cat, True, False
    if (Cat.__tablename__, cat.id) in ctx.created:
        if order is not None:
            cat.sort_order = order
        return cat, False, False
    return cat, False, True


def _group_rows(ctx, res, sheet_key, cat, existing, v, cat_order, cat_word, item=None, item_order=None, item_word="",
                extra_diffs=(), extra_apply=None):
    """Compare / update an existing category row (item None) or an existing item row with the Excel row."""
    diffs = []
    if existing:
        _cmp(diffs, f"{cat_word.capitalize()} order", v[cat_order], cat.sort_order)
    if item is None:
        if existing:
            _cmp(diffs, "Active", v["active"], cat.is_active)
    else:
        _cmp(diffs, f"{item_word.capitalize()} order", v[item_order], item.sort_order)
        diffs += list(extra_diffs)
        _cmp(diffs, "Active", v["active"], item.is_active)

    def apply():
        if existing and v[cat_order] is not None:
            cat.sort_order = v[cat_order]
        if item is None:
            if existing and v["active"] is not None:
                cat.is_active = v["active"]
            return
        if extra_apply:
            extra_apply()
        if v[item_order] is not None:
            item.sort_order = v[item_order]
        if v["active"] is not None:
            item.is_active = v["active"]
    _offer(ctx, res, sheet_key, diffs, apply, [cat, item])


def _master(sheet_key, Cat, Item, cat_key, item_key, cat_order, item_order, cat_word, item_word):
    def proc(ctx, v, res, seen):
        cname, iname = v[cat_key], v[item_key]
        res.label = f"{cname} › {iname}" if iname else cname
        key = (cname.lower(), (iname or "").lower())
        if (dup := seen.get(key)):
            raise CellError(f"Duplicate of row {dup}")
        cat, created, existing = _group(ctx, Cat, cname, v[cat_order])
        if iname:
            item = _find_item(Item, cat.id, iname)
            if item is not None:   # the post / equipment is already in the app
                _group_rows(ctx, res, sheet_key, cat, existing, v, cat_order, cat_word, item, item_order, item_word)
                return key
            order = v[item_order]
            if order is None:
                order = (db_session.scalar(select(func.max(Item.sort_order)).where(Item.category_id == cat.id)) or 0) + 1
            db_session.add(Item(category_id=cat.id, name=iname, sort_order=order,
                                is_active=True if v["active"] is None else v["active"]))
            res.action = "create"
            if existing:   # new item under an existing service / category: its order may differ
                diffs = []
                _cmp(diffs, f"{cat_word.capitalize()} order", v[cat_order], cat.sort_order)
                _offer(ctx, res, sheet_key, diffs, lambda: setattr(cat, "sort_order", v[cat_order]), [cat], creating=True)
            return key
        if existing:
            _group_rows(ctx, res, sheet_key, cat, existing, v, cat_order, cat_word)
            return key
        if v["active"] is not None and created:
            cat.is_active = v["active"]
        res.action = "create" if created else "unchanged"
        return key
    return proc


def _alloc(sheet_key, master_key, Cat, Item, Link, fk, qty_attr, cat_key, item_key, cat_word, item_word, qty_word):
    def proc(ctx, v, res, seen):
        code = v["project"].upper()
        res.label = f"{code} · {v[cat_key]} › {v[item_key]}"
        key = (code, v[cat_key].lower(), v[item_key].lower())
        if (dup := seen.get(key)):
            raise CellError(f"Duplicate of row {dup}")
        if v["assigned"] is False:
            raise CellError("Assigned = No (removing an allocation) is not possible in bulk upload – use Masters → Project configuration")
        mall = ctx.lookup_mall(code)
        if mall is None:
            raise CellError(f"Unknown project code '{code}'" + ctx.failed_row("projects", lambda r: r["code"].upper() == code))
        if sheet_key == "equipment_alloc" and mall.id:
            ctx.alloc_malls.add(mall.id)
        same_master = lambda r: _same_ci(r[cat_key], v[cat_key]) and _same_ci(r[item_key], v[item_key])  # noqa: E731
        cat = _find_cat(Cat, v[cat_key])
        if cat is None:
            raise CellError(f"{cat_word} '{v[cat_key]}' is not in the master (add it on the master sheet)"
                            + ctx.failed_row(master_key, lambda r: same_master(r) or (_same_ci(r[cat_key], v[cat_key])
                                                                                       and not r[item_key])))
        item = _find_item(Item, cat.id, v[item_key])
        if item is None:
            raise CellError(f"{item_word} '{v[item_key]}' is not under {cat.name} in the master"
                            + ctx.failed_row(master_key, same_master))
        link = db_session.scalar(select(Link).where(Link.mall_id == mall.id, getattr(Link, fk) == item.id))
        if link is not None:   # already allocated: compare the quantity
            diffs = []
            _cmp(diffs, qty_word, v["qty"], getattr(link, qty_attr))
            _offer(ctx, res, sheet_key, diffs, lambda: setattr(link, qty_attr, v["qty"]), [link])
            return key
        if v["qty"] is None:
            raise CellError(f"{qty_word} is required")
        db_session.add(Link(mall_id=mall.id, **{fk: item.id, qty_attr: v["qty"]}))
        res.action = "create"
        return key
    return proc


def _p_segments(ctx, v, res, seen):
    name = v["name"]
    res.label = name
    key = name.lower()
    if (dup := seen.get(key)):
        raise CellError(f"Segment {name} appears twice (also row {dup})")
    seg = db_session.scalar(select(Segment).where(_ilike_eq(Segment.name, name)))
    if seg is not None:
        res.label = seg.name
        diffs = []
        _cmp(diffs, "Footfall & parking", v["footfall"], segment_has_footfall(seg))
        _cmp(diffs, "Order", v["order"], seg.sort_order)
        _cmp(diffs, "Active", v["active"], seg.is_active)

        def apply():   # the rules of Masters → Segments
            if v["active"] is False and seg.is_active and not db_session.scalar(
                    select(func.count()).select_from(Segment).where(Segment.is_active, Segment.id != seg.id)):
                raise CellError("At least one segment must stay active")
            if v["footfall"] is not None:
                seg.has_footfall = v["footfall"]
            if v["order"] is not None:
                seg.sort_order = v["order"]
            if v["active"] is not None:
                seg.is_active = v["active"]
        _offer(ctx, res, "segments", diffs, apply, [seg])
        return key
    order = v["order"] if v["order"] is not None else (db_session.scalar(select(func.max(Segment.sort_order))) or 0) + 1
    db_session.add(Segment(name=name, sort_order=order, is_active=True if v["active"] is None else v["active"],
                           has_footfall=v["footfall"]))
    res.action = "create"
    return key


def _p_companies(ctx, v, res, seen):
    name = v["name"]
    res.label = name
    key = name.lower()
    if (dup := seen.get(key)):
        raise CellError(f"Company {name} appears twice (also row {dup})")
    c = db_session.scalar(select(Company).where(_ilike_eq(Company.name, name)))
    if c is not None:
        res.label = c.name
        diffs = []
        _cmp(diffs, "Code", v["code"], c.code, _same_ci)
        _cmp(diffs, "Order", v["order"], c.sort_order)
        _cmp(diffs, "Active", v["active"], c.is_active)

        def apply():
            from .routes.compliance import _apply_company
            data = {"name": c.name, "code": c.code if v["code"] is None else v["code"]}
            if v["order"] is not None:
                data["sort_order"] = v["order"]
            if v["active"] is not None:
                data["is_active"] = v["active"]
            _apply_company(c, data)
        _offer(ctx, res, "companies", diffs, apply, [c])
        return key
    order = v["order"] if v["order"] is not None else (db_session.scalar(select(func.max(Company.sort_order))) or 0) + 1
    db_session.add(Company(name=name, code=(v["code"] or "").upper(), sort_order=order,
                           is_active=True if v["active"] is None else v["active"]))
    res.action = "create"
    return key


def _p_requirements(ctx, v, res, seen):
    cname, iname = v["category"], v["item"]
    res.label = f"{cname} › {iname}" if iname else cname
    key = (cname.lower(), (iname or "").lower())
    if (dup := seen.get(key)):
        raise CellError(f"Duplicate of row {dup}")
    kind = {lbl.lower(): k for k, lbl in VALIDITY_LABELS.items()}.get((v["validity"] or "").lower()) if v["validity"] else None
    if kind in ("years", "months") and not (v["validity_n"] and 1 <= v["validity_n"] <= 600):
        raise CellError("Validity period: give the number of years / months (1 – 600)")
    if (kind or v["validity_n"] is not None or v["authority"] or v["act"]) and not iname:
        raise CellError("Authority, Rules / Act and validity belong to a requirement – fill the Requirement column")
    cat, created, existing = _group(ctx, ComplianceCategory, cname, v["category_order"])
    if iname:
        r = db_session.scalar(select(ComplianceRequirement).where(
            ComplianceRequirement.category_id == cat.id, _ilike_eq(ComplianceRequirement.name, iname)))
        if r is not None:   # the requirement is already in the app: compare it
            target_kind = kind or r.validity or ""
            extra = []
            _cmp(extra, "Issuing authority", v["authority"], r.authority, _same_text)
            _cmp(extra, "Rules / Act", v["act"], r.act, _same_text)
            _cmp(extra, "Validity", kind, r.validity or "", show=lambda k: VALIDITY_LABELS.get(k) or "(blank)")
            if target_kind in ("years", "months") or v["validity_n"] is not None:
                _cmp(extra, "Validity period", v["validity_n"], r.validity_n)

            def extra_apply():
                if v["validity_n"] is not None and target_kind not in ("years", "months"):
                    raise CellError("Validity period only applies to Years or Months – fill Validity too")
                if v["validity_n"] is not None and not 1 <= v["validity_n"] <= 600:
                    raise CellError("Validity period: give the number of years / months (1 – 600)")
                if v["authority"] is not None:
                    r.authority = v["authority"]
                if v["act"] is not None:
                    r.act = v["act"]
                if kind is not None:
                    r.validity = kind
                    if kind not in ("years", "months"):
                        r.validity_n = None
                if v["validity_n"] is not None:
                    r.validity_n = v["validity_n"]
            _group_rows(ctx, res, "compliance_requirements", cat, existing, v, "category_order", "category",
                        r, "item_order", "requirement", extra, extra_apply)
            return key
        order = v["item_order"] if v["item_order"] is not None else \
            (db_session.scalar(select(func.max(ComplianceRequirement.sort_order)).where(ComplianceRequirement.category_id == cat.id)) or 0) + 1
        db_session.add(ComplianceRequirement(
            category_id=cat.id, name=iname, authority=v["authority"] or "", act=v["act"] or "", validity=kind or "",
            validity_n=v["validity_n"] if kind in ("years", "months") else None, sort_order=order,
            is_active=True if v["active"] is None else v["active"]))
        res.action = "create"
        if existing:   # new requirement under an existing category: its order may differ
            diffs = []
            _cmp(diffs, "Category order", v["category_order"], cat.sort_order)
            _offer(ctx, res, "compliance_requirements", diffs,
                   lambda: setattr(cat, "sort_order", v["category_order"]), [cat], creating=True)
        return key
    if existing:
        _group_rows(ctx, res, "compliance_requirements", cat, existing, v, "category_order", "category")
        return key
    if v["active"] is not None and created:
        cat.is_active = v["active"]
    res.action = "create" if created else "unchanged"
    return key


def _backdate(v):
    """-> (typed?, days or None for Unlimited). Blank -> (False, None)."""
    raw = (v["backdate"] or "").strip().lower()
    if not raw:
        return False, None
    if raw in ("unlimited", "no limit", "any", "none"):
        return True, None
    try:
        f = float(raw)
        if not f.is_integer() or not 0 <= f <= 3650:
            raise ValueError
        return True, int(f)
    except ValueError:
        raise CellError(f"Backdate days must be a whole number of days (0 or more) or Unlimited (got '{v['backdate']}')")


def _existing_role(ctx, res, role, v):
    """A Roles row naming a role that exists: compare description, administrator, backdate days and the rights typed
    (blank right cells are not compared); Update applies them with the rules of Roles & permissions."""
    res.label = role.name
    given, backdate = _backdate(v)
    target_admin = role.is_admin if v["is_admin"] is None else v["is_admin"]
    cur = set(role.perm_set)
    if target_admin:
        target = set(PERMISSIONS)
    else:
        yes = {k for k in PERMISSIONS if v.get(f"perm:{k}") is True}
        no = {k for k in PERMISSIONS if v.get(f"perm:{k}") is False}
        target = expand_perms((cur | yes) - no)   # rights a right needs come back with it
    diffs = []
    _cmp(diffs, "Description", v["description"], role.description, _same_text)
    _cmp(diffs, "Administrator", v["is_admin"], role.is_admin)
    if not target_admin:
        added = [PERMISSION_LABELS[k] for k in PERMISSIONS if k in target - cur]
        removed = [PERMISSION_LABELS[k] for k in PERMISSIONS if k in cur - target]
        if added or removed:
            diffs.append({"field": "Rights", "app": f"{len(cur)} rights",
                          "excel": " · ".join(p for p in (("adds " + ", ".join(added)) if added else "",
                                                          ("removes " + ", ".join(removed)) if removed else "") if p)})
        if given and backdate != role.backdate_days:
            show = lambda b: "Unlimited" if b is None else str(b)  # noqa: E731
            diffs.append({"field": "Backdate days", "app": show(role.backdate_days), "excel": show(backdate)})

    def apply():
        from .routes.admin import _apply_role, _check_role_update
        data = {"name": role.name, "description": role.description if v["description"] is None else v["description"],
                "is_admin": target_admin, "perms": sorted(target),
                "backdate_days": backdate if given else role.backdate_days}
        _check_role_update(role, data)
        _apply_role(role, data)
    _offer(ctx, res, "roles", diffs, apply, [role])


def _p_roles(ctx, v, res, seen):
    """A new role with its rights - the rules of Roles & permissions: rights a right needs are added, only an
    administrator can create an administrator role, nobody can give rights they do not hold."""
    name = v["name"]
    res.label = name
    key = name.lower()
    if (dup := seen.get(key)):
        raise CellError(f"Role {name} appears twice (also row {dup})")
    problems = []
    existing = db_session.scalar(select(Role).where(_ilike_eq(Role.name, name)))
    if existing is not None:
        _existing_role(ctx, res, existing, v)
        return key
    is_admin = bool(v["is_admin"])
    chosen = {k for k in PERMISSIONS if v.get(f"perm:{k}")}
    perms = set(PERMISSIONS) if is_admin else expand_perms(chosen)
    if is_admin and not ctx.user.is_admin:
        problems.append("Only an administrator can create an administrator role")
    elif not ctx.user.is_admin and perms & set(ADMIN_ONLY_PERMS):
        problems.append("Only an administrator can give: "
                        + ", ".join(PERMISSION_LABELS[k] for k in ADMIN_ONLY_PERMS if k in perms))
    elif not ctx.user.is_admin:
        missing = [PERMISSION_LABELS[k] for k in PERMISSIONS if k in perms - ctx.user.perm_set]
        if missing:
            problems.append("You cannot give rights you do not have yourself: " + ", ".join(missing[:4])
                            + (f" and {len(missing) - 4} more" if len(missing) > 4 else ""))
    try:
        given, backdate = _backdate(v)
    except CellError as e:
        problems.extend(e.args)
        given, backdate = False, None
    if not given:
        backdate = ROLE_BACKDATE_DEFAULT
    if problems:
        raise CellError(*problems)
    role = Role(name=name, description=v["description"] or "", is_admin=is_admin, perms=join_perms(perms),
                backdate_days=None if is_admin else backdate)
    db_session.add(role)
    if role.backdate_days is None:   # None ("unlimited") on a new row would get the column default (3): set it after the insert
        db_session.flush()
        role.backdate_days = None
    res.action = "create"
    if is_admin:
        res.changes = ["Administrator – every right"]
    else:
        res.changes = [f"{len(perms)} right{'s' if len(perms) != 1 else ''}",
                       "backdate: " + ("unlimited" if backdate is None else f"{backdate} day{'s' if backdate != 1 else ''}")]
        added = [PERMISSION_LABELS[k] for k in PERMISSIONS if k in perms - chosen]
        if added:
            res.changes.append("also gives (needed): " + ", ".join(added))
    return key


def _split_codes(text):
    return [c.strip().upper() for c in re.split(r"[,;\n]+", text or "") if c.strip()]


def _existing_user(ctx, res, u, v):
    """A Users row naming an account that exists: compare it (blank cells are not compared; a typed password always
    counts as a change - passwords cannot be compared); Update applies it with the rules of Administration → Users."""
    res.label = u.username
    if u.id != ctx.user.id and not {m.id for m in u.malls} <= ctx.my_ids:
        res.action = "unchanged"
        res.warnings.append(f"User {u.username} already exists and has projects that are not yours – skipped")
        return
    problems = []
    role = db_session.scalar(select(Role).where(_ilike_eq(Role.name, v["role"])))
    if role is None:
        problems.append(f"Unknown role '{v['role']}' (create it on Roles & permissions first)"
                        + ctx.failed_row("roles", lambda r: _same_ci(r["name"], v["role"])))
    if v["email"] and not EMAIL_RE.match(v["email"]):
        problems.append(f"'{v['email']}' is not a valid email address")
    malls = None
    if v["projects"] is not None:
        codes = _split_codes(v["projects"])
        found = {m.code.upper(): m for m in db_session.scalars(
            select(Mall).where(func.upper(Mall.code).in_(codes)))} if codes else {}
        unknown = [c for c in codes if c not in found]
        if unknown:
            problems.append("Unknown project code(s): " + ", ".join(unknown)
                            + ctx.failed_row("projects", lambda r: r["code"].upper() in unknown))
        malls = list(found.values())
    if problems:
        raise CellError(*problems)
    diffs = []
    _cmp(diffs, "Full name", v["full_name"], u.full_name, _same_text)
    _cmp(diffs, "Email", v["email"], u.email, _same_ci)
    _cmp(diffs, "Role", role.name, u.role.name if u.role else "", _same_ci)
    if malls is not None:
        _cmp(diffs, "Projects", ", ".join(sorted(m.code for m in malls)), ", ".join(sorted(m.code for m in u.malls)))
    _cmp(diffs, "Active", v["active"], u.is_active)
    if not v["password"]:
        _cmp(diffs, "Must change password", v["must_change"], u.must_change_password)
    else:
        diffs.append({"field": "Password", "app": "(not shown)", "excel": "new password"})

    def apply():
        from .routes.admin import _apply_user, _guard_target
        _guard_target(u)
        data = {"username": u.username, "full_name": u.full_name if v["full_name"] is None else v["full_name"],
                "email": u.email if v["email"] is None else v["email"], "role_id": role.id,
                "is_active": u.is_active if v["active"] is None else v["active"],
                "mall_ids": [m.id for m in (u.malls if malls is None else malls)]}
        if v["password"]:
            data["password"] = v["password"]
            data["must_change_password"] = True if v["must_change"] is None else v["must_change"]
        _apply_user(u, data, creating=False)
        if not v["password"] and v["must_change"] is not None:
            u.must_change_password = v["must_change"]
    _offer(ctx, res, "users", diffs, apply, [u])


def _p_users(ctx, v, res, seen):
    uname = v["username"].lower()
    res.label = uname
    if (dup := seen.get(uname)):
        raise CellError(f"User {uname} appears twice (also row {dup})")
    problems = []  # report every problem on the row at once
    existing = db_session.scalar(select(User).where(func.lower(User.username) == uname))
    if existing is not None:
        _existing_user(ctx, res, existing, v)
        return uname
    if not USERNAME_RE.match(uname):
        problems.append("Username may use letters, numbers and . _ @ - (2–64 characters)")
    role = db_session.scalar(select(Role).where(_ilike_eq(Role.name, v["role"])))
    if role is None:
        problems.append(f"Unknown role '{v['role']}' (create it on Roles & permissions first)"
                        + ctx.failed_row("roles", lambda r: _same_ci(r["name"], v["role"])))
    elif not ctx.user.is_admin and role.is_admin:
        problems.append(f"Only an administrator can give the administrator role '{role.name}'")
    elif not ctx.user.is_admin and (role.is_admin or not role.perm_set <= ctx.user.perm_set):
        problems.append(f"You cannot give the role '{role.name}' (it has rights you do not have)")
    elif not ctx.user.is_admin and role.perm_set & set(ADMIN_ONLY_PERMS):
        problems.append(f"Only an administrator can give the role '{role.name}' (it includes "
                        + ", ".join(PERMISSION_LABELS[k] for k in ADMIN_ONLY_PERMS if k in role.perm_set) + ")")
    if v["email"] and not EMAIL_RE.match(v["email"]):
        problems.append(f"'{v['email']}' is not a valid email address")
    malls = None
    if v["projects"] is not None:
        codes = _split_codes(v["projects"])
        found = {m.code.upper(): m for m in db_session.scalars(
            select(Mall).where(func.upper(Mall.code).in_(codes)))} if codes else {}
        unknown = [c for c in codes if c not in found]
        if unknown:
            problems.append("Unknown project code(s): " + ", ".join(unknown)
                            + ctx.failed_row("projects", lambda r: r["code"].upper() in unknown))
        others = [m.code for m in found.values() if m.id not in ctx.my_ids]
        if others:
            problems.append("Not your project(s): " + ", ".join(others))
        malls = sorted(found.values(), key=lambda m: m.name)
    if problems:
        raise CellError(*problems)
    if not v["password"]:
        raise CellError("Password is required for a new user")
    try:
        validate_password(v["password"], uname)
    except ApiError as e:
        raise CellError(e.message)
    u = User(username=uname, full_name=v["full_name"] or "", email=v["email"] or "", role=role,
             is_active=True if v["active"] is None else v["active"])
    u.malls = malls or []
    u.set_password(v["password"])
    u.must_change_password = True if v["must_change"] is None else v["must_change"]
    db_session.add(u)
    res.action = "create"
    return uname


def _resolve_item(cat_name, item_name):
    q = select(EquipmentItem).where(_ilike_eq(EquipmentItem.name, item_name))
    if cat_name:
        cat = _find_cat(EquipmentCategory, cat_name)
        if cat is None:
            raise CellError(f"Equipment category '{cat_name}' is not in the master")
        q = q.where(EquipmentItem.category_id == cat.id)
    items = db_session.scalars(q).all()
    if not items:
        raise CellError(f"Equipment '{item_name}' is not in the equipment master")
    if len(items) > 1:
        raise CellError(f"Equipment '{item_name}' exists in several categories - fill the Category column")
    return items[0]


def _existing_schedule(ctx, res, s, mall, v):
    """A PPM row naming a schedule that exists: compare Title (actual asset name), dates, assignee, vendor, checklist
    and active; Update applies them with the rules of Maintenance → PPM schedules (a date change needs the PPM plan
    to be open for editing)."""
    diffs = []
    _cmp(diffs, "Title", v["title"], s.title, _same_text)
    _cmp(diffs, "Start date", v["start_date"], s.start_date)
    _cmp(diffs, "End date", v["end_date"], s.end_date)
    _cmp(diffs, "Assigned to", v["assignee"], s.assignee.username if s.assignee else "", _same_ci)
    _cmp(diffs, "Vendor", v["vendor"], s.vendor, _same_text)
    _cmp(diffs, "Checklist", v["checklist"], s.checklist, _same_text)
    _cmp(diffs, "Active", v["active"], s.is_active)

    def apply():
        from .routes.maintenance import _apply_schedule, _plan_lock_check
        assignee_id = s.assigned_user_id
        if v["assignee"]:
            who = db_session.scalar(select(User).where(func.lower(User.username) == v["assignee"].lower()))
            if who is None:
                raise CellError(f"User '{v['assignee']}' not found")
            assignee_id = who.id
        start = s.start_date if v["start_date"] is None else v["start_date"]
        end = s.end_date if v["end_date"] is None else v["end_date"]
        if start != s.start_date or end != s.end_date:
            _plan_lock_check("changing the dates")
        _apply_schedule(s, {"frequency": s.frequency, "title": s.title if v["title"] is None else v["title"],
                            "start_date": start.isoformat(),
                            "end_date": end.isoformat() if end else None,
                            "checklist": s.checklist if v["checklist"] is None else v["checklist"],
                            "vendor": s.vendor if v["vendor"] is None else v["vendor"],
                            "assigned_user_id": assignee_id,
                            "is_active": s.is_active if v["active"] is None else v["active"]}, mall.id)
    _offer(ctx, res, "ppm", diffs, apply, [s])


def _p_ppm(ctx, v, res, seen):
    code = v["project"].upper()
    freq = FREQ_BY_LABEL.get(v["frequency"].lower())
    title = v["title"] or ""
    res.label = f"{code} · {v['asset']} · {FREQ_LABELS.get(freq, v['frequency'])}" + (f" · {title}" if title else "")
    key = (code, v["asset"].lower(), freq, title.lower())
    if (dup := seen.get(key)):
        raise CellError(f"Duplicate of row {dup}")
    mall = ctx.lookup_mall(code)
    if mall is None:
        raise CellError(f"Unknown project code '{code}'" + ctx.failed_row("projects", lambda r: r["code"].upper() == code))
    ensure_assets(mall.id)  # units of the (possibly just uploaded) equipment allocation
    asset = db_session.scalar(select(Asset).where(Asset.mall_id == mall.id, _ilike_eq(Asset.name, v["asset"])))
    if asset is not None and not asset.is_active:
        raise CellError(f"'{asset.name}' is not in {code}'s equipment allocation any more (the allocated number of "
                        f"{asset.item.name} is lower, or it was removed) - check the unit number or Project configuration")
    if asset is None:
        raise CellError(f"Asset '{v['asset']}' not found at {code}. Units are named after the equipment allocation, "
                        f"e.g. 'DG #1' for the first DG - check the name and the number of units allocated"
                        + ctx.failed_row("equipment_alloc", lambda r: r["project"].upper() == code
                                         and v["asset"].lower().startswith(r["item"].lower())))
    # matched on project + asset + frequency; the Title (actual asset name) is compared like any other value.
    # An asset with several schedules of this frequency: the one with the same Title.
    cands = db_session.scalars(select(PPMSchedule).where(
        PPMSchedule.asset_id == asset.id, PPMSchedule.frequency == freq).order_by(PPMSchedule.id)).all()
    same = [c for c in cands if (c.title or "").strip().lower() == title.strip().lower()]
    s = same[0] if same else cands[0] if len(cands) == 1 else None
    if s is None and len(cands) > 1:
        raise CellError(f"{v['asset']} has {len(cands)} {FREQ_LABELS[freq].lower()} schedules - put the Title of the "
                        f"one to change ({', '.join(repr(c.title) for c in cands if c.title) or 'they have no Title'})")
    if s is not None and (taken := seen.get(("schedule", s.id))):
        raise CellError(f"Row {taken} already changes this {FREQ_LABELS[freq].lower()} schedule of {v['asset']}")
    if s is not None:   # the schedule exists: compare it
        seen[("schedule", s.id)] = res.row
        _existing_schedule(ctx, res, s, mall, v)
        return key
    creating = True
    assignee = None
    if v["assignee"]:
        assignee = db_session.scalar(select(User).where(func.lower(User.username) == v["assignee"].lower()))
        if assignee is None or not assignee.is_active:
            raise CellError(f"User '{v['assignee']}' not found or inactive")
        if not (assignee.can_access_mall(mall.id) and assignee.has("maintenance.complete")):
            raise CellError(f"{assignee.username} cannot do maintenance at {code} (check their role and projects)")
    elif creating:
        raise CellError("Assigned to is required for a new schedule")
    start = v["start_date"] if v["start_date"] is not None else (None if creating else s.start_date)
    if start is None:
        raise CellError("Start date is required for a new schedule")
    end = v["end_date"] if v["end_date"] is not None else (None if creating else s.end_date)
    if end and end < start:
        raise CellError("End date must be after the start date")
    db_session.add(PPMSchedule(asset_id=asset.id, frequency=freq, title=title, start_date=start, end_date=end,
                               assigned_user_id=assignee.id, vendor=v["vendor"] or "",
                               checklist=v["checklist"] or "", created_by_id=ctx.user.id,
                               is_active=True if v["active"] is None else v["active"]))
    res.action = "create"
    return key


PROCESSORS = {
    "segments": _p_segments,
    "companies": _p_companies,
    "compliance_requirements": _p_requirements,
    "projects": _p_projects,
    "manpower_master": _master("manpower_master", ServiceCategory, ServicePost, "service", "post", "service_order",
                               "post_order", "service", "post"),
    "equipment_master": _master("equipment_master", EquipmentCategory, EquipmentItem, "category", "item",
                                "category_order", "item_order", "category", "equipment"),
    "manpower_alloc": _alloc("manpower_alloc", "manpower_master", ServiceCategory, ServicePost, MallPost, "post_id",
                             "planned_mp", "service", "post", "Service", "Post", "Planned MP"),
    "equipment_alloc": _alloc("equipment_alloc", "equipment_master", EquipmentCategory, EquipmentItem, MallEquipment,
                              "item_id", "total_nos", "category", "item", "Category", "Equipment", "Total Nos"),
    "roles": _p_roles,
    "users": _p_users,
    "ppm": _p_ppm,
}


# Extra right a sheet needs on top of 'bulk.upload'. Every master sheet (segments, projects, manpower / equipment
# masters, companies, compliance requirements, allocations) needs only 'bulk.upload'.
SHEET_PERM = {"users": "users.manage", "ppm": "maintenance.schedules"}


def may_use(user, key) -> bool:
    """Can this user upload / download this sheet? Users: anyone with the 'Users' right (with or without 'Bulk upload');
    Roles: anyone with the 'Roles & permissions' right (with or without 'Bulk upload')."""
    if key == "users":
        return user.has("users.manage")
    if key == "roles":
        return user.has("roles.manage")
    return user.has("bulk.upload") and (key not in SHEET_PERM or user.has(SHEET_PERM[key]))


def sheets_for(user, only=None):
    return [s for s in SHEETS if may_use(user, s.key) and (not only or s.key in only)]


def run_import(parsed: dict, user, commit: bool, updates=()):
    """Validate (and optionally apply) a parsed workbook. Always rolls back unless commit and error-free.
    `updates`: (sheet key, excel row) of rows matching existing entries that the uploader chose to update."""
    ctx = Ctx(user, updates)
    for key, entry in parsed.items():
        if not may_use(user, key) and (entry["rows"] or entry["errors"]):
            entry["rows"] = []
            entry["errors"] = [f"You do not have the right to change {SHEET_BY_KEY[key].title.lower()} - remove this sheet or ask an administrator"]
    sheets, total_errors = [], 0
    try:
        for spec in SHEETS:
            if spec.key not in parsed:
                continue
            entry = parsed[spec.key]
            rows_out, seen = [], {}
            counts = {"create": 0, "update": 0, "remove": 0, "unchanged": 0, "differs": 0, "error": 0}
            proc = PROCESSORS[spec.key]
            for row_no, raw in entry["rows"]:
                res = RowResult(row_no)
                vals = _parse_row(spec, raw, res)
                if not res.errors:
                    try:
                        with db_session.no_autoflush:
                            key = proc(ctx, vals, res, seen)
                        db_session.flush()
                        seen.setdefault(key, row_no)
                    except CellError as e:
                        res.errors.extend(str(a) for a in e.args)
                if res.errors:
                    res.action = "error"
                    res.can_update = False
                    ctx.failed.setdefault(spec.key, []).append((row_no, vals))
                    if not res.label:
                        first = next((vals.get(c.key) for c in spec.cols if vals.get(c.key)), "")
                        res.label = str(first)
                counts[res.action] += 1
                rows_out.append(res.as_dict())
            sheet_errors = list(entry["errors"])
            total_errors += counts["error"] + len(sheet_errors)
            sheets.append({"key": spec.key, "title": spec.title, "counts": counts, "rows": rows_out,
                           "sheet_errors": sheet_errors, "row_count": len(rows_out)})
        changes = sum(s["counts"]["create"] + s["counts"]["update"] + s["counts"]["remove"] for s in sheets)
        applied = bool(commit and total_errors == 0 and changes)
        if applied:
            db_session.flush()
            for mid in ctx.alloc_malls:   # PPM units follow the uploaded equipment counts
                ensure_assets(mid)
            db_session.flush()
        else:
            db_session.rollback()
        return {"sheets": sheets, "errors": total_errors, "changes": changes, "applied": applied,
                "recognised": [s["title"] for s in sheets]}
    except Exception:
        db_session.rollback()
        raise


# =========================================================================== template / export
BRAND = "1F66BE"
HEAD_FILL = PatternFill("solid", fgColor=BRAND)
REQ_FILL = PatternFill("solid", fgColor="184F95")
HEAD_FONT = Font(bold=True, color="FFFFFF", size=10.5)
THIN = Side(style="thin", color="D3D9E3")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _export_rows(key, user):
    """Current data for the template - only the user's projects (and users / schedules within them)."""
    yes = lambda b: "Yes" if b else "No"  # noqa: E731
    mine = {m.id for m in user.malls}
    if key == "segments":
        return [[sg.name, yes(segment_has_footfall(sg)), sg.sort_order, yes(sg.is_active)]
                for sg in db_session.scalars(select(Segment).order_by(Segment.sort_order, Segment.id))]
    if key == "companies":
        return [[c.name, c.code or None, c.sort_order, yes(c.is_active)]
                for c in db_session.scalars(select(Company).order_by(Company.sort_order, Company.name))]
    if key == "compliance_requirements":
        out = []
        for c in db_session.scalars(select(ComplianceCategory).order_by(ComplianceCategory.sort_order, ComplianceCategory.name)):
            reqs = db_session.scalars(select(ComplianceRequirement).where(ComplianceRequirement.category_id == c.id)
                                      .order_by(ComplianceRequirement.sort_order, ComplianceRequirement.name)).all()
            if not reqs:
                out.append([c.name, None, None, None, None, None, c.sort_order, None, yes(c.is_active)])
            for r in reqs:
                out.append([c.name, r.name, r.authority or None, r.act or None, VALIDITY_LABELS.get(r.validity),
                            r.validity_n, c.sort_order, r.sort_order, yes(r.is_active)])
        return out
    if key == "projects":
        malls = [m for m in db_session.scalars(select(Mall)).all() if m.id in mine]
        rank = segment_rank()
        malls.sort(key=lambda m: (rank.get(m.segment or "Malls", 99), natural_key(m.name)))
        return [[m.code, m.name, m.city, m.segment or "Malls", yes(m.is_active)] for m in malls]
    if key in ("manpower_master", "equipment_master"):
        Cat = ServiceCategory if key == "manpower_master" else EquipmentCategory
        out = []
        for c in db_session.scalars(select(Cat).order_by(Cat.sort_order, Cat.name)):
            if not c.items:
                out.append([c.name, None, c.sort_order, None, yes(c.is_active)])
            for i in c.items:
                out.append([c.name, i.name, c.sort_order, i.sort_order, yes(i.is_active)])
        return out
    if key in ("manpower_alloc", "equipment_alloc"):
        Link, Item, Cat, qty = ((MallPost, ServicePost, ServiceCategory, MallPost.planned_mp) if key == "manpower_alloc"
                                else (MallEquipment, EquipmentItem, EquipmentCategory, MallEquipment.total_nos))
        fk = Link.post_id if key == "manpower_alloc" else Link.item_id
        rows = db_session.execute(
            select(Mall.code, Mall.name, Cat.name, Item.name, qty, Cat.sort_order, Item.sort_order)
            .join(Link, Link.mall_id == Mall.id).join(Item, Item.id == fk).join(Cat, Cat.id == Item.category_id)
            .where(Mall.id.in_(mine or {0}))).all()
        rows.sort(key=lambda r: (natural_key(r[1]), r[5], r[2], r[6], natural_key(r[3])))
        return [[r[0], r[2], r[3], r[4], "Yes"] for r in rows]
    if key == "roles":
        return [[r.name, r.description or None, yes(r.is_admin),
                 None if r.is_admin else ("Unlimited" if r.backdate_days is None else r.backdate_days),
                 *[yes(k in r.perm_set) for k in PERMISSIONS]]
                for r in db_session.scalars(select(Role).order_by(Role.name))]
    if key == "users":
        users = [u for u in db_session.scalars(select(User).order_by(User.username)).unique().all()
                 if u.id == user.id or {m.id for m in u.malls} <= mine]
        return [[u.username, u.full_name, u.email, u.role.name if u.role else "",
                 ", ".join(m.code for m in u.malls), yes(u.is_active), None, None] for u in users]
    if key == "ppm":
        rows = [s for s in db_session.scalars(select(PPMSchedule)).unique().all() if s.asset.mall_id in mine]
        codes = {m.id: m for m in db_session.scalars(select(Mall))}
        rows.sort(key=lambda s: (natural_key(codes[s.asset.mall_id].name), natural_key(s.asset.name),
                                 FREQUENCIES.index(s.frequency)))
        return [[codes[s.asset.mall_id].code, s.asset.name, FREQ_LABELS[s.frequency], s.title, s.start_date,
                 s.end_date, s.assignee.username if s.assignee else "", s.vendor, s.checklist, yes(s.is_active)]
                for s in rows]
    return []


def _instructions(ws, roles, sheets=SHEETS):
    ws.sheet_view.showGridLines = False
    ws.column_dimensions["A"].width = 3
    ws.column_dimensions["B"].width = 26
    ws.column_dimensions["C"].width = 30
    ws.column_dimensions["D"].width = 90
    keys = [s.key for s in sheets]
    ws["B2"] = ("Facility DSR – bulk upload of users" if keys == ["users"] else
                "Facility DSR – bulk upload of roles" if keys == ["roles"] else
                "Facility DSR – bulk upload of roles and users" if keys == ["roles", "users"] else
                "Facility DSR – bulk upload of masters and users")
    ws["B2"].font = Font(bold=True, size=16, color="0F172A")
    ws["B3"] = f"Generated {local_now():%d %b %Y %H:%M}. Upload it on Masters → Bulk upload."
    ws["B3"].font = Font(color="6B778C", size=10)
    rules = [
        "Fill only the sheets you need. Sheets you delete or leave empty are ignored.",
        "New rows are added. A row that matches something that already exists (the 'Matched on' columns) is skipped with a warning;",
        "   if its values differ, the upload page lists the differences and you choose Update for the rows to change. Blank cells are not compared.",
        "Columns marked * are required.",
        "Sheets are processed top to bottom, so a project, post, equipment or role added here can be used on later sheets of the same file.",
        "Every upload is checked first. If any row has an error, nothing is saved - fix and upload again.",
        "Existing data is only changed on rows you choose to update; nothing is ever deleted. New posts / equipment / requirements may be added under existing services / categories.",
        "Passwords are required for every new user. For an existing user, a password is only set if you choose Update for that row.",
    ]
    if "roles" in keys:
        rules += ["Roles: Yes in a right's column gives that right; rights it needs are added too (e.g. Enter footfall gives View footfall).",
                  "   You cannot give rights you do not have yourself; only an administrator can create an Administrator role."]
    r = 5
    ws.cell(r, 2, "How it works").font = Font(bold=True, size=12, color=BRAND)
    for text in rules:
        r += 1
        ws.cell(r, 2, "•").alignment = Alignment(horizontal="right")
        ws.cell(r, 3, text)
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
    r += 2
    ws.cell(r, 2, "Sheets").font = Font(bold=True, size=12, color=BRAND)
    r += 1
    for j, h in enumerate(("Sheet", "Matched on", "Purpose and columns"), 2):
        c = ws.cell(r, j, h)
        c.font, c.fill, c.border = HEAD_FONT, HEAD_FILL, BORDER
    for spec in sheets:
        r += 1
        cols = "; ".join(f"{c.header}{' *' if c.required else ''}" for c in spec.cols)
        vals = (spec.title, spec.match, f"{spec.purpose}\n{cols}")
        for j, val in enumerate(vals, 2):
            c = ws.cell(r, j, val)
            c.border = BORDER
            c.alignment = Alignment(wrap_text=True, vertical="top")
        ws.cell(r, 2).font = Font(bold=True)
        ws.row_dimensions[r].height = 46
    r += 2
    ws.cell(r, 2, "Roles available").font = Font(bold=True, size=12, color=BRAND)
    ws.cell(r, 3, ", ".join(roles) or "—")
    ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
    r += 1
    ws.cell(r, 2, "PPM frequencies").font = Font(bold=True, size=12, color=BRAND)
    ws.cell(r, 3, ", ".join(FREQ_LABELS.values()))
    r += 1
    ws.cell(r, 2, "Segments").font = Font(bold=True, size=12, color=BRAND)
    ws.cell(r, 3, ", ".join(segment_names(active_only=True)))


FREE_TEXT = ("segment", "role")  # typed in the template (no dropdown); still checked against the masters on upload


def build_template(with_data: bool, user=None, only=None) -> bytes:
    wb = Workbook()
    roles = [r.name for r in db_session.scalars(select(Role).order_by(Role.name))]
    sheets = sheets_for(user, only) if user is not None else list(SHEETS)
    _instructions(wb.active, roles, sheets)
    wb.active.title = "Instructions"

    lists = wb.create_sheet("Lists")
    list_values = {"bool": ["Yes", "No"], "segment": segment_names(active_only=True), "frequency": list(FREQ_LABELS.values()),
                   "role": roles or ["Administrator"], "validity": list(VALIDITY_LABELS.values())}
    list_ref = {}
    for j, (name, values) in enumerate(list_values.items(), 1):
        lists.cell(1, j, name)
        for i, val in enumerate(values, 2):
            lists.cell(i, j, val)
        col = get_column_letter(j)
        list_ref[name] = f"=Lists!${col}$2:${col}${len(values) + 1}"
    lists.sheet_state = "hidden"

    for spec in sheets:
        ws = wb.create_sheet(spec.title)
        ws.freeze_panes = "A2"
        for j, c in enumerate(spec.cols, 1):
            cell = ws.cell(1, j, f"{c.header} *" if c.required else c.header)
            cell.font, cell.border = HEAD_FONT, BORDER
            cell.fill = REQ_FILL if c.required else HEAD_FILL
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            note = c.help
            if c.key in FREE_TEXT:  # typed, not picked: the note lists the names the upload accepts
                names = list_values[c.key]
                note = f"{note} Type the name; it must match one of: {', '.join(names)}." if names else note
            if note:
                cell.comment = Comment(note, "Facility DSR", width=280, height=90 if c.key not in FREE_TEXT else 140)
            ws.column_dimensions[get_column_letter(j)].width = c.width
            rng = f"{get_column_letter(j)}2:{get_column_letter(j)}{TEMPLATE_ROWS + 1}"
            src = ("bool" if c.kind == "bool" else "frequency" if c.key == "frequency" else
                   "validity" if c.key == "validity" else None)  # Segment and Role are typed freely (no dropdown)
            if src:
                dv = DataValidation(type="list", formula1=list_ref[src], allow_blank=True, showErrorMessage=True,
                                    errorTitle=c.header, error=f"Choose a value from the list for {c.header}.")
                dv.add(rng)
                ws.add_data_validation(dv)
        ws.row_dimensions[1].height = 92 if spec.key == "roles" else 30   # right names wrap over a few lines
        if spec.key == "roles":
            ws.freeze_panes = "B2"   # keep the role name in view while scrolling across the rights
        ws.auto_filter.ref = f"A1:{get_column_letter(len(spec.cols))}1"
        if with_data:
            for i, row in enumerate(_export_rows(spec.key, user), 2):
                for j, val in enumerate(row, 1):
                    cell = ws.cell(i, j, val)
                    if isinstance(val, date):
                        cell.number_format = "dd-mmm-yyyy"
        for j, c in enumerate(spec.cols, 1):
            if c.kind == "date":
                for i in range(2, (ws.max_row if with_data else 1) + 1):
                    ws.cell(i, j).number_format = "dd-mmm-yyyy"
    wb.move_sheet("Lists", offset=len(wb.sheetnames))
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
