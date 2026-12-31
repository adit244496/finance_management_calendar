"""Past data from Excel (Masters -> Past data): templates for any past date range, filled by every project and
uploaded by someone with the "Past data (Excel)" right (administrators have it) - for their own projects only.
See app/past_data.py for the layouts and rules."""
import json

from flask import Blueprint, Response, g, jsonify, request

from ..auth import perm_required
from ..past_data import KINDS, build, check_range, dsr_run, ppm_run, read
from ..utils import ApiError, accessible_malls, parse_date

bp = Blueprint("past_data", __name__, url_prefix="/api/past-data")
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
PAST_DATA = ("past_data.upload",)  # administrators have every right
FILE_NAMES = {"footfall": "Footfall_Parking", "manpower": "Manpower", "equipment": "Equipment_Status", "ppm": "Monthly_PPM"}


def _kind(kind):
    if kind not in KINDS:
        raise ApiError("Unknown template", 404)
    return kind


def _malls():
    malls = accessible_malls(g.user)
    if not malls:
        raise ApiError("No project is assigned to you on the Users page", 403)
    return malls


@bp.get("/<kind>/template.xlsx")
@perm_required(*PAST_DATA)
def template(kind):
    """The blank template of `kind` for ?from=&to= (dates filled in, everything else typed by the projects)."""
    _kind(kind)
    start, end = parse_date(request.args.get("from"), "from"), parse_date(request.args.get("to"), "to")
    check_range(start, end)
    data = build(kind, start, end, _malls())
    name = f"Past_data_{FILE_NAMES[kind]}_{start:%d-%m-%Y}_to_{end:%d-%m-%Y}.xlsx"
    return Response(data, mimetype=XLSX, headers={"Content-Disposition": f'attachment; filename="{name}"'})


def _file():
    f = request.files.get("file")
    if f is None or not f.filename:
        raise ApiError("Choose the filled-in Excel file to upload")
    return f.read()


def _names(field):
    try:
        names = json.loads(request.form.get(field) or "[]")
    except ValueError:
        raise ApiError("Invalid photo list")
    if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
        raise ApiError("Invalid photo list")
    return names


@bp.post("/<kind>/check")
@perm_required(*PAST_DATA)
def check(kind):
    """Preview of the uploaded file: per project + date (DSR) or per row (PPM) what saving would do. Nothing kept."""
    _kind(kind)
    rows = read(kind, _file())
    if not rows:
        raise ApiError("Nothing is typed in this file")
    if kind == "ppm":
        return jsonify(ppm_run(rows, _malls(), _names("photo_names")))
    return jsonify(dsr_run(kind, rows, _malls()))


@bp.post("/<kind>/save")
@perm_required(*PAST_DATA)
def save(kind):
    """DSR: save every new day in one go (refused while any row has a mistake).
    PPM: rows=[excel rows of this batch] + their photos (files 'photos' with names in 'batch_names'); the whole
    file is checked again first with photo_names = every photo chosen in the browser."""
    _kind(kind)
    rows = read(kind, _file())
    if kind != "ppm":
        out = dsr_run(kind, rows, _malls(), save=True)
        return jsonify({**out, "saved": out["counts"].get("new", 0)})
    try:
        batch = {int(r) for r in json.loads(request.form.get("rows") or "[]")}
    except (TypeError, ValueError):
        raise ApiError("Invalid rows")
    sent = request.files.getlist("photos")
    names = _names("batch_names")
    if len(names) != len(sent):
        raise ApiError("Invalid photo list")
    files = {}
    for n, f in zip(names, sent):
        data = f.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            raise ApiError(f"{n}: photo is larger than 8 MB")
        files[n] = data
    out = ppm_run(rows, _malls(), _names("photo_names"), save_rows=batch, files=files)
    return jsonify({"saved": out["saved"], "errors": out["errors"]})
