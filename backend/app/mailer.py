"""Email sending and the common email layout.

The mail server is set in the app (Administration -> Email reports -> Mail server, table ``mail_settings``);
the password is kept encrypted with the app's secret key. The old SMTP_* lines in backend/.env are not used for
sending - they can only be copied into the app once ("Copy from .env").

``render`` builds every notification email the same way: a coloured header with what the email is about,
the facts as a table, and a button that opens the page in the app the email is about.
"""
import base64
import hashlib
import html
import re
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from flask import current_app
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from .db import db_session

EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")
SECURITY = ("starttls", "ssl", "none")


class MailError(RuntimeError):
    pass


def parse_addresses(text: str):
    """Split a comma / semicolon / newline separated list; returns (valid, invalid)."""
    items = [a.strip() for a in re.split(r"[,;\n]+", text or "") if a.strip()]
    seen, valid, invalid = set(), [], []
    for a in items:
        key = a.lower()
        if key in seen:
            continue
        seen.add(key)
        (valid if EMAIL_RE.match(a) else invalid).append(a)
    return valid, invalid


# --------------------------------------------------------------------------- settings
def mail_settings():
    """The one MailSettings row (created empty on first use)."""
    from .models import MailSettings
    row = db_session.scalar(select(MailSettings).order_by(MailSettings.id).limit(1))
    if row is None:
        row = MailSettings()
        db_session.add(row)
        try:
            db_session.commit()
        except IntegrityError:
            db_session.rollback()
            row = db_session.scalar(select(MailSettings).order_by(MailSettings.id).limit(1))
    return row


def _fernet():
    from cryptography.fernet import Fernet
    key = hashlib.sha256(("mail-password:" + str(current_app.config["SECRET_KEY"])).encode()).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def encrypt_secret(plain: str) -> str:
    return _fernet().encrypt(plain.encode()).decode() if plain else ""


def decrypt_secret(token: str) -> str:
    if not token:
        return ""
    from cryptography.fernet import InvalidToken
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken as e:
        raise MailError("The saved mail password can no longer be read (the app's secret key changed). "
                        "Enter the password again in Administration → Email reports → Mail server.") from e


def app_url() -> str:
    """Address of the app placed in email links (Mail server setting, else APP_BASE_URL / the site address)."""
    s = mail_settings()
    return ((s.app_url or "").strip() or current_app.config.get("APP_BASE_URL", "")).rstrip("/")


def _sender(s):
    return (s.from_addr or s.username or "").strip()


def env_mail_settings():
    """SMTP_* values still present in backend/.env (only for the one-time "Copy from .env")."""
    c = current_app.config
    if not c.get("SMTP_HOST"):
        return None
    return {"host": c["SMTP_HOST"], "port": c["SMTP_PORT"], "security": c["SMTP_SECURITY"], "username": c["SMTP_USER"],
            "password": c["SMTP_PASSWORD"], "from_addr": c["SMTP_FROM"], "from_name": c["SMTP_FROM_NAME"],
            "timeout": c["SMTP_TIMEOUT"]}


def smtp_status():
    """What the admin page shows about the mail server (never the password)."""
    from .models import iso
    c = current_app.config
    s = mail_settings()
    return {"configured": bool(s.host and _sender(s)),
            "host": s.host, "port": s.port, "security": s.security, "user": s.username,
            "from": _sender(s), "from_address": s.from_addr, "from_name": s.from_name, "timeout": s.timeout,
            "password_set": bool(s.password_enc), "app_url": s.app_url or "",
            "app_url_default": c.get("APP_BASE_URL", ""), "link_base": app_url(),
            "updated_by": s.updated_by_name, "updated_at": iso(s.updated_at),
            "env_available": bool(env_mail_settings()) and not s.host,
            "suppressed": c["MAIL_SUPPRESS_SEND"]}


