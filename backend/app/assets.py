"""PPM assets are the installed units of each mall's equipment list: "<equipment> #1" .. "#N".

There is no asset register any more: the units always follow the project's equipment allocation
(Masters -> Project configuration). Whenever it may have changed (configuration saved or copied, bulk
upload, the year planner, PPM pickers, start-up) ``ensure_assets`` makes the units match it: missing
units are created, units above the allocated count - or of equipment no longer allocated to the project -
are switched off (hidden from the planner, PPM schedules, the calendar and the unit lists; their done jobs
stay in history) and switched on again if the count is raised later. Units are never deleted.
"""
from sqlalchemy import select, update

from .db import db_session
from .models import Asset, EquipmentItem, MallEquipment, PPMSchedule
from .utils import natural_key


def asset_titles(asset_ids) -> dict:
    """{asset id: actual asset name} from the Title of the asset's PPM schedules (active schedules
    first; different Titles of one asset are joined with " / "). Assets without a Title are left out."""
    ids = list(asset_ids)
    if not ids:
        return {}
    out = {}
    for aid, title in db_session.execute(
            select(PPMSchedule.asset_id, PPMSchedule.title)
            .where(PPMSchedule.asset_id.in_(ids), PPMSchedule.title != "")
            .order_by(PPMSchedule.is_active.desc(), PPMSchedule.id)):
        title = (title or "").strip()
        names = out.setdefault(aid, [])
        if title and title.lower() not in (n.lower() for n in names):
            names.append(title)
    return {aid: " / ".join(n) for aid, n in out.items() if n}


def unit_names(mall_ids, codes=None) -> dict:
    """{equipment item id: [{"name": "DG #1", "title": "Cummins 500 kVA", "mall": "CCSL"}, ...]} - every active
    unit of each equipment at the projects with its actual name (PPM schedule Title, "" when none). Only
    equipment with at least one named unit is included. ``codes`` ({mall id: code}) adds the project code
    to each unit when several projects are shown together."""
    ids = list(mall_ids)
    if not ids:
        return {}
    assets = db_session.execute(
        select(Asset.id, Asset.mall_id, Asset.item_id, Asset.name)
        .where(Asset.mall_id.in_(ids), Asset.is_active)).all()
    titles = asset_titles(a.id for a in assets)
    by_item = {}
    for a in sorted(assets, key=lambda a: ((codes or {}).get(a.mall_id, ""), natural_key(a.name))):
        unit = {"name": a.name, "title": titles.get(a.id, "")}
        if codes:
            unit["mall"] = codes.get(a.mall_id, "")
        by_item.setdefault(a.item_id, []).append(unit)
    return {iid: units for iid, units in by_item.items() if any(u["title"] for u in units)}


def attach_units(rows, mall_ids, codes=None):
    """Add ``units`` (see unit_names) to report rows that carry ``item_id``."""
    units = unit_names(mall_ids, codes)
    for r in rows:
        if units.get(r["item_id"]):
            r["units"] = units[r["item_id"]]
    return rows


