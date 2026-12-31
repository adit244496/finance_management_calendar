"""Administration: malls, masters (manpower posts / equipment), mall-wise assignment, roles, users."""
import csv
import io
from datetime import timedelta

from flask import Blueprint, Response, g, jsonify, request
from sqlalchemy import exists, func, or_, select
from sqlalchemy.exc import IntegrityError

from ..assets import ensure_assets
from ..audit import audit, diff
from ..auth import perm_required
from ..db import db_session, leftover_links
from ..models import (ADMIN_ONLY_PERMS, PERMISSION_GROUPS, PERMISSION_LABELS, PERMISSIONS, SEGMENTS, expand_perms, join_perms, EquipmentCategory, EquipmentEntry, EquipmentItem,
                      EquipmentReport, FootfallReport, Mall, MallEquipment, MallPost,
                      ManpowerEntry, ManpowerReport, Role, Segment, ServiceCategory, ServicePost, User, AuditLog,
                      MaintenanceTask, Asset, PPMSchedule)
from ..segments import default_segment, match_segment, segment_names
from ..utils import ApiError, clean_email, clean_str, json_body, my_mall_ids, opt_date, to_int, validate_password

bp = Blueprint("admin", __name__, url_prefix="/api/admin")

KINDS = {
    "manpower": dict(Cat=ServiceCategory, Item=ServicePost, Link=MallPost, link_fk="post_id",
                     qty="planned_mp", Entry=ManpowerEntry, entry_fk="post_id"),
    "equipment": dict(Cat=EquipmentCategory, Item=EquipmentItem, Link=MallEquipment, link_fk="item_id",
                      qty="total_nos", Entry=EquipmentEntry, entry_fk="item_id"),
}


def _kind(kind):
    if kind not in KINDS:
        raise ApiError("Unknown master type", 404)
    return KINDS[kind]


def _get(model, obj_id, label):
    obj = db_session.get(model, obj_id)
    if obj is None:
        raise ApiError(f"{label} not found", 404)
    return obj


def _my_mall(mall_id, label="Project"):
    """A mall assigned to the signed-in user (admin pages are limited to the user's malls too)."""
    mall = _get(Mall, mall_id, label)
    if mall.id not in my_mall_ids(g.user):
        raise ApiError(f"{mall.name} is not one of your projects", 403)
    return mall


def _within_my_malls(user):
    """A user the signed-in user may see / manage: every mall of theirs is one of mine (or they have none)."""
    return {m.id for m in user.malls} <= my_mall_ids(g.user)


def _commit(conflict_msg="A record with this name already exists"):
    try:
        db_session.commit()
    except IntegrityError:
        db_session.rollback()
        raise ApiError(conflict_msg, 409)


def _log(action, summary, entity="", entity_id=None, mall=None, details=None):
    audit(action, summary, entity=entity, entity_id=entity_id, mall=mall, details=details)
    db_session.commit()


def _required(data, key, label, max_len=128):
    value = clean_str(data.get(key), max_len)
    if not value:
        raise ApiError(f"{label} is required")
    return value


# =========================================================================== MALLS
@bp.get("/malls")
@perm_required("masters.manage", "users.manage")
def malls_list():
    mine = my_mall_ids(g.user)
    malls = [m for m in db_session.scalars(select(Mall).order_by(Mall.name)).all() if m.id in mine]
    posts = dict(db_session.execute(
        select(MallPost.mall_id, func.count()).group_by(MallPost.mall_id)).all())
    equipment = dict(db_session.execute(
        select(MallEquipment.mall_id, func.count()).group_by(MallEquipment.mall_id)).all())
    return jsonify([{**m.to_dict(), "posts": posts.get(m.id, 0), "equipment": equipment.get(m.id, 0)}
                    for m in malls])


def _apply_mall(mall, data):
    mall.code = _required(data, "code", "Code", 32).upper()
    mall.name = _required(data, "name", "Name")
    mall.city = clean_str(data.get("city"), 64)
    seg = clean_str(data.get("segment"), 32) or default_segment()
    active = segment_names(active_only=True)
    found = match_segment(seg, active) or (mall.segment if mall.segment and seg == mall.segment else None)
    if not found:
        raise ApiError("Segment must be one of: " + ", ".join(active) + " (add new ones in Masters → Segments)")
    mall.segment = found
    if "is_active" in data:
        mall.is_active = bool(data["is_active"])


@bp.post("/malls")
@perm_required("masters.manage")
def mall_create():
    mall = Mall()
    _apply_mall(mall, json_body())
    db_session.add(mall)
    g.user.malls.append(mall)  # the creator gets the new mall (everyone works only with their assigned malls)
    _commit("A project with this code already exists")
    _log("mall_created", f"Created project {mall.name} ({mall.code})", "mall", mall.id, mall)
    return jsonify(mall.to_dict()), 201