def mail_ready() -> bool:
    """True when emails can go out (a mail server is set, or tests keep them in memory)."""
    return bool(current_app.config.get("MAIL_SUPPRESS_SEND") or smtp_status()["configured"])


# --------------------------------------------------------------------------- sending
def send_mail(to, subject, html_body, text_body, cc=None, attachments=()):
    """Send one message. attachments: iterable of (filename, bytes, maintype, subtype)."""
    suppress = current_app.config["MAIL_SUPPRESS_SEND"]
    s = mail_settings()
    sender = _sender(s)
    if not suppress and not (s.host and sender):
        raise MailError("Email is not configured. Enter the mail server in Administration → Email reports → Mail server.")
    if not to:
        raise MailError("No recipients")
    cc = [a for a in (cc or []) if a.lower() not in {t.lower() for t in to}]
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((s.from_name or "Facility DSR", sender or "facility-dsr@localhost"))
    msg["To"] = ", ".join(to)
    if cc:
        msg["Cc"] = ", ".join(cc)
    msg["Message-ID"] = make_msgid(domain=(sender or "localhost").split("@")[-1])
    msg.set_content(text_body)
    msg.add_alternative(html_body, subtype="html")
    for filename, data, maintype, subtype in attachments:
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)

    if suppress:  # tests / dry runs: keep the message in memory
        current_app.extensions.setdefault("outbox", []).append(msg)
        return msg
    password = decrypt_secret(s.password_enc)
    timeout = s.timeout or 30
    try:
        if s.security == "ssl":
            server = smtplib.SMTP_SSL(s.host, s.port, timeout=timeout, context=ssl.create_default_context())
        else:
            server = smtplib.SMTP(s.host, s.port, timeout=timeout)
        with server:
            server.ehlo()
            if s.security == "starttls":
                server.starttls(context=ssl.create_default_context())
                server.ehlo()
            if s.username:
                server.login(s.username, password)
            server.send_message(msg, from_addr=sender, to_addrs=list(to) + list(cc))
    except smtplib.SMTPAuthenticationError as e:
        raise MailError("Mail server login failed – check the user name and password in Administration → Email reports → "
                        f"Mail server (Office 365 / Gmail may need an app password). Server said: {e.smtp_code} {e.smtp_error!r}") from e
    except (smtplib.SMTPException, OSError) as e:
        raise MailError(f"Could not send email via {s.host}:{s.port} – {e}") from e
    return msg


# --------------------------------------------------------------------------- the common email layout
TONES = {"info": "#1f66be", "warn": "#b7791f", "danger": "#b42323", "good": "#1f7a4d"}
_FONT = "font-family:Segoe UI,Arial,sans-serif"
_esc = html.escape


def link(path: str) -> str:
    """Full address of an app page ('/compliance?open=3' -> 'https://…/compliance?open=3')."""
    return app_url() + (path if path.startswith("/") else "/" + path)


def button_html(label, path, tone="info", small=False):
    """A button-looking link that works in Outlook and web mail (table cell with a background colour)."""
    pad = "7px 14px" if small else "11px 22px"
    size = "13px" if small else "14px"
    return (f"<table role='presentation' cellspacing='0' cellpadding='0' border='0' style='margin:{'8px 0 4px' if small else '18px 0 6px'}'>"
            f"<tr><td bgcolor='{TONES[tone]}' style='border-radius:6px'>"
            f"<a href='{_esc(link(path))}' target='_blank' style='display:inline-block;padding:{pad};{_FONT};font-size:{size};"
            f"font-weight:600;color:#ffffff;text-decoration:none;border-radius:6px'>{_esc(label)} &rarr;</a></td></tr></table>")