def ensure_assets(mall_id: int, stats: dict | None = None) -> int:
    """Make the mall's units match its equipment allocation (see the module notes): for each allocated
    equipment the first N units (by number: #1, #2 ...) are on, the rest off, and missing units are created.
    Units of equipment no longer allocated are switched off; equipment made inactive in the master is left
    as it is. Returns how many units were created or switched (the caller commits); ``stats`` (optional)
    gets the counts {"created", "off", "on"}. Two small queries when nothing has to change."""
    links = {item_id: (total or 0, name) for item_id, total, name in db_session.execute(
        select(MallEquipment.item_id, MallEquipment.total_nos, EquipmentItem.name)
        .join(EquipmentItem, EquipmentItem.id == MallEquipment.item_id)
        .where(MallEquipment.mall_id == mall_id, EquipmentItem.is_active))}
    rows = db_session.execute(select(Asset.id, Asset.item_id, Asset.name, Asset.is_active)
                              .where(Asset.mall_id == mall_id)).all()
    if not links and not rows:
        return 0
    by_item = {}
    for r in rows:
        by_item.setdefault(r.item_id, []).append(r)
    names = {r.name.lower() for r in rows}
    want_on, want_off = [], []
    unallocated = [iid for iid in by_item if iid not in links]
    if unallocated:   # equipment taken off the project - unless it was made inactive in the master
        active = set(db_session.scalars(select(EquipmentItem.id).where(EquipmentItem.id.in_(unallocated),
                                                                       EquipmentItem.is_active)))
        for iid in unallocated:
            if iid in active:
                want_off += [r.id for r in by_item[iid] if r.is_active]
    created = 0
    for item_id, (total, item_name) in links.items():
        units = sorted(by_item.get(item_id, []), key=lambda r: natural_key(r.name))
        want_on += [r.id for r in units[:total] if not r.is_active]
        want_off += [r.id for r in units[total:] if r.is_active]
        have, k = len(units), 0
        while have < total:
            k += 1
            name = f"{item_name} #{k}"
            if name.lower() in names:
                continue
            db_session.add(Asset(mall_id=mall_id, item_id=item_id, name=name))
            names.add(name.lower())
            have += 1
            created += 1
    for ids, on in ((want_on, True), (want_off, False)):
        for i in range(0, len(ids), 500):
            db_session.execute(update(Asset).where(Asset.id.in_(ids[i:i + 500])).values(is_active=on)
                               .execution_options(synchronize_session="fetch"))
    if created:
        db_session.flush()
    if stats is not None:
        for key, n in (("created", created), ("off", len(want_off)), ("on", len(want_on))):
            stats[key] = stats.get(key, 0) + n
    return created + len(want_on) + len(want_off)


def sync_all_assets() -> dict:
    """ensure_assets for every project (start-up). The caller commits. Returns the summed counts."""
    from .models import Mall
    stats = {}
    for mid in db_session.scalars(select(Mall.id)):
        ensure_assets(mid, stats)
    return stats


# --------------------------------------------------------------------------- PPM schedule Title = actual asset name
# Older data and the old demo used the Title as a schedule name ("Quarterly HRW PPM", "Weekly DG check").
# Those are not names of the asset, so they are cleared (exact matches only - real names are never touched).
_OLD_DEMO_TITLES = {"weekly dg check", "monthly chiller ppm", "monthly lift amc visit", "monthly fire pump test",
                    "quarterly cooling tower service", "quarterly ups check", "half-yearly transformer service",
                    "annual stp overhaul"}


def _is_auto_title(title: str, item_name: str) -> bool:
    from .models import FREQ_LABELS
    t = " ".join((title or "").split()).lower()
    if not t:
        return False
    if t in _OLD_DEMO_TITLES:
        return True
    item = " ".join((item_name or "").split()).lower()
    return any(t in (f"{f.lower()} ppm", f"{f.lower()} {item} ppm") for f in FREQ_LABELS.values())


def clear_auto_ppm_titles() -> int:
    """Empty every PPM schedule Title that is an auto-made schedule name, e.g. 'Quarterly HRW PPM' for an HRW unit.
    Safe to run at every start (the caller commits). Returns how many were cleared."""
    rows = db_session.execute(
        select(PPMSchedule.id, PPMSchedule.title, EquipmentItem.name)
        .join(Asset, Asset.id == PPMSchedule.asset_id).join(EquipmentItem, EquipmentItem.id == Asset.item_id)
        .where(PPMSchedule.title != "")).all()
    ids = [sid for sid, title, item in rows if _is_auto_title(title, item)]
    for i in range(0, len(ids), 500):
        db_session.execute(PPMSchedule.__table__.update().where(PPMSchedule.id.in_(ids[i:i + 500])).values(title=""))
    return len(ids)