@bp.put("/malls/<int:mall_id>")
@perm_required("masters.manage")
def mall_update(mall_id):
    mall = _my_mall(mall_id)
    before = mall.to_dict()
    _apply_mall(mall, json_body())
    _commit("A project with this code already exists")
    _log("mall_updated", f"Updated project {mall.name}", "mall", mall.id, mall, {"changes": diff(before, mall.to_dict())})
    return jsonify(mall.to_dict())


@bp.delete("/malls/<int:mall_id>")
@perm_required("masters.manage")
def mall_delete(mall_id):
    mall = _my_mall(mall_id)
    has_data = any(db_session.scalar(select(exists().where(m.mall_id == mall.id)))
                   for m in (FootfallReport, ManpowerReport, EquipmentReport, MaintenanceTask))
    if has_data:
        mall.is_active = False
        _log("mall_deactivated", f"Deactivated project {mall.name} (has reports)", "mall", mall.id, mall)
        return jsonify({"message": "Project has reports, so it was deactivated instead of deleted.",
                        "deactivated": True})
    audit("mall_deleted", f"Deleted project {mall.name} ({mall.code})", entity="mall", entity_id=mall.id, mall=mall)
    db_session.delete(mall)
    _commit("This project is still linked to other records, so it cannot be deleted - make it inactive instead")
    return jsonify({"message": "Project deleted"})


# =========================================================================== SEGMENTS
def _segment_usage():
    """{segment name: [project codes]} for every project (active or not)."""
    out = {}
    for code, seg in db_session.execute(select(Mall.code, Mall.segment).order_by(Mall.code)):
        out.setdefault(seg or "Malls", []).append(code)
    return out


def _segment_dict(s, usage):
    codes = usage.get(s.name, [])
    return {**s.to_dict(), "projects": len(codes), "project_codes": codes}


def _segment_name(data, current=None):
    name = _required(data, "name", "Segment name", 32)
    clash = db_session.scalar(select(Segment).where(func.lower(Segment.name) == name.lower()))
    if clash is not None and clash is not current:
        raise ApiError(f"A segment called '{clash.name}' already exists", 409)
    return name


@bp.get("/segments")
@perm_required("masters.manage", "users.manage", "email_reports.manage")
def segments_list():
    usage = _segment_usage()
    rows = db_session.scalars(select(Segment).order_by(Segment.sort_order, Segment.id)).all()
    return jsonify([_segment_dict(s, usage) for s in rows])


@bp.post("/segments")
@perm_required("masters.manage")
def segment_create():
    data = json_body()
    seg = Segment(name=_segment_name(data),
                  sort_order=(db_session.scalar(select(func.max(Segment.sort_order))) or 0) + 1,
                  is_active=bool(data.get("is_active", True)),
                  has_footfall=bool(data.get("has_footfall", False)))
    db_session.add(seg)
    _commit("A segment with this name already exists")
    _log("segment_created", f"Created segment {seg.name}", "segment", seg.id)
    return jsonify(_segment_dict(seg, _segment_usage())), 201


@bp.put("/segments/<int:seg_id>")
@perm_required("masters.manage")
def segment_update(seg_id):
    seg = _get(Segment, seg_id, "Segment")
    data = json_body()
    before = seg.to_dict()
    old_name = seg.name
    if "name" in data:
        seg.name = _segment_name(data, current=seg)
    if "is_active" in data:
        active = bool(data["is_active"])
        if not active and seg.is_active and db_session.scalar(
                select(func.count()).select_from(Segment).where(Segment.is_active, Segment.id != seg.id)) == 0:
            raise ApiError("At least one segment must stay active")
        seg.is_active = active
    if "has_footfall" in data:
        seg.has_footfall = bool(data["has_footfall"])
    moved = 0
    if seg.name != old_name:  # keep projects (and therefore reports) in the renamed segment
        moved = db_session.execute(
            Mall.__table__.update().where(Mall.segment == old_name).values(segment=seg.name)).rowcount
    _commit("A segment with this name already exists")
    details = {"changes": diff(before, seg.to_dict())}
    if moved:
        details["projects_moved"] = moved
    _log("segment_updated", f"Updated segment {seg.name}" + (f" (renamed from {old_name})" if seg.name != old_name else ""),
         "segment", seg.id, None, details)
    return jsonify(_segment_dict(seg, _segment_usage()))


