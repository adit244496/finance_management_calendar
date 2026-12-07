"""PPM assets are the installed units of each mall's equipment list: "<equipment> #1" .. "#N".

There is no asset register any more: whenever a mall's equipment counts are known (equipment
allocation, bulk upload, the year planner, PPM pickers) the missing units are created here.
Units are never deleted automatically - lowering a count keeps the history of the extra units.
"""
from collections import Counter

from sqlalchemy import select

from .db import db_session
from .models import Asset, EquipmentItem, MallEquipment


def ensure_assets(mall_id: int) -> int:
    """Create the missing numbered units for every equipment type at the mall. Returns how many
    were created (the caller commits). Two small queries when nothing is missing."""
    links = db_session.execute(
        select(MallEquipment.item_id, MallEquipment.total_nos, EquipmentItem.name)
        .join(EquipmentItem, EquipmentItem.id == MallEquipment.item_id)
        .where(MallEquipment.mall_id == mall_id, EquipmentItem.is_active, MallEquipment.total_nos > 0)).all()
    if not links:
        return 0
    rows = db_session.execute(select(Asset.item_id, Asset.name).where(Asset.mall_id == mall_id)).all()
    have = Counter(item_id for item_id, _ in rows)
    names = {name.lower() for _, name in rows}
    created = 0
    for item_id, total, item_name in links:
        k = 0
        while have[item_id] < total:
            k += 1
            name = f"{item_name} #{k}"
            if name.lower() in names:
                continue
            db_session.add(Asset(mall_id=mall_id, item_id=item_id, name=name))
            names.add(name.lower())
            have[item_id] += 1
            created += 1
    if created:
        db_session.flush()
    return created
