"""Legal compliance: companies, categories & requirements (masters), escalation matrix per project, the
compliance register (licences / approvals / insurance), renew / renewal applied, documents, the Legal
Requirement Matrix Excel - and the in-app notifications (bell)."""
import uuid
from pathlib import Path

from flask import Blueprint, current_app, g, jsonify, request, send_file
from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError

from ..audit import audit
from ..auth import login_required, perm_required
from ..compliance import (STAGE_LABEL, STATE_LABEL, Access, categories, facts, level_people, matrix_workbook,
                          reminder_plan, settings, summarize)
from ..db import db_session
from ..models import (LEVEL_NAMES, LEVELS, STAGES, UPDATED_BY, VALIDITY_KINDS, Company, ComplianceCategory,
                      ComplianceContact, ComplianceDocument, ComplianceItem, ComplianceReminder, ComplianceRequirement,
                      ComplianceRoute, ComplianceTerm, Mall, Notification, User, iso, parse_days, utcnow,
                      validity_label)
from ..utils import ApiError, clean_str, json_body, natural_key, opt_date, to_int, today

bp = Blueprint("compliance", __name__, url_prefix="/api")
VIEW = ("renewals.view", "renewals.manage")
MANAGE = ("renewals.manage",)
DELETE = ("renewals.delete",)  # deleting a whole record (own projects only)
MASTERS = ("masters.manage",)  # companies, categories & requirements, reminder ladder


def _commit(msg="A record with this name already exists"):
    try:
        db_session.commit()
    except IntegrityError:
        db_session.rollback()
        raise ApiError(msg, 409)


def _acc():
    a = g.get("_cmp_access")
    if a is None:
        a = g._cmp_access = Access(g.user)
    return a


def _matrix_right(a):
    """May change escalation matrices - only ever of the projects the user is assigned to (Access.malls)."""
    return a.manage or g.user.has(*MASTERS)


def _need_any_access():
    a = _acc()
    if not a.visible_malls():
        raise ApiError("You do not have access to legal compliance", 403)
    return a


# =========================================================================== companies (master)
@bp.get("/compliance/companies")
@login_required
def companies_list():
    used = dict(db_session.execute(select(ComplianceItem.company_id, func.count()).group_by(ComplianceItem.company_id)).all())
    rows = db_session.scalars(select(Company).order_by(Company.sort_order, Company.name)).all()
    return jsonify([{**c.to_dict(), "records": used.get(c.id, 0)} for c in rows])


def _apply_company(c, data):
    name = clean_str(data.get("name"), 160)
    if not name:
        raise ApiError("Company name is required")
    clash = db_session.scalar(select(Company).where(func.lower(Company.name) == name.lower()))
    if clash is not None and clash is not c:
        raise ApiError(f"A company called '{clash.name}' already exists", 409)
    c.name, c.code = name, clean_str(data.get("code"), 20).upper()
    if "is_active" in data:
        c.is_active = bool(data["is_active"])
    if "sort_order" in data:
        c.sort_order = to_int(data.get("sort_order"), "Order", minimum=0, default=0)


def _company(cid):
    c = db_session.get(Company, cid)
    if c is None:
        raise ApiError("Company not found", 404)
    return c


@bp.post("/compliance/companies")
@perm_required(*MASTERS)
def company_create():
    c = Company(sort_order=(db_session.scalar(select(func.max(Company.sort_order))) or 0) + 1)
    _apply_company(c, json_body())
    db_session.add(c)
    _commit()
    audit("company_created", f"Company {c.name} added", entity="company", entity_id=c.id)
    db_session.commit()
    return jsonify(c.to_dict()), 201


@bp.put("/compliance/companies/<int:cid>")
@perm_required(*MASTERS)
def company_update(cid):
    c = _company(cid)
    _apply_company(c, json_body())
    _commit()
    audit("company_updated", f"Company {c.name} updated", entity="company", entity_id=c.id)
    db_session.commit()
    return jsonify(c.to_dict())


@bp.delete("/compliance/companies/<int:cid>")
@perm_required(*MASTERS)
def company_delete(cid):
    c = _company(cid)
    n = db_session.scalar(select(func.count()).select_from(ComplianceItem).where(ComplianceItem.company_id == c.id))
    if n:
        raise ApiError(f"{n} compliance record(s) use this company – mark it inactive instead.", 409)
    audit("company_deleted", f"Company {c.name} deleted", entity="company", entity_id=c.id)
    db_session.delete(c)
    db_session.commit()
    return jsonify({"message": f"Company {c.name} deleted"})


# =========================================================================== categories & requirements (master)
def _validity(data, kind_key="validity", n_key="validity_n"):
    kind = data.get(kind_key) or ""
    if kind not in VALIDITY_KINDS and kind != "":
        raise ApiError("Validity: choose one time, years or months")
    n = None
    if kind in ("years", "months"):
        n = to_int(data.get(n_key), "Validity", minimum=1, default=0)
        if not n or n > 600:
            raise ApiError("Validity: give the number of years / months (1 – 600)")
    return kind, n


@bp.get("/compliance/requirements")
@login_required
def requirements_list():
    used = dict(db_session.execute(select(ComplianceItem.requirement_id, func.count()).group_by(ComplianceItem.requirement_id)).all())
    in_cat = dict(db_session.execute(select(ComplianceItem.category_id, func.count()).group_by(ComplianceItem.category_id)).all())
    reqs = db_session.scalars(select(ComplianceRequirement).order_by(ComplianceRequirement.sort_order, ComplianceRequirement.name)).all()
    return jsonify({
        "categories": [{**c.to_dict(), "records": in_cat.get(c.id, 0)} for c in categories()],
        "requirements": [{**r.to_dict(), "records": used.get(r.id, 0)} for r in reqs],
    })


def _category(cid):
    c = db_session.get(ComplianceCategory, cid)
    if c is None:
        raise ApiError("Category not found", 404)
    return c


@bp.post("/compliance/categories")
@perm_required(*MASTERS)
def category_create():
    data = json_body()
    name = clean_str(data.get("name"), 96)
    if not name:
        raise ApiError("Category name is required")
    if db_session.scalar(select(ComplianceCategory).where(func.lower(ComplianceCategory.name) == name.lower())):
        raise ApiError(f"A category called '{name}' already exists", 409)
    c = ComplianceCategory(name=name, sort_order=(db_session.scalar(select(func.max(ComplianceCategory.sort_order))) or 0) + 1)
    db_session.add(c)
    _commit()
    audit("compliance_category_created", f"Compliance category {c.name} added", entity="compliance_category", entity_id=c.id)
    db_session.commit()
    return jsonify(c.to_dict()), 201


@bp.put("/compliance/categories/<int:cid>")
@perm_required(*MASTERS)
def category_update(cid):
    c = _category(cid)
    data = json_body()
    if "name" in data:
        name = clean_str(data.get("name"), 96)
        if not name:
            raise ApiError("Category name is required")
        clash = db_session.scalar(select(ComplianceCategory).where(func.lower(ComplianceCategory.name) == name.lower()))
        if clash is not None and clash is not c:
            raise ApiError(f"A category called '{clash.name}' already exists", 409)
        c.name = name
    if "is_active" in data:
        c.is_active = bool(data["is_active"])
    if "sort_order" in data:
        c.sort_order = to_int(data.get("sort_order"), "Order", minimum=0, default=0)
    _commit()
    audit("compliance_category_updated", f"Compliance category {c.name} updated", entity="compliance_category", entity_id=c.id)
    db_session.commit()
    return jsonify(c.to_dict())


@bp.delete("/compliance/categories/<int:cid>")
@perm_required(*MASTERS)
def category_delete(cid):
    c = _category(cid)
    n = db_session.scalar(select(func.count()).select_from(ComplianceItem).where(ComplianceItem.category_id == c.id))
    if n:
        raise ApiError(f"{n} compliance record(s) are in this category – mark it inactive instead.", 409)
    audit("compliance_category_deleted", f"Compliance category {c.name} deleted", entity="compliance_category", entity_id=c.id)
    db_session.execute(delete(ComplianceRoute).where(ComplianceRoute.category_id == c.id))
    db_session.execute(delete(ComplianceContact).where(ComplianceContact.category_id == c.id))
    db_session.execute(delete(ComplianceRequirement).where(ComplianceRequirement.category_id == c.id))
    db_session.delete(c)
    db_session.commit()
    return jsonify({"message": f"Category {c.name} deleted"})


