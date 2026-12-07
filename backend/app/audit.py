"""Audit trail helpers. Entries are added to the current session and committed with the change."""
import json

from flask import current_app, g, has_request_context, request

from .db import db_session
from .models import AuditLog


def client_ip() -> str:
    if not has_request_context():
        return ""
    if current_app.config.get("TRUST_PROXY"):
        fwd = request.headers.get("X-Forwarded-For", "")
        if fwd:
            return fwd.split(",")[0].strip()[:64]
    return (request.remote_addr or "")[:64]


def audit(action, summary="", entity="", entity_id=None, mall=None, details=None, user=None):
    if user is None and has_request_context():
        user = getattr(g, "user", None)
    db_session.add(AuditLog(
        user_id=user.id if user else None, username=user.username if user else "",
        action=action, entity=entity, entity_id=entity_id,
        mall_id=mall.id if mall else None, mall_name=mall.name if mall else "",
        summary=(summary or "")[:255],
        details=json.dumps(details, default=str, ensure_ascii=False) if details else "",
        ip=client_ip()))


def diff(before: dict, after: dict) -> dict:
    """{key: [old, new]} for keys whose value changed."""
    return {k: [before.get(k), after.get(k)]
            for k in sorted(set(before) | set(after)) if before.get(k) != after.get(k)}
