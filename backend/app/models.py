from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Optional

from sqlalchemy import (Boolean, Column, Date, DateTime, Float, ForeignKey, Index, Integer,
                        String, Table, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from werkzeug.security import check_password_hash, generate_password_hash

from .clock import local_now
from .db import Base

FORMS = ("footfall", "manpower", "equipment")
SEGMENTS = ("Malls", "Business Parks", "Residentials", "Outsource")
ROLE_PERMS = ([f"{f}_{a}" for f in FORMS for a in ("view", "edit")] + ["dashboard_view"]
              + ["maintenance_view", "maintenance_edit", "maintenance_manage"])  # legacy switches

# Feature-level rights. Roles hold any subset; users can be given extra rights on top of their role.
# Groups follow the top bar: Dashboard, each daily module, PPM, Compliance, Masters, Admin (only the order and the
# group names changed in Dec 2026 - the rights themselves and their names did not).
PERMISSION_GROUPS = [
    ("Dashboard & comparison", [
        ("dashboard.view", "Dashboard"),
        ("compare.view", "Project comparison"),
    ]),
    ("Footfall & parking", [
        ("footfall.view", "View footfall & parking"),
        ("footfall.edit", "Enter / edit footfall & parking"),
    ]),
    ("Outsourced manpower", [
        ("manpower.view", "View outsourced manpower"),
        ("manpower.edit", "Enter / edit outsourced manpower"),
    ]),
    ("Equipment status", [
        ("equipment.view", "View equipment status"),
        ("equipment.edit", "Enter / edit equipment status"),
    ]),
    ("PPM (AMC / maintenance)", [
        ("maintenance.view", "View maintenance calendar, jobs and plans"),
        ("maintenance.complete", "Fill PPM forms (can be assigned PPM jobs)"),
        ("maintenance.request", "Report breakdowns and book extra servicing"),
        ("maintenance.skip", "Skip, cancel or reopen jobs"),
        ("maintenance.schedules", "Manage PPM schedules and the year planner"),
        ("ppm_plan.submit", "Submit the year's PPM plan"),
        ("ppm_plan.override", "Edit the PPM plan after it is locked (after 30 Jun)"),
    ]),
    ("Legal compliance", [
        ("renewals.view", "View the legal compliance register of your projects"),
        ("renewals.manage", "Manage legal compliance of your projects: add / edit records, documents, renewals and the escalation matrix"),
        ("renewals.delete", "Delete legal compliance records of your projects"),
    ]),
    ("Masters", [
        ("masters.manage", "Projects, masters and project configuration (incl. compliance companies, categories & requirements, reminder ladder)"),
        ("bulk.upload", "Bulk Excel upload"),
        ("past_data.upload", "Past data (Excel): templates and upload for past dates – footfall, manpower, equipment and PPM of your projects"),
    ]),
    ("Administration", [
        ("users.manage", "Users"),
        ("roles.manage", "Roles & permissions"),
        ("audit.view", "Audit log"),
        ("email_reports.manage", "Scheduled email reports"),
        ("alerts.manage", "Alert control centre (missed / half-filled entry alerts)"),
        ("ai.manage", "AI assistant settings (online AI provider, keys, privacy)"),
        ("system.manage", "System & data (clear entries / full reset)"),
    ]),
]
PERMISSIONS = [k for _, items in PERMISSION_GROUPS for k, _ in items]
# Rights only an administrator may give or take away (on roles, extra rights or by choosing a role).
ADMIN_ONLY_PERMS = ("alerts.manage", "ai.manage", "system.manage")
PERMISSION_LABELS = {k: label for _, items in PERMISSION_GROUPS for k, label in items}
# Having a right implies the rights it needs to be useful.
IMPLIES = {
    **{f"{f}.edit": [f"{f}.view"] for f in FORMS},
    **{k: ["maintenance.view"] for k in PERMISSIONS if k.startswith(("maintenance.", "ppm_plan.")) and k != "maintenance.view"},
}


IMPLIES["ppm_plan.override"] = ["maintenance.schedules", "maintenance.view"]
IMPLIES["renewals.manage"] = ["renewals.view"]
IMPLIES["renewals.delete"] = ["renewals.manage", "renewals.view"]
# Earlier names of rights, so Roles sheets exported before a right was renamed still upload.
OLD_PERM_LABELS = {"renewals.manage": ("Manage legal compliance: every record, companies, requirements, escalation matrix",
                                      "Manage legal compliance of your projects: every record, documents, renewals and the escalation matrix"),
                   "masters.manage": ("Projects, masters and project configuration",)}


def expand_perms(keys):
    out = {k for k in keys if k in PERMISSION_LABELS}
    while True:  # follow implications until nothing new is added
        more = {i for k in out for i in IMPLIES.get(k, ())} - out
        if not more:
            return out
        out |= more


def drop_perms(perms, removed):
    """perms without the removed rights and without any right that needs a removed one."""
    removed = set(removed)
    return {k for k in perms if not (expand_perms([k]) & removed)}


def parse_perms(text_value):
    return expand_perms(p.strip() for p in (text_value or "").split(",") if p.strip())


def join_perms(keys):
    return ",".join(k for k in PERMISSIONS if k in set(keys))


def legacy_perms(role):
    """Rights equivalent to the old per-role switches (used once when upgrading a database)."""
    out = set()
    for f in FORMS:
        if getattr(role, f"{f}_view", False):
            out.add(f"{f}.view")
        if getattr(role, f"{f}_edit", False):
            out.update({f"{f}.view", f"{f}.edit"})
    if role.dashboard_view:
        out.update({"dashboard.view", "compare.view"})
    if role.maintenance_view:
        out.add("maintenance.view")
    if role.maintenance_edit:
        out.update({"maintenance.view", "maintenance.complete", "maintenance.request"})
    if role.maintenance_manage:
        out.update({"maintenance.view", "maintenance.complete", "maintenance.request", "maintenance.skip",
                    "maintenance.schedules", "ppm_plan.submit"})
    return out


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(value):
    return value.isoformat() if value else None


def ratio(a, b, digits=2):
    return round(a / b, digits) if b else None


# --------------------------------------------------------------------------- users & roles
user_malls = Table(
    "user_malls", Base.metadata,
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True),
    Column("mall_id", ForeignKey("malls.id", ondelete="CASCADE"), primary_key=True),
)


