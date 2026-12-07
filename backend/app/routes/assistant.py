"""Assistant API: custom report catalogue / preview / download (offline) and the online AI chat; admin settings."""
import io

from flask import Blueprint, Response, g, jsonify, request

from .. import ai_assistant as ai
from .. import custom_reports as cr
from ..audit import audit, diff
from ..auth import login_required, perm_required
from ..db import db_session
from ..mailer import encrypt_secret
from ..models import utcnow
from ..utils import ApiError, clean_str, has_all_malls, json_body, to_int

bp = Blueprint("assistant", __name__, url_prefix="/api")
MIME = {"xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "pdf": "application/pdf"}


# --------------------------------------------------------------------------- custom reports (offline)
@bp.get("/assistant/catalog")
@login_required
def catalog():
    return jsonify({**cr.catalog(g.user), "ai": ai.status_for(g.user)})


@bp.post("/assistant/preview")
@login_required
def preview():
    """Row counts and the first rows of each section, before downloading."""
    spec = cr.parse_spec(g.user, json_body().get("spec"))
    tables = cr.build(g.user, spec)
    out = []
    for t in tables:
        rows = [[v.isoformat() if hasattr(v, "isoformat") else v for v in r] for r in t["rows"][:8]]
        out.append({"title": t["title"], "settings": t["settings"], "columns": [c["label"] for c in t["columns"]],
                    "rows": rows, "count": len(t["rows"]), "notes": t["notes"]})
    return jsonify({"tables": out})


@bp.get("/assistant/report")
@login_required
def download():
    spec = cr.parse_spec(g.user, request.args.get("spec") or "")
    tables = cr.build(g.user, spec)
    info = cr.meta(g.user, spec, tables)
    data = cr.to_xlsx(tables, info) if spec["format"] == "xlsx" else cr.to_pdf(tables, info)
    audit("custom_report_downloaded",
          f"Custom report ({spec['format'].upper()}): {', '.join(t['title'] for t in tables)} · "
          f"{info['period']} · {len(spec['mall_ids'])} project(s)", entity="report",
          details={"sections": [s["key"] for s in spec["sections"]], "mall_ids": spec["mall_ids"]})
    db_session.commit()
    name = cr.filename(spec)
    return Response(io.BytesIO(data).getvalue(), mimetype=MIME[spec["format"]],
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# --------------------------------------------------------------------------- online AI
@bp.get("/assistant/ai")
@login_required
def ai_status():
    return jsonify(ai.status_for(g.user))


@bp.post("/assistant/ai/chat")
@login_required
def ai_chat():
    data = json_body()
    page = data.get("page") if isinstance(data.get("page"), dict) else {}
    res = ai.ask(g.user, data.get("messages") or [], page)
    # who asked and which tools ran - never the text of the question or the answer
    audit("ai_question", f"Online AI question ({ai.settings().provider})", entity="ai",
          details={"tools": res["tools"], "downloads": len(res["downloads"])})
    db_session.commit()
    return jsonify({k: v for k, v in res.items() if k != "tools"})


# --------------------------------------------------------------------------- admin
def _admin_dict(s):
    return {"enabled": s.enabled, "provider": s.provider, "providers": ai.PROVIDERS, "models": ai.MODELS,
            "claude_model": s.claude_model, "gemini_model": s.gemini_model,
            "claude_key_set": bool(s.claude_key_enc), "gemini_key_set": bool(s.gemini_key_enc),
            "allow_figures": s.allow_figures, "daily_limit": s.daily_limit, "ready": ai.ready(s),
            "updated_by": s.updated_by_name, "updated_at": s.updated_at.isoformat() if s.updated_at else None,
            "can_change": has_all_malls(g.user)}


@bp.get("/admin/ai")
@perm_required("ai.manage")
def admin_get():
    return jsonify(_admin_dict(ai.settings()))


@bp.put("/admin/ai")
@perm_required("ai.manage")
def admin_save():
    if not has_all_malls(g.user):
        raise ApiError("The AI assistant covers every project – only a user with access to every project can change it", 403)
    data = json_body()
    s = ai.settings()
    keys = ("enabled", "provider", "claude_model", "gemini_model", "allow_figures", "daily_limit")
    before = {k: getattr(s, k) for k in keys}
    provider = data.get("provider", s.provider)
    if provider not in ai.PROVIDERS:
        raise ApiError("Choose Claude or Gemini")
    limit = to_int(data.get("daily_limit", s.daily_limit), "Daily limit", minimum=1)
    if limit > 1000:
        raise ApiError("Daily limit can be at most 1000 questions per person")
    for k in ("claude_model", "gemini_model"):
        v = clean_str(data.get(k, getattr(s, k)), 64)
        if v and not all(ch.isalnum() or ch in "-._" for ch in v):
            raise ApiError("A model name may only contain letters, numbers, '-', '.' and '_'")
        setattr(s, k, v or ai.MODELS["claude" if k.startswith("claude") else "gemini"][0])
    changed_keys = []
    for p in ("claude", "gemini"):
        if data.get(f"clear_{p}_key"):
            setattr(s, f"{p}_key_enc", "")
            changed_keys.append(f"{p} key removed")
        elif data.get(f"{p}_key"):
            setattr(s, f"{p}_key_enc", encrypt_secret(str(data[f"{p}_key"]).strip()))
            changed_keys.append(f"{p} key changed")
    s.provider, s.daily_limit = provider, limit
    s.enabled = bool(data.get("enabled", s.enabled))
    s.allow_figures = bool(data.get("allow_figures", s.allow_figures))
    if s.enabled and not ai.ready(s):
        raise ApiError(f"Enter the {ai.PROVIDERS[provider]} key before switching the online AI on")
    s.updated_by_name, s.updated_at = g.user.display_name, utcnow()
    changes = diff(before, {k: getattr(s, k) for k in keys})
    if changes or changed_keys:
        audit("ai_settings_updated", "AI assistant settings changed" + (f" ({', '.join(changed_keys)})" if changed_keys else ""),
              entity="ai", details={"changes": changes})  # keys are never logged
    db_session.commit()
    return jsonify({**_admin_dict(s), "message": "AI assistant settings saved"})


@bp.post("/admin/ai/test")
@perm_required("ai.manage")
def admin_test():
    """Checks the key and model with a tiny request that carries no company data."""
    provider = json_body().get("provider") or ai.settings().provider
    if provider not in ai.PROVIDERS:
        raise ApiError("Choose Claude or Gemini")
    s = ai.settings()
    if not (s.claude_key_enc if provider == "claude" else s.gemini_key_enc):
        raise ApiError(f"Save the {ai.PROVIDERS[provider]} key first")
    try:
        answer = ai.test_connection(s, provider)
    except ai.ProviderError as e:
        raise ApiError(str(e), 502)
    audit("ai_test", f"AI connection test ({provider})", entity="ai")
    db_session.commit()
    return jsonify({"message": f"{ai.PROVIDERS[provider]} answered: {answer or '(empty)'}"})

