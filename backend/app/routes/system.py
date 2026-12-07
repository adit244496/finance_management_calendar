"""System administration: environment info and destructive data operations (clear / full reset)."""
from flask import Blueprint, current_app, g, jsonify
from sqlalchemy import delete, func, select

from ..audit import audit
from ..auth import perm_required
from ..db import db_session
from ..models import (Segment, Asset, AuditLog, PPMCategoryDefault, PPMPlanStatus, PPMPlanWeek, EquipmentCategory, MaintenanceTask, PPMSchedule, EquipmentEntry, EquipmentItem, EquipmentReport,
                      FootfallReport, Mall, MallEquipment, MallPost, ManpowerEntry, ManpowerReport,
                      Role, ServiceCategory, ServicePost, User, user_malls)
from ..utils import ApiError, get_mall, has_all_malls, json_body

bp = Blueprint("system", __name__, url_prefix="/api/admin/system")

COUNTED = {"malls": Mall, "users": User, "roles": Role, "assets": Asset, "ppm_schedules": PPMSchedule,
           "maintenance_jobs": MaintenanceTask, "footfall_reports": FootfallReport,
           "manpower_reports": ManpowerReport, "equipment_reports": EquipmentReport,
           "manpower_posts": ServicePost, "equipment_items": EquipmentItem, "audit_entries": AuditLog}


def _count(model, where=None):
    q = select(func.count()).select_from(model)
    return db_session.scalar(q.where(where) if where is not None else q)


@bp.get("")
@perm_required("system.manage")
def info():
    cfg = current_app.config
    engine = db_session.get_bind()
    return jsonify({
        "app": cfg["APP_NAME"], "version": cfg["APP_VERSION"], "env": cfg["APP_ENV"],
        "database": engine.dialect.name,
        "secure_secret": cfg["SECRET_KEY"] != "dev-secret-change-me-in-production",
        "lockout": {"max_failed": cfg["MAX_FAILED_LOGINS"], "minutes": cfg["LOCKOUT_MINUTES"]},
        "session_hours": round(cfg["TOKEN_MAX_AGE"] / 3600, 1),
        "counts": {k: _count(m) for k, m in COUNTED.items()},
    })


def _confirm(data, phrase):
    if str(data.get("confirm") or "").strip().upper() != phrase:
        raise ApiError(f"Type {phrase} to confirm")
    if not g.user.check_password(str(data.get("password") or "")):
        raise ApiError("Your password is incorrect", 403)


def _delete_reports(mall_id=None):
    """Delete saved report entries (all malls or one). Returns counts per form."""
    counts = {}
    for name, report, entry in (("footfall", FootfallReport, None),
                                ("manpower", ManpowerReport, ManpowerEntry),
                                ("equipment", EquipmentReport, EquipmentEntry)):
        where = report.mall_id == mall_id if mall_id else None
        if entry is not None:
            ids = select(report.id)
            if where is not None:
                ids = ids.where(where)
            db_session.execute(delete(entry).where(entry.report_id.in_(ids)),
                               execution_options={"synchronize_session": False})
        stmt = delete(report)
        if where is not None:
            stmt = stmt.where(where)
        counts[name] = db_session.execute(stmt, execution_options={"synchronize_session": False}).rowcount
    # Maintenance job history (photos rows cascade in the DB; files are removed from disk)
    from .maintenance import remove_all_photos
    ids = select(MaintenanceTask.id)
    if mall_id:
        ids = ids.where(MaintenanceTask.mall_id == mall_id)
    task_ids = list(db_session.scalars(ids))
    stmt = delete(MaintenanceTask)
    if mall_id:
        stmt = stmt.where(MaintenanceTask.mall_id == mall_id)
    counts["maintenance"] = db_session.execute(stmt, execution_options={"synchronize_session": False}).rowcount
    remove_all_photos(task_ids)
    return counts