def _requirement(rid):
    r = db_session.get(ComplianceRequirement, rid)
    if r is None:
        raise ApiError("Requirement not found", 404)
    return r


def _apply_requirement(r, data):
    cat = _category(to_int(data.get("category_id"), "Category", minimum=1))
    name = clean_str(data.get("name"), 200)
    if not name:
        raise ApiError("Give the licence / approval a name")
    clash = db_session.scalar(select(ComplianceRequirement).where(ComplianceRequirement.category_id == cat.id,
                                                                  func.lower(ComplianceRequirement.name) == name.lower()))
    if clash is not None and clash is not r:
        raise ApiError(f"'{clash.name}' is already in {cat.name}", 409)
    r.category_id, r.category, r.name = cat.id, cat, name
    r.authority = clean_str(data.get("authority"), 160)
    r.act = clean_str(data.get("act"), 255)
    r.validity, r.validity_n = _validity(data)
    if "is_active" in data:
        r.is_active = bool(data["is_active"])
    if "sort_order" in data:
        r.sort_order = to_int(data.get("sort_order"), "Order", minimum=0, default=0)


@bp.post("/compliance/requirements")
@perm_required(*MASTERS)
def requirement_create():
    r = ComplianceRequirement(sort_order=(db_session.scalar(select(func.max(ComplianceRequirement.sort_order))) or 0) + 1)
    _apply_requirement(r, json_body())
    db_session.add(r)
    _commit()
    audit("compliance_requirement_created", f"Requirement {r.name} ({r.category.name}) added", entity="compliance_requirement", entity_id=r.id)
    db_session.commit()
    return jsonify(r.to_dict()), 201


@bp.put("/compliance/requirements/<int:rid>")
@perm_required(*MASTERS)
def requirement_update(rid):
    r = _requirement(rid)
    _apply_requirement(r, json_body())
    _commit()
    audit("compliance_requirement_updated", f"Requirement {r.name} updated", entity="compliance_requirement", entity_id=r.id)
    db_session.commit()
    return jsonify(r.to_dict())


@bp.delete("/compliance/requirements/<int:rid>")
@perm_required(*MASTERS)
def requirement_delete(rid):
    r = _requirement(rid)
    n = db_session.scalar(select(func.count()).select_from(ComplianceItem).where(ComplianceItem.requirement_id == r.id))
    if n:
        raise ApiError(f"{n} compliance record(s) were made from this requirement – mark it inactive instead.", 409)
    audit("compliance_requirement_deleted", f"Requirement {r.name} deleted", entity="compliance_requirement", entity_id=r.id)
    db_session.delete(r)
    db_session.commit()
    return jsonify({"message": f"{r.name} deleted"})


# =========================================================================== reminder ladder (settings)
@bp.get("/compliance/settings")
@login_required
def settings_get():
    _need_any_access()
    return jsonify(settings().to_dict())


@bp.put("/compliance/settings")
@perm_required(*MASTERS)  # one ladder for every project
def settings_save():
    st = settings()
    data = json_body()
    for lv in data.get("levels") or []:
        n = to_int(lv.get("level"), "level", minimum=1)
        if n not in LEVELS:
            raise ApiError("Unknown level")
        raw = lv.get("days")
        raw = ",".join(str(x) for x in raw) if isinstance(raw, list) else str(raw or "")
        if any(p.strip() and not p.strip().isdigit() for p in raw.replace(";", ",").split(",")):
            raise ApiError(f"Level {n}: use whole numbers of days separated by commas, e.g. 45, 30, 15, 0")
        days = parse_days(raw)
        if any(d > 730 for d in days):
            raise ApiError(f"Level {n}: at most 730 days before expiry")
        setattr(st, f"l{n}_days", ",".join(str(d) for d in days))
        after = to_int(lv.get("after"), f"Level {n} repeat", minimum=0, default=0)
        if after > 365:
            raise ApiError(f"Level {n}: repeat at most every 365 days")
        setattr(st, f"l{n}_after", after)
    if "due_window" in data:
        st.due_window = to_int(data.get("due_window"), "Due window", minimum=1, default=45)
        if st.due_window > 365:
            raise ApiError("Due window: at most 365 days")
    st.updated_by_name, st.updated_at = g.user.display_name, utcnow()
    audit("compliance_ladder_updated", "Compliance reminder ladder updated", entity="compliance_settings", entity_id=st.id,
          details=st.to_dict())
    db_session.commit()
    return jsonify(st.to_dict())


# =========================================================================== escalation matrix (per project)
def _project(mall_id, need_manage=False):
    a = _acc()
    mall = a.malls.get(mall_id)
    if mall is None or not a.sees(mall_id):
        raise ApiError("Project not found", 404)
    if need_manage and not _matrix_right(a):
        raise ApiError("Only compliance managers can change the escalation matrix", 403)
    return mall


@bp.get("/compliance/matrix/<int:mall_id>")
@login_required
def matrix_get(mall_id):
    mall = _project(mall_id)
    contacts = db_session.scalars(select(ComplianceContact).where(ComplianceContact.mall_id == mall.id)).unique().all()
    routes = {r.category_id: r.updated_by for r in db_session.scalars(select(ComplianceRoute).where(ComplianceRoute.mall_id == mall.id))}
    people = db_session.scalars(select(User).where(User.is_active).order_by(User.full_name, User.username)).unique().all()
    pick = lambda lv, cat=None: [c.user_id for c in contacts if c.level == lv and c.category_id == cat]  # noqa: E731
    return jsonify({
        "mall": {"id": mall.id, "code": mall.code, "name": mall.name, "segment": mall.segment},
        "levels": {str(lv): pick(lv) for lv in LEVELS},
        "default_updated_by": routes.get(None, "both"),
        "categories": [{"id": c.id, "name": c.name, "is_active": c.is_active, "level2": pick(2, c.id),
                        "updated_by": routes.get(c.id, "")} for c in categories()],
        "users": [{"id": u.id, "name": u.display_name, "email": u.email, "role": u.role.name if u.role else ""}
                  for u in people if u.can_access_mall(mall.id)],
        "level_names": {str(k): v for k, v in LEVEL_NAMES.items()},
        "can_edit": _matrix_right(_acc()),
    })


@bp.put("/compliance/matrix/<int:mall_id>")
@login_required
def matrix_save(mall_id):
    mall = _project(mall_id, need_manage=True)
    data = json_body()
    allowed = {u.id for u in db_session.scalars(select(User).where(User.is_active)).unique() if u.can_access_mall(mall.id)}
    cats = {c.id for c in categories()}

    def ids(v, label):
        out = []
        for i in v or []:
            uid = to_int(i, label, minimum=1)
            if uid not in allowed:
                raise ApiError(f"{label}: choose people who have access to {mall.code} (Users page)")
            if uid not in out:
                out.append(uid)
        return out

    rows = []
    levels = data.get("levels") or {}
    for lv in LEVELS:
        for uid in ids(levels.get(str(lv)) or levels.get(lv), LEVEL_NAMES[lv]):
            rows.append(ComplianceContact(mall_id=mall.id, level=lv, category_id=None, user_id=uid))
    routes = []
    dflt = data.get("default_updated_by") or "both"
    if dflt not in UPDATED_BY:
        raise ApiError("Who updates: choose Level 1, Level 2 or both")
    routes.append(ComplianceRoute(mall_id=mall.id, category_id=None, updated_by=dflt))
    for c in data.get("categories") or []:
        cid = to_int(c.get("id"), "category", minimum=1)
        if cid not in cats:
            raise ApiError("Unknown category")
        for uid in ids(c.get("level2"), f"{LEVEL_NAMES[2]}"):
            rows.append(ComplianceContact(mall_id=mall.id, level=2, category_id=cid, user_id=uid))
        ub = c.get("updated_by") or ""
        if ub and ub not in UPDATED_BY:
            raise ApiError("Who updates: choose Level 1, Level 2 or both")
        if ub:
            routes.append(ComplianceRoute(mall_id=mall.id, category_id=cid, updated_by=ub))
    db_session.execute(delete(ComplianceContact).where(ComplianceContact.mall_id == mall.id))
    db_session.execute(delete(ComplianceRoute).where(ComplianceRoute.mall_id == mall.id))
    db_session.add_all(rows + routes)
    audit("compliance_matrix_updated", f"Escalation matrix of {mall.code} updated", entity="mall", entity_id=mall.id,
          details={"people": len(rows)})
    db_session.commit()
    g._cmp_access = None
    return matrix_get(mall.id)


