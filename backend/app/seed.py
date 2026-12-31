"""Initial master data (taken from the paper DSR forms), default roles and admin user."""
import logging
import os

from sqlalchemy import select

from .db import db_session
from .models import (PERMISSIONS, EquipmentCategory, EquipmentItem, Role, ServiceCategory, ServicePost, User,
                     join_perms, legacy_perms)

SERVICE_MASTER = [
    ("Security", ["ASO/SO", "SS", "SUP", "HG", "Guard"]),
    ("Parking", ["IC Parking", "SUP", "TL", "Cashier", "Operator"]),
    ("Housekeeping", ["IC HK", "SUP", "HK"]),
    ("Landscaping", ["LS IC", "SUP", "Gardener"]),
    ("MEP", ["Shift Engineer", "Electrical Sup", "Electrician", "Plumber", "HVAC Sup",
             "HVAC Operator", "DG Operator", "Lift Operator", "BMS Operator", "Fire Sup",
             "Fireman", "Civil Sup", "Mason", "Carpenter", "Helper", "STP Sup", "STP Operator",
             "WTP Operator"]),
    ("Admin / CRM", ["CRM Executive", "Office Assistant"]),
]

EQUIPMENT_MASTER = [
    ("Electrical", ["VCB", "Battery Charger", "Transformer", "UPS", "DG", "LT Panel",
                    "Elevator / Escalator", "Earth Pit & L. Arrester"]),
    ("HVAC", ["Chiller", "Cooling Tower", "Pumps", "AHU", "Ventilation Exhaust", "HRW",
              "VRF Unit", "DX Unit"]),
    ("Fire Safety", ["Hydrant Pump Main", "Sprinkler Pump Main", "Standby Pump DG/Elec",
                     "Hydrant Jockey Pump", "Sprinkler Jockey Pump", "Booster Pump",
                     "Hydrant System", "Detection Panel", "Smoke Detector", "Heat Detector",
                     "Extinguisher ABC", "Extinguisher AFFF", "Extinguisher CO2", "Sprinklers",
                     "Fire Tank Storage", "Gas Bank"]),
    ("PHE", ["Municipal Supply", "Borewell / Submersible", "WTP", "RO", "STP",
             "Water Supply Pump", "Sump / D Water Pump", "Fountain / Waterbody Pump"]),
    ("Security", ["CCTV", "NVR/DVR (30 days record)", "PA System", "DFMD", "HHMD", "UVSM",
                  "Walkie Talkie", "Dragon Light Torch", "Parking / Mcarpark System"]),
    ("Housekeeping", ["Scrubbing Machine", "Vacuum Cleaner", "Jet Pressure Machine",
                      "Sweeping Machine"]),
    ("Landscaping", ["Lawn Mower", "Grass Cutting Machine", "Spraygun Machine"]),
]

MAINT_ALL = dict(maintenance_view=True, maintenance_edit=True, maintenance_manage=True)
ALL = dict(footfall_view=True, footfall_edit=True, manpower_view=True, manpower_edit=True,
           equipment_view=True, equipment_edit=True, dashboard_view=True, **MAINT_ALL)
# Maintenance permissions applied to the standard roles (also used when upgrading an existing DB).
MAINT_DEFAULTS = {
    "Mall Manager": MAINT_ALL,
    "Facility Engineer": dict(maintenance_view=True, maintenance_edit=True),
    "Management Viewer": dict(maintenance_view=True),
}
DEFAULT_ROLES = [
    dict(name="Administrator", description="Full access, masters and user management",
         is_admin=True, backdate_days=None, **ALL),
    dict(name="Mall Manager", description="Fills and reviews all forms for assigned malls",
         backdate_days=7, **ALL),
    dict(name="Security & Parking Supervisor", description="Footfall/parking and manpower",
         footfall_view=True, footfall_edit=True, manpower_view=True, manpower_edit=True,
         backdate_days=1),
    dict(name="Facility Engineer", description="Equipment status; views manpower",
         equipment_view=True, equipment_edit=True, manpower_view=True, backdate_days=2,
         maintenance_view=True, maintenance_edit=True),
    dict(name="Management Viewer", description="Read-only access to all forms and dashboard",
         footfall_view=True, manpower_view=True, equipment_view=True, dashboard_view=True,
         maintenance_view=True, backdate_days=0),
]

# Legal compliance rights of the standard roles (added after the per-form switches; admins hold everything).
RENEWAL_RIGHTS = {
    "Mall Manager": ["renewals.view", "renewals.manage"],
    "Facility Engineer": ["renewals.view"],
    "Management Viewer": ["renewals.view"],
}

DEFAULT_ADMIN = ("admin", "Admin@123")
log = logging.getLogger("app.seed")


def _admin_settings():
    """Bootstrap administrator from .env (ADMIN_USERNAME / ADMIN_PASSWORD / ADMIN_FULL_NAME)."""
    return ((os.environ.get("ADMIN_USERNAME") or DEFAULT_ADMIN[0]).strip().lower(),
            os.environ.get("ADMIN_PASSWORD") or DEFAULT_ADMIN[1],
            os.environ.get("ADMIN_FULL_NAME") or "System Administrator")