@bp.post("/clear-reports")
@perm_required("system.manage")
def clear_reports():
    """Delete report entries only (keeps malls, masters, configuration and users)."""
    data = json_body()
    _confirm(data, "DELETE")
    mall = get_mall(data["mall_id"]) if data.get("mall_id") else None
    if mall is None and not has_all_malls(g.user):
        raise ApiError("Choose one of your projects – only users with every project can clear all projects", 403)
    counts = _delete_reports(mall.id if mall else None)
    audit("data_cleared", f"Cleared report entries for {mall.name if mall else 'all projects'}",
          entity="system", mall=mall, details={"deleted": counts})
    db_session.commit()
    db_session.expire_all()
    return jsonify({"message": f"Deleted {sum(counts.values())} report(s)", "deleted": counts})


@bp.post("/reset")
@perm_required("system.manage")
def full_reset():
    """Factory reset: delete all reports, malls, masters, mall configuration and every user except
    the administrator performing the reset; then re-seed the default masters.
    Roles and the audit trail are kept."""
    data = json_body()
    _confirm(data, "RESET")
    me = g.user
    if not has_all_malls(me):
        raise ApiError("Only a user with access to every project can reset the whole system", 403)
    counts = _delete_reports()
    opts = {"synchronize_session": False}
    counts["mall_configuration"] = (db_session.execute(delete(MallPost), execution_options=opts).rowcount
                                    + db_session.execute(delete(MallEquipment), execution_options=opts).rowcount)
    db_session.execute(user_malls.delete())
    db_session.execute(delete(PPMPlanWeek), execution_options=opts)
    db_session.execute(delete(PPMCategoryDefault), execution_options=opts)
    db_session.execute(delete(PPMPlanStatus), execution_options=opts)
    # legal compliance (register, escalation matrix, companies, requirements) and in-app notifications
    from ..models import (Company, ComplianceCategory, ComplianceContact, ComplianceDocument, ComplianceItem,
                          ComplianceReminder, ComplianceRequirement, ComplianceRoute, ComplianceTerm, Notification)
    import shutil
    from pathlib import Path
    from flask import current_app
    shutil.rmtree(Path(current_app.config["UPLOAD_DIR"]) / "compliance", ignore_errors=True)  # licence copies
    for model in (Notification, ComplianceReminder, ComplianceTerm, ComplianceDocument, ComplianceContact, ComplianceRoute):
        db_session.execute(delete(model), execution_options=opts)
    counts["compliance_records"] = db_session.execute(delete(ComplianceItem), execution_options=opts).rowcount
    for model in (ComplianceRequirement, ComplianceCategory, Company):
        db_session.execute(delete(model), execution_options=opts)
    db_session.execute(delete(PPMSchedule), execution_options=opts)
    counts["assets"] = db_session.execute(delete(Asset), execution_options=opts).rowcount
    counts["malls"] = db_session.execute(delete(Mall), execution_options=opts).rowcount
    db_session.execute(delete(Segment), execution_options=opts)  # default segments are re-seeded below
    db_session.execute(delete(ServicePost), execution_options=opts)
    db_session.execute(delete(ServiceCategory), execution_options=opts)
    db_session.execute(delete(EquipmentItem), execution_options=opts)
    db_session.execute(delete(EquipmentCategory), execution_options=opts)
    counts["users"] = db_session.execute(delete(User).where(User.id != me.id), execution_options=opts).rowcount
    audit("system_reset", "Full system reset: reports, projects, masters, configuration and users cleared",
          entity="system", details={"deleted": counts}, user=me)
    db_session.commit()
    db_session.expire_all()

    from ..seed import seed_basics
    seed_basics()  # re-create default manpower & equipment masters
    return jsonify({"message": "System reset complete. Default masters were re-created.", "deleted": counts})


# --------------------------------------------------------------------------- full backup / restore (Excel + files)
def _need_all_projects(what):
    if not has_all_malls(g.user):
        raise ApiError(f"Only a user with access to every project can {what}", 403)