# =========================================================================== register
def _brief(it, t, window, a):
    f = facts(it, t, window)
    return {"id": it.id, "mall_id": it.mall_id, "mall": {"id": it.mall.id, "code": it.mall.code, "name": it.mall.name},
            "company_id": it.company_id, "company": it.company.name if it.company else "",
            "company_code": it.company.code if it.company else "",
            "category_id": it.category_id, "category": it.category.name, "requirement_id": it.requirement_id,
            "particulars": it.particulars, "location": it.location, "quantity": it.quantity, "licence_no": it.licence_no,
            "authority": it.authority, "act": it.act, "validity": it.validity, "validity_n": it.validity_n,
            "validity_label": validity_label(it.validity, it.validity_n),
            "issue_date": iso(it.issue_date), "expiry_date": iso(it.expiry_date), "stage": it.stage,
            "stage_label": STAGE_LABEL.get(it.stage, it.stage), "applied_on": iso(it.applied_on),
            "application_ref": it.application_ref, "remarks": it.remarks, "updated_at": iso(it.updated_at),
            "updated_by": it.updated_by_name, "can_edit": a.edits(it.mall_id, it.category_id), **f}


def _item(iid):
    it = db_session.get(ComplianceItem, iid)
    if it is None or not _acc().sees(it.mall_id):
        raise ApiError("Record not found", 404)
    return it


def _editable(it_or_mall, category_id=None):
    a = _acc()
    mall_id, cat = (it_or_mall.mall_id, it_or_mall.category_id) if isinstance(it_or_mall, ComplianceItem) else (it_or_mall, category_id)
    if not a.edits(mall_id, cat):
        route = a.route(mall_id, cat)
        who = {"l1": "Level 1 (unit head)", "l2": "Level 2 (compliance team)", "both": "Level 1 or Level 2"}[route]
        raise ApiError(f"Only {who} of this project's escalation matrix (or a compliance manager) can update these records", 403)


@bp.get("/compliance/options")
@login_required
def options():
    a = _need_any_access()
    cats = categories()
    malls = sorted(a.visible_malls(), key=lambda m: m.name)
    return jsonify({
        "malls": [{"id": m.id, "code": m.code, "name": m.name, "segment": m.segment or "Malls",
                   "edit_categories": a.edit_categories(m.id, cats)} for m in malls],
        "companies": [c.to_dict() for c in db_session.scalars(select(Company).order_by(Company.sort_order, Company.name))],
        "categories": [c.to_dict() for c in cats],
        "requirements": [r.to_dict() for r in db_session.scalars(
            select(ComplianceRequirement).order_by(ComplianceRequirement.sort_order, ComplianceRequirement.name))],
        "states": [{"key": k, "label": v} for k, v in STATE_LABEL.items()],
        "stages": [{"key": k, "label": v} for k, v in STAGE_LABEL.items()],
        "due_window": settings().due_window,
        "manage": a.manage, "masters": g.user.has(*MASTERS), "matrix": _matrix_right(a),
    })


@bp.get("/compliance/items")
@login_required
def items_list():
    """Register (?mall_id= &category_id= &company_id= &state= &q=) with KPIs over the chosen project(s)."""
    a = _need_any_access()
    t, window = today(), settings().due_window
    mall_ids = [m.id for m in a.visible_malls()]
    mid = request.args.get("mall_id")
    if mid and mid.isdigit():
        mall_ids = [i for i in mall_ids if i == int(mid)]
    rows = db_session.scalars(select(ComplianceItem).where(ComplianceItem.mall_id.in_(mall_ids))).unique().all() if mall_ids else []
    rows.sort(key=lambda i: (i.mall.name, i.category.sort_order, i.category.name, natural_key(i.particulars),
                             natural_key(i.location or ""), i.id))
    cat, comp = request.args.get("category_id"), request.args.get("company_id")
    state = (request.args.get("state") or "").strip()
    q = (request.args.get("q") or "").strip().lower()
    kpis = {k: 0 for k in STATE_LABEL}
    kpis.update({"applicable": 0, "compliant": 0, "attention": 0, "expired_applied": 0})
    out = []
    for it in rows:
        b = _brief(it, t, window, a)
        kpis[b["state"]] += 1
        if b["state"] != "na":
            kpis["applicable"] += 1
            kpis["compliant"] += 1 if b["compliant"] else 0
        kpis["attention"] += 1 if b["attention"] else 0
        kpis["expired_applied"] += 1 if (b["state"] == "applied" and b["expired"]) else 0
        if cat and cat.isdigit() and it.category_id != int(cat):
            continue
        if comp and comp.isdigit() and it.company_id != int(comp):
            continue
        if state == "attention" and not b["attention"]:
            continue
        if state and state != "attention" and b["state"] != state:
            continue
        if q and q not in " ".join([it.particulars, it.location, it.licence_no, it.authority, it.act, it.remarks,
                                    it.category.name, it.mall.code, it.company.name if it.company else ""]).lower() \
                and not (q.lstrip("#").isdigit() and int(q.lstrip("#")) == it.id):   # "102" or "#102" finds Record ID 102
            continue
        out.append(b)
    kpis["pct"] = round(kpis["compliant"] * 100 / kpis["applicable"], 1) if kpis["applicable"] else None
    return jsonify({"today": iso(t), "due_window": window, "rows": out, "kpis": kpis})


def _apply_item(it, data, a, creating=False):
    mall_id = to_int(data.get("mall_id") if creating else it.mall_id, "Project", minimum=1)
    if mall_id not in a.malls or not a.sees(mall_id):
        raise ApiError("You can only add records for your own projects", 403)
    cat = db_session.get(ComplianceCategory, to_int(data.get("category_id"), "Category", minimum=1))
    if cat is None:
        raise ApiError("Choose a category (add them under Masters → Compliance requirements)")
    _editable(mall_id, cat.id)
    if not creating and cat.id != it.category_id:
        _editable(it)   # moving a record out of a category needs the right there too
    it.mall_id, it.category_id, it.category = mall_id, cat.id, cat
    rid = data.get("requirement_id")
    req = db_session.get(ComplianceRequirement, to_int(rid, "Requirement", minimum=1)) if rid not in (None, "", 0) else None
    if req is not None and req.category_id != cat.id:
        raise ApiError("The requirement belongs to another category")
    it.requirement_id = req.id if req else None
    it.particulars = clean_str(data.get("particulars"), 200) or (req.name if req else "")
    if not it.particulars:
        raise ApiError("Give the licence / approval a name (Particulars)")
    cid = data.get("company_id")
    if cid in (None, "", 0):
        it.company_id = None
    else:
        comp = db_session.get(Company, to_int(cid, "Company", minimum=1))
        if comp is None:
            raise ApiError("Unknown company")
        if not comp.is_active and comp.id != it.company_id:
            raise ApiError(f"{comp.name} is inactive")
        it.company_id = comp.id
    it.location = clean_str(data.get("location"), 160)
    qty = data.get("quantity")
    it.quantity = None if qty in (None, "") else to_int(qty, "No.", minimum=0)
    it.licence_no = clean_str(data.get("licence_no"), 120)
    it.authority = clean_str(data.get("authority"), 160)
    it.act = clean_str(data.get("act"), 255)
    it.validity, it.validity_n = _validity(data)
    it.issue_date = opt_date(data.get("issue_date"), "Issue date")
    it.expiry_date = opt_date(data.get("expiry_date"), "Expiry date")
    stage = data.get("stage") or "obtained"
    if stage not in STAGES:
        raise ApiError("Unknown status")
    it.stage = stage
    if it.issue_date and it.expiry_date and it.expiry_date < it.issue_date:
        raise ApiError("The expiry date is before the issue date")
    if stage in ("obtained", "applied") and not it.expiry_date and it.validity != "one_time":
        raise ApiError("Enter the expiry date (or choose validity 'One time')")
    it.applied_on = opt_date(data.get("applied_on"), "Applied on") if stage == "applied" else None
    it.application_ref = clean_str(data.get("application_ref"), 120) if stage == "applied" else ""
    it.remarks = clean_str(data.get("remarks"), 4000)
    if stage == "not_applicable" and not it.remarks:
        raise ApiError("Say why it is not applicable (Remarks)")
    it.updated_by_name = g.user.display_name