def details_html(rows):
    """[(label, value)] as a two-column facts table. A value may be (text, colour)."""
    if not rows:
        return ""
    trs = []
    for k, v in rows:
        text, colour = v if isinstance(v, tuple) else (v, "#0f172a")
        trs.append(f"<tr><td style='padding:5px 14px 5px 0;color:#6b778c;vertical-align:top;white-space:nowrap'>{_esc(str(k))}</td>"
                   f"<td style='padding:5px 0;color:{colour};font-weight:600'>{_esc(str(text))}</td></tr>")
    return f"<table role='presentation' style='font-size:13.5px;border-collapse:collapse;margin:10px 0'>{''.join(trs)}</table>"


def table_html(head, rows):
    """A simple list table; cells are already-escaped HTML."""
    th = "".join(f"<th align='left' style='padding:6px 10px;background:#f1f4f9;color:#3f4b5f;font-size:12px'>{h}</th>" for h in head)
    trs = "".join("<tr>" + "".join(f"<td style='padding:6px 10px;border-bottom:1px solid #e5e9f0;vertical-align:top'>{c}</td>"
                                   for c in r) + "</tr>" for r in rows)
    return f"<table role='presentation' style='font-size:13px;border-collapse:collapse;margin:10px 0;width:100%'><tr>{th}</tr>{trs}</table>"


def render(*, kicker, title, intro=(), details=(), body_html="", button=None, greeting=None, tone="info",
           why="", text_lines=()):
    """(html, text) of a notification email.
    kicker: small line above the title (what kind of email); intro: paragraphs (plain text);
    details: [(label, value)]; body_html: extra (escaped) HTML; button: (label, path) - the page the email is about;
    why: why the person gets it (footer)."""
    s = mail_settings()
    brand = s.from_name or "Facility DSR"
    colour = TONES.get(tone, TONES["info"])
    paras = "".join(f"<p style='margin:0 0 10px'>{_esc(p)}</p>" for p in intro if p)
    hi = f"<p style='margin:0 0 12px'>Dear {_esc(greeting)},</p>" if greeting else ""
    btn = ""
    if button:
        btn = (button_html(button[0], button[1], tone if tone != "warn" else "info")
               + f"<p style='font-size:11.5px;color:#7a8599;margin:2px 0 0'>Or open this link: "
                 f"<a href='{_esc(link(button[1]))}' style='color:#1f66be'>{_esc(link(button[1]))}</a></p>")
    foot = (f"{_esc(why)} " if why else "") + ("Administrators can switch this email off, change when it is sent or add "
                                                "people in copy in Administration → Email reports → Automatic notifications.")
    page = (f"<div style='background:#f4f6fa;padding:18px 10px'>"
            f"<div style='{_FONT};font-size:14px;color:#0f172a;max-width:680px;margin:0 auto;background:#ffffff;"
            f"border:1px solid #e5e9f0;border-radius:10px;overflow:hidden'>"
            f"<div style='border-top:5px solid {colour};padding:16px 22px 6px'>"
            f"<div style='font-size:11.5px;letter-spacing:.1em;text-transform:uppercase;color:{colour};font-weight:700'>{_esc(brand)} · {_esc(kicker)}</div>"
            f"<div style='font-size:19px;font-weight:700;margin-top:4px;line-height:1.3'>{_esc(title)}</div></div>"
            f"<div style='padding:10px 22px 18px'>{hi}{paras}{details_html(details)}{body_html}{btn}</div>"
            f"<div style='padding:10px 22px 14px;border-top:1px solid #e5e9f0;font-size:11.5px;color:#7a8599'>"
            f"Automatic email from {_esc(brand)} – please do not reply. {foot}</div></div></div>")
    text = [title, ""]
    if greeting:
        text += [f"Dear {greeting},", ""]
    text += [p for p in intro if p]
    text += [f"{k}: {v[0] if isinstance(v, tuple) else v}" for k, v in details]
    text += list(text_lines)
    if button:
        text += ["", f"{button[0]}: {link(button[1])}"]
    text += ["", f"Automatic email from {brand}. {why}".strip()]
    return page, "\n".join(text)
