"""Online AI for the assistant (Claude or Gemini), with as much secrecy as the design allows.

What protects company data:
  * Off until an administrator switches it on and enters a key (Administration -> AI assistant); keys are stored
    encrypted with the app's secret key and never sent back to the browser.
  * Project names and codes never reach the AI: each project gets an alias ("Project A"), the user's text is
    masked before it is sent and the AI's reply is unmasked on the server. The company name, e-mail addresses,
    phone numbers and the user's own name are masked too.
  * The AI sees figures only through two tools that run here with the user's rights and assigned projects, and
    only when the administrator allows figures. Results are totals / grouped rows (at most MAX_ROWS), never
    names of people, free-text remarks, licence numbers or company names.
  * Nothing of the conversation is stored on the server: the browser keeps it in memory only. The audit log
    records who asked, the provider and which tools ran - not the text.
  * A daily question limit per user, short timeouts, only the last few messages are sent.
"""
import json
import logging
import re
import urllib.error
import urllib.request
from datetime import date, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError

from . import custom_reports as cr
from .db import db_session
from .mailer import decrypt_secret
from .utils import ApiError, accessible_malls, natural_key, today

log = logging.getLogger("app.ai")
PROVIDERS = {"claude": "Claude (Anthropic)", "gemini": "Gemini (Google)"}
MODELS = {"claude": ["claude-sonnet-5-5", "claude-haiku-5-5", "claude-opus-5-5"],
          "gemini": ["gemini-2.5-flash", "gemini-2.5-pro"]}
MAX_ROWS = 150
MAX_HISTORY = 12
MAX_CHARS = 2000
MAX_STEPS = 7       # tool rounds; the last one must answer with what it has (no more tools)
TIMEOUT = 60
COMPANY_TERMS = ("Ambuja Neotia", "Ambuja", "Neotia")
GENERIC_WORDS = {"mall", "malls", "park", "parks", "business", "residency", "residences", "residential", "services",
                 "service", "support", "facility", "facilities", "outsource", "heights", "tower", "towers", "city",
                 "centre", "center", "square", "plaza", "the", "and", "project", "green", "garden", "gardens"}


# --------------------------------------------------------------------------- settings / usage
def settings():
    from .models import AISettings
    row = db_session.scalar(select(AISettings).order_by(AISettings.id).limit(1))
    if row is None:
        row = AISettings()
        db_session.add(row)
        try:
            db_session.commit()
        except IntegrityError:
            db_session.rollback()
            row = db_session.scalar(select(AISettings).order_by(AISettings.id).limit(1))
    return row


def key_of(s, provider=None):
    provider = provider or s.provider
    return decrypt_secret(s.claude_key_enc if provider == "claude" else s.gemini_key_enc)


def ready(s=None) -> bool:
    s = s or settings()
    return bool(s.enabled and (s.claude_key_enc if s.provider == "claude" else s.gemini_key_enc))


def used_today(user_id) -> int:
    from .models import AIUsage
    return db_session.scalar(select(AIUsage.count).where(AIUsage.user_id == user_id, AIUsage.day == today())) or 0


def take_one(user, limit):
    """Count one question; refuses when the daily limit is reached."""
    from .models import AIUsage
    t = today()
    row = db_session.scalar(select(AIUsage).where(AIUsage.user_id == user.id, AIUsage.day == t))
    if row is None:
        db_session.add(AIUsage(user_id=user.id, day=t, count=0))
        try:
            db_session.commit()
        except IntegrityError:
            db_session.rollback()
    n = db_session.execute(update(AIUsage).where(AIUsage.user_id == user.id, AIUsage.day == t, AIUsage.count < limit)
                           .values(count=AIUsage.count + 1).execution_options(synchronize_session=False)).rowcount
    db_session.commit()
    if not n:
        raise ApiError(f"You have used today's {limit} AI questions. The offline assistant still works.", 429)


def status_for(user):
    s = settings()
    return {"online": ready(s), "provider": s.provider, "provider_label": PROVIDERS.get(s.provider, s.provider),
            "allow_figures": bool(s.allow_figures), "limit": s.daily_limit,
            "left": max(0, s.daily_limit - used_today(user.id)) if ready(s) else 0}


# --------------------------------------------------------------------------- masking
def _alias(i):
    letters = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        letters = chr(65 + r) + letters
    return f"Project {letters}"