@bp.put("/segments/order")
@perm_required("masters.manage")
def segments_reorder():
    ids = json_body().get("ids") or []
    rows = {s.id: s for s in db_session.scalars(select(Segment))}
    if sorted(rows) != sorted(int(i) for i in ids if str(i).isdigit()):
        raise ApiError("Send every segment exactly once")
    for n, i in enumerate(ids, 1):
        rows[int(i)].sort_order = n
    _commit()
    _log("segments_reordered", "Changed the segment order: " + ", ".join(rows[int(i)].name for i in ids), "segment")
    usage = _segment_usage()
    return jsonify([_segment_dict(rows[int(i)], usage) for i in ids])


@bp.delete("/segments/<int:seg_id>")
@perm_required("masters.manage")
def segment_delete(seg_id):
    seg = _get(Segment, seg_id, "Segment")
    codes = _segment_usage().get(seg.name, [])
    if codes:
        raise ApiError(f"{len(codes)} project{'s' if len(codes) != 1 else ''} ({', '.join(codes[:8])}"
                       f"{'…' if len(codes) > 8 else ''}) use this segment. Move them to another segment in "
                       "Masters → Projects first, or mark the segment inactive.", 409)
    if seg.is_active and db_session.scalar(
            select(func.count()).select_from(Segment).where(Segment.is_active, Segment.id != seg.id)) == 0:
        raise ApiError("At least one segment must stay active")
    audit("segment_deleted", f"Deleted segment {seg.name}", entity="segment", entity_id=seg.id)
    db_session.delete(seg)
    _commit("This segment is still linked to other records, so it cannot be deleted - make it inactive instead")
    return jsonify({"message": f"Segment {seg.name} deleted"})


# =========================================================================== MASTERS
def _item_usage(k, item_id):
    """Why a master item cannot be deleted ("" = it can): it is in saved daily reports or - for equipment - its
    units (DG #1, DG #2 …) have PPM schedules or maintenance jobs."""
    entry = k["Entry"]
    if db_session.scalar(select(exists().where(getattr(entry, k["entry_fk"]) == item_id))):
        return "saved reports"
    if k["Item"] is EquipmentItem:
        units = select(Asset.id).where(Asset.item_id == item_id)
        if (db_session.scalar(select(exists().where(PPMSchedule.asset_id.in_(units))))
                or db_session.scalar(select(exists().where(MaintenanceTask.asset_id.in_(units))))):
            return "PPM schedules or maintenance jobs"
    if leftover_links(k["Item"].__tablename__, [item_id]):  # e.g. old contract_posts rows -> service_posts
        return "old records kept from an earlier version of the app"
    return ""


def _item_in_use(k, item_id):
    return bool(_item_usage(k, item_id))


def _drop_units(k, item_ids):
    """Before deleting equipment: remove its units that were created automatically from the project allocations
    (they have no schedules or jobs - _item_usage checked that). Without this the database refuses the delete."""
    if k["Item"] is EquipmentItem and item_ids:
        db_session.execute(Asset.__table__.delete().where(Asset.item_id.in_(list(item_ids))))


def _cat_dict(cat, with_items=True):
    d = {"id": cat.id, "name": cat.name, "sort_order": cat.sort_order, "is_active": cat.is_active}
    if with_items:
        d["items"] = [{"id": i.id, "name": i.name, "sort_order": i.sort_order, "is_active": i.is_active,
                       "category_id": cat.id} for i in cat.items]
    return d


@bp.get("/master/<kind>")
@perm_required("masters.manage")
def master_list(kind):
    k = _kind(kind)
    cats = db_session.scalars(select(k["Cat"]).order_by(k["Cat"].sort_order, k["Cat"].name)).all()
    return jsonify([_cat_dict(c) for c in cats])


@bp.post("/master/<kind>/categories")
@perm_required("masters.manage")
def master_cat_create(kind):
    k = _kind(kind)
    data = json_body()
    cat = k["Cat"](name=_required(data, "name", "Name", 64),
                   sort_order=to_int(data.get("sort_order"), "sort_order", minimum=None))
    db_session.add(cat)
    _commit()
    _log("master_changed", f"{kind.title()} master: added service '{cat.name}'", f"{kind}_category", cat.id)
    return jsonify(_cat_dict(cat)), 201


@bp.put("/master/<kind>/categories/<int:cat_id>")
@perm_required("masters.manage")
def master_cat_update(kind, cat_id):
    k = _kind(kind)
    cat = _get(k["Cat"], cat_id, "Category")
    data = json_body()
    before = _cat_dict(cat, with_items=False)
    if "name" in data:
        cat.name = _required(data, "name", "Name", 64)
    if "sort_order" in data:
        cat.sort_order = to_int(data.get("sort_order"), "sort_order", minimum=None)
    if "is_active" in data:
        cat.is_active = bool(data["is_active"])
    _commit()
    _log("master_changed", f"{kind.title()} master: updated service '{cat.name}'", f"{kind}_category", cat.id,
         details={"changes": diff(before, _cat_dict(cat, with_items=False))})
    return jsonify(_cat_dict(cat))


