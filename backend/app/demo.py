"""Demo data for evaluation and training.  `python manage.py demo`

Safe to run any number of times: every part checks what is already in the database and only adds
what is missing:

  1. Demo projects: 3 per segment (Malls, Business Parks, Residentials, Outsource) with made-up names
                                                 - created if their code is not used yet, and given to
                                                   every administrator (everyone sees only assigned projects)
  2. Their manpower / equipment configuration   - added if a project has none
  3. Demo users (password Demo@123): a manager per segment, security, engineer, compliance team and a
     head-office viewer                          - created if missing; existing demo users get the demo projects
  4. Daily reports (footfall, manpower, equipment) for EVERY active project, from the 1st of the current
     month up to yesterday (today is left open), or the last --days days
                                                 - only for (project, date, form) combinations that have no
                                                   report yet (never overwrites anything). Footfall & parking
                                                   only for projects whose segment keeps it (Malls).
  5. AMC / PPM maintenance per project           - asset register, PPM schedules, completed service history
                                                   (no photos), overdue jobs, breakdowns and extra servicing;
                                                   added only if the project has no PPM schedules or jobs yet
  6. Complete PPM plan for the current FY        - for every active project except those in --ppm-skip:
                                                   assets for every installed unit, a schedule (or "No PPM")
                                                   for every asset, one planned week in every period, every
                                                   past job up to yesterday completed, plan submitted.
  7. Legal compliance                            - demo companies, categories and requirements (generic,
                                                   made-up), an escalation matrix per demo project and a
                                                   register with a spread of valid / due / expired / renewal
                                                   applied / not obtained records; added only for a project
                                                   with no compliance records yet. Reminders already due are
                                                   logged as skipped, so no burst of emails on the first run.
"""
import random
from datetime import date, datetime, timedelta

from sqlalchemy import select

from .db import db_session
from .models import (Asset, EquipmentEntry, EquipmentItem, EquipmentReport, FootfallReport, MaintenanceTask, Mall,
                     MallEquipment, MallPost, ManpowerEntry, ManpowerReport, Notification, PPMCategoryDefault, PPMPlanWeek,
                     PPMSchedule, Role, ServicePost, User, utcnow)
from .assets import demo_asset_name
from .ppm import fy_bounds, fy_of, fy_periods, fy_weeks, load_plans, occurrences, period_of
from .ppm_plan import completeness, status_row
from .seed import seed_basics
from .utils import natural_key, today

# code, name, city, segment, size (footfall / manpower scale) - made-up names
DEMO_PROJECTS = [
    ("RVM", "Riverside Mall", "Howrah", "Malls", 1.0),
    ("SKM", "Skyline Mall", "Kolkata", "Malls", 0.75),
    ("SNM", "Sunrise Mall", "Asansol", "Malls", 0.5),
    ("EBP", "Eastgate Business Park", "Kolkata", "Business Parks", 0.8),
    ("TTP", "Tech Tower Park", "Salt Lake", "Business Parks", 0.6),
    ("CBP", "Crescent Business Park", "Siliguri", "Business Parks", 0.45),
    ("LVR", "Lakeview Residency", "Kolkata", "Residentials", 0.6),
    ("GHR", "Green Heights", "Durgapur", "Residentials", 0.5),
    ("PGR", "Palm Grove Residences", "Bhubaneswar", "Residentials", 0.4),
    ("HOS", "Harbour Outsource Services", "Haldia", "Outsource", 0.5),
    ("MFS", "Metro Facility Services", "Kolkata", "Outsource", 0.45),
    ("CPS", "Citypoint Support Services", "Ranchi", "Outsource", 0.4),
]
_SEG = lambda seg: [c for c, _, _, sg, _ in DEMO_PROJECTS if sg == seg]  # noqa: E731
DEMO_PASSWORD = "Demo@123"
DEMO_USERS = [("manager", "Priya Sen", "Mall Manager", _SEG("Malls")),
              ("bpmanager", "Neha Gupta", "Mall Manager", _SEG("Business Parks")),
              ("resmanager", "Sourav Bose", "Mall Manager", _SEG("Residentials")),
              ("osmanager", "Anita Pal", "Mall Manager", _SEG("Outsource")),
              ("security", "Rakesh Das", "Security & Parking Supervisor", _SEG("Malls")[:2]),
              ("engineer", "Arjun Roy", "Facility Engineer", ["RVM", "EBP", "LVR", "HOS"]),
              ("compliance", "Compliance Team", "Management Viewer", [c for c, *_ in DEMO_PROJECTS]),
              ("viewer", "Head Office", "Management Viewer", [c for c, *_ in DEMO_PROJECTS])]
SEGMENT_MANAGER = {"Malls": "manager", "Business Parks": "bpmanager", "Residentials": "resmanager", "Outsource": "osmanager"}

# (equipment item, units scheduled, frequency, old schedule name (unused - jobs are named "<Frequency> PPM" and the
#  schedule Title holds a made-up actual asset name), checklist, AMC vendor)
PPM_PLAN = [
    ("DG", 2, "weekly", "Weekly DG check",
     "Check fuel & lube oil level\nCheck battery voltage\nNo-load trial run 15 min", "Cummins Sales & Service"),
    ("Chiller", 2, "monthly", "Monthly chiller PPM",
     "Check refrigerant pressure\nClean condenser tubes\nRecord amps & temperatures", "Blue Star AMC"),
    ("Elevator / Escalator", 2, "monthly", "Monthly lift AMC visit",
     "Safety gear test\nDoor operation check\nLubrication", "Otis Elevator Co."),
    ("Hydrant Pump Main", 1, "monthly", "Monthly fire pump test",
     "Auto-start test\nPressure switch check", "SafeGuard Fire Systems"),
    ("Cooling Tower", 1, "quarterly", "Quarterly cooling tower service",
     "Clean basin & fill\nCheck fan belt\nChemical dosing", ""),
    ("UPS", 1, "quarterly", "Quarterly UPS check", "Battery backup test\nClean filters", ""),
    ("Transformer", 1, "half_yearly", "Half-yearly transformer service",
     "Oil BDV test\nSilica gel check\nIR values", ""),
    ("STP", 1, "yearly", "Annual STP overhaul", "Blower overhaul\nDiffuser cleaning", ""),
]


# --------------------------------------------------------------------------- helpers
def _fy_start(d: date) -> date:
    return date(d.year if d.month >= 4 else d.year - 1, 4, 1)


# --------------------------------------------------------------------------- 1-3: malls, config, users
def _ensure_malls(rng):
    """Create the demo projects that are missing (by code), then give every active project a manpower /
    equipment list if it has none. Returns ([(mall, scale)], notes, codes created)."""
    from .segments import ensure_segments
    notes, made = [], []
    have = {m.code.upper() for m in db_session.scalars(select(Mall))}
    for code, name, city, seg, _ in DEMO_PROJECTS:
        if code not in have:
            db_session.add(Mall(code=code, name=name, city=city, segment=seg, is_active=True))
            made.append(code)
    db_session.flush()
    ensure_segments()   # the segments the demo projects use exist in Masters → Segments
    if made:
        notes.append(f"created {len(made)} demo projects ({', '.join(made)})")
    scale_of = {code: scale for code, _, _, _, scale in DEMO_PROJECTS}
    malls = []
    for mall in db_session.scalars(select(Mall).where(Mall.is_active).order_by(Mall.id)):
        scale = scale_of.get(mall.code, 0.7)
        if (n := _ensure_manpower_list(mall, scale)):
            notes.append(f"{n} manpower posts for {mall.code}")
        if (n := _ensure_equipment_list(mall)):
            notes.append(f"{n} equipment types for {mall.code}")
        malls.append((mall, scale))
    return malls, notes, made


