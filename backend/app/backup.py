"""Full backup and restore of the app's data: an Excel workbook (one sheet per table) in a ZIP with the uploaded files.

Backup
  * Every table of models.py becomes a sheet named after the table. Row 1 holds the column names, then one row per
    record, with its ID, so links between tables (user -> role, report -> project ...) come back exactly.
  * Numbers and TRUE / FALSE are written as such; dates and times as ISO text (2026-04-01, 2026-04-01 09:30:00.123456)
    so they return to the second; text as text (never as a formula).
  * Text a cell cannot hold exactly (over 32,000 characters, control characters, or an empty text where the column may
    also be blank) is written in parts to the '_long_values' sheet; its cell shows <<value in _long_values>>.
  * A table with more than 1,000,000 rows continues on 'table~2', 'table~3' ...
  * The ZIP also holds every file of the upload folder (licence copies, maintenance photos) under files/.
  * Read in one read-only snapshot (PostgreSQL REPEATABLE READ), so the tables agree with each other.

Restore (replace everything)
  * The whole file is checked first: format, value types and lengths, required values, duplicate IDs and every
    link between tables. Nothing is changed unless the file is clean.
  * A safety copy of the current data (and files) is written to BACKUP_DIR first.
  * In ONE database transaction every table is emptied and refilled from the workbook (IDs kept; PostgreSQL ID
    sequences are moved past the restored IDs). Any database error rolls everything back.
  * Then the upload folder is replaced by the files in the ZIP (a bare .xlsx leaves the current files as they are).
  * Passwords are restored as their stored hashes, so everyone signs in as before. Saved SMTP / AI keys are stored
    encrypted with SECRET_KEY and work only when the server uses the same SECRET_KEY.
"""
import base64
import os
import re
import shutil
import tempfile
import threading
import zipfile
from datetime import date, datetime
from pathlib import Path, PurePosixPath

import openpyxl
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import Boolean, Date, DateTime, Float, Integer, String, func, select, text

from .db import Base, db_session

FORMAT = "Facility DSR full backup"
FORMAT_VERSION = 1
ABOUT = "About"
LONG = "_long_values"
MARKER = "<<value in _long_values>>"
CELL_MAX = 32000          # Excel holds up to 32,767 characters per cell
CHUNK = 30000
SHEET_ROWS = 1_000_000    # Excel holds 1,048,576 rows per sheet
FILES = "files/"
KEEP_SAFETY = 5           # safety copies kept in BACKUP_DIR (oldest removed)
MAX_ERRORS = 100
SAFETY_RE = re.compile(r"^before-restore-\d{8}-\d{6}\.zip$")
_restore_lock = threading.Lock()

HEAD_FONT = Font(bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="1F4E79")


class BackupError(Exception):
    """A problem with the uploaded backup file (shown to the user)."""


def tables():
    from . import models  # noqa: F401  (register every table)
    return list(Base.metadata.sorted_tables)  # parents before children


def _kind(col):
    t = col.type
    if isinstance(t, Boolean):
        return "bool"
    if isinstance(t, DateTime):
        return "datetime"
    if isinstance(t, Date):
        return "date"
    if isinstance(t, Integer):
        return "int"
    if isinstance(t, Float):
        return "float"
    return "str"


def _row_key(table, values):
    return "|".join(str(values[c.name]) for c in table.primary_key.columns)


def _needs_long(col, v):
    return (len(v) > CELL_MAX or v == MARKER or bool(ILLEGAL_CHARACTERS_RE.search(v))
            or (v == "" and col.nullable))


def _upload_files(upload_dir):
    base = Path(upload_dir)
    if not base.is_dir():
        return []
    return sorted(p for p in base.rglob("*") if p.is_file())


# --------------------------------------------------------------------------- backup
def _head_row(ws, names):
    cells = []
    for n in names:
        cell = WriteOnlyCell(ws, value=n)
        cell.font, cell.fill = HEAD_FONT, HEAD_FILL
        cells.append(cell)
    ws.append(cells)


def _new_sheet(wb, name, names):
    ws = wb.create_sheet(name)
    for i, n in enumerate(names, start=1):
        ws.column_dimensions[get_column_letter(i)].width = min(max(len(n) + 3, 12), 40)
    ws.freeze_panes = "A2"
    _head_row(ws, names)
    return ws