def _detail(it):
    t, st = today(), settings()
    a = _acc()
    logged = set(db_session.scalars(select(ComplianceReminder.rule_key).where(
        ComplianceReminder.item_id == it.id, ComplianceReminder.term_end == it.expiry_date))) if it.expiry_date else set()
    upcoming = [{"key": p["key"], "level": p["level"], "date": iso(p["fire"]), "label": p["label"]}
                for p in reminder_plan(it, st, t, upcoming_only=True) if p["key"] not in logged][:12]
    sent = db_session.scalars(select(ComplianceReminder).where(ComplianceReminder.item_id == it.id)
                              .order_by(ComplianceReminder.fire_date.desc(), ComplianceReminder.id.desc()).limit(40)).all()
    return {
        **_brief(it, t, st.due_window, a),
        "people": {str(lv): [u.display_name for u in level_people(it, lv)] for lv in LEVELS},
        "updated_by_rule": a.route(it.mall_id, it.category_id),
        "created_by": it.created_by_name, "created_at": iso(it.created_at),
        "history": [{"licence_no": h.licence_no, "issue_date": iso(h.issue_date), "expiry_date": iso(h.expiry_date),
                     "note": h.note, "renewed_at": iso(h.renewed_at), "renewed_by": h.renewed_by_name} for h in it.terms],
        "upcoming_reminders": upcoming,
        "sent_reminders": [{"date": iso(s.fire_date), "level": s.level, "status": s.status, "subject": s.subject,
                            "recipients": s.recipients, "error": s.error, "rule": s.rule_key} for s in sent],
        "documents": [d.to_dict() for d in it.documents],
        "can_delete": g.user.has(*DELETE),
    }


@bp.get("/compliance/items/<int:iid>")
@login_required
def item_get(iid):
    return jsonify(_detail(_item(iid)))


@bp.post("/compliance/items")
@login_required
def item_create():
    a = _need_any_access()
    it = ComplianceItem(created_by_name=g.user.display_name)
    _apply_item(it, json_body(), a, creating=True)
    db_session.add(it)
    db_session.commit()
    audit("compliance_item_created", f"{it.particulars} ({it.mall.code}) added to the compliance register",
          entity="compliance_item", entity_id=it.id)
    db_session.commit()
    return jsonify(_detail(it)), 201


@bp.post("/compliance/items/from-checklist")
@login_required
def items_from_checklist():
    """Add requirements from the master to a project in one go (status 'Not obtained' until filled in)."""
    a = _need_any_access()
    data = json_body()
    mall_id = to_int(data.get("mall_id"), "Project", minimum=1)
    if mall_id not in a.malls or not a.sees(mall_id):
        raise ApiError("You can only add records for your own projects", 403)
    cid = data.get("company_id")
    comp = db_session.get(Company, to_int(cid, "Company", minimum=1)) if cid not in (None, "", 0) else None
    lines = data.get("items") or []
    if not lines:
        raise ApiError("Tick at least one licence / approval")
    made = []
    for line in lines[:300]:
        req = db_session.get(ComplianceRequirement, to_int(line.get("requirement_id"), "Requirement", minimum=1))
        if req is None:
            raise ApiError("Unknown requirement")
        _editable(mall_id, req.category_id)
        count = to_int(line.get("count"), "Records", minimum=1, default=1)
        if count > 50:
            raise ApiError("At most 50 records per licence at a time")
        for k in range(count):
            made.append(ComplianceItem(
                mall_id=mall_id, category_id=req.category_id, requirement_id=req.id, particulars=req.name,
                location=" ".join(x for x in (clean_str(line.get("location"), 150), str(k + 1) if count > 1 else "") if x),
                authority=req.authority, act=req.act, validity=req.validity, validity_n=req.validity_n,
                company_id=comp.id if comp else None, stage="not_obtained",
                created_by_name=g.user.display_name, updated_by_name=g.user.display_name))
    db_session.add_all(made)
    db_session.flush()
    mall = db_session.get(Mall, mall_id)
    audit("compliance_items_added", f"{len(made)} record(s) added to the compliance register of {mall.code} from the checklist",
          entity="mall", entity_id=mall_id)
    db_session.commit()
    return jsonify({"message": f"{len(made)} record(s) added – fill in the licence details", "ids": [i.id for i in made]}), 201


@bp.put("/compliance/items/<int:iid>")
@login_required
def item_update(iid):
    it = _item(iid)
    _editable(it)
    _apply_item(it, json_body(), _acc())
    db_session.commit()
    audit("compliance_item_updated", f"{it.particulars} ({it.mall.code}) updated – {facts(it, today(), settings().due_window)['state_label']}",
          entity="compliance_item", entity_id=it.id)
    db_session.commit()
    return jsonify(_detail(it))


@bp.delete("/compliance/items/<int:iid>")
@perm_required(*DELETE)
def item_delete(iid):
    it = _item(iid)
    files = [_doc_path(d) for d in it.documents]
    audit("compliance_item_deleted", f"{it.particulars} ({it.mall.code}) deleted from the compliance register",
          entity="compliance_item", entity_id=it.id)
    db_session.delete(it)
    db_session.commit()
    for f in files:
        _remove_file(f)
    return jsonify({"message": "Record deleted"})


@bp.post("/compliance/items/<int:iid>/renew")
@login_required
def item_renew(iid):
    """The new licence is issued: the current one goes to the history, reminders restart for the new expiry."""
    it = _item(iid)
    _editable(it)
    data = json_body()
    expiry = opt_date(data.get("expiry_date"), "New expiry date")
    issue = opt_date(data.get("issue_date"), "Issue date")
    if not expiry and it.validity != "one_time":
        raise ApiError("Enter the new expiry date")
    if expiry and it.expiry_date and expiry <= it.expiry_date:
        raise ApiError("The new expiry date must be after the current one")
    if issue and expiry and expiry < issue:
        raise ApiError("The expiry date is before the issue date")
    if it.stage in ("obtained", "applied") and (it.expiry_date or it.licence_no):
        it.terms.insert(0, ComplianceTerm(licence_no=it.licence_no, issue_date=it.issue_date, expiry_date=it.expiry_date,
                                          note=clean_str(data.get("note"), 1000), renewed_by_name=g.user.display_name))
    it.licence_no = clean_str(data.get("licence_no"), 120) or it.licence_no
    it.issue_date, it.expiry_date = issue, expiry
    it.stage, it.applied_on, it.application_ref = "obtained", None, ""
    it.updated_by_name = g.user.display_name
    audit("compliance_item_renewed", f"{it.particulars} ({it.mall.code}) renewed"
          + (f" – valid until {expiry:%d %b %Y}" if expiry else ""), entity="compliance_item", entity_id=it.id)
    db_session.commit()
    return jsonify({"message": f"Renewed{f' until {expiry:%d %b %Y}' if expiry else ''}", "item": _detail(it)})


@bp.post("/compliance/items/<int:iid>/applied")
@login_required
def item_applied(iid):
    """Renewal applied for (with the date and application / reference number): before-expiry reminders stop."""
    it = _item(iid)
    _editable(it)
    data = json_body()
    if it.stage not in ("obtained", "applied", "not_obtained"):
        raise ApiError("Not applicable records cannot be applied for – edit the record first")
    on = opt_date(data.get("applied_on"), "Applied on") or today()
    if on > today():
        raise ApiError("The application date cannot be in the future")
    it.stage, it.applied_on = "applied", on
    it.application_ref = clean_str(data.get("application_ref"), 120)
    note = clean_str(data.get("note"), 1000)
    if note:
        it.remarks = (f"{it.remarks}\n" if it.remarks else "") + f"{on:%d.%m.%Y}: {note}"
    it.updated_by_name = g.user.display_name
    audit("compliance_item_applied", f"{it.particulars} ({it.mall.code}): renewal applied on {on:%d %b %Y}",
          entity="compliance_item", entity_id=it.id)
    db_session.commit()
    return jsonify({"message": "Marked as renewal applied", "item": _detail(it)})


