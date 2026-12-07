"""Segment master helpers (Malls, Business Parks, Residentials …).

Projects keep the segment *name* in ``Mall.segment`` (so reports, exports and old data keep working);
the ``segments`` table is the editable list of allowed names and their report order.
"""
from sqlalchemy import func, select

from .db import db_session
from .models import SEGMENTS, Mall, Segment, segment_has_footfall


def segment_names(active_only: bool = False) -> list[str]:
    """Segment names in report order. Falls back to the built-in list if the master is empty."""
    q = select(Segment.name).order_by(Segment.sort_order, Segment.id)
    if active_only:
        q = q.where(Segment.is_active)
    return list(db_session.scalars(q)) or list(SEGMENTS)


def segment_rank() -> dict:
    """{segment name: position} for sorting projects segment-wise."""
    return {n: i for i, n in enumerate(segment_names())}


def default_segment() -> str:
    names = segment_names(active_only=True)
    return "Malls" if "Malls" in names else names[0]


def match_segment(value: str, names) -> str | None:
    """Case-insensitive lookup; returns the stored spelling."""
    v = (value or "").strip().lower()
    return next((n for n in names if n.lower() == v), None)


def ensure_segments():
    """Seed the default segments once, and register any segment a project already uses
    (e.g. data created before the master existed). Idempotent; caller commits."""
    existing = {n.lower() for n in db_session.scalars(select(Segment.name))}
    order = db_session.scalar(select(func.max(Segment.sort_order))) or 0
    wanted = [] if existing else list(SEGMENTS)
    used = sorted({s for s in db_session.scalars(select(Mall.segment).distinct()) if s})
    for name in wanted + used:
        if name.lower() not in existing:
            order += 1
            db_session.add(Segment(name=name[:32], sort_order=order, is_active=True))
            existing.add(name.lower())
    db_session.flush()
    # Footfall & parking tick, once: on for the Malls segment, off for the others (then set in Masters → Segments)
    for seg in db_session.scalars(select(Segment).where(Segment.has_footfall.is_(None))):
        seg.has_footfall = segment_has_footfall(seg)
    db_session.flush()


def footfall_segments() -> set:
    """Names of the segments whose projects keep footfall & parking."""
    rows = db_session.scalars(select(Segment)).all()
    return {s.name for s in rows if segment_has_footfall(s)} if rows else {"Malls"}