# Made-up makes / models for demo and training data only (python manage.py demo / demo-asset-names).
_DEMO_NAMES = {
    "DG": ["Cummins C500 D5 500 kVA", "Kirloskar KG1-250 250 kVA", "Caterpillar C15 750 kVA", "Mahindra Powerol 320 kVA"],
    "VCB": ["Siemens 3AH5 11 kV VCB", "ABB VD4 11 kV VCB", "Schneider Evolis 11 kV VCB"],
    "Transformer": ["Kirloskar 1600 kVA 11/0.433 kV", "Voltamp 2000 kVA dry type", "ABB 1250 kVA oil cooled"],
    "UPS": ["APC Symmetra 40 kVA", "Emerson Liebert 60 kVA", "Eaton 93PM 80 kVA"],
    "Battery Charger": ["Amara Raja 110 V DC charger", "Statcon 48 V float charger"],
    "LT Panel": ["L&T PCC panel 4000 A", "Schneider MCC panel 1600 A", "Siemens APFC panel 600 kVAr"],
    "Elevator / Escalator": ["Otis Gen2 passenger lift 13 pax", "Schindler 5500 lift 20 pax", "KONE TravelMaster escalator",
                             "Johnson Lifts service lift 2 t"],
    "Chiller": ["Carrier 30XW 400 TR", "Daikin EWAD-TZ 350 TR", "Trane CenTraVac 500 TR", "Blue Star screw 250 TR"],
    "Cooling Tower": ["Paharpur 500 TR FRP tower", "Mihir 400 TR cross-flow tower"],
    "AHU": ["Zeco double-skin AHU 15,000 CFM", "Blue Star AHU 10,000 CFM", "Edgetech AHU 8,000 CFM"],
    "Pumps": ["Grundfos NB 80-250 30 kW", "KSB Etanorm 100 HP", "Kirloskar KDS 25 HP"],
    "VRF Unit": ["Daikin VRV X 20 HP", "Mitsubishi City Multi 16 HP"],
    "DX Unit": ["Voltas package unit 11 TR", "Carrier ductable 8.5 TR"],
    "Hydrant Pump Main": ["Kirloskar DSM 2850 LPM 75 HP", "Mather+Platt 2280 LPM 60 HP"],
    "Sprinkler Pump Main": ["Kirloskar DSM 2280 LPM 60 HP", "Grundfos HS 2850 LPM"],
    "Standby Pump DG/Elec": ["Kirloskar diesel engine pump 2850 LPM"],
    "Booster Pump": ["Grundfos Hydro MPC 7.5 HP", "Lubi booster set 5 HP"],
    "STP": ["Thermax MBBR STP 500 KLD", "Ion Exchange SBR STP 300 KLD"],
    "WTP": ["Ion Exchange WTP 200 KLD"], "RO": ["Kent RO 2,000 LPH", "Thermax RO 5,000 LPH"],
    "CCTV": ["Hikvision 4 MP IP camera", "CP Plus 2 MP dome camera"], "NVR/DVR (30 days record)": ["Hikvision 64-ch NVR"],
    "UVSM": ["Securico under-vehicle scanner"], "DFMD": ["Garrett PD 6500i DFMD"],
}
_DEMO_MAKES = ["Kirloskar", "Siemens", "ABB", "Schneider", "Grundfos", "Crompton", "Havells", "L&T", "Blue Star", "Voltas"]


def demo_asset_name(item_name: str, key: str) -> str:
    """A made-up but realistic actual name for a demo unit; ``key`` (e.g. "<mall id>-DG #1") picks it, so the
    same unit always gets the same name."""
    import zlib
    n = zlib.crc32(key.lower().encode())
    names = _DEMO_NAMES.get(item_name)
    if names:
        return names[n % len(names)][:128]
    return f"{_DEMO_MAKES[n % len(_DEMO_MAKES)]} {item_name}"[:128]


def fill_demo_asset_names(only_empty: bool = True) -> int:
    """Give every PPM schedule (with an empty Title) a made-up actual name - demo / training databases only.
    The caller commits. Returns how many were filled."""
    rows = db_session.execute(
        select(PPMSchedule, Asset.mall_id, Asset.name, EquipmentItem.name)
        .join(Asset, Asset.id == PPMSchedule.asset_id).join(EquipmentItem, EquipmentItem.id == Asset.item_id)).all()
    done = 0
    for s, mall_id, asset_name, item_name in rows:
        if only_empty and (s.title or "").strip():
            continue
        s.title = demo_asset_name(item_name, f"{mall_id}-{asset_name}")
        done += 1
    return done