def write_workbook(path, conn, meta):
    """Write every table to an .xlsx at `path` (using connection `conn`). Returns {table: rows}."""
    wb = openpyxl.Workbook(write_only=True)
    about = wb.create_sheet(ABOUT)
    about.column_dimensions["A"].width = 28
    about.column_dimensions["B"].width = 34
    about.column_dimensions["C"].width = 12
    longs = []
    counts, sheet_of = {}, {}
    for t in tables():
        cols = list(t.columns)
        kinds = [_kind(c) for c in cols]
        ws = _new_sheet(wb, t.name, [c.name for c in cols])
        sheets, n = [t.name], 0
        result = conn.execution_options(yield_per=2000).execute(select(t).order_by(*t.primary_key.columns))
        for row in result.mappings():
            if n and n % SHEET_ROWS == 0:
                ws = _new_sheet(wb, f"{t.name}~{len(sheets) + 1}", [c.name for c in cols])
                sheets.append(ws.title)
            cells = []
            for col, kind in zip(cols, kinds):
                v = row[col.name]
                if v is None:
                    cells.append(None)
                    continue
                if kind == "datetime":
                    v = v.isoformat(sep=" ")
                elif kind == "date":
                    v = v.isoformat()
                elif kind == "str":
                    v = str(v)
                    if _needs_long(col, v):
                        enc = "base64" if ILLEGAL_CHARACTERS_RE.search(v) else "text"
                        body = base64.b64encode(v.encode("utf-8")).decode("ascii") if enc == "base64" else v
                        parts = [body[i:i + CHUNK] for i in range(0, len(body), CHUNK)] or [""]
                        key = _row_key(t, row)
                        for p, chunk in enumerate(parts, start=1):
                            longs.append([t.name, key, col.name, enc, p, chunk])
                        v = MARKER
                cell = WriteOnlyCell(ws, value=v)
                if isinstance(v, str):
                    cell.data_type = "s"  # text, even when it starts with '=' (never a formula)
                cells.append(cell)
            ws.append(cells)
            n += 1
        counts[t.name], sheet_of[t.name] = n, ", ".join(sheets)

    lws = _new_sheet(wb, LONG, ["table", "row", "column", "encoding", "part", "text"])
    for r in longs:
        cells = [WriteOnlyCell(lws, value=x) for x in r]
        for cell in cells:
            if isinstance(cell.value, str):
                cell.data_type = "s"
        lws.append(cells)

    title = WriteOnlyCell(about, value=FORMAT)
    title.font = Font(bold=True, size=14)
    about.append([title])
    for k, v in (("Format", FORMAT), ("Format version", FORMAT_VERSION), *meta.items()):
        about.append([k, v])
    about.append([])
    for line in ("Restore: Administration -> System & data -> Restore from backup. Upload the whole .zip to bring back",
                 "the documents and photos too. The restore REPLACES all current data with the data of this file.",
                 "Keep this file safe: it holds all company data, user names and password hashes.",
                 "Do not edit the sheets: IDs link the tables together, and the restore checks every link."):
        about.append([line])
    about.append([])
    _head_row(about, ["Table", "Sheet", "Rows"])
    for name, n in counts.items():
        about.append([name, sheet_of[name], n])
    wb.save(path)
    return counts