class Masker:
    """Replaces project names / codes, the company name and personal details before anything is sent, and puts
    the project names back in the AI's reply."""

    def __init__(self, user):
        self.malls = sorted(accessible_malls(user), key=lambda m: natural_key(m.code))
        self.alias = {m.id: _alias(i) for i, m in enumerate(self.malls)}
        self.by_alias = {a.lower(): m for m, a in ((m, self.alias[m.id]) for m in self.malls)}
        terms = {}
        names = [m.name for m in self.malls]
        for m in self.malls:
            a = self.alias[m.id]
            terms[m.name] = a
            terms[m.code] = a
            for w in re.findall(r"[A-Za-z]{4,}", m.name):  # a distinctive word of the name ("Riverside")
                if w.lower() not in GENERIC_WORDS and sum(w.lower() in n.lower() for n in names) == 1:
                    terms.setdefault(w, a)
        for t in COMPANY_TERMS:
            terms[t] = "the company"
        for t in {user.display_name, user.username}:
            if t and len(t) >= 3:
                terms[t] = "the user"
        self.terms = sorted(terms.items(), key=lambda kv: -len(kv[0]))
        self._re = re.compile(r"\b(" + "|".join(re.escape(k) for k, _ in self.terms) + r")\b", re.I) if self.terms else None
        self._lookup = {k.lower(): v for k, v in self.terms}
        self._back = re.compile(r"\bProject ([A-Z]{1,2})\b")

    def mask(self, text):
        text = str(text or "")[:MAX_CHARS]
        text = re.sub(r"[\w.+-]+@[\w-]+\.[\w.-]+", "[email]", text)
        text = re.sub(r"(?<!\w)\+?\d[\d\s-]{8,}\d(?!\w)", "[phone]", text)
        if self._re:
            text = self._re.sub(lambda m_: self._lookup[m_.group(0).lower()], text)
        return text

    def unmask(self, text):
        def back(m_):
            mall = self.by_alias.get(m_.group(0).lower())
            return f"{mall.name} ({mall.code})" if mall else m_.group(0)
        return self._back.sub(back, text or "")

    def project_ids(self, names):
        """Aliases (or 'all') from the AI -> mall ids."""
        if not names or names == "all" or (isinstance(names, list) and any(str(n).lower() == "all" for n in names)):
            return [m.id for m in self.malls]
        out = []
        for n in names if isinstance(names, list) else [names]:
            m = self.by_alias.get(str(n).strip().lower())
            if m is None:
                raise ApiError(f"Unknown project '{n}' – use the project names from the list (e.g. Project A)")
            out.append(m.id)
        return out

    def label(self, mid):
        return self.alias.get(mid, "Other project")


# --------------------------------------------------------------------------- tools (run here, with the user's rights)
def _section_schema():
    return {"type": "object", "properties": {
        "section": {"type": "string", "enum": list(cr.SECTIONS), "description": "Report section"},
        "time": {"type": "string", "enum": ["list", "day", "week", "month", "year", "all"],
                 "description": "Time grain: list = each record (equipment, maintenance, compliance only); year = financial year; all = whole period"},
        "by": {"type": "array", "items": {"type": "string"}, "description": "Extra grouping, e.g. project, category, post, item, kind, status"},
        "columns": {"type": "array", "items": {"type": "string"}, "description": "Column keys from the catalogue (empty = defaults)"},
        "only_issues": {"type": "boolean", "description": "Equipment list: only items not serviceable"},
    }, "required": ["section"]}


def tool_defs(allow_figures):
    common = {
        "projects": {"type": "array", "items": {"type": "string"}, "description": "Project aliases like 'Project A', or ['all']"},
        "from": {"type": "string", "description": "Start date YYYY-MM-DD"},
        "to": {"type": "string", "description": "End date YYYY-MM-DD (at most 366 days after the start)"},
    }
    defs = [{
        "name": "make_download",
        "description": "Prepare an Excel or PDF report the user can download with a button. Use when the user asks for a "
                       "file, report, sheet, Excel or PDF. The file itself is built by the app, not by you.",
        "parameters": {"type": "object", "properties": {
            **common,
            "format": {"type": "string", "enum": ["xlsx", "pdf"], "description": "xlsx = Excel, pdf = PDF"},
            "title": {"type": "string", "description": "Short title for the report"},
            "sections": {"type": "array", "items": _section_schema(), "description": "One entry per report section"},
        }, "required": ["projects", "from", "to", "format", "sections"]},
    }]
    if allow_figures:
        defs.append({
            "name": "get_figures",
            "description": "Read figures of one report section (totals / grouped rows, at most 150 rows) to answer a "
                           "question. Never guess numbers - always use this.",
            "parameters": {"type": "object", "properties": {**common, **_section_schema()["properties"]},
                           "required": ["section", "projects", "from", "to"]},
        })
    return defs