def ensure_admin():
    """Guarantee the system always has at least one active administrator.

    Runs on every start-up. If no active user holds an administrator role, the bootstrap admin
    account (ADMIN_USERNAME, default 'admin') is created, or restored if it exists but was
    disabled, locked or demoted. Its password is set to ADMIN_PASSWORD and must be changed at the
    next sign-in. Returns a message describing what was done, or None if nothing was needed."""
    from .audit import audit

    admin_role = db_session.scalar(select(Role).where(Role.is_admin).order_by(Role.id).limit(1))
    if admin_role is None:
        admin_role = db_session.scalar(select(Role).where(Role.name == DEFAULT_ROLES[0]["name"]))
        if admin_role is None:
            admin_role = Role(**DEFAULT_ROLES[0])
            db_session.add(admin_role)
        else:  # a role with the admin name exists but lost its rights
            admin_role.is_admin = True
        db_session.flush()

    has_admin = db_session.scalar(
        select(User.id).join(Role, User.role_id == Role.id)
        .where(Role.is_admin, User.is_active).limit(1))
    if has_admin:
        return None

    username, password, full_name = _admin_settings()
    user = db_session.scalar(select(User).where(User.username == username))
    created = user is None
    if created:
        user = User(username=username, full_name=full_name)
        db_session.add(user)
    user.role = admin_role
    user.is_active = True
    user.failed_logins, user.locked_until = 0, None
    user.set_password(password)
    user.must_change_password = True
    db_session.flush()
    msg = (f"No active administrator found - {'created' if created else 'restored'} "
           f"administrator account '{username}'. Sign in with the ADMIN_PASSWORD from .env "
           f"(default {DEFAULT_ADMIN[1]}) and set a new password.")
    audit("admin_bootstrap", msg[:255], entity="user", entity_id=user.id, user=user)
    log.warning(msg)
    return msg


def _seed_master(cat_model, item_model, master):
    if db_session.scalar(select(cat_model.id).limit(1)):
        return
    for ci, (cat_name, items) in enumerate(master, start=1):
        cat = cat_model(name=cat_name, sort_order=ci * 10)
        cat.items = [item_model(name=n, sort_order=i) for i, n in enumerate(items, start=1)]
        db_session.add(cat)


def apply_permission_upgrades(schema_changes):
    """When the maintenance permission columns are added to an existing database, give the
    standard roles sensible defaults (admins always have full access)."""
    if "created column roles.maintenance_view" not in (schema_changes or []):
        return
    for role in db_session.scalars(select(Role)):
        for k, v in MAINT_DEFAULTS.get(role.name, {}).items():
            setattr(role, k, v)
    db_session.commit()


def convert_legacy_roles():
    """Give every role that predates feature rights the rights equivalent to its old switches."""
    changed = 0
    for role in db_session.scalars(select(Role).where(Role.perms.is_(None))):
        role.perms = join_perms(PERMISSIONS if role.is_admin else legacy_perms(role))
        changed += 1
    if changed:
        log.warning("Permissions: converted %d role(s) to feature-level rights", changed)


def grant_renewal_rights(only_names=None):
    """Add the standard legal-compliance rights to the standard roles (keeps every right they already have).
    Returns {role name: [rights added]}."""
    added = {}
    for role in db_session.scalars(select(Role).where(Role.name.in_(list(RENEWAL_RIGHTS)))):
        if role.is_admin or (only_names and role.name not in only_names):
            continue
        have = set(p for p in (role.perms or "").split(",") if p)
        new = [k for k in RENEWAL_RIGHTS[role.name] if k not in have]
        if new:
            role.perms = join_perms(have | set(new))
            added[role.name] = new
    db_session.flush()
    return added


def seed_basics():
    """Idempotent: only fills empty tables."""
    new_install = not db_session.scalar(select(Role.id).limit(1))
    if new_install:
        for r in DEFAULT_ROLES:
            db_session.add(Role(**r))
        db_session.flush()
    convert_legacy_roles()
    if new_install:
        grant_renewal_rights()
    admin_msg = ensure_admin()  # mandatory: there is always an active administrator
    _seed_master(ServiceCategory, ServicePost, SERVICE_MASTER)
    _seed_master(EquipmentCategory, EquipmentItem, EQUIPMENT_MASTER)
    from .segments import ensure_segments
    ensure_segments()  # segment master (Malls, Business Parks …) + any segment projects already use
    from .assets import clear_auto_ppm_titles, sync_all_assets
    units = sync_all_assets()  # PPM units = the equipment allocation (extra units switched off, missing ones made)
    if units.get("off") or units.get("on"):
        log.warning("PPM units: %d switched off (above the project's allocated count or no longer allocated), "
                    "%d switched back on, %d created - to match Project configuration",
                    units.get("off", 0), units.get("on", 0), units.get("created", 0))
    cleared = clear_auto_ppm_titles()  # PPM Title = actual asset name: drop old auto-made schedule names
    if cleared:
        log.warning("PPM schedules: cleared %d auto-made Title(s) such as 'Quarterly HRW PPM' (Title now holds the "
                    "actual asset name)", cleared)
    db_session.commit()
    return admin_msg