def write_backup(target, user, config):
    """Write a full backup ZIP (workbook + uploaded files) to `target` (a path or a binary file object).
    Returns (counts, files)."""
    from .clock import local_now

    engine = db_session.get_bind()
    stamp = local_now()
    files = _upload_files(config["UPLOAD_DIR"])
    meta = {"App": f"{config['APP_NAME']} {config['APP_VERSION']}",
            "Created": stamp.strftime("%Y-%m-%d %H:%M:%S"),
            "Created by": getattr(user, "username", "") or "",
            "Database": engine.dialect.name,
            "Files included": len(files)}
    work = tempfile.mkdtemp(prefix="fdsr-backup-")
    try:
        xlsx = Path(work) / f"facility-backup-{stamp:%Y-%m-%d-%H%M}.xlsx"
        opts = {"isolation_level": "REPEATABLE READ", "postgresql_readonly": True} \
            if engine.dialect.name == "postgresql" else {}
        with engine.connect() as conn:
            conn = conn.execution_options(**opts)
            with conn.begin():
                counts = write_workbook(xlsx, conn, meta)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, allowZip64=True) as z:
            z.write(xlsx, xlsx.name)
            z.writestr("README.txt", (
                f"{FORMAT} - {meta['Created']}\r\n\r\n"
                f"{xlsx.name}: every table of the app, one sheet per table.\r\n"
                "files/: the uploaded documents and photos.\r\n\r\n"
                "To restore: Administration -> System & data -> Restore from backup, and upload this .zip as it is.\r\n"
                "Keep this file safe - it holds all company data, user names and password hashes.\r\n"))
            base = Path(config["UPLOAD_DIR"])
            for f in files:
                z.write(f, FILES + f.relative_to(base).as_posix())
        return counts, len(files)
    finally:
        shutil.rmtree(work, ignore_errors=True)


def safety_copies(config):
    d = Path(config["BACKUP_DIR"])
    if not d.is_dir():
        return []
    return sorted((p for p in d.iterdir() if p.is_file() and SAFETY_RE.match(p.name)), key=lambda p: p.name, reverse=True)


def _write_safety_copy(user, config):
    from .clock import local_now

    d = Path(config["BACKUP_DIR"])
    d.mkdir(parents=True, exist_ok=True)
    path = d / f"before-restore-{local_now():%Y%m%d-%H%M%S}.zip"
    tmp = path.with_suffix(".part")
    write_backup(str(tmp), user, config)
    os.replace(tmp, path)
    for old in safety_copies(config)[KEEP_SAFETY:]:
        old.unlink(missing_ok=True)
    return path


# --------------------------------------------------------------------------- reading a backup
def _safe_member(name):
    p = PurePosixPath(name.replace("\\", "/"))
    if p.is_absolute() or ".." in p.parts or (p.parts and ":" in p.parts[0]):
        raise BackupError(f"The ZIP contains an unsafe path: {name}")
    return p


def open_backup(src, work):
    """`src`: uploaded file path. Returns (xlsx path, ZipFile or None, [file members])."""
    if zipfile.is_zipfile(src):
        z = zipfile.ZipFile(src)
        if "xl/workbook.xml" in z.namelist():  # an .xlsx is itself a ZIP: the bare workbook, without files
            z.close()
            xlsx = Path(work) / "backup.xlsx"   # openpyxl goes by the file name's extension
            shutil.copyfile(src, xlsx)
            return xlsx, None, []
        books = [i for i in z.infolist() if not i.is_dir() and i.filename.lower().endswith(".xlsx") and "/" not in i.filename]
        if len(books) != 1:
            raise BackupError("The ZIP must contain exactly one backup workbook (.xlsx) next to the files/ folder")
        members = []
        for i in z.infolist():
            p = _safe_member(i.filename)
            if not i.is_dir() and i.filename.startswith(FILES):
                members.append((i, PurePosixPath(*p.parts[1:])))
        xlsx = Path(work) / "backup.xlsx"
        with z.open(books[0]) as fsrc, open(xlsx, "wb") as fdst:
            shutil.copyfileobj(fsrc, fdst)
        return xlsx, z, members
    return Path(src), None, []