def _jsonable(v):
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, float):
        return round(v, 2)
    return v


class Session:
    """One question: the masker, the tools and what came out of them (download buttons)."""

    def __init__(self, user, s):
        self.user, self.s = user, s
        self.masker = Masker(user)
        self.downloads, self.tools_used = [], []

    def _spec(self, args, sections):
        raw = {"from": args.get("from"), "to": args.get("to"), "format": args.get("format") or "xlsx",
               "title": args.get("title") or "", "mall_ids": self.masker.project_ids(args.get("projects")),
               "sections": [{"key": x.get("section"), "time": x.get("time"), "by": x.get("by") or [],
                             "columns": x.get("columns") or [], "only_issues": x.get("only_issues")} for x in sections]}
        return cr.parse_spec(self.user, raw, private=True)

    def run_tool(self, name, args):
        self.tools_used.append(name)
        try:
            if name == "make_download":
                spec = self._spec(args, args.get("sections") or [])
                spec["title"] = self.masker.unmask(spec["title"])
                self.downloads.append(cr.spec_json(spec))
                return {"ok": True, "button": len(self.downloads),
                        "note": "A download button is shown to the user under your reply. Tell them to press it."}
            if name == "get_figures":
                if not self.s.allow_figures:
                    return {"error": "Reading figures is switched off by the administrator."}
                spec = self._spec(args, [args])
                t = cr.build(self.user, spec, project_label=self.masker.label)[0]
                rows = [[_jsonable(v) for v in r] for r in t["rows"][:MAX_ROWS]]
                out = {"section": t["title"], "grouping": t["settings"], "columns": [c["label"] for c in t["columns"]],
                       "rows": rows, "total": [_jsonable(v) for v in t["total"]] if t["total"] else None,
                       "rows_total": len(t["rows"]), "truncated": len(t["rows"]) > MAX_ROWS,
                       "notes": [self.masker.mask(n) for n in t["notes"]]}
                if not rows:
                    out["empty_because"] = self._why_empty(spec)
                return out
            return {"error": f"Unknown tool {name}"}
        except ApiError as e:
            return {"error": self.masker.mask(str(e)), "hint": "Fix the arguments using the catalogue in the instructions."}

    def _why_empty(self, spec):
        """An empty result with the reason, so the AI answers instead of retrying other settings."""
        from .models import REPORT_MODELS
        sec = spec["sections"][0]
        start, end = spec["from"], spec["to"]
        period = f"{start:%a %d %b %Y} to {end:%a %d %b %Y}"
        Model = REPORT_MODELS.get(sec["key"])
        if Model is None:
            return f"No {sec['key']} records match for {period}. This is the answer - do not retry with other settings."
        ids = list(spec["mall_ids"])
        days = db_session.scalar(select(func.count(func.distinct(Model.report_date))).where(
            Model.mall_id.in_(ids), Model.report_date.between(start, end))) or 0
        latest = db_session.scalar(select(func.max(Model.report_date)).where(Model.mall_id.in_(ids), Model.report_date <= end))
        if not days:
            return (f"No {sec['key']} status was entered for any of these projects from {period}"
                    + (f"; the latest entry is for {latest:%a %d %b %Y}." if latest else "; nothing has been entered yet.")
                    + " Tell the user this. Do not retry with other groupings or projects.")
        if sec.get("only_issues"):
            return (f"{sec['key'].capitalize()} status was entered on {days} day(s) between {period} and every "
                    "equipment was serviceable on those days. This is the answer - do not retry.")
        return f"Entries exist on {days} day(s) of {period}, but none match these settings. Say so; do not retry."


def _catalog_text(user):
    cat = cr.catalog(user, private=True)
    lines = []
    for sec in cat["sections"]:
        lines.append(f"- {sec['key']} ({sec['title']}): time {', '.join(t['key'] for t in sec['time'])}; "
                     f"by {', '.join(b['key'] for b in sec['by']) or '-'}; "
                     f"grouped columns {', '.join(m['key'] for m in sec['measures'])}"
                     + (f"; list columns {', '.join(f['key'] for f in sec['fields'])}" if sec["fields"] else ""))
    return "\n".join(lines) or "- (no report sections are allowed for this user)"