@bp.delete("/master/<kind>/categories/<int:cat_id>")
@perm_required("masters.manage")
def master_cat_delete(kind, cat_id):
    k = _kind(kind)
    cat = _get(k["Cat"], cat_id, "Category")
    reasons = sorted({r for r in (_item_usage(k, i.id) for i in cat.items) if r})
    if reasons:
        cat.is_active = False
        _log("master_changed", f"{kind.title()} master: deactivated service '{cat.name}' (in use)", f"{kind}_category", cat.id)
        return jsonify({"message": f"Category is used in {' and '.join(reasons)}, so it was deactivated.",
                        "deactivated": True})
    audit("master_changed", f"{kind.title()} master: deleted service '{cat.name}'", entity=f"{kind}_category", entity_id=cat.id)
    _drop_units(k, [i.id for i in cat.items])
    db_session.delete(cat)
    _commit("This category is still linked to other records, so it cannot be deleted - make it inactive instead")
    return jsonify({"message": "Category deleted"})


@bp.post("/master/<kind>/items")
@perm_required("masters.manage")
def master_item_create(kind):
    k = _kind(kind)
    data = json_body()
    cat = _get(k["Cat"], to_int(data.get("category_id"), "category_id", minimum=1), "Category")
    item = k["Item"](category_id=cat.id, name=_required(data, "name", "Name", 96),
                     sort_order=to_int(data.get("sort_order"), "sort_order", minimum=None,
                                       default=(max((i.sort_order for i in cat.items), default=0) + 1)))
    db_session.add(item)
    _commit("This name already exists in the category")
    _log("master_changed", f"{kind.title()} master: added '{item.name}' under '{cat.name}'", f"{kind}_item", item.id)
    db_session.refresh(cat)
    return jsonify(_cat_dict(cat)), 201


@bp.put("/master/<kind>/items/<int:item_id>")
@perm_required("masters.manage")
def master_item_update(kind, item_id):
    k = _kind(kind)
    item = _get(k["Item"], item_id, "Item")
    data = json_body()
    before = {"name": item.name, "sort_order": item.sort_order, "is_active": item.is_active}
    if "name" in data:
        item.name = _required(data, "name", "Name", 96)
    if "sort_order" in data:
        item.sort_order = to_int(data.get("sort_order"), "sort_order", minimum=None)
    if "is_active" in data:
        item.is_active = bool(data["is_active"])
    _commit("This name already exists in the category")
    _log("master_changed", f"{kind.title()} master: updated '{item.name}'", f"{kind}_item", item.id,
         details={"changes": diff(before, {"name": item.name, "sort_order": item.sort_order, "is_active": item.is_active})})
    return jsonify({"id": item.id, "name": item.name, "sort_order": item.sort_order,
                    "is_active": item.is_active, "category_id": item.category_id})


@bp.delete("/master/<kind>/items/<int:item_id>")
@perm_required("masters.manage")
def master_item_delete(kind, item_id):
    k = _kind(kind)
    item = _get(k["Item"], item_id, "Item")
    reason = _item_usage(k, item.id)
    if reason:
        item.is_active = False
        _log("master_changed", f"{kind.title()} master: deactivated '{item.name}' (in use)", f"{kind}_item", item.id)
        return jsonify({"message": f"Item is used in {reason}, so it was deactivated.",
                        "deactivated": True})
    audit("master_changed", f"{kind.title()} master: deleted '{item.name}'", entity=f"{kind}_item", entity_id=item.id)
    _drop_units(k, [item.id])
    db_session.delete(item)
    _commit("This item is still linked to other records, so it cannot be deleted - make it inactive instead")
    return jsonify({"message": "Item deleted"})


# =========================================================================== MALL CONFIGURATION
@bp.get("/malls/<int:mall_id>/config/<kind>")
@perm_required("masters.manage")
def mall_config_get(mall_id, kind):
    k = _kind(kind)
    mall = _my_mall(mall_id)
    Link = k["Link"]
    links = {getattr(l, k["link_fk"]): getattr(l, k["qty"])
             for l in db_session.scalars(select(Link).where(Link.mall_id == mall.id))}
    cats = db_session.scalars(select(k["Cat"]).order_by(k["Cat"].sort_order, k["Cat"].name)).all()
    return jsonify({"mall": mall.to_dict(), "categories": [{
        "id": c.id, "name": c.name, "is_active": c.is_active,
        "items": [{"id": i.id, "name": i.name, "is_active": i.is_active,
                   "assigned": i.id in links, "qty": links.get(i.id, 0)} for i in c.items]}
        for c in cats]})