def _convert(kind, col, v):
    """Workbook cell -> database value (raises ValueError with what was expected)."""
    if isinstance(v, str) and v == "" and kind != "str":
        v = None
    if v is None:
        if kind == "str":
            return None if col.nullable else ""
        return None
    if kind == "int":
        if isinstance(v, bool):
            return int(v)
        if isinstance(v, int):
            return v
        if isinstance(v, float) and v.is_integer():
            return int(v)
        if isinstance(v, str) and re.fullmatch(r"\s*-?\d+\s*", v):
            return int(v)
        raise ValueError("a whole number")
    if kind == "float":
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return float(v)
        try:
            return float(str(v).strip())
        except ValueError:
            raise ValueError("a number") from None
    if kind == "bool":
        if isinstance(v, bool):
            return v
        s = str(v).strip().lower()
        if s in ("true", "1", "yes", "1.0"):
            return True
        if s in ("false", "0", "no", "0.0"):
            return False
        raise ValueError("TRUE or FALSE")
    if kind == "date":
        if isinstance(v, datetime):
            return v.date()
        if isinstance(v, date):
            return v
        try:
            return date.fromisoformat(str(v).strip())
        except ValueError:
            raise ValueError("a date like 2026-04-01") from None
    if kind == "datetime":
        if isinstance(v, datetime):
            return v
        if isinstance(v, date):
            return datetime(v.year, v.month, v.day)
        try:
            return datetime.fromisoformat(str(v).strip())
        except ValueError:
            raise ValueError("a date and time like 2026-04-01 09:30:00") from None
    # text
    if isinstance(v, bool):
        v = "TRUE" if v else "FALSE"
    elif isinstance(v, float) and v.is_integer():
        v = str(int(v))
    elif isinstance(v, datetime):
        v = v.isoformat(sep=" ")
    elif not isinstance(v, str):
        v = str(v)
    length = getattr(col.type, "length", None)
    if isinstance(col.type, String) and length and len(v) > length:
        raise ValueError(f"at most {length} characters (it has {len(v)})")
    return v


def _has_default(col):
    return col.default is not None or col.server_default is not None


class Parsed:
    def __init__(self):
        self.about = {}
        self.rows = {}        # table -> [dict]
        self.errors = []
        self.more_errors = 0
        self.warnings = []

    def error(self, msg):
        if len(self.errors) < MAX_ERRORS:
            self.errors.append(msg)
        else:
            self.more_errors += 1


def read_workbook(xlsx):
    """Read and check a backup workbook. Returns Parsed (errors listed; nothing is written)."""
    out = Parsed()
    try:
        wb = openpyxl.load_workbook(xlsx, read_only=True, data_only=True)
    except Exception:
        raise BackupError("This is not a backup file (.zip or .xlsx made by Download full backup)") from None
    try:
        if ABOUT not in wb.sheetnames:
            raise BackupError("This workbook is not a full backup (the About sheet is missing). "
                              "Use a file made by Download full backup.")
        for r in wb[ABOUT].iter_rows(min_row=2, max_col=2, values_only=True):
            if not r or r[0] in (None, ""):
                break
            out.about[str(r[0]).strip()] = r[1]
        if out.about.get("Format") != FORMAT:
            raise BackupError("This workbook is not a full backup of this app (About → Format does not match)")
        try:
            version = int(out.about.get("Format version") or 0)
        except (TypeError, ValueError):
            version = 0
        if version > FORMAT_VERSION:
            raise BackupError("This backup was made by a newer version of the app – update the app before restoring it")

        longs = {}
        if LONG in wb.sheetnames:
            parts = {}
            for r in wb[LONG].iter_rows(min_row=2, max_col=6, values_only=True):
                if not r or r[0] in (None, ""):
                    continue
                tname, key, cname, enc, part, chunk = (list(r) + [None] * 6)[:6]
                parts.setdefault((str(tname), str(key), str(cname)), []).append((int(part or 1), enc, chunk or ""))
            for k, ps in parts.items():
                ps.sort(key=lambda x: x[0])
                body = "".join(str(p[2]) for p in ps)
                longs[k] = base64.b64decode(body).decode("utf-8") if ps[0][1] == "base64" else body

        known = {t.name for t in tables()}
        for s in wb.sheetnames:
            if s not in (ABOUT, LONG) and s.split("~")[0] not in known:
                out.warnings.append(f"Sheet '{s}' is not a table of this app version – it is ignored")

        for t in tables():
            _read_table(wb, t, longs, out)
        if not out.errors:
            _check_links(out)
    finally:
        wb.close()
    return out


