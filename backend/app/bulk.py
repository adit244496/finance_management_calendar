"""Bulk Excel upload / download for all masters and users - ADD ONLY: rows matching existing data are errors.

One workbook, one sheet per master, processed in dependency order inside a single transaction:

    Segments -> Projects -> Manpower master -> Equipment master -> Companies -> Compliance requirements
    -> Manpower allocation -> Equipment allocation -> Roles -> Users -> Assets -> PPM schedules

Rights: the 'Bulk upload' right covers every master sheet; Users also needs 'Users' (and people with only the
'Users' right can bulk upload the Users sheet on its own); Roles needs 'Roles & permissions' (also on its own);
PPM schedules also needs the PPM schedules right.

Rows are matched on a natural key (project code, service + post, username, project + asset name …). Bulk upload only
adds: a row that matches existing data is an error (change existing entries on their pages). New items may be added
under an existing service / category; the existing service / category itself is left as it is.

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
from .models import (ADMIN_ONLY_PERMS, FREQ_LABELS, FREQUENCIES, IMPLIES, PERMISSION_GROUPS, PERMISSION_LABELS, PERMISSIONS, Asset, Company,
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
            cols.append(Col(label, f"perm:{key}", kind="bool", width=15,
                            help=f"{group}. Yes = the role has this right; blank / No = it has not."
                                 + (f" Yes also gives: {', '.join(needs)}." if needs else "")))
    return cols

SHEETS = [
    Sheet("segments", "Segments", "Project segments (Malls, Business Parks, Residentials …) and whether they keep footfall & parking.",
          "Segment", [
        Col("Segment", "name", True, width=22, maxlen=32, help="Name of a NEW segment, e.g. Warehousing. Existing segments are refused."),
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
        Col("Company", "name", True, width=34, maxlen=160, help="Full name of a NEW company / legal entity. Existing companies are refused."),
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
        Col("Role", "name", True, width=22, maxlen=64, help="Name of a NEW role, e.g. Site engineer. Existing roles are refused."),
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
            help="Required. 8+ characters, letters and numbers, not containing the username."),
        Col("Must change password", "must_change", kind="bool", width=12,
            help="Yes (default): the user must choose a new password at first sign-in."),
    ]),
    Sheet("ppm", "PPM schedules", "Planned preventive maintenance for each asset.",
          "Project code + Asset name + Frequency + Title", [
        Col("Project code", "project", True, width=13, maxlen=32),
        Col("Asset name", "asset", True, width=22, maxlen=96,
            help="Unit name made from the equipment allocation: equipment name + #number, e.g. 'DG #1'."),
        Col("Frequency", "frequency", True, kind="choice", width=13, choices=tuple(FREQ_LABELS.values()),
            help="Weekly, Monthly, Quarterly, Half-yearly or Yearly."),
        Col("Title", "title", width=24, help="Optional, e.g. 'Monthly DG service'. Lets one asset have two schedules of the same frequency."),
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
        wanted = {_norm(c.header): c for c in spec.cols}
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
    def __init__(self, user):
        self.user = user
        self.sheets = []
        self.created = set()   # (table, id) of groups (services, categories) created by this upload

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

    def as_dict(self):
        return {"row": self.row, "action": self.action, "label": self.label,
                "changes": self.changes, "errors": self.errors}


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
    if ctx.lookup_mall(code, any_mall=True) is not None:
        raise CellError(f"Project {code} already exists – bulk upload only adds new projects (change it on Masters → Projects)")
    m = Mall(code=code, name=v["name"], city=v["city"] or "", segment=v["segment"] or default_segment(),
             is_active=True if v["active"] is None else v["active"])
    db_session.add(m)
    ctx.user.malls.append(m)  # the uploader gets the new project
    res.action = "create"
    return code


def _group(ctx, Cat, name, order, cat_word, item_name, page):
    """The service / category of a master row: created if new. An existing one (not created by this upload) can take
    new items, but bulk upload cannot change it or add it again."""
    cat = _find_cat(Cat, name)
    if cat is None:
        if order is None:
            order = (db_session.scalar(select(func.max(Cat.sort_order))) or 0) + 1
        cat = Cat(name=name, sort_order=order, is_active=True)
        db_session.add(cat)
        db_session.flush()
        ctx.created.add((Cat.__tablename__, cat.id))
        return cat, True
    if (Cat.__tablename__, cat.id) in ctx.created:   # made earlier in this file: its later rows may set the order
        if order is not None:
            cat.sort_order = order
        return cat, False
    if not item_name:
        raise CellError(f"{cat_word.capitalize()} {cat.name} already exists – bulk upload only adds new entries (change it on {page})")
    if order is not None and order != cat.sort_order:
        raise CellError(f"{cat_word.capitalize()} order of the existing {cat_word} {cat.name} cannot be changed by bulk upload "
                        f"(it is {cat.sort_order}) – leave it blank, or change it on {page}")
    return cat, False


def _master(Cat, Item, cat_key, item_key, cat_order, item_order, cat_word, item_word, page):
    def proc(ctx, v, res, seen):
        cname, iname = v[cat_key], v[item_key]
        res.label = f"{cname} › {iname}" if iname else cname
        key = (cname.lower(), (iname or "").lower())
        if (dup := seen.get(key)):
            raise CellError(f"Duplicate of row {dup}")
        cat, created = _group(ctx, Cat, cname, v[cat_order], cat_word, iname, page)
        if iname:
            if _find_item(Item, cat.id, iname) is not None:
                raise CellError(f"{item_word.capitalize()} {iname} already exists under {cat.name} – bulk upload only adds new entries "
                                f"(change it on {page})")
            order = v[item_order]
            if order is None:
                order = (db_session.scalar(select(func.max(Item.sort_order)).where(Item.category_id == cat.id)) or 0) + 1
            db_session.add(Item(category_id=cat.id, name=iname, sort_order=order,
                                is_active=True if v["active"] is None else v["active"]))
            created = True
        elif v["active"] is not None and created:
            cat.is_active = v["active"]
        res.action = "create" if created else "unchanged"
        return key
    return proc


def _alloc(Cat, Item, Link, fk, qty_attr, cat_key, item_key, cat_word, item_word, qty_word):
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
            raise CellError(f"Unknown project code '{code}'")
        cat = _find_cat(Cat, v[cat_key])
        if cat is None:
            raise CellError(f"{cat_word} '{v[cat_key]}' is not in the master (add it on the master sheet)")
        item = _find_item(Item, cat.id, v[item_key])
        if item is None:
            raise CellError(f"{item_word} '{v[item_key]}' is not under {cat.name} in the master")
        if db_session.scalar(select(Link).where(Link.mall_id == mall.id, getattr(Link, fk) == item.id)) is not None:
            raise CellError(f"{item.name} is already allocated to {mall.code} – change it on Masters → Project configuration")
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
        raise CellError(f"Segment {seg.name} already exists – bulk upload only adds new segments (change it on Masters → Segments)")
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
        raise CellError(f"Company {c.name} already exists – bulk upload only adds new companies (change it on Masters → Companies)")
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
    page = "Masters → Compliance requirements"
    cat, created = _group(ctx, ComplianceCategory, cname, v["category_order"], "category", iname, page)
    if iname:
        if db_session.scalar(select(ComplianceRequirement).where(
                ComplianceRequirement.category_id == cat.id, _ilike_eq(ComplianceRequirement.name, iname))) is not None:
            raise CellError(f"Requirement {iname} already exists under {cat.name} – bulk upload only adds new entries (change it on {page})")
        order = v["item_order"] if v["item_order"] is not None else \
            (db_session.scalar(select(func.max(ComplianceRequirement.sort_order)).where(ComplianceRequirement.category_id == cat.id)) or 0) + 1
        db_session.add(ComplianceRequirement(
            category_id=cat.id, name=iname, authority=v["authority"] or "", act=v["act"] or "", validity=kind or "",
            validity_n=v["validity_n"] if kind in ("years", "months") else None, sort_order=order,
            is_active=True if v["active"] is None else v["active"]))
        created = True
    elif v["active"] is not None and created:
        cat.is_active = v["active"]
    res.action = "create" if created else "unchanged"
    return key


def _p_roles(ctx, v, res, seen):
    """A new role with its rights - the rules of Roles & permissions: rights a right needs are added, only an
    administrator can create an administrator role, nobody can give rights they do not hold."""
    name = v["name"]
    res.label = name
    key = name.lower()
    if (dup := seen.get(key)):
        raise CellError(f"Role {name} appears twice (also row {dup})")
    problems = []
    if db_session.scalar(select(Role).where(_ilike_eq(Role.name, name))) is not None:
        problems.append(f"Role {name} already exists – bulk upload only adds new roles (change it on Administration → Roles & permissions)")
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
    raw = (v["backdate"] or "").strip().lower()
    backdate = ROLE_BACKDATE_DEFAULT
    if raw in ("unlimited", "no limit", "any", "none"):
        backdate = None
    elif raw:
        try:
            f = float(raw)
            if not f.is_integer() or not 0 <= f <= 3650:
                raise ValueError
            backdate = int(f)
        except ValueError:
            problems.append(f"Backdate days must be a whole number of days (0 or more) or Unlimited (got '{v['backdate']}')")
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


def _p_users(ctx, v, res, seen):
    uname = v["username"].lower()
    res.label = uname
    if (dup := seen.get(uname)):
        raise CellError(f"User {uname} appears twice (also row {dup})")
    problems = []  # report every problem on the row at once
    if db_session.scalar(select(User).where(func.lower(User.username) == uname)) is not None:
        problems.append(f"User {uname} already exists – bulk upload only adds new users (change it on Administration → Users)")
    if not USERNAME_RE.match(uname):
        problems.append("Username may use letters, numbers and . _ @ - (2–64 characters)")
    role = db_session.scalar(select(Role).where(_ilike_eq(Role.name, v["role"])))
    if role is None:
        problems.append(f"Unknown role '{v['role']}' (create it on Roles & permissions first)")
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
            problems.append("Unknown project code(s): " + ", ".join(unknown))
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
        raise CellError(f"Unknown project code '{code}'")
    ensure_assets(mall.id)  # units of the (possibly just uploaded) equipment allocation
    asset = db_session.scalar(select(Asset).where(Asset.mall_id == mall.id, _ilike_eq(Asset.name, v["asset"])))
    if asset is None:
        raise CellError(f"Asset '{v['asset']}' not found at {code}. Units are named after the equipment allocation, "
                        f"e.g. 'DG #1' for the first DG - check the name and the number of units allocated")
    s = db_session.scalars(select(PPMSchedule).where(
        PPMSchedule.asset_id == asset.id, PPMSchedule.frequency == freq,
        func.lower(PPMSchedule.title) == title.lower()).order_by(PPMSchedule.id)).first()
    if s is not None:
        raise CellError("This schedule already exists – bulk upload only adds new schedules (change it on Maintenance → PPM schedules)")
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
    "manpower_master": _master(ServiceCategory, ServicePost, "service", "post", "service_order", "post_order",
                               "service", "post", "Masters → Manpower master"),
    "equipment_master": _master(EquipmentCategory, EquipmentItem, "category", "item", "category_order",
                                "item_order", "category", "equipment", "Masters → Equipment master"),
    "manpower_alloc": _alloc(ServiceCategory, ServicePost, MallPost, "post_id", "planned_mp", "service", "post",
                             "Service", "Post", "Planned MP"),
    "equipment_alloc": _alloc(EquipmentCategory, EquipmentItem, MallEquipment, "item_id", "total_nos", "category",
                              "item", "Category", "Equipment", "Total Nos"),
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


def run_import(parsed: dict, user, commit: bool):
    """Validate (and optionally apply) a parsed workbook. Always rolls back unless commit and error-free."""
    ctx = Ctx(user)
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
            counts = {"create": 0, "update": 0, "remove": 0, "unchanged": 0, "error": 0}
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
        "Bulk upload only ADDS new entries. A row that matches something that already exists (the 'Matched on' columns) is an error -",
        "   change existing entries on their own pages (Masters, Users, PPM schedules). The current-data export is a reference copy only.",
        "Columns marked * are required.",
        "Sheets are processed top to bottom, so a project or post added here can be used on later sheets.",
        "Every upload is checked first. If any row has an error, nothing is saved - fix and upload again.",
        "Nothing is changed or deleted in existing data. New posts / equipment / requirements may be added under existing services / categories.",
        "Passwords are required for every (new) user.",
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