def _week(k):
    mon = today() - timedelta(days=today().weekday()) + timedelta(weeks=k)
    return f"{mon:%Y-%m-%d} to {min(mon + timedelta(days=6), today()):%Y-%m-%d}"


def system_prompt(sess, page):
    m = sess.masker
    projects = "\n".join(f"- {m.alias[x.id]}: segment {x.segment}{'' if x.has_footfall else ' (no footfall & parking)'}"
                         for x in m.malls) or "- none"
    page = page or {}
    help_text = m.mask(str(page.get("help") or "")[:4000])
    return f"""You are the assistant inside a facility management web app (daily status reports of footfall & parking,
outsourced manpower and equipment, AMC / PPM maintenance and legal compliance). Today is {today():%A %d %B %Y}.
The financial year runs 1 April - 31 March.

Help users with how to use the app and with reports. Answer briefly in simple English (short sentences, bullet
points for steps). Use the page help below for "how do I" questions; if a question is about another page, name the
menu path. Never make up figures: use get_figures (if available) and say which projects and dates they cover.
For a file (Excel / PDF), call make_download, then tell the user to press the button under your reply.
If something is not possible with the tools, say so plainly.

Using the tools well (you have only a few tool calls per question):
- Ask for all projects at once (projects ["all"], add "project" to "by" when the split matters) - never one call per project.
- "Not serviceable / down / not working" equipment: section equipment, time "list", only_issues true.
- An empty result is an answer: read "empty_because" and tell the user - do not retry with other settings or dates.
- Dates: today {today():%Y-%m-%d}; this week {_week(0)}; last week {_week(-1)};
  this month {today().replace(day=1):%Y-%m-%d} to {today():%Y-%m-%d}.

Privacy: projects are shown to you only as aliases (Project A, Project B ...). Always refer to them by these
aliases; the app shows the real names to the user. Do not ask for or repeat personal details.
{'' if sess.s.allow_figures else 'Reading figures is switched off by the administrator - you can only prepare downloads and explain the app.'}

Projects this user may use:
{projects}

Report sections and column keys this user may use:
{_catalog_text(sess.user)}

Current page: {m.mask(str(page.get('title') or ''))} ({str(page.get('path') or '')[:80]})
Help for this page:
{help_text or '(none)'}
"""


# --------------------------------------------------------------------------- providers
def _claude(s, system, history, tools, run_tool):
    import anthropic
    client = anthropic.Anthropic(api_key=key_of(s, "claude"), timeout=TIMEOUT, max_retries=1)
    msgs = [{"role": h["role"], "content": h["text"]} for h in history]
    defs = [{"name": t["name"], "description": t["description"], "input_schema": t["parameters"]} for t in tools]
    for step in range(MAX_STEPS):
        last = step == MAX_STEPS - 1
        extra = {"tools": defs, **({"tool_choice": {"type": "none"}} if last else {})} if defs else {}
        resp = client.messages.create(model=s.claude_model or MODELS["claude"][0], max_tokens=1500,
                                      system=system + (LAST_ROUND if last else ""), messages=msgs, **extra)
        calls = [b for b in resp.content if b.type == "tool_use"]
        text = "".join(b.text for b in resp.content if b.type == "text")
        if resp.stop_reason != "tool_use" or not calls:
            return text or "Sorry – no answer came back. Please try again."
        msgs.append({"role": "assistant", "content": [b.model_dump(exclude_none=True) for b in resp.content]})
        msgs.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": b.id, "content": json.dumps(run_tool(b.name, b.input or {}), default=str)}
            for b in calls]})
    return "Sorry – that needed too many steps. Please ask in a simpler way."


def _gemini_schema(sch):
    """JSON schema -> Gemini's schema (upper-case types, no unsupported keys)."""
    out = {}
    for k, v in sch.items():
        if k == "type":
            out["type"] = v.upper()
        elif k == "properties":
            out["properties"] = {pk: _gemini_schema(pv) for pk, pv in v.items()}
        elif k == "items":
            out["items"] = _gemini_schema(v)
        elif k in ("description", "enum", "required"):
            out[k] = v
    return out