def _ensure_manpower_list(mall, scale=0.7):
    """Give a mall with no manpower configured a typical post list with planned manpower."""
    if db_session.scalar(select(MallPost.id).where(MallPost.mall_id == mall.id).limit(1)):
        return 0
    n = 0
    for p in db_session.scalars(select(ServicePost).where(ServicePost.is_active)).all():
        r = random.Random(f"{mall.code}-post-{p.id}")
        if r.random() < 0.55 + 0.4 * scale:
            db_session.add(MallPost(mall_id=mall.id, post_id=p.id, planned_mp=max(1, round(r.randint(1, 8) * scale))))
            n += 1
    db_session.flush()
    return n


def _ensure_users(malls):
    """Demo users with their projects; an existing demo user gets any demo project it is missing."""
    by_code = {m.code: m for m, _ in malls}
    roles = {r.name: r for r in db_session.scalars(select(Role))}
    created = []
    for uname, full, role, codes in DEMO_USERS:
        mine = [by_code[c] for c in codes if c in by_code]
        u = db_session.scalar(select(User).where(User.username == uname))
        if u is not None:
            u.malls.extend(m for m in mine if m not in u.malls)
            continue
        if role not in roles or not mine:
            continue
        u = User(username=uname, full_name=full, role=roles[role], malls=mine)
        u.set_password(DEMO_PASSWORD)
        db_session.add(u)
        created.append(uname)
    db_session.flush()
    return created


# --------------------------------------------------------------------------- realistic daily figures
NIGHT_SHIFT_SERVICES = ("security", "parking", "mep", "electrical", "technical")  # services that run shift C


def _split(n, weights):
    """Split n people over shifts in proportion to weights (largest remainder: the parts always add up to n)."""
    total = sum(weights) or 1
    raw = [n * w / total for w in weights]
    parts = [int(x) for x in raw]
    for i in sorted(range(len(raw)), key=lambda i: raw[i] - parts[i], reverse=True)[:n - sum(parts)]:
        parts[i] += 1
    return parts


def _manpower_entry(mp, rng):
    """One post's day. Actual MP (deployed that day) is usually the planned MP, now and then one fewer
    or one extra; every person on duty is in a shift or absent, so G + A + B + C + Abs = Actual MP (the save rule)."""
    planned = mp.planned_mp or 0
    r = rng.random()
    actual = max(planned - 1, 0) if planned > 1 and r < 0.08 else planned + 1 if planned and r > 0.96 else planned
    absent = min(actual, rng.choice([1, 1, 1, 2])) if actual and rng.random() < 0.2 else 0
    present = actual - absent
    service = (mp.post.category.name if mp.post is not None and mp.post.category is not None else "").lower()
    if present <= 1:
        g, a, b, c = present, 0, 0, 0
    elif any(k in service for k in NIGHT_SHIFT_SERVICES):
        g, a, b, c = _split(present, [1, 3, 3, 2])   # round-the-clock posts: A / B / C carry most people
    else:
        g, a, b, c = _split(present, [4, 3, 2, 0])   # day services: general shift plus A and B
    return ManpowerEntry(post_id=mp.post_id, planned_mp=planned, actual_mp=actual,
                         shift_g=g, shift_a=a, shift_b=b, shift_c=c, absent=absent)


# --------------------------------------------------------------------------- 4: daily reports
def _existing_dates(model, mall_id, start, end):
    return set(db_session.scalars(select(model.report_date).where(
        model.mall_id == mall_id, model.report_date.between(start, end))))