def _read_table(wb, t, longs, out):
    sheets = [s for s in wb.sheetnames if s == t.name or (s.startswith(t.name + "~") and s[len(t.name) + 1:].isdigit())]
    sheets.sort(key=lambda s: int(s.split("~")[1]) if "~" in s else 1)
    rows = out.rows[t.name] = []
    if not sheets:
        out.warnings.append(f"No sheet for table '{t.name}' (an older backup?) – it will be empty after the restore")
        return
    cols = {c.name: c for c in t.columns}
    pk = [c.name for c in t.primary_key.columns]
    seen = {}
    for sname in sheets:
        it = wb[sname].iter_rows(values_only=True)
        header = next(it, None) or ()
        colmap = []
        names = []
        for i, h in enumerate(header):
            if h in (None, ""):
                continue
            h = str(h).strip()
            if h in names:
                out.error(f"{sname}: column '{h}' appears twice")
                continue
            names.append(h)
            if h in cols:
                colmap.append((i, cols[h], _kind(cols[h])))
            elif sname == t.name:
                out.warnings.append(f"{sname}: column '{h}' is not in this app version – it is ignored")
        missing = [c for n, c in cols.items() if n not in names]
        for c in missing:
            if c.name in pk or (not c.nullable and not _has_default(c)):
                out.error(f"{sname}: required column '{c.name}' is missing")
            elif sname == t.name:
                out.warnings.append(f"{sname}: column '{c.name}' is missing (an older backup?) – its default is used")
        if out.errors and any(e.startswith(f"{sname}:") for e in out.errors):
            continue
        for rn, r in enumerate(it, start=2):
            if not r or all(v is None or v == "" for v in r):
                continue
            rec, pending, bad = {}, [], False
            for i, col, kind in colmap:
                raw = r[i] if i < len(r) else None
                if raw == MARKER:
                    pending.append(col)
                    continue
                try:
                    rec[col.name] = _convert(kind, col, raw)
                except ValueError as err:
                    out.error(f"{sname} row {rn}: {col.name} must be {err} (found {str(raw)[:40]!r})")
                    bad = True
            if bad:
                continue
            if any(rec.get(k) is None for k in pk):
                out.error(f"{sname} row {rn}: {', '.join(pk)} is missing")
                continue
            key = _row_key(t, rec)
            for col in pending:
                v = longs.get((t.name, key, col.name))
                if v is None:
                    out.error(f"{sname} row {rn}: the value of {col.name} is missing from the {LONG} sheet")
                    bad = True
                else:
                    rec[col.name] = v
            for name, v in list(rec.items()):
                if v is None and not cols[name].nullable:
                    if _has_default(cols[name]):
                        del rec[name]          # the column default is used
                    else:
                        out.error(f"{sname} row {rn}: {name} is required")
                        bad = True
            if bad:
                continue
            if key in seen:
                out.error(f"{sname} row {rn}: {'/'.join(pk)} {key} appears twice (also row {seen[key]})")
                continue
            seen[key] = rn
            rec["__row"] = (sname, rn)
            rows.append(rec)


def _check_links(out):
    """Every link (foreign key) must point to a row of the backup."""
    ids = {}
    for t in tables():
        for col in t.columns:
            for fk in col.foreign_keys:
                target = fk.column
                key = (target.table.name, target.name)
                if key not in ids:
                    ids[key] = {r.get(target.name) for r in out.rows.get(target.table.name, [])}
                for rec in out.rows.get(t.name, []):
                    v = rec.get(col.name)
                    if v is not None and v not in ids[key]:
                        sname, rn = rec["__row"]
                        out.error(f"{sname} row {rn}: {col.name} {v} does not exist in {target.table.name}")


def summary(parsed, files, current_counts):
    return {
        "about": {k: (v.isoformat() if isinstance(v, (date, datetime)) else v) for k, v in parsed.about.items()},
        "tables": [{"table": t.name, "rows": len(parsed.rows.get(t.name, [])), "current": current_counts.get(t.name, 0)}
                   for t in tables()],
        "total_rows": sum(len(v) for v in parsed.rows.values()),
        "files": files,
        "errors": parsed.errors, "more_errors": parsed.more_errors, "warnings": parsed.warnings,
        "ok": not parsed.errors,
    }


def current_counts():
    return {t.name: db_session.scalar(select(func.count()).select_from(t)) or 0 for t in tables()}


