import math
from datetime import timedelta
from functools import wraps

from flask import Blueprint, current_app, g, jsonify, request
from itsdangerous import BadSignature, SignatureExpired, URLSafeTimedSerializer
from sqlalchemy import select

from .audit import audit
from .db import db_session
from .models import User, utcnow
from .utils import ApiError, json_body, validate_password

bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def _serializer():
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="fm-auth-token")


def _pw_fingerprint(user: User) -> str:
    # Changing the password invalidates every token issued before the change.
    return user.password_hash[-12:]


def make_token(user: User) -> str:
    return _serializer().dumps({"uid": user.id, "pf": _pw_fingerprint(user)})


def user_from_request():
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return None
    try:
        data = _serializer().loads(header[7:], max_age=current_app.config["TOKEN_MAX_AGE"])
    except (BadSignature, SignatureExpired):
        return None
    user = db_session.get(User, data.get("uid"))
    if not user or not user.is_active or data.get("pf") != _pw_fingerprint(user):
        return None
    return user


def login_required(fn):
    @wraps(fn)
    def wrapper(*args, **kwargs):
        user = user_from_request()
        if user is None:
            raise ApiError("Your session has expired. Please sign in again.", 401)
        g.user = user
        if user.must_change_password and not request.path.startswith("/api/auth/"):
            raise ApiError("You must change your password before continuing", 403,
                           code="password_change_required")
        return fn(*args, **kwargs)
    return wrapper


def perm_required(*perms):
    """Signed-in user holding any of the given rights (administrators hold all)."""
    def deco(fn):
        @login_required
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if not g.user.has(*perms):
                raise ApiError("You do not have permission for this", 403)
            return fn(*args, **kwargs)
        return wrapper
    return deco


def admin_required(fn):
    @login_required
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not g.user.is_admin:
            raise ApiError("Administrator access required", 403)
        return fn(*args, **kwargs)
    return wrapper


@bp.post("/login")
def login():
    data = json_body()
    username = str(data.get("username") or "").strip().lower()
    password = str(data.get("password") or "")
    user = db_session.scalar(select(User).where(User.username == username))
    now = utcnow()
    cfg = current_app.config

    if user and user.is_locked:
        minutes = max(1, math.ceil((user.locked_until - now).total_seconds() / 60))
        audit("login_blocked", f"Sign-in attempt on locked account '{username}'", entity="user",
              entity_id=user.id, user=user)
        db_session.commit()
        raise ApiError(f"This account is locked after repeated failed sign-ins. "
                       f"Try again in {minutes} minute(s) or ask an administrator to unlock it.", 423)

    if not user or not user.check_password(password):
        if user:
            user.failed_logins = (user.failed_logins or 0) + 1
            if user.failed_logins >= cfg["MAX_FAILED_LOGINS"]:
                user.locked_until = now + timedelta(minutes=cfg["LOCKOUT_MINUTES"])
                user.failed_logins = 0
                audit("account_locked", f"Account '{username}' locked for {cfg['LOCKOUT_MINUTES']} min "
                      "after repeated failed sign-ins", entity="user", entity_id=user.id, user=user)
        audit("login_failed", f"Failed sign-in for '{username[:40]}'", entity="user",
              entity_id=user.id if user else None, user=user)
        db_session.commit()
        raise ApiError("Invalid username or password", 401)

    if not user.is_active:
        audit("login_failed", f"Sign-in attempt on disabled account '{username}'", entity="user",
              entity_id=user.id, user=user)
        db_session.commit()
        raise ApiError("This account is disabled", 403)

    user.failed_logins = 0
    user.locked_until = None
    user.last_login = now
    audit("login", "Signed in", entity="user", entity_id=user.id, user=user)
    db_session.commit()
    return jsonify({"token": make_token(user), "user": user.to_dict()})


@bp.get("/me")
@login_required
def me():
    from .models import ComplianceContact
    mine = {m.id for m in g.user.malls if m.is_active}
    contact = bool(mine) and db_session.scalar(select(ComplianceContact.id).where(
        ComplianceContact.user_id == g.user.id, ComplianceContact.mall_id.in_(mine)).limit(1)) is not None
    return jsonify({**g.user.to_dict(), "compliance_contact": contact, "app": {
        "name": current_app.config["APP_NAME"], "version": current_app.config["APP_VERSION"],
        "env": current_app.config["APP_ENV"]}})


@bp.put("/profile")
@login_required
def update_profile():
    """Your own email address (compliance reminders, scheduled reports) and how reminders are emailed."""
    from .utils import clean_email
    data = json_body()
    before = (g.user.email, bool(g.user.reminder_digest))
    if "email" in data:
        g.user.email = clean_email(data.get("email"))
    if "reminder_digest" in data:
        g.user.reminder_digest = bool(data.get("reminder_digest"))
    if (g.user.email, bool(g.user.reminder_digest)) != before:
        audit("profile_updated", "Updated own email / reminder settings", entity="user", entity_id=g.user.id,
              details={"email": g.user.email, "daily_digest": bool(g.user.reminder_digest)})
    db_session.commit()
    return jsonify({**g.user.to_dict(), "message": "Saved"})


@bp.post("/change-password")
@login_required
def change_password():
    """Only the one-time change at the first sign-in after a user manager set / reset the password. At any other
    time a password can be changed only by a user with the Users right (Administration -> Users)."""
    if not g.user.must_change_password:
        raise ApiError("Passwords can only be changed by a user manager (Administration → Users). "
                       "Ask someone with the Users right to reset yours.", 403)
    data = json_body()
    current = str(data.get("current_password") or "")
    new = str(data.get("new_password") or "")
    first = g.user.must_change_password and not current
    # First sign-in: the temporary password from the administrator was just checked at sign-in (that is
    # how this session exists), so it is not asked again. Otherwise the current password is required.
    if not first and not g.user.check_password(current):
        raise ApiError("Current password is incorrect")
    if g.user.check_password(new):
        raise ApiError("The new password must be different from the current one"
                       + (" (the temporary password you signed in with)" if first else ""))
    validate_password(new, g.user.username)
    g.user.set_password(new)
    g.user.must_change_password = False
    audit("password_changed", "Changed own password", entity="user", entity_id=g.user.id)
    db_session.commit()
    return jsonify({"token": make_token(g.user), "message": "Password changed"})


@bp.post("/logout")
@login_required
def logout():
    audit("logout", "Signed out", entity="user", entity_id=g.user.id)
    db_session.commit()
    return jsonify({"message": "Signed out"})