def _gemini(s, system, history, tools, run_tool):
    model = (s.gemini_model or MODELS["gemini"][0]).strip()
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    contents = [{"role": "model" if h["role"] == "assistant" else "user", "parts": [{"text": h["text"]}]} for h in history]
    body_tools = [{"functionDeclarations": [{"name": t["name"], "description": t["description"],
                                             "parameters": _gemini_schema(t["parameters"])} for t in tools]}]
    for step in range(MAX_STEPS):
        last = step == MAX_STEPS - 1
        body = {"systemInstruction": {"parts": [{"text": system + (LAST_ROUND if last else "")}]}, "contents": contents,
                "generationConfig": {"temperature": 0.2, "maxOutputTokens": 1500}}
        if tools:
            body["tools"] = body_tools
            if last:
                body["toolConfig"] = {"functionCallingConfig": {"mode": "NONE"}}
        req = urllib.request.Request(url, data=json.dumps(body, default=str).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "x-goog-api-key": key_of(s, "gemini")})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
                data = json.loads(r.read().decode())
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = json.loads(e.read().decode()).get("error", {}).get("message", "")
            except Exception:  # noqa: BLE001 - only for the message
                pass
            raise ProviderError(f"Gemini answered {e.code}: {detail[:200] or e.reason}") from e
        cand = (data.get("candidates") or [{}])[0]
        content = cand.get("content") or {"role": "model", "parts": []}
        parts = content.get("parts") or []
        calls = [p["functionCall"] for p in parts if "functionCall" in p]
        text = "".join(p.get("text", "") for p in parts if "text" in p and not p.get("thought"))
        if not calls:
            return text or "Sorry – no answer came back. Please try again."
        contents.append(content)  # as sent back (keeps Gemini's thought signatures)
        contents.append({"role": "user", "parts": [{"functionResponse": {"name": c["name"], "response": run_tool(c["name"], c.get("args") or {})}}
                                                    for c in calls]})
    return "Sorry – that needed too many steps. Please ask in a simpler way."


LAST_ROUND = ("\n\nNo more tool calls are possible for this question. Answer now with what the tools returned; "
              "if something is missing, say what you found and suggest a simpler follow-up question.")


class ProviderError(RuntimeError):
    pass


CALLERS = {"claude": _claude, "gemini": _gemini}


def _call(s, system, history, tools, run_tool):
    try:
        return CALLERS[s.provider](s, system, history, tools, run_tool)
    except ProviderError:
        raise
    except Exception as e:  # noqa: BLE001 - the provider's own errors (network, key, model name)
        name = type(e).__name__
        msg = str(e)
        for k in ("api_key", "key="):
            if k in msg:
                msg = "see the server log"
        log.warning("AI provider %s failed: %s %s", s.provider, name, msg[:300])
        raise ProviderError(f"{PROVIDERS.get(s.provider, s.provider)} could not answer ({name}). "
                            "Check the key and model in Administration → AI assistant.") from e


# --------------------------------------------------------------------------- one question
def ask(user, messages, page):
    """messages: [{role: user|assistant, text}] (last one = the question). Returns {reply, downloads, left}."""
    s = settings()
    if not ready(s):
        raise ApiError("The online AI is not set up. Ask an administrator (Administration → AI assistant).", 409)
    msgs = [m for m in (messages or []) if isinstance(m, dict) and m.get("role") in ("user", "assistant") and str(m.get("text") or "").strip()]
    if not msgs or msgs[-1]["role"] != "user":
        raise ApiError("Type a question")
    take_one(user, s.daily_limit)
    sess = Session(user, s)
    history = [{"role": m["role"], "text": sess.masker.mask(m["text"])} for m in msgs[-MAX_HISTORY:]]
    while history and history[0]["role"] != "user":
        history.pop(0)
    try:
        text = _call(s, system_prompt(sess, page), history, tool_defs(s.allow_figures), sess.run_tool)
    except ProviderError as e:
        raise ApiError(str(e), 502)
    return {"reply": sess.masker.unmask(text).strip(), "downloads": sess.downloads, "tools": sess.tools_used,
            "left": max(0, s.daily_limit - used_today(user.id))}


def test_connection(s, provider):
    """A tiny request with no company data, to check the key and model."""
    probe = type("S", (), {"provider": provider, "claude_key_enc": s.claude_key_enc, "gemini_key_enc": s.gemini_key_enc,
                           "claude_model": s.claude_model, "gemini_model": s.gemini_model})()
    text = _call(probe, "Reply with the single word OK.", [{"role": "user", "text": "Connection test"}], [], lambda *a: {})
    return (text or "").strip()[:60]


__all__ = ["PROVIDERS", "MODELS", "settings", "ready", "status_for", "ask", "test_connection", "Masker"]