@bp.get("/backup")
@perm_required("system.manage")
def download_backup():
    """Everything in the app as a ZIP: one workbook (a sheet per table) plus the uploaded documents and photos."""
    import tempfile
    from flask import send_file
    from .. import backup as bk
    from ..clock import local_now
    _need_all_projects("download a full backup")
    tmp = tempfile.TemporaryFile()
    try:
        counts, files = bk.write_backup(tmp, g.user, current_app.config)
    except Exception:
        tmp.close()
        raise
    audit("backup_downloaded", f"Full backup downloaded: {sum(counts.values())} rows, {files} file(s)",
          entity="system", details={"rows": sum(counts.values()), "files": files})
    db_session.commit()
    tmp.seek(0)
    return send_file(tmp, mimetype="application/zip", as_attachment=True,
                     download_name=f"facility-backup-{local_now():%Y-%m-%d-%H%M}.zip")


@bp.post("/restore")
@perm_required("system.manage")
def restore_backup():
    """mode=check: read and check the uploaded backup (nothing changes). mode=restore (confirm=RESTORE + password):
    replace ALL data and files with the backup, after a safety copy of the current data."""
    import os
    import shutil
    import tempfile
    from types import SimpleNamespace
    from flask import request
    from .. import backup as bk
    _need_all_projects("restore a backup")
    f = request.files.get("file")
    if not f or not f.filename:
        raise ApiError("Choose the backup file (.zip or .xlsx)")
    mode = (request.form.get("mode") or "check").lower()
    work = tempfile.mkdtemp(prefix="fdsr-upload-")
    try:
        path = os.path.join(work, "upload.bin")
        f.save(path)
        if mode == "check":
            try:
                return jsonify(bk.check(path))
            except bk.BackupError as err:
                raise ApiError(str(err)) from None
        _confirm({"confirm": request.form.get("confirm"), "password": request.form.get("password")}, "RESTORE")
        me_id, me_hash, me_name = g.user.id, g.user.password_hash, g.user.username
        try:
            res = bk.restore(path, g.user, current_app.config)
        except bk.BackupError as err:
            raise ApiError(str(err)) from None
        db_session.expire_all()
        from ..seed import ensure_admin
        admin_msg = ensure_admin()  # there is always an active administrator
        me = db_session.scalar(select(User).where(User.username == me_name))
        created = res["about"].get("Created") or "?"
        audit("data_restored", f"All data replaced by the full backup of {created}"[:255], entity="system",
              user=me or SimpleNamespace(id=None, username=me_name),
              details={"backup_created": str(created), "rows": res["rows"], "files": res["files"],
                       "safety_copy": res["safety_copy"], "by": me_name})
        db_session.commit()
        still_in = bool(me and me.id == me_id and me.password_hash == me_hash and me.is_active)
        files = "kept as they were" if res["files"] is None else f"{res['files']} file(s) restored"
        return jsonify({
            "message": f"Restore complete: {res['rows']} rows from the backup of {created}; documents and photos {files}.",
            "rows": res["rows"], "files": res["files"], "safety_copy": res["safety_copy"],
            "signed_in": still_in, "admin_notice": admin_msg})
    finally:
        shutil.rmtree(work, ignore_errors=True)


@bp.get("/backups")
@perm_required("system.manage")
def list_safety_copies():
    """Safety copies made automatically before each restore (newest first)."""
    from datetime import datetime
    from .. import backup as bk
    _need_all_projects("see the safety copies")
    return jsonify([{"name": p.name, "size": p.stat().st_size,
                     "created": datetime.strptime(p.name[15:30], "%Y%m%d-%H%M%S").isoformat(sep=" ")}
                    for p in bk.safety_copies(current_app.config)])


@bp.get("/backups/<name>")
@perm_required("system.manage")
def download_safety_copy(name):
    from flask import send_file
    from .. import backup as bk
    _need_all_projects("download a safety copy")
    match = next((p for p in bk.safety_copies(current_app.config) if p.name == name), None)
    if match is None:
        raise ApiError("Safety copy not found", 404)
    return send_file(match, mimetype="application/zip", as_attachment=True, download_name=match.name)