class Role(Base):
    __tablename__ = "roles"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    description: Mapped[str] = mapped_column(String(255), default="")
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    footfall_view: Mapped[bool] = mapped_column(Boolean, default=False)
    footfall_edit: Mapped[bool] = mapped_column(Boolean, default=False)
    manpower_view: Mapped[bool] = mapped_column(Boolean, default=False)
    manpower_edit: Mapped[bool] = mapped_column(Boolean, default=False)
    equipment_view: Mapped[bool] = mapped_column(Boolean, default=False)
    equipment_edit: Mapped[bool] = mapped_column(Boolean, default=False)
    dashboard_view: Mapped[bool] = mapped_column(Boolean, default=False)
    # AMC / PPM maintenance: view calendar; edit = complete assigned jobs, raise breakdowns,
    # schedule extra servicing; manage = asset register and PPM schedules.
    maintenance_view: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    maintenance_edit: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    maintenance_manage: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    # How many days back a user of this role may create/edit entries. None = unlimited.
    backdate_days: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, default=3)
    # Feature rights, comma separated (see PERMISSIONS). NULL = not yet converted from the legacy switches.
    perms: Mapped[Optional[str]] = mapped_column(Text, nullable=True)

    users: Mapped[list["User"]] = relationship(back_populates="role")

    @property
    def perm_set(self):
        if self.is_admin:
            return set(PERMISSIONS)
        return parse_perms(self.perms) if self.perms is not None else expand_perms(legacy_perms(self))

    def to_dict(self):
        return {"id": self.id, "name": self.name, "description": self.description,
                "is_admin": self.is_admin, "backdate_days": self.backdate_days,
                "user_count": len(self.users), "perms": sorted(self.perm_set, key=PERMISSIONS.index)}


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(128), default="")
    email: Mapped[str] = mapped_column(String(128), default="")
    password_hash: Mapped[str] = mapped_column(String(256))
    role_id: Mapped[int] = mapped_column(ForeignKey("roles.id"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    last_login: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    failed_logins: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    locked_until: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    password_changed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    # Rights given to this user on top of the role (comma separated, see PERMISSIONS).
    extra_perms: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Rights of the role taken away from this user only (comma separated). Rights that need a removed
    # right (e.g. "enter footfall" needs "view footfall") are taken away with it.
    removed_perms: Mapped[str] = mapped_column(Text, default="", server_default="")
    # Compliance reminder emails: False = each reminder by itself, True = one daily digest (in-app stays instant)
    reminder_digest: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    last_digest_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)

    role: Mapped[Role] = relationship(back_populates="users", lazy="joined")
    malls: Mapped[list["Mall"]] = relationship(secondary=user_malls, order_by="Mall.name")

    def set_password(self, password: str):
        self.password_hash = generate_password_hash(password)
        self.password_changed_at = utcnow()

    def check_password(self, password: str) -> bool:
        return check_password_hash(self.password_hash, password)

    @property
    def is_admin(self) -> bool:
        return bool(self.role and self.role.is_admin)

    @property
    def display_name(self) -> str:
        return self.full_name or self.username

    @property
    def is_locked(self) -> bool:
        return bool(self.locked_until and self.locked_until > utcnow())

    def can_access_mall(self, mall_id: int) -> bool:
        """Every user - administrators included - works only with the malls assigned on the Users page."""
        return any(m.id == mall_id for m in self.malls)

    @property
    def extra_perm_set(self):
        return parse_perms(self.extra_perms)

    @property
    def removed_perm_set(self):
        return {p.strip() for p in (self.removed_perms or "").split(",") if p.strip() in PERMISSION_LABELS}

    @property
    def perm_set(self):
        # cached on the instance; the key changes whenever the role or extra rights change
        key = (self.role_id, self.role.is_admin if self.role else False, self.role.perms if self.role else None,
               self.extra_perms, self.removed_perms)
        cached = self.__dict__.get("_perm_cache")
        if cached and cached[0] == key:
            return cached[1]
        value = set(PERMISSIONS) if self.is_admin else (self.role.perm_set if self.role else set()) | self.extra_perm_set
        if not self.is_admin and self.removed_perm_set:
            value = drop_perms(value, self.removed_perm_set)
        self.__dict__["_perm_cache"] = (key, value)
        return value

    def has(self, *perms) -> bool:
        """True if the user holds any of the given rights (administrators hold all)."""
        if self.is_admin:
            return True
        mine = self.perm_set
        return any(p in mine for p in perms)

    def can(self, form: str, action: str = "view") -> bool:
        """Compatibility helper: form in footfall/manpower/equipment/maintenance; view / edit / manage."""
        if form == "maintenance":
            return self.has({"view": "maintenance.view", "edit": "maintenance.complete",
                             "manage": "maintenance.schedules"}[action])
        return self.has(f"{form}.{'edit' if action == 'edit' else 'view'}")

    def permissions(self):
        p = {f: {"view": self.can(f, "view"), "edit": self.can(f, "edit")} for f in FORMS}
        p["dashboard"] = self.has("dashboard.view")
        p["maintenance"] = {a: self.can("maintenance", a) for a in ("view", "edit", "manage")}
        p["admin"] = self.is_admin
        p["perms"] = sorted(self.perm_set, key=PERMISSIONS.index)
        return p

    def to_dict(self):
        return {"id": self.id, "username": self.username, "full_name": self.full_name,
                "email": self.email, "reminder_digest": bool(self.reminder_digest),
                "is_active": self.is_active, "role_id": self.role_id,
                "role_name": self.role.name if self.role else None, "is_admin": self.is_admin,
                "backdate_days": None if self.is_admin else self.role.backdate_days,
                "mall_ids": [m.id for m in self.malls],
                "mall_names": [m.name for m in self.malls],
                "last_login": iso(self.last_login), "is_locked": self.is_locked,
                "must_change_password": self.must_change_password,
                "password_changed_at": iso(self.password_changed_at),
                "extra_perms": sorted(self.extra_perm_set, key=PERMISSIONS.index),
                "removed_perms": [] if self.is_admin else sorted(self.removed_perm_set, key=PERMISSIONS.index),
                "permissions": self.permissions()}


# --------------------------------------------------------------------------- malls
class Mall(Base):
    __tablename__ = "malls"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(32), unique=True)
    name: Mapped[str] = mapped_column(String(128))
    city: Mapped[str] = mapped_column(String(64), default="")
    # Portfolio segment used to group projects in consolidated reports (Malls, Business Parks …)
    segment: Mapped[str] = mapped_column(String(32), default="Malls", server_default="Malls")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    # the segment master row (by name) - says whether the project keeps footfall & parking
    segment_row: Mapped[Optional["Segment"]] = relationship(
        "Segment", primaryjoin="foreign(Mall.segment) == Segment.name", viewonly=True, lazy="joined")

    @property
    def has_footfall(self) -> bool:
        """Footfall & parking is kept only for projects whose segment has it ticked (Masters → Segments)."""
        return segment_has_footfall(self.segment_row, self.segment)

    def to_dict(self):
        return {"id": self.id, "code": self.code, "name": self.name, "city": self.city,
                "segment": self.segment or "Malls", "is_active": self.is_active, "footfall": self.has_footfall}