@bp.put("/malls/<int:mall_id>/config/<kind>")
@perm_required("masters.manage")
def mall_config_save(mall_id, kind):
    k = _kind(kind)
    mall = _my_mall(mall_id)
    Link, fk, qty = k["Link"], k["link_fk"], k["qty"]
    data = json_body()
    existing = {getattr(l, fk): l for l in db_session.scalars(select(Link).where(Link.mall_id == mall.id))}
    names = dict(db_session.execute(select(k["Item"].id, k["Item"].name)).all())
    valid_ids = set(names)
    before = {names.get(i, i): getattr(l, qty) for i, l in existing.items()}
    wanted = {}
    for row in data.get("items") or []:
        iid = to_int(row.get("id"), "id", minimum=1)
        if iid not in valid_ids:
            raise ApiError(f"Unknown item #{iid}")
        if row.get("assigned"):
            wanted[iid] = to_int(row.get("qty"), "quantity")
    for iid, link in existing.items():
        if iid not in wanted:
            db_session.delete(link)
    for iid, q in wanted.items():
        link = existing.get(iid) or Link(mall_id=mall.id, **{fk: iid})
        setattr(link, qty, q)
        db_session.add(link)
    changes = diff(before, {names.get(i, i): q for i, q in wanted.items()})
    if changes:
        audit("mall_config_updated", f"{kind.title()} configuration updated for {mall.name}",
              entity=f"{kind}_config", entity_id=mall.id, mall=mall, details={"changes": changes})
    if kind == "equipment":
        db_session.flush()
        ensure_assets(mall.id)  # PPM units follow the new counts at once
    db_session.commit()
    return mall_config_get(mall_id, kind)


@bp.post("/malls/<int:mall_id>/copy-config")
@perm_required("masters.manage")
def mall_config_copy(mall_id):
    target = _my_mall(mall_id)
    data = json_body()
    source = _my_mall(to_int(data.get("from_mall_id"), "from_mall_id", minimum=1), "Source project")
    if source.id == target.id:
        raise ApiError("Choose a different project to copy from")
    kinds = data.get("kinds") or list(KINDS)
    for kind in kinds:
        k = _kind(kind)
        Link, fk, qty = k["Link"], k["link_fk"], k["qty"]
        for l in db_session.scalars(select(Link).where(Link.mall_id == target.id)):
            db_session.delete(l)
        db_session.flush()
        for l in db_session.scalars(select(Link).where(Link.mall_id == source.id)).all():
            db_session.add(Link(mall_id=target.id, **{fk: getattr(l, fk), qty: getattr(l, qty)}))
    audit("mall_config_copied", f"Copied {', '.join(kinds)} configuration from {source.name} to {target.name}",
          entity="mall_config", entity_id=target.id, mall=target)
    if "equipment" in kinds:
        db_session.flush()
        ensure_assets(target.id)  # PPM units follow the copied counts
    db_session.commit()
    return jsonify({"message": f"Configuration copied from {source.name}"})


# =========================================================================== RIGHTS CATALOGUE
@bp.get("/permissions")
@perm_required("roles.manage", "users.manage")
def permissions_catalogue():
    mine = g.user.perm_set
    return jsonify({"groups": [{"name": name, "items": [{"key": k, "label": label, "mine": k in mine, "admin_only": k in ADMIN_ONLY_PERMS} for k, label in items]}
                               for name, items in PERMISSION_GROUPS],
                    "is_admin": g.user.is_admin, "admin_only": list(ADMIN_ONLY_PERMS), "min_admins": MIN_ADMINS})


def _clean_perms(values):
    keys = [str(v) for v in (values or [])]
    unknown = [k for k in keys if k not in PERMISSION_LABELS]
    if unknown:
        raise ApiError("Unknown right(s): " + ", ".join(unknown[:5]))
    return expand_perms(keys)


def _guard_grant(perms, is_admin=False):
    """Nobody can hand out rights they do not hold themselves (administrators hold all)."""
    me = g.user
    if me.is_admin:
        return
    if is_admin:
        raise ApiError("Only an administrator can give administrator rights", 403)
    missing = [PERMISSION_LABELS[k] for k in PERMISSIONS if k in set(perms) - me.perm_set]
    if missing:
        raise ApiError("You cannot give rights you do not have yourself: " + ", ".join(missing[:4]), 403)