def _fill_reports(malls, days, rng, admin):
    """days=None: the current month (of yesterday) only; else also the last `days` days."""
    end = today() - timedelta(days=1)
    month_start = end.replace(day=1)  # current month (of yesterday): every day is filled, no gaps
    start = month_start if days is None else min(end - timedelta(days=days), month_start)
    days = (end - start).days
    added = {"footfall": 0, "manpower": 0, "equipment": 0}
    for mall, scale in malls:
        have_ff = _existing_dates(FootfallReport, mall.id, start, end)
        have_mp = _existing_dates(ManpowerReport, mall.id, start, end)
        have_eq = _existing_dates(EquipmentReport, mall.id, start, end)
        mposts = db_session.scalars(select(MallPost).where(MallPost.mall_id == mall.id)).all()
        mequip = db_session.scalars(select(MallEquipment).where(MallEquipment.mall_id == mall.id)).all()
        faults = {}  # item_id -> (count, since, target); runs across all days for continuity
        for i in range(days, -1, -1):
            d = end - timedelta(days=i)
            for me in mequip:
                if me.item_id in faults and d >= faults[me.item_id][2] and rng.random() < 0.5:
                    del faults[me.item_id]
                if me.item_id not in faults and rng.random() < 0.006:
                    faults[me.item_id] = (rng.randint(1, max(1, me.total_nos // 3)), d,
                                          d + timedelta(days=rng.randint(3, 15)))
            # an occasional missed day in older months, like real life - fixed per mall/date so
            # re-runs never fill it. The current month is always complete up to yesterday.
            if d < month_start and random.Random(f"{mall.code}-{d.isoformat()}").random() < 0.06:
                continue
            weekend = d.weekday() >= 5
            if d not in have_ff and mall.has_footfall:  # footfall & parking: malls only
                mall_ff = int(18000 * scale * (1.45 if weekend else 1.0) * rng.uniform(0.85, 1.15))
                tw = int(mall_ff * rng.uniform(0.035, 0.05))
                fw = int(mall_ff * rng.uniform(0.02, 0.032))
                tw_free, fw_free = int(tw * rng.uniform(0.01, 0.04)), int(fw * rng.uniform(0.01, 0.05))
                r = FootfallReport(mall_id=mall.id, report_date=d, mall_ff=mall_ff,
                                   inox_ff=int(mall_ff * rng.uniform(0.07, 0.12)),
                                   tw_nos=tw, tw_collection=(tw - tw_free) * 20, tw_free=tw_free,
                                   fw_nos=fw, fw_collection=(fw - fw_free) * 50, fw_free=fw_free,
                                   anomaly_note="Festival weekend - higher than usual footfall."
                                   if weekend and rng.random() < 0.1 else "")
                r.touch(admin)
                db_session.add(r)
                added["footfall"] += 1
            if d not in have_mp and mposts:
                r = ManpowerReport(mall_id=mall.id, report_date=d)
                for mp in mposts:
                    r.entries.append(_manpower_entry(mp, rng))
                r.touch(admin)
                db_session.add(r)
                added["manpower"] += 1
            if d not in have_eq and mequip:
                r = EquipmentReport(mall_id=mall.id, report_date=d)
                for me in mequip:
                    us, since, target = faults.get(me.item_id, (0, None, None))
                    us = min(us, me.total_nos)
                    r.entries.append(EquipmentEntry(
                        item_id=me.item_id, total_nos=me.total_nos, serviceable=me.total_nos - us,
                        unserviceable=us, us_from=since if us else None, target_date=target if us else None,
                        remarks=rng.choice(["Spare part awaited from vendor.", "AMC vendor informed.",
                                            "Under repair."]) if us else ""))
                r.touch(admin)
                db_session.add(r)
                added["equipment"] += 1
    db_session.flush()
    return added


# --------------------------------------------------------------------------- 5: maintenance
def _ensure_plan_equipment(mall, rng):
    """Make sure the equipment used by the PPM plan is installed at the demo mall."""
    items = {i.name: i for i in db_session.scalars(select(EquipmentItem))}
    links = {l.item_id: l for l in db_session.scalars(select(MallEquipment).where(MallEquipment.mall_id == mall.id))}
    for name, units, *_ in PPM_PLAN:
        item = items.get(name)
        if item is None:
            continue
        link = links.get(item.id)
        if link is None:
            db_session.add(MallEquipment(mall_id=mall.id, item_id=item.id, total_nos=units + rng.randint(0, 2)))
        elif link.total_nos < units:
            link.total_nos = units
    db_session.flush()


def _seed_maintenance(mall, rng, users):
    # Skip only if this mall already has maintenance planned or recorded. An asset register on its
    # own (e.g. made with "Generate from equipment list") is reused, not duplicated.
    has_plan = db_session.scalar(select(PPMSchedule.id).join(Asset, PPMSchedule.asset_id == Asset.id)
                                 .where(Asset.mall_id == mall.id).limit(1))
    has_jobs = db_session.scalar(select(MaintenanceTask.id).where(MaintenanceTask.mall_id == mall.id).limit(1))
    if has_plan or has_jobs:
        return None
    _ensure_plan_equipment(mall, rng)
    t0 = today()

    # Asset register: keep existing assets; add numbered units (DG #1, DG #2 ...) for equipment
    # types that have none yet.
    assets, created = {}, 0
    for a in sorted(db_session.scalars(select(Asset).where(Asset.mall_id == mall.id, Asset.is_active)),
                    key=lambda x: natural_key(x.name)):
        assets.setdefault(a.item.name, []).append(a)
    taken = {a.name for v in assets.values() for a in v}
    for link in db_session.scalars(select(MallEquipment).where(MallEquipment.mall_id == mall.id)):
        item = db_session.get(EquipmentItem, link.item_id)
        if assets.get(item.name):
            continue
        for k in range(1, link.total_nos + 1):
            name = f"{item.name} #{k}"
            if name in taken:
                continue
            a = Asset(mall_id=mall.id, item_id=item.id, name=name)
            db_session.add(a)
            assets.setdefault(item.name, []).append(a)
            created += 1
    db_session.flush()

    who = _maintainers(mall, users)   # people who have the project and may complete PPM jobs
    start = _fy_start(t0 - timedelta(days=150))  # gives several months of history
    yesterday = t0 - timedelta(days=1)
    schedules = done = overdue = 0
    for n, (name, units, freq, title, checklist, vendor) in enumerate(PPM_PLAN):
        for a in assets.get(name, [])[:units]:
            assignee = who[n % len(who)]
            s = PPMSchedule(asset_id=a.id, frequency=freq, title=demo_asset_name(name, f"{mall.id}-{a.name}"),
                            checklist=checklist, vendor=vendor,
                            start_date=start, assigned_user_id=assignee.id, created_by_id=users["admin"].id)
            db_session.add(s)
            db_session.flush()
            schedules += 1
            occ = occurrences(s, start, yesterday)
            for i, (ps, due) in enumerate(occ):
                recent = i >= len(occ) - 2
                if recent and rng.random() < (0.5 if freq == "weekly" else 0.35):
                    overdue += 1  # left open on purpose -> shows red / overdue
                    continue
                done_on = due - timedelta(days=rng.randint(0, max(0, (due - ps).days // 3)))
                result = rng.choices(["ok", "issue_found", "partial"], [0.85, 0.1, 0.05])[0]
                t = MaintenanceTask(
                    mall_id=mall.id, asset_id=a.id, schedule_id=s.id, kind="ppm", frequency=freq,
                    title=s.display_title, period_start=ps, due_date=due, assigned_user_id=assignee.id, status="done",
                    created_by_id=assignee.id, created_by_name=assignee.display_name, done_date=done_on,
                    performed_by=vendor or rng.choice(["Ramesh (MEP)", "Sanjay (MEP)", "In-house MEP team"]),
                    result=result, remarks={"ok": "All parameters normal.",
                                            "issue_found": "Minor leakage noticed; rectification planned.",
                                            "partial": "Pending spare; balance work on next visit."}[result],
                    completed_by_id=assignee.id, completed_by_name=assignee.display_name,
                    completed_at=datetime.combine(done_on, datetime.min.time()) + timedelta(hours=rng.randint(9, 18)))
                db_session.add(t)
                done += 1

    # Breakdowns and extra servicing
    first = lambda item: (assets.get(item) or [a for v in assets.values() for a in v] or [None])[0]  # noqa: E731
    jobs = [("breakdown", first("DG"), "DG not taking load", "DG trips on load transfer; AVR suspected.", "high", 1, None),
            ("breakdown", first("Chiller"), "Chiller high discharge pressure alarm", "", "normal", 3, None),
            ("adhoc", first("DG"), "Load bank test", "Annual load bank test with vendor.", "normal", 6, None),
            ("breakdown", first("Chiller"), "Condenser pump seal leak", "", "critical", -2, "Mechanical seal replaced.")]
    extra = 0
    for kind, asset, title, desc, prio, offset, fixed in jobs:
        if asset is None:
            continue
        due = t0 + timedelta(days=offset)
        raiser = who[0]
        t = MaintenanceTask(mall_id=mall.id, asset_id=asset.id, kind=kind, title=title, description=desc,
                            priority=prio, period_start=due if kind == "adhoc" else min(t0, due) - timedelta(days=1),
                            due_date=due, created_by_id=raiser.id, created_by_name=raiser.display_name)
        if fixed:
            t.status, t.done_date, t.performed_by, t.result, t.remarks = "done", due, "Kirloskar Pumps", "ok", fixed
            t.completed_by_id, t.completed_by_name = raiser.id, raiser.display_name
            t.completed_at = datetime.combine(due, datetime.min.time()) + timedelta(hours=15)
        db_session.add(t)
        extra += 1
    db_session.flush()
    return {"assets": created, "assets_reused": sum(len(v) for v in assets.values()) - created, "schedules": schedules,
            "done": done, "overdue": overdue, "other_jobs": extra}


# --------------------------------------------------------------------------- 6: complete PPM plan
# Frequency per equipment type (None = "No PPM"); anything not listed uses its system's default.
PPM_FREQ = {
    "DG": "weekly", "VCB": "yearly", "Battery Charger": "quarterly", "Transformer": "half_yearly",
    "UPS": "quarterly", "LT Panel": "quarterly", "Elevator / Escalator": "monthly", "Earth Pit & L. Arrester": "half_yearly",
    "Chiller": "monthly", "Cooling Tower": "quarterly", "Pumps": "monthly", "AHU": "monthly",
    "Ventilation Exhaust": "quarterly", "HRW": "quarterly", "VRF Unit": "quarterly", "DX Unit": "quarterly",
    "Hydrant Pump Main": "monthly", "Sprinkler Pump Main": "monthly", "Standby Pump DG/Elec": "monthly",
    "Hydrant Jockey Pump": "monthly", "Sprinkler Jockey Pump": "monthly", "Booster Pump": "quarterly",
    "Hydrant System": "quarterly", "Detection Panel": "monthly", "Smoke Detector": "half_yearly",
    "Heat Detector": "half_yearly", "Extinguisher ABC": "quarterly", "Extinguisher AFFF": "quarterly",
    "Extinguisher CO2": "quarterly", "Sprinklers": "yearly", "Fire Tank Storage": "half_yearly", "Gas Bank": "half_yearly",
    "Municipal Supply": None, "Borewell / Submersible": "quarterly", "WTP": "monthly", "RO": "monthly", "STP": "monthly",
    "Water Supply Pump": "monthly", "Sump / D Water Pump": "quarterly", "Fountain / Waterbody Pump": "quarterly",
    "CCTV": "quarterly", "NVR/DVR (30 days record)": "quarterly", "PA System": "half_yearly", "DFMD": "quarterly",
    "HHMD": "quarterly", "UVSM": "quarterly", "Walkie Talkie": None, "Dragon Light Torch": None,
    "Parking / Mcarpark System": "quarterly", "Scrubbing Machine": "quarterly", "Vacuum Cleaner": "quarterly",
    "Jet Pressure Machine": "quarterly", "Sweeping Machine": "quarterly", "Lawn Mower": "half_yearly",
    "Grass Cutting Machine": "half_yearly", "Spraygun Machine": "half_yearly",
}
SYSTEM_FREQ = {"Electrical": "quarterly", "HVAC": "monthly", "Fire Safety": "quarterly", "PHE": "quarterly",
               "Security": "quarterly", "Housekeeping": "quarterly", "Landscaping": "half_yearly"}
SYSTEM_CHECKLIST = {
    "Electrical": "Visual inspection & cleaning\nTighten terminations\nIR / earth values\nRecord readings",
    "HVAC": "Clean filters & coils\nCheck belts, bearings & vibration\nRecord pressures / temperatures",
    "Fire Safety": "Functional test\nCheck pressure / charge\nUpdate maintenance tag",
    "PHE": "Check pump operation & leakage\nClean strainers\nRecord flow / pressure",
}
DEFAULT_CHECKLIST = "Visual inspection\nCleaning\nFunctional check\nRecord observations"


def _ensure_equipment_list(mall):
    """Give a mall with no equipment configured a typical equipment list (needed for its assets)."""
    if db_session.scalar(select(MallEquipment.id).where(MallEquipment.mall_id == mall.id).limit(1)):
        return 0
    n = 0
    for it in db_session.scalars(select(EquipmentItem).where(EquipmentItem.is_active)).all():
        if random.Random(f"{mall.code}-{it.id}").random() < 0.8:
            db_session.add(MallEquipment(mall_id=mall.id, item_id=it.id,
                                         total_nos=random.Random(f"{mall.code}#{it.id}").randint(1, 6)))
            n += 1
    db_session.flush()
    return n


def _maintainers(mall, users):
    pool = [u for u in users.values() if u and u.is_active and u.can_access_mall(mall.id) and u.has("maintenance.complete")]
    pool.sort(key=lambda u: (u.is_admin, u.id))  # site people first, administrators as fallback
    if pool:
        return pool
    admins = [u for u in users.values() if u and u.is_active and u.is_admin and u.can_access_mall(mall.id)]
    return admins[:1] or [users["admin"]]  # only people who have the mall (everyone sees only assigned malls)


def _complete_ppm(mall, rng, users, leave_open=0):
    """Fill everything the current financial year's PPM plan is missing for one mall. leave_open: up to this
    many jobs due in the last 10 days are left undone, so they show as overdue (like real life)."""
    t0 = today()
    fy = fy_of(t0)
    fs, fe = fy_bounds(fy)
    yesterday = t0 - timedelta(days=1)
    out = {"config": 0, "assets": 0, "schedules": 0, "no_ppm": 0, "planned": 0, "done": 0, "overdue": 0, "submitted": False}

    out["config"] = _ensure_equipment_list(mall)
    links = db_session.scalars(select(MallEquipment).where(MallEquipment.mall_id == mall.id)).all()

    # assets: one per installed unit
    assets = db_session.scalars(select(Asset).where(Asset.mall_id == mall.id)).unique().all()
    names = {a.name for a in assets}
    for link in links:
        item = db_session.get(EquipmentItem, link.item_id)
        if not item.is_active:
            continue
        have = sum(1 for a in assets if a.item_id == item.id and a.is_active)
        k = 0
        while have < link.total_nos:
            k += 1
            name = f"{item.name} #{k}"
            if name in names:
                continue
            a = Asset(mall_id=mall.id, item_id=item.id, item=item, name=name)
            db_session.add(a)
            assets.append(a)
            names.add(name)
            have += 1
            out["assets"] += 1
    db_session.flush()

    # a schedule (or "No PPM") for every active asset
    who = _maintainers(mall, users)
    scheds = db_session.scalars(select(PPMSchedule).join(Asset, PPMSchedule.asset_id == Asset.id).where(
        Asset.mall_id == mall.id, PPMSchedule.is_active)).unique().all()
    covered = {sc.asset_id for sc in scheds if sc.start_date <= fe and not (sc.end_date and sc.end_date < fs)}
    by_cat = {}
    for a in sorted((a for a in assets if a.is_active), key=lambda x: natural_key(x.name)):
        if a.no_ppm or a.id in covered:
            continue
        cat = a.item.category.name
        freq = PPM_FREQ[a.item.name] if a.item.name in PPM_FREQ else SYSTEM_FREQ.get(cat, "quarterly")
        if freq is None:
            a.no_ppm = True
            out["no_ppm"] += 1
            continue
        assignee = who[by_cat.setdefault(cat, len(by_cat)) % len(who)]
        sc = PPMSchedule(asset_id=a.id, frequency=freq, title=demo_asset_name(a.item.name, f"{mall.id}-{a.name}"),
                         checklist=SYSTEM_CHECKLIST.get(cat, DEFAULT_CHECKLIST), vendor="", start_date=fs,
                         assigned_user_id=assignee.id, created_by_id=users["admin"].id, is_active=True)
        db_session.add(sc)
        scheds.append(sc)
        out["schedules"] += 1
    db_session.flush()

    # system default assignees (used by the planner for new rows)
    have_def = {d.category_id for d in db_session.scalars(select(PPMCategoryDefault).where(PPMCategoryDefault.mall_id == mall.id))}
    for cat_id in sorted({a.item.category_id for a in assets}):
        if cat_id not in have_def:
            db_session.add(PPMCategoryDefault(mall_id=mall.id, category_id=cat_id, assigned_user_id=who[cat_id % len(who)].id))

    # one planned week in every period of the year (staggered so the work is spread out)
    weeks = fy_weeks(fy)
    plans = load_plans([sc.id for sc in scheds])
    for sc in scheds:
        if sc.frequency == "weekly" or fy in plans.get(sc.id, {}) or sc.start_date > fe:
            continue
        for pi, (ps, pe) in enumerate(fy_periods(sc.frequency, fy)):
            if pe < sc.start_date:
                continue
            cand = [d for _, d, _ in weeks if ps <= d <= pe]
            db_session.add(PPMPlanWeek(schedule_id=sc.id, fy=fy, plan_date=cand[(sc.asset_id * 7 + pi * 3) % len(cand)]))
        out["planned"] += 1
    db_session.flush()

    # every job due up to yesterday completed (no photos - they are optional), unless already recorded
    plans = load_plans([sc.id for sc in scheds])
    freq_of = {sc.id: sc.frequency for sc in scheds}
    closed = {(sid, period_of(freq_of[sid], ps or d)[0]) for sid, ps, d in db_session.execute(
        select(MaintenanceTask.schedule_id, MaintenanceTask.period_start, MaintenanceTask.due_date).where(
            MaintenanceTask.mall_id == mall.id, MaintenanceTask.schedule_id.is_not(None),
            MaintenanceTask.due_date.between(fs - timedelta(days=7), fe + timedelta(days=7)))) if sid in freq_of}
    by_id = {u.id: u for u in users.values() if u}
    left_open = 0
    for sc in scheds:
        if not yesterday >= fs:
            break
        assignee = by_id.get(sc.assigned_user_id)
        if assignee is None or not assignee.can_access_mall(mall.id):  # only people who have the mall
            assignee = who[sc.asset_id % len(who)]
        for ps, due in occurrences(sc, fs, yesterday, plans):
            key = (sc.id, period_of(sc.frequency, ps)[0])
            if key in closed:
                continue
            if (left_open < leave_open and due >= yesterday - timedelta(days=10)
                    and random.Random(f"open-{sc.id}-{due}").random() < 0.15):
                left_open += 1
                out["overdue"] = left_open
                continue  # not done yet -> overdue
            closed.add(key)
            span = max(0, min((due - ps).days, (yesterday - ps).days))
            done_on = ps + timedelta(days=random.Random(f"{sc.id}-{due}").randint(0, span))
            t = MaintenanceTask(
                mall_id=mall.id, asset_id=sc.asset_id, schedule_id=sc.id, kind="ppm", frequency=sc.frequency,
                title=sc.display_title, period_start=ps, due_date=due, assigned_user_id=assignee.id, status="done",
                created_by_id=assignee.id, created_by_name=assignee.display_name, done_date=done_on,
                performed_by=rng.choice(["In-house MEP team", "Ramesh (MEP)", "Sanjay (MEP)", "AMC vendor"]),
                result=(res := rng.choices(["ok", "issue_found", "partial"], [0.9, 0.07, 0.03])[0]),
                remarks={"ok": "All parameters normal.", "issue_found": "Minor issue found; rectification planned.",
                         "partial": "Spare awaited; balance work on next visit."}[res], completed_by_id=assignee.id,
                completed_by_name=assignee.display_name,
                completed_at=datetime.combine(done_on, datetime.min.time()) + timedelta(hours=rng.randint(9, 18)))
            db_session.add(t)
            out["done"] += 1
    db_session.flush()

    # submit the plan once it is complete
    if completeness(mall.id, fy)["complete"]:
        st = status_row(mall.id, fy, create=True)
        if not st.submitted_at:
            st.submitted_at = min(utcnow(), datetime(fy, 3, 28, 11, 0))
            st.submitted_by_id, st.submitted_by_name = users["admin"].id, users["admin"].display_name
            out["submitted"] = True
    out["complete"] = completeness(mall.id, fy)
    return out


# --------------------------------------------------------------------------- entry point
def seed_demo(days=None, seed=7, ppm_skip=()):
    rng = random.Random(seed)
    seed_basics()
    admins = db_session.scalars(select(User).join(Role, User.role_id == Role.id)
                                .where(Role.is_admin, User.is_active).order_by(User.id)).unique().all()
    admin = admins[0] if admins else None
    malls, config_notes, made = _ensure_malls(rng)
    demo_codes = {c for c, *_ in DEMO_PROJECTS}
    for a_ in admins:  # demo projects go to every administrator (everyone sees only assigned projects)
        a_.malls.extend(m for m, _ in malls if m.code in demo_codes and m not in a_.malls)
    db_session.flush()
    new_users = _ensure_users(malls)
    reports = _fill_reports(malls, days, rng, admin)
    db_session.commit()

    users = {u.username: u for u in db_session.scalars(select(User)).unique()}
    users["admin"] = admin
    maint, plan = {}, {}
    skip = {c.strip().upper() for c in ppm_skip if c and c.strip()}
    for mall in db_session.scalars(select(Mall).where(Mall.is_active).order_by(Mall.id)).all():
        if mall.code.upper() in skip:
            continue
        configured = _ensure_equipment_list(mall)
        maint[mall.code] = _seed_maintenance(mall, rng, users)
        plan[mall.code] = _complete_ppm(mall, rng, users)
        plan[mall.code]["config"] += configured
        db_session.commit()
    compliance = _seed_compliance([m for m, _ in malls if m.code in demo_codes], users, rng)
    db_session.commit()

    print("Demo data (only missing data is added):")
    print("  malls / configuration :", ", ".join(config_notes) if config_notes else "already present")
    print("  demo users            :", ", ".join(new_users) + f" (password {DEMO_PASSWORD})" if new_users else "already present")
    total = sum(reports.values())
    print("  daily reports added   :", f"{reports['footfall']} footfall, {reports['manpower']} manpower, "
          f"{reports['equipment']} equipment" if total else "none missing")
    for code, r in maint.items():
        print(f"  maintenance {code:<10}:", "already has PPM schedules / jobs - skipped" if r is None else
              f"{r['assets']} assets added ({r['assets_reused']} existing reused), {r['schedules']} PPM schedules, {r['done']} completed services, "
              f"{r['other_jobs']} breakdown / extra-servicing jobs")
    fy = fy_of(today())
    for code, r in plan.items():
        c = r["complete"]
        added = [f"{r['config']} equipment types" if r["config"] else "", f"{r['assets']} assets" if r["assets"] else "",
                 f"{r['schedules']} schedules" if r["schedules"] else "", f"{r['no_ppm']} marked No PPM" if r["no_ppm"] else "",
                 f"{r['planned']} schedules planned" if r["planned"] else "", f"{r['done']} past jobs completed" if r["done"] else ""]
        added = ", ".join(a for a in added if a) or "nothing missing"
        state = "complete" + (" and submitted" if r["submitted"] else "") if c["complete"] else f"{len(c['missing'])} item(s) still missing"
        print(f"  PPM plan FY {fy}-{str(fy + 1)[-2:]} {code:<6}: {added} -> {state}")
    if skip:
        print(f"  PPM plan skipped for  : {', '.join(sorted(skip))}")
    print("  legal compliance      :", (f"{compliance['records']} records for {compliance['projects']} project(s), "
                                       f"{compliance['requirements']} requirements and {compliance['companies']} companies added")
          if compliance["projects"] else "already present")
    return {"reports": reports, "maintenance": maint, "plan": plan, "compliance": compliance}


# --------------------------------------------------------------------------- 7: legal compliance
DEMO_COMPANIES = [("Eastline Realty Pvt Ltd", "ERPL"), ("Northbank Developers Ltd", "NDL"), ("Greenfield Estates Ltd", "GEL")]
COMPANY_OF_SEGMENT = {"Malls": 0, "Business Parks": 1, "Residentials": 2, "Outsource": 1}
# category -> [(licence, authority, rules / act, validity, years, segments (None = all), how many: int | "lifts" | "escalators")]
DEMO_REQUIREMENTS = [
    ("Building clearances", [
        ("Building plan sanction", "Municipal Corporation", "Municipal Building Rules", "one_time", None, None, 1),
        ("Occupancy certificate", "Municipal Corporation", "Municipal Building Rules", "one_time", None, None, 1),
        ("Structural stability certificate", "Chartered structural engineer", "National Building Code", "years", 5, None, 1)]),
    ("Fire", [
        ("Fire licence", "Fire & Emergency Services", "Fire Services Act", "years", 3, None, 1),
        ("Fire safety audit", "Fire & Emergency Services", "Fire Services Act", "years", 1, None, 1)]),
    ("Lifts & escalators", [
        ("Lift licence", "Lift Inspectorate", "Lifts and Escalators Act", "years", 1, None, "lifts"),
        ("Escalator licence", "Lift Inspectorate", "Lifts and Escalators Act", "years", 1, ("Malls",), "escalators")]),
    ("Electrical & DG", [
        ("DG set installation approval", "Electrical Inspectorate", "CEA (Safety) Regulations", "one_time", None, None, 1),
        ("Electrical installation inspection", "Electrical Inspectorate", "CEA (Safety) Regulations", "years", 1, None, 1)]),
    ("Pollution control", [
        ("Consent to operate", "State Pollution Control Board", "Air and Water Acts", "years", 5, None, 1),
        ("Hazardous waste authorisation", "State Pollution Control Board", "Hazardous Waste Rules", "years", 5, ("Malls", "Business Parks"), 1)]),
    ("Insurance", [
        ("Property all-risk insurance", "Insurance company", "", "years", 1, None, 1),
        ("Public liability insurance", "Insurance company", "Public Liability Insurance Act", "years", 1, None, 1)]),
    ("Labour", [
        ("Contract labour registration", "Labour Department", "Contract Labour (R&A) Act", "one_time", None, None, 1),
        ("Shop & establishment registration", "Labour Department", "Shops & Establishments Act", "years", 5, ("Malls", "Business Parks", "Outsource"), 1)]),
    ("Trade licence", [
        ("Trade licence", "Municipal Corporation", "Municipal Act", "years", 1, None, 1)]),
]


def _plus_years(d, n):
    try:
        return d.replace(year=d.year + n)
    except ValueError:  # 29 Feb
        return d.replace(year=d.year + n, day=28)


def _seed_compliance(projects, users, rng):
    """Masters (companies, categories, requirements), an escalation matrix and a register per demo project
    that has no compliance records yet."""
    from .compliance import reminder_plan, settings
    from .models import (Company, ComplianceCategory, ComplianceContact, ComplianceItem, ComplianceReminder,
                         ComplianceRequirement, ComplianceRoute, ComplianceTerm)
    out = {"projects": 0, "records": 0, "requirements": 0, "companies": 0}
    st = settings()
    t0 = today()
    companies = {c.code: c for c in db_session.scalars(select(Company))}
    comp = []
    for name, code in DEMO_COMPANIES:
        c = companies.get(code) or db_session.scalar(select(Company).where(Company.name == name))
        if c is None:
            c = Company(name=name, code=code, sort_order=len(companies) + len(comp))
            db_session.add(c)
            out["companies"] += 1
        comp.append(c)
    cats = {c.name: c for c in db_session.scalars(select(ComplianceCategory))}
    reqs = {}
    for k, (cname, items) in enumerate(DEMO_REQUIREMENTS):
        cat = cats.get(cname)
        if cat is None:
            cat = cats[cname] = ComplianceCategory(name=cname, sort_order=k + 1)
            db_session.add(cat)
            db_session.flush()
        have = {r.name: r for r in db_session.scalars(select(ComplianceRequirement).where(ComplianceRequirement.category_id == cat.id))}
        for j, (rname, auth, act, val, n, _, _) in enumerate(items):
            r = have.get(rname)
            if r is None:
                r = ComplianceRequirement(category_id=cat.id, category=cat, name=rname, authority=auth, act=act,
                                          validity=val, validity_n=n, sort_order=k * 10 + j)
                db_session.add(r)
                out["requirements"] += 1
            reqs[rname] = r
    db_session.flush()

    for idx, mall in enumerate(projects):
        if db_session.scalar(select(ComplianceItem.id).where(ComplianceItem.mall_id == mall.id).limit(1)):
            continue
        seg = mall.segment or "Malls"
        here = lambda un: users.get(un) if users.get(un) and users[un].can_access_mall(mall.id) else None  # noqa: E731
        # escalation matrix (only if the project has none yet)
        if not db_session.scalar(select(ComplianceContact.id).where(ComplianceContact.mall_id == mall.id).limit(1)):
            for level, uname in ((1, SEGMENT_MANAGER.get(seg)), (2, "compliance"), (3, "viewer"), (4, "admin")):
                u = here(uname) if uname else None
                if u:
                    db_session.add(ComplianceContact(mall_id=mall.id, level=level, category_id=None, user_id=u.id))
            if here("engineer"):  # the engineer handles fire & lifts at the projects they have
                for cname in ("Fire", "Lifts & escalators"):
                    db_session.add(ComplianceContact(mall_id=mall.id, level=2, category_id=cats[cname].id, user_id=here("engineer").id))
            db_session.add(ComplianceRoute(mall_id=mall.id, category_id=None, updated_by="l2" if idx % 3 == 2 else "both"))
        r_ = random.Random(f"compliance-{mall.code}")
        company = comp[COMPANY_OF_SEGMENT.get(seg, 0)]
        scale = next((sc for c, *_, sc in DEMO_PROJECTS if c == mall.code), 0.6)
        made = []
        for cname, items in DEMO_REQUIREMENTS:
            for rname, auth, act, val, n, segs, count in items:
                if segs and seg not in segs:
                    continue
                req = reqs[rname]
                if count == "lifts":
                    count, loc = max(2, round(6 * scale)), "Lift"
                elif count == "escalators":
                    count, loc = max(2, round(4 * scale)), "Escalator"
                else:
                    loc = ""
                for k in range(count):
                    it = ComplianceItem(mall_id=mall.id, company_id=company.id, category_id=req.category_id,
                                        requirement_id=req.id, particulars=rname, location=f"{loc} {k + 1}" if loc else "",
                                        authority=auth, act=act, validity=val, validity_n=n,
                                        created_by_name="Demo data", updated_by_name="Demo data")
                    abbr = "".join(w[0] for w in rname.split() if w[0].isalpha()).upper()[:4]
                    number = f"{mall.code}/{abbr}/{r_.randint(1000, 9999)}"
                    if seg == "Outsource" and rname == "Occupancy certificate":
                        it.stage, it.remarks = "not_applicable", "Client premises – the certificate is held by the property owner."
                    elif val == "one_time":
                        it.stage, it.licence_no = "obtained", number
                        it.issue_date = t0 - timedelta(days=r_.randint(400, 3000))
                    else:
                        x = r_.random()
                        it.licence_no = number
                        if x < 0.05:
                            it.stage, exp = "obtained", t0 - timedelta(days=r_.randint(3, 40))           # expired
                        elif x < 0.08:
                            exp = t0 - timedelta(days=r_.randint(1, 20))                                 # applied, ran out
                            it.stage, it.applied_on = "applied", exp - timedelta(days=r_.randint(10, 30))
                            it.application_ref = f"APP/{r_.randint(10000, 99999)}"
                        elif x < 0.13:
                            exp = t0 + timedelta(days=r_.randint(5, 40))                                 # applied in time
                            it.stage, it.applied_on = "applied", t0 - timedelta(days=r_.randint(2, 25))
                            it.application_ref = f"APP/{r_.randint(10000, 99999)}"
                        elif x < 0.25:
                            it.stage, exp = "obtained", t0 + timedelta(days=r_.randint(0, 45))           # due for renewal
                        elif x < 0.28:
                            it.stage, exp, it.licence_no = "not_obtained", None, ""                     # not obtained
                            it.remarks = "Application documents being compiled."
                        else:
                            it.stage, exp = "obtained", t0 + timedelta(days=r_.randint(46, max(60, n * 365)))
                        it.expiry_date = exp
                        if exp:
                            it.issue_date = _plus_years(exp, -n) + timedelta(days=1)
                            if r_.random() < 0.5:  # renewed before: the earlier licence is in the history
                                it.terms.append(ComplianceTerm(licence_no=f"{number}-OLD", issue_date=_plus_years(it.issue_date, -n),
                                                               expiry_date=it.issue_date - timedelta(days=1),
                                                               renewed_by_name="Demo data"))
                    made.append(it)
        db_session.add_all(made)
        db_session.flush()
        for it in made:  # reminders whose day has come are logged as skipped (no burst of emails)
            for p in reminder_plan(it, st, t0):
                if p["fire"] <= t0:
                    db_session.add(ComplianceReminder(item_id=it.id, level=p["level"], rule_key=p["key"],
                                                      term_end=it.expiry_date, fire_date=p["fire"], status="skipped"))
        out["projects"] += 1
        out["records"] += len(made)
        db_session.commit()
    db_session.commit()
    return out


# =========================================================================== reset: fresh, correct entries
# `python manage.py reset-demo` - keeps malls, masters, mall configuration (posts / MP, equipment), assets,
# PPM schedules & plans, users and roles; deletes every entry and creates them again so they follow the
# app's rules: G + A + B + C + Abs = MP for every post, S + U/S = Total No's, free vehicles <= vehicles.

# Rough size of each project (footfall); others are sized from their planned manpower.
MALL_SCALE = {"CCSL": 1.0, "CCNT": 0.75, "CCSG": 0.7, "CCPT": 0.65, "CCHD": 0.45,
              "CCM": 1.0, "RSM": 0.7, "GLX": 0.45, **{c: sc for c, *_, sc in DEMO_PROJECTS}}
DAY_FACTOR = [0.88, 0.85, 0.9, 0.93, 1.08, 1.38, 1.47]  # Mon .. Sun

def _people(mall, users):
    """Active users who have this mall."""
    return [u for u in users if u.is_active and u.can_access_mall(mall.id)]


def _entered_by(mall, form, users, fallback):
    """Who saved a form at a mall: someone there who may enter it (site staff first, then an administrator),
    else anyone who has the mall - never someone without access to it."""
    here = _people(mall, users)
    ok = sorted((u for u in here if u.can(form, "edit")), key=lambda u: (u.is_admin, u.id))
    return (ok or sorted(here, key=lambda u: (not u.is_admin, u.id)) or [fallback])[0]


def _mall_scale(mall, mposts):
    if mall.code in MALL_SCALE:
        return MALL_SCALE[mall.code]
    return max(0.35, min(1.1, sum(p.planned_mp for p in mposts) / 160))


def _footfall_report(mall, d, scale, rng):
    mall_ff = int(26000 * scale * DAY_FACTOR[d.weekday()] * rng.uniform(0.9, 1.1))
    tw, fw = int(mall_ff * rng.uniform(0.03, 0.045)), int(mall_ff * rng.uniform(0.018, 0.028))
    tw_free, fw_free = int(tw * rng.uniform(0.01, 0.04)), int(fw * rng.uniform(0.01, 0.05))  # free <= vehicles
    note = ""
    if d.weekday() >= 5 and rng.random() < 0.12:
        note = rng.choice(["Weekend promotion at the atrium - higher than usual footfall.",
                           "Movie release weekend - INOX footfall up.", "Live music event in the evening."])
    elif rng.random() < 0.03:
        note = rng.choice(["Heavy rain in the evening - footfall lower.",
                           "Parking boom barrier down for 2 hours; manual tickets issued."])
    return FootfallReport(mall_id=mall.id, report_date=d, mall_ff=mall_ff, inox_ff=int(mall_ff * rng.uniform(0.07, 0.11)),
                          tw_nos=tw, tw_collection=(tw - tw_free) * 20, tw_free=tw_free,
                          fw_nos=fw, fw_collection=(fw - fw_free) * 50, fw_free=fw_free, anomaly_note=note)


def _gap_plan(malls, t0, start):
    """A few recent days per mall left not filled or half filled (for the calendar colours and entry alerts):
    {(mall_id, date, form): "missed" | "half"}. All are 3-8 days ago, so already past the alert delay."""
    plan = {}
    for i, mall in enumerate(malls):
        picks = []
        if i % 2 == 0 and mall.has_footfall:
            picks.append((3 + i % 4, "footfall", "missed"))
        if i % 2 == 1:
            picks.append((4 + i % 3, "manpower", "half"))
        if i == 0:
            picks.append((6, "manpower", "missed"))
        if i % 3 == 0:
            picks.append((5, "equipment", "half"))
        if i % 3 == 1:
            picks.append((7, "equipment", "missed"))
        for back, form, kind in picks:
            d = t0 - timedelta(days=back)
            if d >= start:
                plan[(mall.id, d, form)] = kind
    return plan


def _daily_reports(mall, start, end, rng, users, admin, gaps):
    mposts = db_session.scalars(select(MallPost).join(ServicePost, MallPost.post_id == ServicePost.id)
                                .where(MallPost.mall_id == mall.id, ServicePost.is_active)).all()
    mequip = db_session.scalars(select(MallEquipment).join(EquipmentItem, MallEquipment.item_id == EquipmentItem.id)
                                .where(MallEquipment.mall_id == mall.id, EquipmentItem.is_active)).all()
    scale = _mall_scale(mall, mposts)
    who = {f: _entered_by(mall, f, users, admin) for f in ("footfall", "manpower", "equipment")}
    added = {"footfall": 0, "manpower": 0, "equipment": 0, "missed": 0, "half": 0}
    faults = {}  # item_id -> (count, since, target): breakdowns that last several days
    d = start - timedelta(days=20)  # warm up, so the first days already have some breakdowns running
    while d <= end:
        for me in mequip:
            if me.item_id in faults and d >= faults[me.item_id][2] and rng.random() < 0.5:
                del faults[me.item_id]
            if me.item_id not in faults and me.total_nos and rng.random() < 0.007:
                faults[me.item_id] = (rng.randint(1, max(1, me.total_nos // 3)), d, d + timedelta(days=rng.randint(3, 15)))
        if d < start:
            d += timedelta(days=1)
            continue
        gap = {f: gaps.get((mall.id, d, f)) for f in ("footfall", "manpower", "equipment")}
        if gap["footfall"] != "missed" and mall.has_footfall:  # footfall & parking: malls only
            r = _footfall_report(mall, d, scale, rng)
            r.touch(who["footfall"])
            db_session.add(r)
            added["footfall"] += 1
        if mposts and gap["manpower"] != "missed":
            r = ManpowerReport(mall_id=mall.id, report_date=d)
            rows = mposts
            if gap["manpower"] == "half":  # saved, but some posts have no figures yet
                rows = [p for k, p in enumerate(mposts) if k % 6 != 2]
                added["half"] += 1
            for mp in rows:
                r.entries.append(_manpower_entry(mp, rng))
            r.touch(who["manpower"])
            db_session.add(r)
            added["manpower"] += 1
        if mequip and gap["equipment"] != "missed":
            r = EquipmentReport(mall_id=mall.id, report_date=d)
            items = mequip
            if gap["equipment"] == "half":
                items = [m for k, m in enumerate(mequip) if k % 7 != 3]
                added["half"] += 1
            for me in items:
                us, since, target = faults.get(me.item_id, (0, None, None))
                us = min(us, me.total_nos)
                r.entries.append(EquipmentEntry(  # S + U/S = Total No's
                    item_id=me.item_id, total_nos=me.total_nos, serviceable=me.total_nos - us, unserviceable=us,
                    us_from=since if us else None, target_date=target if us else None,
                    remarks=rng.choice(["Spare part awaited from vendor.", "AMC vendor informed; visit scheduled.",
                                        "Under repair by in-house team."]) if us else ""))
            r.touch(who["equipment"])
            db_session.add(r)
            added["equipment"] += 1
        added["missed"] += sum(1 for v in gap.values() if v == "missed")
        d += timedelta(days=1)
    db_session.flush()
    return added


def _extra_jobs(mall, rng, users, t0):
    """Breakdowns and extra servicing at a mall: some open, one overdue, one fixed."""
    who = _maintainers(mall, users)
    assets = db_session.scalars(select(Asset).where(Asset.mall_id == mall.id, Asset.is_active)).unique().all()
    by_item = {}
    for a in sorted(assets, key=lambda x: natural_key(x.name)):
        by_item.setdefault(a.item.name, []).append(a)

    def pick(*names):
        return next((by_item[n][0] for n in names if by_item.get(n)), assets[0] if assets else None)

    jobs = [("breakdown", pick("DG"), "DG not taking load", "DG trips on load transfer; AVR suspected.", "high", 1, None),
            ("breakdown", pick("Chiller", "AHU"), "High discharge pressure alarm", "Alarm at 3 pm; unit isolated.", "normal", 3, None),
            ("breakdown", pick("Elevator / Escalator"), "Escalator stopped - step chain noise", "", "high", -2, None),
            ("adhoc", pick("DG"), "Annual load bank test", "Load bank test with the AMC vendor.", "normal", 6, None),
            ("breakdown", pick("Pumps", "Water Supply Pump", "Hydrant Pump Main"), "Pump mechanical seal leak", "",
             "critical", -4, "Mechanical seal replaced; pump tested OK.")]
    n = 0
    for kind, asset, title, desc, prio, offset, fixed in jobs:
        if asset is None:
            continue
        due = t0 + timedelta(days=offset)
        raiser = who[n % len(who)]
        t = MaintenanceTask(mall_id=mall.id, asset_id=asset.id, kind=kind, title=title, description=desc, priority=prio,
                            period_start=due if kind == "adhoc" else min(t0, due) - timedelta(days=1), due_date=due,
                            assigned_user_id=raiser.id, created_by_id=raiser.id, created_by_name=raiser.display_name)
        if fixed:
            t.status, t.done_date, t.performed_by, t.result, t.remarks = "done", due, "In-house MEP team", "ok", fixed
            t.completed_by_id, t.completed_by_name = raiser.id, raiser.display_name
            t.completed_at = datetime.combine(due, datetime.min.time()) + timedelta(hours=15)
        db_session.add(t)
        n += 1
    db_session.flush()
    return n


def _wipe_entries():
    """Delete every entry (keeps malls, masters, configuration, assets, PPM schedules & plans, users, roles)."""
    from sqlalchemy import delete

    from .routes.system import _delete_reports
    counts = _delete_reports()  # daily reports and maintenance jobs (with their photo files)
    # the legal compliance register is real data - a demo reset leaves it alone
    counts["notifications"] = db_session.execute(delete(Notification)).rowcount
    db_session.flush()
    return counts


def reset_demo(days=30, seed=11, ppm_skip=("CCPT",), gaps=True):
    """Delete all entries and create correct demo entries for every active mall (see the note above)."""
    from .audit import audit
    rng = random.Random(seed)
    seed_basics()
    t0 = today()
    end = t0 - timedelta(days=1)
    start = end - timedelta(days=max(1, days) - 1)
    deleted = _wipe_entries()

    all_users = db_session.scalars(select(User).where(User.is_active)).unique().all()
    admins = sorted((u for u in all_users if u.is_admin), key=lambda u: (-len(u.malls), u.id))
    admin = admins[0] if admins else all_users[0]
    malls = db_session.scalars(select(Mall).where(Mall.is_active).order_by(Mall.id)).all()
    gap_plan = _gap_plan(malls, t0, start) if gaps else {}

    reports = {"footfall": 0, "manpower": 0, "equipment": 0, "missed": 0, "half": 0}
    for mall in malls:
        for k, v in _daily_reports(mall, start, end, rng, all_users, admin, gap_plan).items():
            reports[k] += v
    db_session.commit()

    users = {u.username: u for u in all_users}
    users["admin"] = admin
    skip = {c.strip().upper() for c in ppm_skip if c and c.strip()}
    maint = {}
    for mall in malls:
        if mall.code.upper() in skip:
            continue
        r = _complete_ppm(mall, rng, users, leave_open=4)
        r["extra"] = _extra_jobs(mall, rng, users, t0)
        maint[mall.code] = r
        db_session.commit()

    audit("demo_reset", f"Demo data reset: {days} days of entries for {len(malls)} malls", user=admin,
          details={"deleted": deleted, "reports": reports})
    db_session.commit()

    print(f"Reset done - entries from {start:%d %b %Y} to {end:%d %b %Y} for {len(malls)} malls")
    print("  deleted        :", ", ".join(f"{v} {k}" for k, v in deleted.items()))
    print("  daily reports  :", f"{reports['footfall']} footfall, {reports['manpower']} manpower, {reports['equipment']} equipment"
          + (f" ({reports['missed']} form-days left not filled, {reports['half']} half filled)" if gaps else ""))
    for code, r in maint.items():
        print(f"  maintenance {code:<5}: {r['done']} PPM jobs done since {fy_bounds(fy_of(t0))[0]:%d %b}, "
              f"{r['overdue']} left overdue, {r['extra']} breakdown / extra jobs")
    if skip:
        print(f"  no maintenance : {', '.join(sorted(skip))} (PPM plan not filled in)")
    return {"deleted": deleted, "reports": reports, "maintenance": maint}