# --------------------------------------------------------------------------- restore
def _replace_tables(parsed):
    engine = db_session.get_bind()
    db_session.rollback()  # the request's own transaction must not hold anything while the tables are replaced
    order = tables()
    with engine.begin() as conn:
        for t in reversed(order):
            conn.execute(t.delete())
        for t in order:
            groups = {}
            for rec in parsed.rows.get(t.name, []):
                row = {k: v for k, v in rec.items() if k != "__row"}
                groups.setdefault(tuple(sorted(row)), []).append(row)
            for rows in groups.values():
                for i in range(0, len(rows), 1000):
                    conn.execute(t.insert(), rows[i:i + 1000])
        if engine.dialect.name == "postgresql":
            for t in order:
                if [c.name for c in t.primary_key.columns] == ["id"]:
                    q = engine.dialect.identifier_preparer.quote(t.name)
                    conn.execute(text(f"SELECT setval(pg_get_serial_sequence(:t, 'id'), "
                                      f"COALESCE((SELECT MAX(id) FROM {q}), 0) + 1, false)"), {"t": t.name})


def _extract_files(z, members, staging):
    for info, rel in members:
        if not rel.parts:
            continue
        dest = staging.joinpath(*rel.parts)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with z.open(info) as fsrc, open(dest, "wb") as fdst:
            shutil.copyfileobj(fsrc, fdst)


def _swap_upload_dir(staging, upload_dir):
    """Put the staged files in place of the upload folder."""
    upload_dir = Path(upload_dir)
    old = upload_dir.with_name(upload_dir.name + ".before-restore")
    shutil.rmtree(old, ignore_errors=True)
    try:
        if upload_dir.exists():
            os.replace(upload_dir, old)
    except OSError:  # a file is in use (Windows): empty the folder in place and copy the files in
        for p in sorted(upload_dir.rglob("*"), key=lambda q: len(q.parts), reverse=True):
            try:
                p.unlink() if p.is_file() else p.rmdir()
            except OSError:
                pass
        shutil.copytree(staging, upload_dir, dirs_exist_ok=True)
        shutil.rmtree(staging, ignore_errors=True)
        return
    os.replace(staging, upload_dir)
    shutil.rmtree(old, ignore_errors=True)


def restore(src, user, config):
    """Check `src` (uploaded .zip / .xlsx path) and, when clean, replace all data with it. Returns a summary dict.
    Raises BackupError when the file cannot be restored (nothing is changed then)."""
    if not _restore_lock.acquire(blocking=False):
        raise BackupError("A restore is already running")
    work = tempfile.mkdtemp(prefix="fdsr-restore-")
    z = None
    try:
        xlsx, z, members = open_backup(src, work)
        parsed = read_workbook(xlsx)
        if parsed.errors:
            raise BackupError(f"The backup has {len(parsed.errors) + parsed.more_errors} problem(s) – nothing was changed. "
                              f"First: {parsed.errors[0]}")
        staging = None
        if z is not None:
            upload_dir = Path(config["UPLOAD_DIR"])
            upload_dir.parent.mkdir(parents=True, exist_ok=True)
            staging = upload_dir.with_name(upload_dir.name + ".restoring")
            shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir()
            _extract_files(z, members, staging)
        username = user.username
        safety = _write_safety_copy(user, config)
        try:
            _replace_tables(parsed)
        except Exception as err:
            if staging is not None:
                shutil.rmtree(staging, ignore_errors=True)
            detail = str(getattr(err, "orig", err)).strip().splitlines()[0][:300]
            raise BackupError(f"The database refused the backup – nothing was changed. ({detail})") from err
        if staging is not None:
            _swap_upload_dir(staging, config["UPLOAD_DIR"])
        return {"rows": sum(len(v) for v in parsed.rows.values()), "files": len(members) if z is not None else None,
                "safety_copy": safety.name, "username": username, "about": parsed.about}
    finally:
        if z is not None:
            z.close()
        shutil.rmtree(work, ignore_errors=True)
        _restore_lock.release()


def check(src):
    """Read and check an uploaded backup without changing anything. Returns the summary dict."""
    work = tempfile.mkdtemp(prefix="fdsr-check-")
    z = None
    try:
        xlsx, z, members = open_backup(src, work)
        parsed = read_workbook(xlsx)
        if z is None:
            parsed.warnings.append("This is a workbook without files: the current documents and photos are kept as they "
                                   "are. Upload the whole .zip to restore them too.")
        return summary(parsed, len(members) if z is not None else None, current_counts())
    finally:
        if z is not None:
            z.close()
        shutil.rmtree(work, ignore_errors=True)