MIN_ADMINS = 1  # active users with an administrator role that must always remain


def _guard_admin_only(before, after):
    """System & data, AI assistant settings and Alert control centre: only administrators give or remove them."""
    if g.user.is_admin:
        return
    changed = (set(before) ^ set(after)) & set(ADMIN_ONLY_PERMS)
    if changed:
        raise ApiError("Only an administrator can give or take away: "
                       + ", ".join(PERMISSION_LABELS[k] for k in ADMIN_ONLY_PERMS if k in changed), 403)


def _active_admins(exclude_user=None, exclude_role=None):
    """Number of active users with an administrator role (optionally not counting one user / one role)."""
    q = select(func.count(User.id)).join(Role, User.role_id == Role.id).where(Role.is_admin, User.is_active)
    if exclude_user is not None:
        q = q.where(User.id != exclude_user)
    if exclude_role is not None:
        q = q.where(Role.id != exclude_role)
    with db_session.no_autoflush:
        return db_session.scalar(q) or 0


def _keep_admins(remaining, what):
    if remaining < MIN_ADMINS:
        raise ApiError(f"{what} - at least one active administrator must always remain. "
                       "Give another user an administrator role first.")


def _admin_roles():
    with db_session.no_autoflush:
        return db_session.scalar(select(func.count(Role.id)).where(Role.is_admin)) or 0


def _guard_target(user):
    """Only administrators may change administrators or people with rights the editor lacks; nobody may
    change a user who has malls outside their own."""
    me = g.user
    if not me.is_admin and user.is_admin:
        raise ApiError(f"{user.display_name} has the Administrator role - only an administrator can edit, "
                       "delete or unlock them", 403)
    if user.id != me.id and not _within_my_malls(user):
        raise ApiError(f"{user.display_name} has projects that are not yours, so you cannot change them", 403)
    if me.is_admin or user.id == me.id:
        return
    if user.is_admin or not user.perm_set <= me.perm_set:
        raise ApiError(f"Only an administrator can change {user.display_name} (they have rights you do not have)", 403)


# =========================================================================== ROLES
@bp.get("/roles")
@perm_required("roles.manage", "users.manage")
def roles_list():
    return jsonify([r.to_dict() for r in db_session.scalars(select(Role).order_by(Role.name))])


def _role_snapshot(role):
    return {"name": role.name, "is_admin": role.is_admin, "backdate_days": role.backdate_days,
            "rights": ", ".join(PERMISSION_LABELS[k] for k in PERMISSIONS if k in role.perm_set) if not role.is_admin else "all"}


def _apply_role(role, data):
    role.name = _required(data, "name", "Role name", 64)
    role.description = clean_str(data.get("description"), 255)
    is_admin = bool(data.get("is_admin"))
    perms = _clean_perms(data.get("perms"))
    _guard_admin_only(role.perm_set if role.id else set(), set(PERMISSIONS) if is_admin else perms)
    _guard_grant(perms, is_admin)
    role.is_admin = is_admin
    role.perms = join_perms(PERMISSIONS if is_admin else perms)
    bd = data.get("backdate_days")
    role.backdate_days = None if bd in (None, "") else to_int(bd, "backdate_days")


def _guard_role(role):
    me = g.user
    if me.is_admin:
        return
    if role.is_admin:
        raise ApiError(f"Only an administrator can edit or delete the administrator role '{role.name}'", 403)
    if role.is_admin or not role.perm_set <= me.perm_set:
        raise ApiError("Only an administrator can change this role (it has rights you do not have)", 403)


@bp.post("/roles")
@perm_required("roles.manage")
def role_create():
    role = Role()
    _apply_role(role, json_body())
    db_session.add(role)
    _commit("A role with this name already exists")
    _log("role_created", f"Created role '{role.name}'", "role", role.id, details=_role_snapshot(role))
    return jsonify(role.to_dict()), 201


def _check_role_update(role, data):
    """Rules for changing an existing role (Roles & permissions page and bulk upload)."""
    _guard_role(role)
    if role.is_admin and not data.get("is_admin"):
        if _admin_roles() <= 1:
            raise ApiError(f"'{role.name}' is the only administrator role, so it cannot be deactivated")
        if any(u.is_active for u in role.users):
            _keep_admins(_active_admins(exclude_role=role.id), f"Cannot clear the Administrator tick on '{role.name}': its users are the only active administrators")
    if role.id == g.user.role_id and role.is_admin and not data.get("is_admin"):
        raise ApiError("You cannot remove administrator rights from your own role")