# --------------------------------------------------------------------------- summary & Excel
@bp.get("/compliance/summary")
@login_required
def summary():
    """Dashboard: KPIs and the project x category grid."""
    a = _acc()
    malls = sorted(a.visible_malls(), key=lambda m: m.name)
    if not malls:
        raise ApiError("You do not have access to legal compliance", 403)
    t, window = today(), settings().due_window
    items = db_session.scalars(select(ComplianceItem).where(ComplianceItem.mall_id.in_([m.id for m in malls]))).unique().all()
    per, cats = summarize(items, malls, t, window)
    k = {s: sum(per[m.id]["counts"][s] for m in malls) for s in STATE_LABEL}
    applicable = sum(per[m.id]["applicable"] for m in malls)
    ok = sum(per[m.id]["compliant"] for m in malls)
    urgent = []
    # licences in hand whose expiry falls in each of the next 12 months (this month first) - for the Dashboard graph
    months = [((t.year * 12 + t.month - 1 + i) // 12, (t.month - 1 + i) % 12 + 1) for i in range(12)]
    expiring = {ym: 0 for ym in months}
    states = ("valid", "applied", "due", "missing", "expired")
    by_cat = {c.id: dict.fromkeys(states, 0) for c in cats}
    by_company = {}
    outlook_labels = ["Expired", "Within 30 days", "31–90 days", "91–180 days", "181–365 days", "Over a year", "No expiry date"]
    outlook = dict.fromkeys(outlook_labels, 0)
    for it in items:
        f = facts(it, t, window)
        if f["state"] != "na":
            by_cat.setdefault(it.category_id, dict.fromkeys(states, 0))[f["state"]] += 1
            co = by_company.setdefault(it.company.name if it.company else "No company", [0, 0])
            co[0] += 1
            co[1] += 1 if f["compliant"] else 0
        if f["state"] not in ("na", "missing"):   # licences in hand: how long until they expire
            left = f["days_left"]
            outlook["No expiry date" if left is None else "Expired" if left < 0 else "Within 30 days" if left <= 30
                    else "31–90 days" if left <= 90 else "91–180 days" if left <= 180 else "181–365 days" if left <= 365
                    else "Over a year"] += 1
        if f["attention"]:
            urgent.append({"id": it.id, "mall": it.mall.code, "particulars": it.particulars, "location": it.location,
                           "category": it.category.name, "expiry_date": iso(it.expiry_date), **f})
        ym = (it.expiry_date.year, it.expiry_date.month) if it.expiry_date else None
        if ym in expiring and it.expiry_date >= t and f["state"] not in ("na", "missing"):
            expiring[ym] += 1
    urgent.sort(key=lambda x: (x["state"] != "expired" and not x["expired"], x["state"] == "missing",
                               x["days_left"] if x["days_left"] is not None else 99999))
    return jsonify({
        "today": iso(t), "due_window": window, "kpis": {**k, "applicable": applicable, "compliant": ok,
                                                        "pct": round(ok * 100 / applicable, 1) if applicable else None},
        "categories": [{"id": c.id, "name": c.name} for c in cats],
        "projects": [{"id": m.id, "code": m.code, "name": m.name, "pct": per[m.id]["pct"], "applicable": per[m.id]["applicable"],
                      "counts": per[m.id]["counts"], "cells": {str(cid): v for cid, v in per[m.id]["cells"].items()}} for m in malls],
        "urgent": urgent[:25],
        "expiring": [{"month": f"{y}-{m:02d}", "count": expiring[(y, m)]} for y, m in months],
        "by_category_state": [{"category": c.name, **by_cat.get(c.id, dict.fromkeys(states, 0))} for c in cats],
        "outlook": [{"label": k, "count": outlook[k]} for k in outlook_labels],
        "by_company": sorted(({"company": k, "applicable": v[0], "pct": round(v[1] * 100 / v[0], 1) if v[0] else None}
                              for k, v in by_company.items()), key=lambda x: (x["pct"] if x["pct"] is not None else 101, x["company"])),
    })


@bp.get("/compliance/matrix.xlsx")
@login_required
def matrix_excel():
    """The Legal Requirement Matrix: summary + one sheet per project, status as on a date (?mall_id= &as_on=)."""
    import io
    a = _need_any_access()
    malls = sorted(a.visible_malls(), key=lambda m: m.name)
    mid = request.args.get("mall_id")
    if mid and mid.isdigit():
        malls = [m for m in malls if m.id == int(mid)]
        if not malls:
            raise ApiError("Project not found", 404)
    as_on = opt_date(request.args.get("as_on"), "Status as on") or today()
    data = matrix_workbook(malls, as_on, settings().due_window)
    name = f"Legal_Requirement_Matrix_{malls[0].code if len(malls) == 1 else 'All'}_{as_on:%Y-%m-%d}.xlsx"
    return send_file(io.BytesIO(data), as_attachment=True, download_name=name,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", max_age=0)


# =========================================================================== register in Excel (template download / upload)
def _need_manage():
    a = _need_any_access()
    if not a.manage:
        raise ApiError("Only compliance managers ('Manage legal compliance') can download or upload the register in Excel", 403)
    return a


@bp.get("/compliance/register.xlsx")
@login_required
def register_template():
    """Upload template (?records=1: filled with the existing records of your projects, with their Record IDs; ?mall_id=)."""
    import io
    from ..compliance_xlsx import STAGE_TEXT, VALIDITY_TEXT, build_template
    a = _need_manage()
    malls = sorted(a.visible_malls(), key=lambda m: m.code)
    mid = request.args.get("mall_id")
    chosen = [m for m in malls if m.id == int(mid)] if mid and mid.isdigit() else malls
    cats = [c for c in categories() if c.is_active]
    cat_name = {c.id: c.name for c in categories()}
    companies = [c.name for c in db_session.scalars(select(Company).where(Company.is_active).order_by(Company.sort_order, Company.name))]
    reqs = [(cat_name.get(r.category_id, ""), r.name) for r in db_session.scalars(
        select(ComplianceRequirement).where(ComplianceRequirement.is_active)
        .order_by(ComplianceRequirement.category_id, ComplianceRequirement.sort_order, ComplianceRequirement.name))
        if r.category_id in {c.id for c in cats}]
    records = []
    with_records = request.args.get("records") in ("1", "true", "yes")
    if with_records and chosen:
        items = db_session.scalars(select(ComplianceItem).where(ComplianceItem.mall_id.in_([m.id for m in chosen]))).unique().all()
        items.sort(key=lambda i: (i.mall.code, i.category.sort_order, i.category.name, natural_key(i.particulars),
                                  natural_key(i.location or ""), i.id))
        records = [{"id": it.id, "project": it.mall.code, "company": it.company.name if it.company else None,
                    "category": it.category.name, "particulars": it.particulars, "location": it.location or None,
                    "quantity": it.quantity, "licence_no": it.licence_no or None, "authority": it.authority or None,
                    "act": it.act or None, "validity": VALIDITY_TEXT.get(it.validity), "validity_n": it.validity_n,
                    "issue_date": it.issue_date, "expiry_date": it.expiry_date, "stage": STAGE_TEXT.get(it.stage, it.stage),
                    "applied_on": it.applied_on, "application_ref": it.application_ref or None, "remarks": it.remarks or None}
                   for it in items]
    data = build_template([(m.code, m.name) for m in malls], companies, [(c.id, c.name) for c in cats], reqs, records,
                          settings().due_window)
    scope = chosen[0].code if len(chosen) == 1 and mid else "All"
    name = f"Legal_Compliance_Register_{scope}_{today():%Y-%m-%d}.xlsx" if with_records else "Legal_Compliance_Register_Template.xlsx"
    return send_file(io.BytesIO(data), as_attachment=True, download_name=name,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", max_age=0)


# fields compared to show what an upload changes (label, how to show the value)
_DIFF = [("mall_id", "Project", lambda it: it.mall.code if it.mall else ""), ("company_id", "Company", lambda it: it.company.name if it.company else ""),
         ("category_id", "Category", lambda it: it.category.name if it.category else ""), ("particulars", "Particulars", None),
         ("location", "Location", None), ("quantity", "No. of units", None), ("licence_no", "Licence / registration no.", None),
         ("authority", "Issuing authority", None), ("act", "Rules / Act", None),
         ("validity", "Validity", lambda it: validity_label(it.validity, it.validity_n)), ("validity_n", None, None),
         ("issue_date", "Issue date", lambda it: iso(it.issue_date)), ("expiry_date", "Expiry date", lambda it: iso(it.expiry_date)),
         ("stage", "Stage", lambda it: STAGE_LABEL.get(it.stage, it.stage)), ("applied_on", "Renewal applied on", lambda it: iso(it.applied_on)),
         ("application_ref", "Application no.", None), ("remarks", "Remarks", None)]


def _snap(it):
    return {f: getattr(it, f) for f, *_ in _DIFF} | {"_show": {f: (show(it) if show else getattr(it, f)) for f, _l, show in _DIFF if _l}}


def _row_data(rec, it, lookups):
    """The upload row as the register form's data (a blank cell keeps the existing record's value)."""
    from ..compliance_xlsx import EXAMPLE_MARK, as_date, as_int, as_text, expiry_from
    malls, cats, comps, reqs = lookups
    if (as_text(rec.get("remarks")) or "").upper().startswith(EXAMPLE_MARK):
        raise ApiError("This is the template's example row – delete it before uploading")
    data = {} if it is None else {
        "mall_id": it.mall_id, "category_id": it.category_id, "requirement_id": it.requirement_id, "company_id": it.company_id,
        "particulars": it.particulars, "location": it.location, "quantity": it.quantity, "licence_no": it.licence_no,
        "authority": it.authority, "act": it.act, "validity": it.validity, "validity_n": it.validity_n,
        "issue_date": iso(it.issue_date), "expiry_date": iso(it.expiry_date), "stage": it.stage,
        "applied_on": iso(it.applied_on), "application_ref": it.application_ref, "remarks": it.remarks}
    code = as_text(rec.get("project"))
    if code:
        mall = malls.get(code.upper())
        if mall is None:
            raise ApiError(f"Unknown project '{code}' (or not one of your projects)")
        if it is not None and mall.id != it.mall_id:
            raise ApiError(f"Record ID {it.id} belongs to {it.mall.code}, not {mall.code} – move a record to another project in the app")
        data["mall_id"] = mall.id
    elif it is None:
        raise ApiError("Project code is required")
    cname = as_text(rec.get("category"))
    if cname:
        cat = cats.get(cname.lower())
        if cat is None:
            raise ApiError(f"Unknown category '{cname}' – add it under Masters → Compliance requirements first")
        if not cat.is_active and (it is None or cat.id != it.category_id):
            raise ApiError(f"Category '{cat.name}' is inactive")
        if it is None or cat.id != it.category_id:
            data["requirement_id"] = None
        data["category_id"] = cat.id
    elif it is None:
        raise ApiError("Category is required")
    comp = as_text(rec.get("company"))
    if comp:
        c = comps.get(comp.lower())
        if c is None:
            raise ApiError(f"Unknown company '{comp}' – add it under Masters → Companies first")
        data["company_id"] = c.id
    part = as_text(rec.get("particulars"))
    if part:
        data["particulars"] = part
    elif it is None:
        raise ApiError("Particulars is required")
    req = reqs.get((data["category_id"], (data.get("particulars") or "").lower()))
    if req is not None:
        data["requirement_id"] = req.id
    elif part and it is not None and part.lower() != (it.particulars or "").lower():
        data["requirement_id"] = None
    for key, label in (("location", None), ("licence_no", None), ("authority", None), ("act", None), ("application_ref", None), ("remarks", None)):
        v = as_text(rec.get(key))
        if v is not None:
            data[key] = v
    qty = as_int(rec.get("quantity"), "No. of units")
    if qty is not None:
        data["quantity"] = qty
    vt = as_text(rec.get("validity"))
    if vt:
        kind = {"one time": "one_time", "one_time": "one_time", "onetime": "one_time", "years": "years", "year": "years",
                "months": "months", "month": "months"}.get(vt.lower())
        if kind is None:
            raise ApiError(f"Validity type '{vt}' – use One time, Years or Months")
        data["validity"] = kind
        if kind == "one_time":
            data["validity_n"] = None
    vn = as_int(rec.get("validity_period"), "Validity period") if "validity_period" in rec else as_int(rec.get("validity_n"), "Validity period")
    if vn is not None:
        data["validity_n"] = vn
    if it is None and req is not None:   # new record: blanks taken from the requirement
        data.setdefault("authority", req.authority)
        data.setdefault("act", req.act)
        if not data.get("validity"):
            data["validity"], data["validity_n"] = req.validity, req.validity_n
    for key, label in (("issue_date", "Issue date"), ("expiry_date", "Expiry date"), ("applied_on", "Renewal applied on")):
        d = as_date(rec.get(key), label)
        if d is not None:
            data[key] = d.isoformat()
    if rec.get("expiry_date") is None and (it is None or rec.get("issue_date") is not None or vt or vn is not None):
        issue = as_date(data.get("issue_date"), "Issue date") if data.get("issue_date") else None
        exp = expiry_from(issue, data.get("validity"), data.get("validity_n"))
        if exp:
            data["expiry_date"] = exp.isoformat()
    st = as_text(rec.get("stage"))
    if st:
        key = {v.lower(): k for k, v in STAGE_LABEL.items()} | {"in hand": "obtained", "licence in hand": "obtained", "obtained": "obtained",
                                                               "applied": "applied", "not obtained": "not_obtained", "not applicable": "not_applicable", "na": "not_applicable"}
        stage = key.get(st.lower())
        if stage is None:
            raise ApiError(f"Stage '{st}' – use Licence in hand, Renewal applied, Not obtained or Not applicable")
        data["stage"] = stage
    elif it is None:
        raise ApiError("Stage is required")
    return data


@bp.post("/compliance/register/import")
@login_required
def register_import():
    """Check (commit=0) or save (commit=1) an uploaded register: blank Record ID = new record, a Record ID updates
    that record. Unknown projects, companies or categories are rejected. All rows or nothing."""
    from ..compliance_xlsx import as_int, read_upload
    a = _need_manage()
    f = request.files.get("file")
    if f is None or not f.filename:
        raise ApiError("Choose the Excel file to upload")
    raw = f.read(20 * 1024 * 1024 + 1)
    if len(raw) > 20 * 1024 * 1024:
        raise ApiError("The file is larger than 20 MB")
    commit = request.form.get("commit") in ("1", "true", "yes")
    rows = read_upload(raw)
    if not rows:
        raise ApiError("The register sheet has no rows to upload")
    malls = {m.code.upper(): m for m in a.visible_malls()}
    all_cats = categories()
    cats = {c.name.lower(): c for c in all_cats}
    comps = {}
    for c in db_session.scalars(select(Company)):
        comps[c.name.lower()] = c
        if c.code:
            comps.setdefault(c.code.lower(), c)
    reqs = {(r.category_id, r.name.lower()): r for r in db_session.scalars(select(ComplianceRequirement).where(ComplianceRequirement.is_active))}
    lookups = (malls, cats, comps, reqs)

    results, created, updated, seen = [], [], [], {}
    for n, rec in rows:
        res = {"row": n, "id": None, "project": rec.get("project"), "particulars": rec.get("particulars"),
               "location": rec.get("location"), "result": "", "messages": [], "changes": []}
        try:
            rid = as_int(rec.get("id"), "Record ID")
            it = None
            if rid:
                res["id"] = rid
                if rid in seen:
                    raise ApiError(f"Record ID {rid} is also on row {seen[rid]} – clear the Record ID of a copied row to add it as new")
                seen[rid] = n
                it = db_session.get(ComplianceItem, rid)
                if it is None or not a.sees(it.mall_id):
                    raise ApiError(f"Record ID {rid} does not exist in your projects – leave Record ID blank to add a new record")
                res["project"] = res["project"] or it.mall.code
                res["particulars"] = res["particulars"] or it.particulars
                _editable(it)
            data = _row_data(rec, it, lookups)
            if it is None:
                new = ComplianceItem(created_by_name=g.user.display_name)
                _apply_item(new, data, a, creating=True)
                created.append((res, new))
                res["result"] = "new"
            else:
                before = _snap(it)
                _apply_item(it, data, a)
                after = _snap(it)
                diffs = [f"{label}: {before['_show'][f] or '—'} → {after['_show'][f] or '—'}" for f, label, _s in _DIFF
                         if label and before["_show"][f] != after["_show"][f]]
                if diffs:
                    res["result"], res["changes"] = "update", diffs
                    updated.append((res, it, diffs))
                else:
                    res["result"] = "unchanged"
        except ApiError as e:
            res["result"], res["messages"] = "error", [e.message]
        results.append(res)

    summary = {k: sum(1 for r in results if r["result"] == k) for k in ("new", "update", "unchanged", "error")}
    summary["total"] = len(results)
    done = False
    if commit and not summary["error"] and (created or updated):
        for res, it in created:
            db_session.add(it)
        db_session.flush()
        for res, it in created:
            res["id"] = it.id
            audit("compliance_item_created", f"{it.particulars} ({it.mall.code}) added to the compliance register (Excel upload)",
                  entity="compliance_item", entity_id=it.id)
        for res, it, diffs in updated:
            audit("compliance_item_updated", f"{it.particulars} ({it.mall.code}) updated by Excel upload", entity="compliance_item",
                  entity_id=it.id, details={"changes": diffs})
        audit("compliance_register_imported", f"Compliance register uploaded from Excel: {summary['new']} added, {summary['update']} updated",
              entity="compliance_item", details={"file": f.filename, **summary})
        db_session.commit()
        done = True
    else:
        db_session.rollback()   # a check (or a file with errors) changes nothing
    return jsonify({"summary": summary, "rows": results, "committed": done})


# --------------------------------------------------------------------------- documents
DOC_TYPES = {  # magic bytes -> (content type, extensions allowed)
    b"%PDF": ("application/pdf", (".pdf",)),
    b"\xff\xd8\xff": ("image/jpeg", (".jpg", ".jpeg")),
    b"\x89PNG": ("image/png", (".png",)),
    b"PK\x03\x04": (None, (".docx", ".xlsx", ".pptx")),
    b"\xd0\xcf\x11\xe0": (None, (".doc", ".xls")),
}
OFFICE = {".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
          ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
          ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
          ".doc": "application/msword", ".xls": "application/vnd.ms-excel"}
MAX_DOC_BYTES = 20 * 1024 * 1024
MAX_DOCS = 20


def _remove_file(path):
    """Delete a stored file; a file still open elsewhere (Windows) is left behind and logged, not an error."""
    try:
        path.unlink(missing_ok=True)
    except OSError as e:
        current_app.logger.warning("Could not delete %s: %s", path, e)


def _doc_dir():
    return Path(current_app.config["UPLOAD_DIR"]) / "compliance"


def _doc_path(d):
    return _doc_dir() / str(d.item_id) / d.stored_name


def _doc_type(head: bytes, filename: str):
    ext = Path(filename or "").suffix.lower()
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image/webp", ".webp"
    for magic, (ctype, exts) in DOC_TYPES.items():
        if head.startswith(magic):
            if ctype:
                return ctype, exts[0] if ext not in exts else ext
            if ext in exts:
                return OFFICE[ext], ext
    return None, None


@bp.post("/compliance/items/<int:iid>/documents")
@login_required
def document_upload(iid):
    it = _item(iid)
    _editable(it)
    files = [f for f in request.files.getlist("files") if f and f.filename]
    if not files:
        raise ApiError("Choose one or more files")
    # replace=1 (renewal with the new licence copy): the record's current documents are deleted for good once the
    # new ones are stored - never before, so a failed upload leaves the old documents in place
    replace = request.form.get("replace") == "1"
    old = list(it.documents) if replace else []
    if (0 if replace else len(it.documents)) + len(files) > MAX_DOCS:
        raise ApiError(f"A record can have at most {MAX_DOCS} documents")
    note = clean_str(request.form.get("note"), 255)
    folder = _doc_dir() / str(it.id)
    saved = []
    old_paths = [_doc_path(d) for d in old]
    try:
        for f in files:
            data = f.read(MAX_DOC_BYTES + 1)
            if len(data) > MAX_DOC_BYTES:
                raise ApiError(f"{f.filename}: larger than 20 MB")
            ctype, ext = _doc_type(data[:16], f.filename)
            if not ctype:
                raise ApiError(f"{f.filename}: only PDF, Word, Excel or image (JPEG / PNG / WEBP) files are allowed")
            folder.mkdir(parents=True, exist_ok=True)
            name = uuid.uuid4().hex + ext
            (folder / name).write_bytes(data)
            saved.append(folder / name)
            it.documents.append(ComplianceDocument(stored_name=name, original_name=clean_str(f.filename, 255), content_type=ctype,
                                                   size=len(data), note=note, uploaded_by_name=g.user.display_name))
        for d in old:
            it.documents.remove(d)
        audit("compliance_documents_replaced" if old else "compliance_documents_added",
              f"{it.particulars} ({it.mall.code}): {len(files)} document(s) added"
              + (f", {len(old)} earlier document(s) deleted ({', '.join(d.original_name for d in old)[:400]})" if old else ""),
              entity="compliance_item", entity_id=it.id)
        db_session.commit()
    except Exception:
        db_session.rollback()
        for f in saved:
            f.unlink(missing_ok=True)
        raise
    for p in old_paths:
        _remove_file(p)
    return jsonify({"message": f"{len(files)} document(s) uploaded" + (f", {len(old)} earlier document(s) deleted" if old else ""),
                    "replaced": len(old), "item": _detail(it)})


def _document(did):
    d = db_session.get(ComplianceDocument, did)
    if d is None or not _acc().sees(d.item.mall_id):
        raise ApiError("Document not found", 404)
    return d


@bp.get("/compliance/documents/<int:did>")
@login_required
def document_get(did):
    d = _document(did)
    path = _doc_path(d)
    if not path.is_file():
        raise ApiError("The file is missing on the server", 404)
    return send_file(path, mimetype=d.content_type, as_attachment=request.args.get("inline") != "1",
                     download_name=d.original_name, max_age=0)


@bp.delete("/compliance/documents/<int:did>")
@login_required
def document_delete(did):
    d = _document(did)
    it = d.item
    _editable(it)
    path = _doc_path(d)
    audit("compliance_document_deleted", f"{it.particulars} ({it.mall.code}): document {d.original_name} deleted",
          entity="compliance_item", entity_id=it.id)
    it.documents.remove(d)
    db_session.commit()
    _remove_file(path)
    return jsonify({"message": "Document deleted", "item": _detail(it)})


# =========================================================================== notifications (bell)
@bp.get("/notifications/settings")
@login_required
def notification_settings():
    return jsonify({"reminder_digest": bool(g.user.reminder_digest), "email": g.user.email or ""})


@bp.put("/notifications/settings")
@login_required
def notification_settings_save():
    g.user.reminder_digest = bool(json_body().get("reminder_digest"))
    db_session.commit()
    return jsonify({"reminder_digest": g.user.reminder_digest, "email": g.user.email or "",
                    "message": "You will get one email a day" if g.user.reminder_digest else "You will get each reminder by email"})


@bp.get("/notifications")
@login_required
def notifications_list():
    rows = db_session.scalars(select(Notification).where(Notification.user_id == g.user.id)
                              .order_by(Notification.created_at.desc(), Notification.id.desc()).limit(50)).all()
    unread = db_session.scalar(select(func.count()).select_from(Notification).where(
        Notification.user_id == g.user.id, Notification.read_at.is_(None)))
    return jsonify({"unread": unread, "items": [n.to_dict() for n in rows]})


@bp.post("/notifications/read")
@login_required
def notifications_read():
    data = json_body()
    q = update(Notification).where(Notification.user_id == g.user.id, Notification.read_at.is_(None))
    ids = [to_int(i, "id") for i in data.get("ids") or []]
    if ids:
        q = q.where(Notification.id.in_(ids))
    elif not data.get("all"):
        raise ApiError("Nothing to mark")
    db_session.execute(q.values(read_at=utcnow()).execution_options(synchronize_session=False))
    db_session.commit()
    return jsonify({"ok": True})


# =========================================================================== escalation matrix: Excel (project-wise)
def _matrix_editor():
    a = _acc()
    if not _matrix_right(a):
        raise ApiError("Only compliance managers can download or upload the escalation matrix", 403)
    return a


def _matrix_state(mall_ids):
    """{mall_id: {"people": {(level, category_id): [user_id]}, "who": {category_id: code}}} as saved now."""
    out = {mid: {"people": {}, "who": {}} for mid in mall_ids}
    if not mall_ids:
        return out
    for c in db_session.scalars(select(ComplianceContact).where(ComplianceContact.mall_id.in_(mall_ids))
                                .order_by(ComplianceContact.id)).unique():
        out[c.mall_id]["people"].setdefault((c.level, c.category_id), []).append(c.user_id)
    for r in db_session.scalars(select(ComplianceRoute).where(ComplianceRoute.mall_id.in_(mall_ids))):
        out[r.mall_id]["who"][r.category_id] = r.updated_by
    return out


def _matrix_lines(state, cat_name, user_name):
    """Readable {label: text} of one project's matrix (for the before / after of an upload)."""
    from ..compliance_matrix_xlsx import WHO_TEXT
    lines = {}
    for (lv, cid), uids in sorted(state["people"].items(), key=lambda x: (x[0][0], cat_name.get(x[0][1], ""))):
        if not uids:
            continue
        label = LEVEL_NAMES[lv] if lv != 2 else (f"Level 2 – {cat_name.get(cid, '?')}" if cid else "Level 2 – all categories")
        lines[label] = ", ".join(sorted(user_name.get(u, f"#{u}") for u in uids))
    who = state["who"]
    lines["Who updates"] = WHO_TEXT.get(who.get(None) or "both")
    for cid, code in sorted(((k, v) for k, v in who.items() if k is not None), key=lambda x: cat_name.get(x[0], "")):
        lines[f"Who updates – {cat_name.get(cid, '?')}"] = WHO_TEXT.get(code, code)
    return lines


@bp.get("/compliance/escalation.xlsx")
@login_required
def escalation_template():
    """Escalation matrix upload template (?records=1: filled with the current matrix; ?mall_id= one project)."""
    import io
    from ..compliance_matrix_xlsx import build_template
    a = _matrix_editor()
    projects = sorted(a.visible_malls(), key=lambda m: natural_key(m.code))
    mid = to_int(request.args.get("mall_id"), "mall_id", minimum=1) if request.args.get("mall_id") else None
    picked = [m for m in projects if m.id == mid] if mid else projects
    cats = categories()
    cat_name = {c.id: c.name for c in cats}
    users = db_session.scalars(select(User).where(User.is_active).order_by(User.username)).unique().all()
    people = [(u, [m.code for m in projects if u.can_access_mall(m.id)]) for u in users]
    people = [(u, codes) for u, codes in people if codes]
    by_id = {u.id: u for u in users}
    matrices = {}
    if request.args.get("records") in ("1", "true", "yes"):
        state = _matrix_state([m.id for m in picked])
        for m in picked:
            st = state[m.id]
            rows = []
            for (lv, cid), uids in sorted(st["people"].items(), key=lambda x: (x[0][0], cat_name.get(x[0][1], ""))):
                for uid in uids:
                    u = by_id.get(uid) or db_session.get(User, uid)
                    rows.append((lv, cat_name.get(cid) if cid else None, u.username, u.display_name))
            who = [(None, st["who"].get(None) or "both")] + sorted(
                ((cat_name.get(k), v) for k, v in st["who"].items() if k is not None), key=lambda x: x[0] or "")
            matrices[m.id] = {"people": rows, "who": who}
    content = build_template(picked if mid else projects, cats, people, matrices)
    which = picked[0].code if mid and picked else "All"
    return send_file(io.BytesIO(content), as_attachment=True,
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                     download_name=f"Escalation_matrix_{which}_{today().isoformat()}.xlsx")


@bp.post("/compliance/escalation/import")
@login_required
def escalation_import():
    """Check (commit=0) or save (commit=1) an uploaded escalation matrix. Each sheet replaces its part of every
    project listed on it (people / who updates); projects not listed keep it. All rows or nothing."""
    from ..compliance_matrix_xlsx import MATRIX, WHO, as_level, as_who, read_upload
    a = _matrix_editor()
    f = request.files.get("file")
    if f is None or not f.filename:
        raise ApiError("Choose the Excel file to upload")
    raw = f.read(10 * 1024 * 1024 + 1)
    if len(raw) > 10 * 1024 * 1024:
        raise ApiError("The file is larger than 10 MB")
    commit = request.form.get("commit") in ("1", "true", "yes")
    mrows, wrows = read_upload(raw)
    malls = {m.code.upper(): m for m in a.visible_malls()}
    cats = {c.name.lower(): c for c in categories()}
    users = db_session.scalars(select(User)).unique().all()
    by_name = {u.username.lower(): u for u in users}
    emails = {}
    for u in users:
        if u.email:
            emails.setdefault(u.email.lower(), []).append(u)

    def project(rec):
        code = (rec.get("project") or "").upper()
        if not code:
            raise ApiError("Project code is required")
        m = malls.get(code)
        if m is None:
            raise ApiError(f"Project {code} is not one of your projects")
        return m

    def category(rec):
        name = rec.get("category")
        if not name:
            return None
        c = cats.get(name.lower())
        if c is None:
            raise ApiError(f"Category '{name}' does not exist – add it under Masters → Compliance requirements")
        return c

    errors, people, who, seen = [], {}, {}, {}
    for n, rec in mrows or []:
        try:
            m = project(rec)
            lv = as_level(rec.get("level"))
            c = category(rec)
            if c is not None and lv != 2:
                raise ApiError("A category can only be given for Level 2 (leave it blank for other levels)")
            key = (rec.get("username") or "").lower()
            if not key:
                raise ApiError("Username is required")
            u = by_name.get(key) or (emails[key][0] if len(emails.get(key, [])) == 1 else None)
            if u is None:
                raise ApiError(f"User '{rec.get('username')}' does not exist")
            if not u.is_active:
                raise ApiError(f"{u.display_name} is inactive")
            if not u.can_access_mall(m.id):
                raise ApiError(f"{u.display_name} does not have project {m.code} (give it on the Users page first)")
            k = (MATRIX, m.id, lv, c.id if c else None, u.id)
            if k in seen:
                raise ApiError(f"{u.username} is already listed for {m.code} at this level (row {seen[k]})")
            seen[k] = n
            people.setdefault(m.id, {}).setdefault((lv, c.id if c else None), []).append(u.id)
        except ApiError as e:
            errors.append({"sheet": MATRIX, "row": n, "project": rec.get("project") or "", "message": e.message})
    for n, rec in wrows or []:
        try:
            m = project(rec)
            c = category(rec)
            code = as_who(rec.get("who"))
            k = (WHO, m.id, c.id if c else None)
            if k in seen:
                raise ApiError(f"{m.code} {'– ' + c.name if c else '(whole project)'} is also on row {seen[k]}")
            seen[k] = n
            who.setdefault(m.id, {})[c.id if c else None] = code
        except ApiError as e:
            errors.append({"sheet": WHO, "row": n, "project": rec.get("project") or "", "message": e.message})

    ids = sorted(set(people) | set(who), key=lambda i: natural_key(a.malls[i].code))
    current = _matrix_state(ids)
    cat_name = {c.id: c.name for c in cats.values()}
    user_name = {u.id: u.display_name for u in users}
    results, changed = [], []
    for mid in ids:
        cur = current[mid]
        new = {"people": people[mid] if mid in people else cur["people"],
               "who": ({None: "both", **who[mid]} if mid in who else cur["who"])}
        before, after = _matrix_lines(cur, cat_name, user_name), _matrix_lines(new, cat_name, user_name)
        diffs = [{"what": k, "before": before.get(k, "—"), "after": after.get(k, "—")}
                 for k in list(dict.fromkeys([*before, *after])) if before.get(k, "—") != after.get(k, "—")]
        m = a.malls[mid]
        parts = [p for p, inc in (("people", mid in people), ("who updates", mid in who)) if inc]
        results.append({"project": m.code, "name": m.name, "replaces": parts,
                        "result": "update" if diffs else "unchanged", "changes": diffs})
        if diffs:
            changed.append((m, new, mid in people, mid in who, diffs))
    summary = {"projects": len(results), "update": len(changed), "unchanged": len(results) - len(changed),
               "errors": len(errors)}
    saved = False
    if commit and not errors and changed:
        for m, new, do_people, do_who, diffs in changed:
            if do_people:
                db_session.execute(delete(ComplianceContact).where(ComplianceContact.mall_id == m.id))
                db_session.add_all([ComplianceContact(mall_id=m.id, level=lv, category_id=cid, user_id=uid)
                                    for (lv, cid), uids in new["people"].items() for uid in uids])
            if do_who:
                db_session.execute(delete(ComplianceRoute).where(ComplianceRoute.mall_id == m.id))
                db_session.add_all([ComplianceRoute(mall_id=m.id, category_id=cid, updated_by=code)
                                    for cid, code in new["who"].items()])
            audit("compliance_matrix_imported", f"Escalation matrix of {m.code} updated by Excel upload", entity="mall",
                  entity_id=m.id, details={"changes": diffs})
        audit("compliance_matrix_upload", f"Escalation matrix uploaded from Excel: {len(changed)} project(s) changed",
              entity="mall", details={"file": f.filename, **summary})
        db_session.commit()
        g._cmp_access = None
        saved = True
    return jsonify({"projects": results, "errors": errors, "summary": summary, "saved": saved})
