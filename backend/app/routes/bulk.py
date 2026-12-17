"""Bulk Excel upload / download of masters and users.

'Bulk upload' right: every master sheet (+ Users with the 'Users' right, PPM schedules with the PPM right).
'Users' right alone: the Users sheet only (?only=users - the Users page's "Bulk upload users").
'Roles & permissions' right alone: the Roles sheet only (?only=roles - the Roles page's "Bulk upload roles")."""
import io
import json

from flask import Blueprint, g, jsonify, request, send_file

from ..audit import audit
from ..auth import perm_required
from ..bulk import MAX_FILE_BYTES, SHEETS, build_template, read_workbook, run_import, sheets_for
from ..db import db_session
from ..utils import ApiError, today

bp = Blueprint("bulk", __name__, url_prefix="/api/admin/bulk")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
RIGHTS = ("bulk.upload", "users.manage", "roles.manage")
ON_THEIR_OWN = (("users", "users.manage"), ("roles", "roles.manage"))   # sheets usable without 'Bulk upload'


def _only():
    """?only=users / roles (or a form field) limits everything to those sheets; without 'Bulk upload' only the Users
    and / or Roles sheet is possible (the one asked for, else the first the user has the right for)."""
    raw = request.values.get("only") or ""
    only = {k.strip() for k in raw.split(",") if k.strip()} or None
    if not g.user.has("bulk.upload"):
        allowed = [k for k, right in ON_THEIR_OWN if g.user.has(right)]
        only = (only & set(allowed)) if only and only & set(allowed) else set(allowed[:1])
    return only


def _stem(only):
    return {frozenset({"users"}): ("facility_dsr_users", "users"),
            frozenset({"roles"}): ("facility_dsr_roles", "roles")}.get(frozenset(only or ()), ("facility_dsr_masters", "masters & users"))


@bp.get("/sheets")
@perm_required(*RIGHTS)
def sheets():
    return jsonify([{"key": s.key, "title": s.title, "purpose": s.purpose, "match": s.match,
                     "columns": [{"header": c.header, "required": c.required, "help": c.help} for c in s.cols]}
                    for s in sheets_for(g.user, _only())])


@bp.get("/template")
@perm_required(*RIGHTS)
def template():
    with_data = request.args.get("data") in ("1", "true", "yes")
    only = _only()
    stem, what = _stem(only)
    content = build_template(with_data, g.user, only)
    if with_data:
        audit("bulk_export", f"Downloaded {what} workbook (with current data)", entity="bulk")
        db_session.commit()
    name = f"{stem}_{today().isoformat()}.xlsx" if with_data else f"{stem}_template.xlsx"
    return send_file(io.BytesIO(content), mimetype=XLSX, as_attachment=True, download_name=name)


@bp.post("/import")
@perm_required(*RIGHTS)
def import_file():
    f = request.files.get("file")
    if not f or not f.filename:
        raise ApiError("Choose an Excel file to upload")
    if not f.filename.lower().endswith((".xlsx", ".xlsm")):
        raise ApiError("Upload an Excel .xlsx file")
    commit = request.form.get("mode") == "import"
    parsed = read_workbook(f.read(MAX_FILE_BYTES + 1))
    only = _only()
    if only:  # e.g. the Users page: other sheets in the file are ignored
        parsed = {k: v for k, v in parsed.items() if k in only}
    if not parsed:
        names = [s.title for s in SHEETS if not only or s.key in only]
        raise ApiError("No recognised sheets in this file. Sheet names must match the template: " + ", ".join(names))
    try:   # rows matching existing entries that the uploader chose to update: [["users", 7], ...]
        updates = {(str(k), int(r)) for k, r in json.loads(request.form.get("updates") or "[]")}
    except (ValueError, TypeError):
        raise ApiError("The list of rows to update could not be read - upload the file again")
    result = run_import(parsed, g.user, commit, updates)
    result["filename"] = f.filename
    if result["applied"]:
        tot = {k: sum(s["counts"][k] for s in result["sheets"]) for k in ("create", "update", "remove")}
        details = {s["title"]: {**{k: v for k, v in s["counts"].items() if v and k != "unchanged"},
                                "rows": [f'{r["action"]}: {r["label"]}' + (f' ({", ".join(r["changes"])})' if r["changes"] else "")
                                         for r in s["rows"] if r["action"] in ("create", "update", "remove")][:200]}
                   for s in result["sheets"]}
        audit("bulk_import", f"Bulk upload '{f.filename}': {tot['create']} created, {tot['update']} updated, "
                             f"{tot['remove']} removed", entity="bulk", details=details)
        db_session.commit()
    return jsonify(result)