@bp.put("/roles/<int:role_id>")
@perm_required("roles.manage")
def role_update(role_id):
    role = _get(Role, role_id, "Role")
    data = json_body()
    _check_role_update(role, data)
    before = _role_snapshot(role)
    _apply_role(role, data)
    _commit("A role with this name already exists")
    _log("role_updated", f"Updated role '{role.name}'", "role", role.id,
         details={"changes": diff(before, _role_snapshot(role))})
    return jsonify(role.to_dict())


@bp.delete("/roles/<int:role_id>")
@perm_required("roles.manage")
def role_delete(role_id):
    role = _get(Role, role_id, "Role")
    _guard_role(role)
    if role.is_admin and _admin_roles() <= 1:
        raise ApiError(f"'{role.name}' is the only administrator role, so it cannot be deleted")
    if role.users:
        raise ApiError("This role is assigned to users. Reassign them first.")
    audit("role_deleted", f"Deleted role '{role.name}'", entity="role", entity_id=role.id)
    db_session.delete(role)
    _commit("This role is still linked to other records, so it cannot be deleted - make it inactive instead")
    return jsonify({"message": "Role deleted"})


# =========================================================================== USERS
@bp.get("/users")
@perm_required("users.manage")
def users_list():
    """Users whose malls are all among the signed-in user's malls (plus users without malls, and yourself)."""
    users = db_session.scalars(select(User).order_by(User.username)).unique().all()
    return jsonify([u.to_dict() for u in users if u.id == g.user.id or _within_my_malls(u)])


def _apply_user(user, data, creating):
    rights_before = set() if creating else set(user.perm_set)
    user.username = _required(data, "username", "Username", 64).lower()
    user.full_name = clean_str(data.get("full_name"), 128)
    user.email = clean_email(data.get("email"))
    if "reminder_digest" in data:
        user.reminder_digest = bool(data.get("reminder_digest"))
    role = _get(Role, to_int(data.get("role_id"), "role_id", minimum=1), "Role")
    if user.id == g.user.id and g.user.is_admin and not role.is_admin:
        raise ApiError("You cannot remove administrator rights from your own account")
    if not creating and user.is_admin and user.is_active and not (role.is_admin and data.get("is_active", True)):
        _keep_admins(_active_admins(exclude_user=user.id),
                     f"Cannot {'deactivate' if role.is_admin else 'move'} {user.display_name}: they are the only active administrator")
    if role.id != user.role_id:
        _guard_grant(role.perm_set, role.is_admin)
    user.role = role
    if "extra_perms" in data:
        extra = _clean_perms(data.get("extra_perms")) - role.perm_set
        if extra != user.extra_perm_set:
            _guard_grant(extra)
        user.extra_perms = join_perms(extra)
    if role.is_admin:
        user.removed_perms = ""
    else:
        if "removed_perms" in data:
            removed = {str(k) for k in (data.get("removed_perms") or [])}
            unknown = removed - set(PERMISSION_LABELS)
            if unknown:
                raise ApiError("Unknown right(s): " + ", ".join(sorted(unknown)[:5]))
        else:
            removed = user.removed_perm_set
        user.removed_perms = join_perms(removed & role.perm_set)  # only rights of the role can be taken away
    _guard_admin_only(rights_before, set(PERMISSIONS) if role.is_admin else user.perm_set)
    active = bool(data.get("is_active", True))
    if user.id == g.user.id and not active:
        raise ApiError("You cannot deactivate your own account")
    user.is_active = active
    mall_ids = {to_int(m, "mall_ids", minimum=1) for m in (data.get("mall_ids") or [])}
    mine = my_mall_ids(g.user)
    current = {m.id for m in user.malls} if user.id else set()
    if mall_ids - mine - current:
        raise ApiError("You can only give projects that are assigned to you")
    if user.id == g.user.id and mall_ids - current:
        raise ApiError("You cannot add projects to your own account – ask another administrator")
    if user.id == g.user.id and not mall_ids:
        raise ApiError("Keep at least one project on your own account")
    user.malls = db_session.scalars(select(Mall).where(Mall.id.in_(mall_ids))).all() if mall_ids else []
    password = str(data.get("password") or "")
    if creating or password:
        validate_password(password, user.username)
        user.set_password(password)
        # Passwords set by an administrator are temporary: the user must choose their own.
        user.must_change_password = bool(data.get("must_change_password", True)) and user.id != g.user.id
        user.failed_logins, user.locked_until = 0, None
        return True
    return False


def _user_snapshot(u):
    return {"username": u.username, "full_name": u.full_name, "email": u.email,
            "role": u.role.name if u.role else None, "is_active": u.is_active,
            "malls": sorted(m.name for m in u.malls),
            "extra_rights": ", ".join(PERMISSION_LABELS[k] for k in PERMISSIONS if k in u.extra_perm_set),
            "removed_rights": ", ".join(PERMISSION_LABELS[k] for k in PERMISSIONS if k in u.removed_perm_set)}