def segment_has_footfall(seg, name=None) -> bool:
    """A segment's footfall tick; not set yet (older databases) → only the Malls segment."""
    if seg is not None and seg.has_footfall is not None:
        return bool(seg.has_footfall)
    return ((seg.name if seg is not None else name) or "Malls").strip().lower() == "malls"


class Segment(Base):
    """Segment master (Malls, Business Parks, Residentials …). Projects store the segment *name* in
    Mall.segment; renaming a segment renames it on its projects too. Order = order in reports."""
    __tablename__ = "segments"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(32), unique=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    # projects of this segment keep the Footfall & parking report (malls); others only manpower & equipment
    has_footfall: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    def to_dict(self):
        return {"id": self.id, "name": self.name, "sort_order": self.sort_order, "is_active": self.is_active,
                "has_footfall": segment_has_footfall(self)}


# --------------------------------------------------------------------------- masters
class ServiceCategory(Base):
    """Manpower master: service (e.g. Security, Parking, MEP)."""
    __tablename__ = "service_categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    items: Mapped[list["ServicePost"]] = relationship(
        back_populates="category", cascade="all, delete-orphan",
        order_by=lambda: [ServicePost.sort_order, ServicePost.name])


class ServicePost(Base):
    """Manpower master: post under a service (e.g. ASO/SO, Guard)."""
    __tablename__ = "service_posts"
    __table_args__ = (UniqueConstraint("category_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("service_categories.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(64))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    category: Mapped[ServiceCategory] = relationship(back_populates="items")
    mall_links: Mapped[list["MallPost"]] = relationship(back_populates="post", cascade="all, delete-orphan")


class MallPost(Base):
    """Post assigned to a mall, with planned manpower (MP)."""
    __tablename__ = "mall_posts"
    __table_args__ = (UniqueConstraint("mall_id", "post_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mall_id: Mapped[int] = mapped_column(ForeignKey("malls.id", ondelete="CASCADE"))
    post_id: Mapped[int] = mapped_column(ForeignKey("service_posts.id", ondelete="CASCADE"))
    planned_mp: Mapped[int] = mapped_column(Integer, default=0)
    post: Mapped[ServicePost] = relationship(back_populates="mall_links")


class EquipmentCategory(Base):
    __tablename__ = "equipment_categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    items: Mapped[list["EquipmentItem"]] = relationship(
        back_populates="category", cascade="all, delete-orphan",
        order_by=lambda: [EquipmentItem.sort_order, EquipmentItem.name])


class EquipmentItem(Base):
    __tablename__ = "equipment_items"
    __table_args__ = (UniqueConstraint("category_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("equipment_categories.id", ondelete="CASCADE"))
    name: Mapped[str] = mapped_column(String(96))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    category: Mapped[EquipmentCategory] = relationship(back_populates="items", lazy="joined")
    mall_links: Mapped[list["MallEquipment"]] = relationship(back_populates="item", cascade="all, delete-orphan")


class MallEquipment(Base):
    """Equipment installed at a mall, with total numbers."""
    __tablename__ = "mall_equipment"
    __table_args__ = (UniqueConstraint("mall_id", "item_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mall_id: Mapped[int] = mapped_column(ForeignKey("malls.id", ondelete="CASCADE"))
    item_id: Mapped[int] = mapped_column(ForeignKey("equipment_items.id", ondelete="CASCADE"))
    total_nos: Mapped[int] = mapped_column(Integer, default=0)
    item: Mapped[EquipmentItem] = relationship(back_populates="mall_links")


# --------------------------------------------------------------------------- daily reports
class AuditMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    updated_by_name: Mapped[str] = mapped_column(String(128), default="")
    # Optimistic-locking counter: incremented on every save; a stale client gets HTTP 409.
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")

    def touch(self, user: User):
        if self.created_by_id is None:
            self.created_by_id = user.id
        self.updated_by_id = user.id
        self.updated_by_name = user.display_name
        self.updated_at = utcnow()
        self.version = (self.version or 0) + 1

    def audit_dict(self):
        return {"created_at": iso(self.created_at), "updated_at": iso(self.updated_at),
                "updated_by": self.updated_by_name, "version": self.version}


FOOTFALL_FIELDS = {
    "mall_ff": int, "inox_ff": int,
    "tw_nos": int, "tw_collection": float, "tw_free": int,
    "fw_nos": int, "fw_collection": float, "fw_free": int,
}


def footfall_metrics(v: dict) -> dict:
    """Totals and ratios for the footfall & parking sheet (works on a single day or summed values)."""
    tv = v["tw_nos"] + v["fw_nos"]
    tc = round(v["tw_collection"] + v["fw_collection"], 2)
    tf = v["tw_free"] + v["fw_free"]
    return {
        "total_vehicles": tv, "total_collection": tc, "total_free": tf,
        "ff_to_collection": ratio(v["mall_ff"], tc),      # Mall footfall per ₹ collected
        "ff_to_vehicle": ratio(v["mall_ff"], tv),         # Mall footfall per vehicle
        "tw_to_fw": ratio(v["tw_nos"], v["fw_nos"]),      # 2W : 4W
        "ff_to_inox": ratio(v["mall_ff"], v["inox_ff"]),  # Total footfall : INOX footfall
        # Estimated share of parking collection attributable to INOX patrons
        "inox_collection_impact": round(tc * v["inox_ff"] / v["mall_ff"], 2) if v["mall_ff"] else None,
    }


class FootfallReport(AuditMixin, Base):
    __tablename__ = "footfall_reports"
    __table_args__ = (UniqueConstraint("mall_id", "report_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mall_id: Mapped[int] = mapped_column(ForeignKey("malls.id", ondelete="CASCADE"), index=True)
    report_date: Mapped[date] = mapped_column(Date, index=True)
    mall_ff: Mapped[int] = mapped_column(Integer, default=0)
    inox_ff: Mapped[int] = mapped_column(Integer, default=0)
    tw_nos: Mapped[int] = mapped_column(Integer, default=0)
    tw_collection: Mapped[float] = mapped_column(Float, default=0)
    tw_free: Mapped[int] = mapped_column(Integer, default=0)
    fw_nos: Mapped[int] = mapped_column(Integer, default=0)
    fw_collection: Mapped[float] = mapped_column(Float, default=0)
    fw_free: Mapped[int] = mapped_column(Integer, default=0)
    anomaly_note: Mapped[str] = mapped_column(Text, default="")

    def values(self):
        return {k: getattr(self, k) for k in FOOTFALL_FIELDS}

    def to_dict(self):
        d = {"id": self.id, "mall_id": self.mall_id, "date": iso(self.report_date),
             **self.values(), "anomaly_note": self.anomaly_note, **self.audit_dict()}
        d.update(footfall_metrics(d))
        return d


class ManpowerReport(AuditMixin, Base):
    __tablename__ = "manpower_reports"
    __table_args__ = (UniqueConstraint("mall_id", "report_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mall_id: Mapped[int] = mapped_column(ForeignKey("malls.id", ondelete="CASCADE"), index=True)
    report_date: Mapped[date] = mapped_column(Date, index=True)
    training_details: Mapped[str] = mapped_column(Text, default="")
    incident_brief: Mapped[str] = mapped_column(Text, default="")
    entries: Mapped[list["ManpowerEntry"]] = relationship(
        back_populates="report", cascade="all, delete-orphan")


class ManpowerEntry(Base):
    __tablename__ = "manpower_entries"
    __table_args__ = (UniqueConstraint("report_id", "post_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("manpower_reports.id", ondelete="CASCADE"))
    post_id: Mapped[int] = mapped_column(ForeignKey("service_posts.id"))
    planned_mp: Mapped[int] = mapped_column(Integer, default=0)  # snapshot of mall config at save time
    shift_g: Mapped[int] = mapped_column(Integer, default=0)
    shift_a: Mapped[int] = mapped_column(Integer, default=0)
    shift_b: Mapped[int] = mapped_column(Integer, default=0)
    shift_c: Mapped[int] = mapped_column(Integer, default=0)
    absent: Mapped[int] = mapped_column(Integer, default=0)
    # manpower actually deployed that day (typed); G + A + B + C + Abs must equal it.
    # Empty on days saved before it existed - those were checked against the planned MP.
    actual_mp: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    report: Mapped[ManpowerReport] = relationship(back_populates="entries")
    post: Mapped[ServicePost] = relationship(lazy="joined")

    @property
    def present(self) -> int:
        return self.shift_g + self.shift_a + self.shift_b + self.shift_c

    @property
    def actual(self) -> int:
        return self.planned_mp if self.actual_mp is None else self.actual_mp


class EquipmentReport(AuditMixin, Base):
    __tablename__ = "equipment_reports"
    __table_args__ = (UniqueConstraint("mall_id", "report_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mall_id: Mapped[int] = mapped_column(ForeignKey("malls.id", ondelete="CASCADE"), index=True)
    report_date: Mapped[date] = mapped_column(Date, index=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    entries: Mapped[list["EquipmentEntry"]] = relationship(
        back_populates="report", cascade="all, delete-orphan")


class EquipmentEntry(Base):
    __tablename__ = "equipment_entries"
    __table_args__ = (UniqueConstraint("report_id", "item_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    report_id: Mapped[int] = mapped_column(ForeignKey("equipment_reports.id", ondelete="CASCADE"))
    item_id: Mapped[int] = mapped_column(ForeignKey("equipment_items.id"))
    total_nos: Mapped[int] = mapped_column(Integer, default=0)  # snapshot of mall config at save time
    serviceable: Mapped[int] = mapped_column(Integer, default=0)
    unserviceable: Mapped[int] = mapped_column(Integer, default=0)
    us_from: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    remarks: Mapped[str] = mapped_column(Text, default="")
    target_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    report: Mapped[EquipmentReport] = relationship(back_populates="entries")
    item: Mapped[EquipmentItem] = relationship(lazy="joined")


class AuditLog(Base):
    """Immutable trail of sign-ins, report changes and administrative actions."""
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    username: Mapped[str] = mapped_column(String(64), default="")
    action: Mapped[str] = mapped_column(String(48), index=True)
    entity: Mapped[str] = mapped_column(String(48), default="")
    entity_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    mall_id: Mapped[Optional[int]] = mapped_column(Integer, nullable=True, index=True)  # no FK: survives mall deletion
    mall_name: Mapped[str] = mapped_column(String(128), default="")
    summary: Mapped[str] = mapped_column(String(255), default="")
    details: Mapped[str] = mapped_column(Text, default="")
    ip: Mapped[str] = mapped_column(String(64), default="")

    def to_dict(self):
        import json
        try:
            details = json.loads(self.details) if self.details else None
        except ValueError:
            details = self.details
        return {"id": self.id, "ts": iso(self.ts), "username": self.username, "action": self.action,
                "entity": self.entity, "entity_id": self.entity_id, "mall_id": self.mall_id,
                "mall_name": self.mall_name, "summary": self.summary, "details": details, "ip": self.ip}


# --------------------------------------------------------------------------- maintenance (AMC / PPM)
FREQUENCIES = ("weekly", "monthly", "quarterly", "half_yearly", "yearly")
FREQ_LABELS = {"weekly": "Weekly", "monthly": "Monthly", "quarterly": "Quarterly",
               "half_yearly": "Half-yearly", "yearly": "Yearly"}
TASK_KINDS = ("ppm", "adhoc", "breakdown")


class Asset(Base):
    """One installed unit at a mall (e.g. "DG #1") - the unit PPM is scheduled for. Assets are created
    automatically from the mall's equipment list (see ``app.assets.ensure_assets``); there is no register."""
    __tablename__ = "assets"
    __table_args__ = (UniqueConstraint("mall_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mall_id: Mapped[int] = mapped_column(ForeignKey("malls.id", ondelete="CASCADE"), index=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("equipment_items.id"))
    name: Mapped[str] = mapped_column(String(96))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    # Marked "No PPM" on the year planner: needs no planned maintenance (counts as planned).
    no_ppm: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    item: Mapped[EquipmentItem] = relationship(lazy="joined")

    def brief(self):
        return {"id": self.id, "name": self.name, "item_id": self.item_id, "item": self.item.name,
                "category": self.item.category.name, "no_ppm": self.no_ppm}


class PPMSchedule(Base):
    """Planned preventive maintenance plan for one asset at a fixed frequency."""
    __tablename__ = "ppm_schedules"
    id: Mapped[int] = mapped_column(primary_key=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"), index=True)
    frequency: Mapped[str] = mapped_column(String(16))
    title: Mapped[str] = mapped_column(String(128), default="")
    checklist: Mapped[str] = mapped_column(Text, default="")
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    assigned_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    vendor: Mapped[str] = mapped_column(String(128), default="")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    asset: Mapped[Asset] = relationship(lazy="joined")
    assignee: Mapped[Optional["User"]] = relationship(foreign_keys=[assigned_user_id], lazy="joined")

    @property
    def display_title(self):
        # Name of the schedule and of its jobs: always "<Frequency> PPM". ``title`` holds the actual
        # name of the asset (e.g. "Cummins 500 kVA"), shown behind the "i" icon (see assets.unit_names).
        return f"{FREQ_LABELS.get(self.frequency, self.frequency)} PPM"


class PPMPlanWeek(Base):
    """A week ticked on the financial-year PPM planner for a schedule. When a schedule has plan weeks
    for a financial year, those weeks replace the automatic period-end due dates for that year:
    the job is dated the week's first day (Monday, or 1 April) and becomes overdue after its Sunday."""
    __tablename__ = "ppm_plan_weeks"
    __table_args__ = (UniqueConstraint("schedule_id", "plan_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    schedule_id: Mapped[int] = mapped_column(ForeignKey("ppm_schedules.id", ondelete="CASCADE"), index=True)
    fy: Mapped[int] = mapped_column(Integer, index=True)
    plan_date: Mapped[date] = mapped_column(Date)


class PPMPlanStatus(Base):
    """Submission state of one project's PPM plan for one financial year (+ alert bookkeeping)."""
    __tablename__ = "ppm_plan_status"
    __table_args__ = (UniqueConstraint("mall_id", "fy"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mall_id: Mapped[int] = mapped_column(ForeignKey("malls.id", ondelete="CASCADE"), index=True)
    fy: Mapped[int] = mapped_column(Integer)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    submitted_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    submitted_by_name: Mapped[str] = mapped_column(String(128), default="", server_default="")
    last_alert_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)


class PPMCategoryDefault(Base):
    """Default PPM assignee per equipment system (category) at a project, used by the planner."""
    __tablename__ = "ppm_category_defaults"
    __table_args__ = (UniqueConstraint("mall_id", "category_id"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    mall_id: Mapped[int] = mapped_column(ForeignKey("malls.id", ondelete="CASCADE"), index=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("equipment_categories.id", ondelete="CASCADE"))
    assigned_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)


class MaintenanceTask(Base):
    """A maintenance job: a completed/cancelled PPM occurrence, an extra scheduled servicing (adhoc)
    or a breakdown repair. Pending PPM occurrences are computed from schedules and only stored once
    they are completed (or cancelled)."""
    __tablename__ = "maintenance_tasks"
    # (mall_id, due_date): every job list / count reads "these projects, this date window" - without it the
    # database reads a project's whole history (all years) and filters by date
    __table_args__ = (UniqueConstraint("schedule_id", "due_date"),
                      Index("ix_maintenance_tasks_mall_due", "mall_id", "due_date"))
    id: Mapped[int] = mapped_column(primary_key=True)
    mall_id: Mapped[int] = mapped_column(ForeignKey("malls.id", ondelete="CASCADE"), index=True)
    asset_id: Mapped[int] = mapped_column(ForeignKey("assets.id", ondelete="CASCADE"), index=True)
    schedule_id: Mapped[Optional[int]] = mapped_column(ForeignKey("ppm_schedules.id", ondelete="SET NULL"), nullable=True)
    kind: Mapped[str] = mapped_column(String(16), default="ppm")
    frequency: Mapped[str] = mapped_column(String(16), default="")
    title: Mapped[str] = mapped_column(String(160), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    priority: Mapped[str] = mapped_column(String(12), default="normal")
    period_start: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    due_date: Mapped[date] = mapped_column(Date, index=True)
    assigned_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    status: Mapped[str] = mapped_column(String(12), default="pending", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_by_name: Mapped[str] = mapped_column(String(128), default="")
    done_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    performed_by: Mapped[str] = mapped_column(String(128), default="")
    result: Mapped[str] = mapped_column(String(24), default="")
    remarks: Mapped[str] = mapped_column(Text, default="")
    completed_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    completed_by_name: Mapped[str] = mapped_column(String(128), default="")
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    cancel_reason: Mapped[str] = mapped_column(Text, default="")
    asset: Mapped[Asset] = relationship(lazy="joined")
    schedule: Mapped[Optional[PPMSchedule]] = relationship()
    assignee: Mapped[Optional["User"]] = relationship(foreign_keys=[assigned_user_id], lazy="joined")
    photos: Mapped[list["MaintenancePhoto"]] = relationship(
        back_populates="task", cascade="all, delete-orphan", order_by="MaintenancePhoto.id")


class MaintenancePhoto(Base):
    __tablename__ = "maintenance_photos"
    id: Mapped[int] = mapped_column(primary_key=True)
    task_id: Mapped[int] = mapped_column(ForeignKey("maintenance_tasks.id", ondelete="CASCADE"), index=True)
    stored_name: Mapped[str] = mapped_column(String(128))
    original_name: Mapped[str] = mapped_column(String(255), default="")
    content_type: Mapped[str] = mapped_column(String(64), default="image/jpeg")
    size: Mapped[int] = mapped_column(Integer, default=0)
    uploaded_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    task: Mapped[MaintenanceTask] = relationship(back_populates="photos")

    def to_dict(self):
        return {"id": self.id, "name": self.original_name, "content_type": self.content_type,
                "size": self.size, "created_at": iso(self.created_at)}


# --------------------------------------------------------------------------- scheduled email reports
REPORT_KINDS = ("footfall", "manpower", "equipment", "maintenance", "compliance")
REPORT_FREQUENCIES = ("daily", "weekly", "monthly", "yearly")

report_schedule_malls = Table(
    "report_schedule_malls", Base.metadata,
    Column("schedule_id", ForeignKey("report_schedules.id", ondelete="CASCADE"), primary_key=True),
    Column("mall_id", ForeignKey("malls.id", ondelete="CASCADE"), primary_key=True),
)


class ReportSchedule(Base):
    """An automatic email: which reports, for which projects, to whom and how often."""
    __tablename__ = "report_schedules"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    frequency: Mapped[str] = mapped_column(String(12), default="daily")
    send_time: Mapped[str] = mapped_column(String(5), default="09:00")          # HH:MM, server local time
    weekday: Mapped[int] = mapped_column(Integer, default=0, server_default="0")        # weekly: 0 = Monday
    day_of_month: Mapped[int] = mapped_column(Integer, default=1, server_default="1")   # monthly / yearly
    month: Mapped[int] = mapped_column(Integer, default=4, server_default="4")          # yearly
    report_day: Mapped[str] = mapped_column(String(10), default="previous", server_default="previous")  # daily
    reports: Mapped[str] = mapped_column(String(128), default="footfall,manpower,equipment")
    all_malls: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    recipients: Mapped[str] = mapped_column(Text, default="")
    cc: Mapped[str] = mapped_column(Text, default="")
    subject: Mapped[str] = mapped_column(String(200), default="")
    attach_excel: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    next_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True, index=True)
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_status: Mapped[str] = mapped_column(String(12), default="")
    last_error: Mapped[str] = mapped_column(Text, default="")
    created_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    malls: Mapped[list[Mall]] = relationship(secondary=report_schedule_malls, order_by="Mall.name")

    @property
    def report_list(self):
        return [r for r in (self.reports or "").split(",") if r in REPORT_KINDS]


class ReportDispatch(Base):
    """Delivery log of every scheduled / manual / test email."""
    __tablename__ = "report_dispatches"
    id: Mapped[int] = mapped_column(primary_key=True)
    schedule_id: Mapped[Optional[int]] = mapped_column(ForeignKey("report_schedules.id", ondelete="SET NULL"),
                                                       nullable=True, index=True)
    schedule_name: Mapped[str] = mapped_column(String(128), default="")
    trigger: Mapped[str] = mapped_column(String(12), default="schedule")   # schedule | manual | test
    ran_at: Mapped[datetime] = mapped_column(DateTime, default=lambda: local_now(), index=True)
    period_from: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    period_to: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    recipients: Mapped[str] = mapped_column(Text, default="")
    subject: Mapped[str] = mapped_column(String(255), default="")
    status: Mapped[str] = mapped_column(String(12), default="sent")       # sent | failed
    error: Mapped[str] = mapped_column(Text, default="")
    attachment_bytes: Mapped[int] = mapped_column(Integer, default=0)
    user_name: Mapped[str] = mapped_column(String(128), default="")

    def to_dict(self):
        return {"id": self.id, "schedule_id": self.schedule_id, "schedule_name": self.schedule_name,
                "trigger": self.trigger, "ran_at": iso(self.ran_at), "period_from": iso(self.period_from),
                "period_to": iso(self.period_to), "recipients": self.recipients, "subject": self.subject,
                "status": self.status, "error": self.error, "attachment_bytes": self.attachment_bytes,
                "user_name": self.user_name}


REPORT_MODELS = {"footfall": FootfallReport, "manpower": ManpowerReport, "equipment": EquipmentReport}


# =========================================================================== LEGAL COMPLIANCE
# Statutory licences, approvals, NOCs and insurance per project (the "Legal Requirement Matrix"), with an
# escalation ladder per project: Level 1 unit head, Level 2 compliance team (per category), Level 3 segment
# head, Level 4 business head. The old contract tables (contracts, contract_types ...) are no longer used.
DEFAULT_LADDER = {1: "45,30,15,0", 2: "45,30,15,0", 3: "45,30,15", 4: "15,0"}   # days before the expiry date
DEFAULT_AFTER = {1: 7, 2: 7, 3: 15, 4: 30}                                      # repeat after expiry; 0 = off
LEVELS = (1, 2, 3, 4)
LEVEL_NAMES = {1: "Level 1 – Unit head", 2: "Level 2 – Compliance team", 3: "Level 3 – Segment head",
               4: "Level 4 – Business head"}
VALIDITY_KINDS = ("one_time", "years", "months")
STAGES = ("obtained", "applied", "not_obtained", "not_applicable")
UPDATED_BY = ("both", "l1", "l2")


def parse_days(text_value) -> list:
    """'90, 60,30' -> [90, 60, 30] (non-negative, unique, largest first)."""
    out = set()
    for part in str(text_value or "").replace(";", ",").split(","):
        part = part.strip()
        if part.isdigit():
            out.add(int(part))
    return sorted(out, reverse=True)


def validity_label(kind, n):
    if kind == "one_time":
        return "One time"
    if kind in ("years", "months") and n:
        unit = "year" if kind == "years" else "month"
        return f"{n} {unit}{'s' if n != 1 else ''}"
    return ""


class Company(Base):
    """Master: company / legal entity holding the licences (chosen on each compliance record)."""
    __tablename__ = "companies"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(160), unique=True)
    code: Mapped[str] = mapped_column(String(20), default="")
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    def to_dict(self):
        return {"id": self.id, "name": self.name, "code": self.code, "sort_order": self.sort_order,
                "is_active": self.is_active}


class ComplianceCategory(Base):
    """Master: scope of work (Building clearances, Fire, Lifts, Insurance ...). Level 2 is set per category."""
    __tablename__ = "compliance_categories"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(96), unique=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    def to_dict(self):
        return {"id": self.id, "name": self.name, "sort_order": self.sort_order, "is_active": self.is_active}


class ComplianceRequirement(Base):
    """Master: one licence / approval / policy that a project may need, with its usual authority and validity."""
    __tablename__ = "compliance_requirements"
    __table_args__ = (UniqueConstraint("category_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("compliance_categories.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    authority: Mapped[str] = mapped_column(String(160), default="")
    act: Mapped[str] = mapped_column(String(255), default="")
    validity: Mapped[str] = mapped_column(String(10), default="")      # one_time | years | months | '' (not set)
    validity_n: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    category: Mapped[ComplianceCategory] = relationship(lazy="joined")

    def to_dict(self):
        return {"id": self.id, "category_id": self.category_id, "category": self.category.name, "name": self.name,
                "authority": self.authority, "act": self.act, "validity": self.validity, "validity_n": self.validity_n,
                "validity_label": validity_label(self.validity, self.validity_n), "sort_order": self.sort_order,
                "is_active": self.is_active}


class ComplianceContact(Base):
    """Escalation matrix: a person at a level for a project (Level 2 optionally for one category only)."""
    __tablename__ = "compliance_contacts"
    id: Mapped[int] = mapped_column(primary_key=True)
    mall_id: Mapped[int] = mapped_column(ForeignKey("malls.id", ondelete="CASCADE"), index=True)
    level: Mapped[int] = mapped_column(Integer)
    category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("compliance_categories.id", ondelete="CASCADE"),
                                                       nullable=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    user: Mapped["User"] = relationship(lazy="joined")


class ComplianceRoute(Base):
    """Who keeps a project's register up to date: Level 1, Level 2 or both (per category; no category =
    the project's default)."""
    __tablename__ = "compliance_routes"
    id: Mapped[int] = mapped_column(primary_key=True)
    mall_id: Mapped[int] = mapped_column(ForeignKey("malls.id", ondelete="CASCADE"), index=True)
    category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("compliance_categories.id", ondelete="CASCADE"),
                                                       nullable=True)
    updated_by: Mapped[str] = mapped_column(String(4), default="both")


class ComplianceSettings(Base):
    """One row: the reminder ladder (days before the expiry date, per level) and the 'due' window."""
    __tablename__ = "compliance_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    l1_days: Mapped[str] = mapped_column(String(64), default=DEFAULT_LADDER[1])
    l2_days: Mapped[str] = mapped_column(String(64), default=DEFAULT_LADDER[2])
    l3_days: Mapped[str] = mapped_column(String(64), default=DEFAULT_LADDER[3])
    l4_days: Mapped[str] = mapped_column(String(64), default=DEFAULT_LADDER[4])
    l1_after: Mapped[int] = mapped_column(Integer, default=DEFAULT_AFTER[1])
    l2_after: Mapped[int] = mapped_column(Integer, default=DEFAULT_AFTER[2])
    l3_after: Mapped[int] = mapped_column(Integer, default=DEFAULT_AFTER[3])
    l4_after: Mapped[int] = mapped_column(Integer, default=DEFAULT_AFTER[4])
    due_window: Mapped[int] = mapped_column(Integer, default=45)
    updated_by_name: Mapped[str] = mapped_column(String(128), default="")
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def days(self, level):
        return parse_days(getattr(self, f"l{level}_days"))

    def after(self, level):
        return getattr(self, f"l{level}_after") or 0

    def to_dict(self):
        return {"levels": [{"level": lv, "name": LEVEL_NAMES[lv], "days": self.days(lv), "after": self.after(lv)}
                           for lv in LEVELS],
                "due_window": self.due_window, "updated_by": self.updated_by_name, "updated_at": iso(self.updated_at)}


class ComplianceItem(Base):
    """One licence / approval / policy of a project (a row of the Legal Requirement Matrix)."""
    __tablename__ = "compliance_items"
    id: Mapped[int] = mapped_column(primary_key=True)
    mall_id: Mapped[int] = mapped_column(ForeignKey("malls.id", ondelete="CASCADE"), index=True)
    company_id: Mapped[Optional[int]] = mapped_column(ForeignKey("companies.id", ondelete="SET NULL"), nullable=True)
    category_id: Mapped[int] = mapped_column(ForeignKey("compliance_categories.id"), index=True)
    requirement_id: Mapped[Optional[int]] = mapped_column(ForeignKey("compliance_requirements.id", ondelete="SET NULL"),
                                                          nullable=True)
    particulars: Mapped[str] = mapped_column(String(200))
    location: Mapped[str] = mapped_column(String(160), default="")
    quantity: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    licence_no: Mapped[str] = mapped_column(String(120), default="")
    authority: Mapped[str] = mapped_column(String(160), default="")
    act: Mapped[str] = mapped_column(String(255), default="")
    validity: Mapped[str] = mapped_column(String(10), default="")
    validity_n: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    issue_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True, index=True)
    stage: Mapped[str] = mapped_column(String(16), default="obtained")   # see STAGES
    applied_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    application_ref: Mapped[str] = mapped_column(String(120), default="")
    remarks: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    created_by_name: Mapped[str] = mapped_column(String(128), default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    updated_by_name: Mapped[str] = mapped_column(String(128), default="")
    mall: Mapped["Mall"] = relationship(lazy="joined")
    company: Mapped[Optional[Company]] = relationship(lazy="joined")
    category: Mapped[ComplianceCategory] = relationship(lazy="joined")
    requirement: Mapped[Optional[ComplianceRequirement]] = relationship()
    terms: Mapped[list["ComplianceTerm"]] = relationship(back_populates="item", cascade="all, delete-orphan",
                                                         order_by="ComplianceTerm.renewed_at.desc()")
    documents: Mapped[list["ComplianceDocument"]] = relationship(back_populates="item", cascade="all, delete-orphan",
                                                                 order_by="ComplianceDocument.uploaded_at.desc()")


class ComplianceTerm(Base):
    """An earlier licence of a record, kept when it is renewed."""
    __tablename__ = "compliance_terms"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("compliance_items.id", ondelete="CASCADE"), index=True)
    licence_no: Mapped[str] = mapped_column(String(120), default="")
    issue_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    expiry_date: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    note: Mapped[str] = mapped_column(Text, default="")
    renewed_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    renewed_by_name: Mapped[str] = mapped_column(String(128), default="")
    item: Mapped[ComplianceItem] = relationship(back_populates="terms")


class ComplianceDocument(Base):
    """A file kept with a record (licence copy, application, receipt ...); stored under UPLOAD_DIR/compliance."""
    __tablename__ = "compliance_documents"
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("compliance_items.id", ondelete="CASCADE"), index=True)
    stored_name: Mapped[str] = mapped_column(String(64))
    original_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100))
    size: Mapped[int] = mapped_column(Integer)
    note: Mapped[str] = mapped_column(String(255), default="")
    uploaded_by_name: Mapped[str] = mapped_column(String(128), default="")
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    item: Mapped[ComplianceItem] = relationship(back_populates="documents")

    def to_dict(self):
        return {"id": self.id, "name": self.original_name, "content_type": self.content_type, "size": self.size,
                "note": self.note, "uploaded_by": self.uploaded_by_name, "uploaded_at": iso(self.uploaded_at)}


class ComplianceReminder(Base):
    """One reminder (level + step) for one expiry date of a record - logged so it is sent exactly once."""
    __tablename__ = "compliance_reminders"
    __table_args__ = (UniqueConstraint("item_id", "rule_key", "term_end"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    item_id: Mapped[int] = mapped_column(ForeignKey("compliance_items.id", ondelete="CASCADE"), index=True)
    level: Mapped[int] = mapped_column(Integer, default=1)
    rule_key: Mapped[str] = mapped_column(String(32))
    term_end: Mapped[date] = mapped_column(Date)
    fire_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(16), default="sent")  # sent | skipped | nobody | failed
    subject: Mapped[str] = mapped_column(String(255), default="")
    recipients: Mapped[str] = mapped_column(Text, default="")
    error: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class Notification(Base):
    """In-app notification (the bell in the top bar)."""
    __tablename__ = "notifications"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    kind: Mapped[str] = mapped_column(String(32), default="renewal")
    title: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text, default="")
    link: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    def to_dict(self):
        return {"id": self.id, "kind": self.kind, "title": self.title, "body": self.body, "link": self.link,
                "created_at": iso(self.created_at), "read": self.read_at is not None}


class EntryAlertSettings(Base):
    """Alert control centre (one row): daily alerts to each mall's entry staff about days that are still
    not filled or only half filled a few days later."""
    __tablename__ = "entry_alert_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")  # off until an admin switches it on
    channel: Mapped[str] = mapped_column(String(8), default="app", server_default="app")      # app | email | both
    grace_days: Mapped[int] = mapped_column(Integer, default=2, server_default="2")          # alert once a day is this late
    lookback: Mapped[str] = mapped_column(String(8), default="days", server_default="days")  # days | window
    lookback_days: Mapped[int] = mapped_column(Integer, default=30, server_default="30")
    forms: Mapped[str] = mapped_column(String(64), default="footfall,manpower,equipment",
                                       server_default="footfall,manpower,equipment")
    include_partial: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    include_admins: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    send_time: Mapped[str] = mapped_column(String(5), default="09:00", server_default="09:00")
    cc: Mapped[str] = mapped_column(Text, default="", server_default="")  # always copied on the alert emails
    last_run_on: Mapped[Optional[date]] = mapped_column(Date, nullable=True)
    last_run_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)
    last_result: Mapped[str] = mapped_column(Text, default="", server_default="")
    updated_by_name: Mapped[str] = mapped_column(String(128), default="", server_default="")
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    @property
    def form_list(self):
        return [f for f in FORMS if f in (self.forms or "").split(",")]

    def to_dict(self):
        return {"enabled": self.enabled, "channel": self.channel, "grace_days": self.grace_days,
                "lookback": self.lookback, "lookback_days": self.lookback_days, "forms": self.form_list,
                "include_partial": self.include_partial, "include_admins": self.include_admins,
                "send_time": self.send_time, "cc": self.cc or "",
                "last_run_on": iso(self.last_run_on), "last_run_at": iso(self.last_run_at),
                "last_result": self.last_result, "updated_by": self.updated_by_name, "updated_at": iso(self.updated_at)}


class MailSettings(Base):
    """Mail server used for every email (one row; Administration -> Email reports). The password is stored
    encrypted with the app's secret key and never sent back to the browser."""
    __tablename__ = "mail_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    host: Mapped[str] = mapped_column(String(255), default="", server_default="")
    port: Mapped[int] = mapped_column(Integer, default=587, server_default="587")
    security: Mapped[str] = mapped_column(String(10), default="starttls", server_default="starttls")  # starttls | ssl | none
    username: Mapped[str] = mapped_column(String(255), default="", server_default="")
    password_enc: Mapped[str] = mapped_column(Text, default="", server_default="")
    from_addr: Mapped[str] = mapped_column(String(255), default="", server_default="")
    from_name: Mapped[str] = mapped_column(String(128), default="Facility DSR", server_default="Facility DSR")
    timeout: Mapped[int] = mapped_column(Integer, default=30, server_default="30")
    app_url: Mapped[str] = mapped_column(String(255), default="", server_default="")  # link in emails ('' = default)
    updated_by_name: Mapped[str] = mapped_column(String(128), default="", server_default="")
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class NotificationRule(Base):
    """Controls of one automatic notification (Administration -> Email reports -> Automatic notifications):
    on / off, bell / email / both, send time (and weekday), extra CC. Entry alerts keep theirs in EntryAlertSettings."""
    __tablename__ = "notification_rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(32), unique=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")
    channel: Mapped[str] = mapped_column(String(8), default="both", server_default="both")  # app | email | both
    send_time: Mapped[str] = mapped_column(String(5), default="00:00", server_default="00:00")
    weekday: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)  # 0 = Monday (weekly ones)
    cc: Mapped[str] = mapped_column(Text, default="", server_default="")
    updated_by_name: Mapped[str] = mapped_column(String(128), default="", server_default="")
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AISettings(Base):
    """Online AI of the assistant (one row; Administration -> AI assistant). Keys are stored encrypted and never
    sent back to the browser. Off until an administrator switches it on."""
    __tablename__ = "ai_settings"
    id: Mapped[int] = mapped_column(primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    provider: Mapped[str] = mapped_column(String(16), default="claude", server_default="claude")  # claude | gemini
    claude_key_enc: Mapped[str] = mapped_column(Text, default="", server_default="")
    claude_model: Mapped[str] = mapped_column(String(64), default="claude-sonnet-5-5", server_default="claude-sonnet-5-5")
    gemini_key_enc: Mapped[str] = mapped_column(Text, default="", server_default="")
    gemini_model: Mapped[str] = mapped_column(String(64), default="gemini-2.5-flash", server_default="gemini-2.5-flash")
    allow_figures: Mapped[bool] = mapped_column(Boolean, default=True, server_default="1")  # AI may read report figures
    daily_limit: Mapped[int] = mapped_column(Integer, default=40, server_default="40")        # questions per user per day
    updated_by_name: Mapped[str] = mapped_column(String(128), default="", server_default="")
    updated_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)


class AIUsage(Base):
    """Questions asked to the online AI per user per day (for the daily limit; no content is kept)."""
    __tablename__ = "ai_usage"
    __table_args__ = (UniqueConstraint("user_id", "day"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    day: Mapped[date] = mapped_column(Date)
    count: Mapped[int] = mapped_column(Integer, default=0)