@bp.post("/users")
@perm_required("users.manage")
def user_create():
    user = User()
    _apply_user(user, json_body(), creating=True)
    db_session.add(user)
    _commit("This username is already taken")
    _log("user_created", f"Created user '{user.username}' ({user.role.name})", "user", user.id,
         details=_user_snapshot(user))
    return jsonify(user.to_dict()), 201


@bp.put("/users/<int:user_id>")
@perm_required("users.manage")
def user_update(user_id):
    user = _get(User, user_id, "User")
    _guard_target(user)
    before = _user_snapshot(user)
    pw_reset = _apply_user(user, json_body(), creating=False)
    _commit("This username is already taken")
    changes = diff(before, _user_snapshot(user))
    if pw_reset:
        changes["password"] = ["", "reset by administrator"]
    _log("user_updated", f"Updated user '{user.username}'", "user", user.id, details={"changes": changes})
    return jsonify(user.to_dict())


@bp.delete("/users/<int:user_id>")
@perm_required("users.manage")
def user_delete(user_id):
    user = _get(User, user_id, "User")
    if user.id == g.user.id:
        raise ApiError("You cannot delete your own account")
    _guard_target(user)
    if user.is_admin and user.is_active:
        _keep_admins(_active_admins(exclude_user=user.id), f"Cannot delete {user.display_name}: they are the only active administrator")
    audit("user_deleted", f"Deleted user '{user.username}'", entity="user", entity_id=user.id)
    db_session.delete(user)
    _commit("This user is still linked to other records, so it cannot be deleted - make it inactive instead")
    return jsonify({"message": "User deleted"})


@bp.post("/users/<int:user_id>/unlock")
@perm_required("users.manage")
def user_unlock(user_id):
    user = _get(User, user_id, "User")
    _guard_target(user)
    user.failed_logins, user.locked_until = 0, None
    _log("user_unlocked", f"Unlocked account '{user.username}'", "user", user.id)
    return jsonify(user.to_dict())


# =========================================================================== AUDIT LOG
def _audit_query():
    a = request.args
    q = select(AuditLog)
    if a.get("action"):
        q = q.where(AuditLog.action == a["action"])
    if a.get("entity"):
        q = q.where(AuditLog.entity == a["entity"])
    if a.get("user"):
        q = q.where(AuditLog.username.ilike(f"%{a['user'].strip()}%"))
    # only events of the user's malls, plus company-wide events (no mall)
    q = q.where(or_(AuditLog.mall_id.is_(None), AuditLog.mall_id.in_(my_mall_ids(g.user) or {0})))
    if a.get("mall_id"):
        q = q.where(AuditLog.mall_id == to_int(a["mall_id"], "mall_id"))
    start, end = opt_date(a.get("from"), "from"), opt_date(a.get("to"), "to")
    if start:
        q = q.where(AuditLog.ts >= start)
    if end:
        q = q.where(AuditLog.ts < end + timedelta(days=1))
    if a.get("q"):
        like = f"%{a['q'].strip()}%"
        q = q.where(or_(AuditLog.summary.ilike(like), AuditLog.details.ilike(like),
                        AuditLog.mall_name.ilike(like)))
    return q


@bp.get("/audit")
@perm_required("audit.view")
def audit_list():
    q = _audit_query()
    if request.args.get("format") == "csv":
        rows = db_session.scalars(q.order_by(AuditLog.id.desc()).limit(50000)).all()
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["Time (UTC)", "User", "Action", "Entity", "Entity ID", "Project", "Summary", "Details", "IP"])
        for r in rows:
            w.writerow([r.ts.isoformat(timespec="seconds"), r.username, r.action, r.entity, r.entity_id,
                        r.mall_name, r.summary, r.details, r.ip])
        return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=audit_log.csv"})
    page = to_int(request.args.get("page"), "page", minimum=1, default=1)
    per_page = min(to_int(request.args.get("per_page"), "per_page", minimum=1, default=50), 200)
    total = db_session.scalar(select(func.count()).select_from(q.subquery()))
    items = db_session.scalars(q.order_by(AuditLog.id.desc()).offset((page - 1) * per_page).limit(per_page)).all()
    actions = sorted(db_session.scalars(select(AuditLog.action).distinct()))
    return jsonify({"items": [i.to_dict() for i in items], "total": total, "page": page,
                    "per_page": per_page, "pages": max(1, -(-total // per_page)), "actions": actions})
