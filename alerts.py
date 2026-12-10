"""Send the SOS alert by Email (SMTP), SMS (Twilio) and WhatsApp (Twilio or CallMeBot)."""
from __future__ import annotations

import smtplib
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from email.message import EmailMessage
from urllib.parse import quote, quote_plus

import requests

TIMEOUT = 20


def build_message(settings: dict, reason: str, location: dict | None) -> str:
    when = time.strftime("%d %b %Y, %I:%M %p")
    lines = [
        "🚨 SOS ALERT — Silent Signal",
        f"{settings.get('user_name') or 'Someone'} has signalled for HELP.",
        f"Detected: {reason}",
        f"Time: {when}",
    ]
    if location and location.get("lat") is not None:
        lines.append(f"Location: https://maps.google.com/?q={location['lat']:.6f},{location['lng']:.6f}")
    if settings.get("custom_message"):
        lines.append("")
        lines.append(settings["custom_message"])
    return "\n".join(lines)


# ------------------------------------------------------------------ email
def email_subject(settings: dict) -> str:
    return f"🚨 SOS ALERT from {settings.get('user_name') or 'Silent Signal'}"


def send_email(settings: dict, to: str, body: str, snapshot: bytes | None = None):
    user, pwd = settings.get("smtp_user"), settings.get("smtp_password")
    if not (user and pwd and settings.get("smtp_host")):
        raise RuntimeError("Email is not configured (Settings → Email).")
    msg = EmailMessage()
    msg["Subject"] = email_subject(settings)
    msg["From"] = settings.get("smtp_from") or user
    msg["To"] = to
    msg.set_content(body)
    if snapshot:
        msg.add_attachment(snapshot, maintype="image", subtype="jpeg", filename="sos_snapshot.jpg")
    port = int(settings.get("smtp_port") or 587)
    ctx = ssl.create_default_context()
    if port == 465:
        with smtplib.SMTP_SSL(settings["smtp_host"], port, context=ctx, timeout=TIMEOUT) as s:
            s.login(user, pwd)
            s.send_message(msg)
    else:
        with smtplib.SMTP(settings["smtp_host"], port, timeout=TIMEOUT) as s:
            s.starttls(context=ctx)
            s.login(user, pwd)
            s.send_message(msg)


# ------------------------------------------------------------------ twilio
def _twilio(settings: dict, frm: str, to: str, body: str):
    sid, token = settings.get("twilio_account_sid"), settings.get("twilio_auth_token")
    if not (sid and token and frm):
        raise RuntimeError("Twilio is not configured (Settings → SMS / WhatsApp).")
    r = requests.post(
        f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
        data={"From": frm, "To": to, "Body": body},
        auth=(sid, token), timeout=TIMEOUT,
    )
    if r.status_code >= 300:
        try:
            detail = r.json().get("message", r.text)
        except ValueError:
            detail = r.text
        raise RuntimeError(f"Twilio error {r.status_code}: {detail}")


def send_sms(settings: dict, phone: str, body: str):
    _twilio(settings, settings.get("twilio_sms_from", ""), phone, body)


def send_whatsapp(settings: dict, contact: dict, body: str):
    if settings.get("whatsapp_provider") == "callmebot":
        key = contact.get("callmebot_key")
        if not key:
            raise RuntimeError("CallMeBot API key missing for this contact.")
        url = (f"https://api.callmebot.com/whatsapp.php?phone={quote_plus(contact['phone'])}"
               f"&text={quote_plus(body)}&apikey={quote_plus(key)}")
        r = requests.get(url, timeout=TIMEOUT)
        if r.status_code >= 300:
            raise RuntimeError(f"CallMeBot error {r.status_code}: {r.text[:200]}")
        return
    frm = settings.get("twilio_whatsapp_from", "")
    if frm and not frm.startswith("whatsapp:"):
        frm = "whatsapp:" + frm
    _twilio(settings, frm, "whatsapp:" + contact["phone"], body)


# ------------------------------------------------------------------ fan-out
def dispatch(settings: dict, contacts: list[dict], body: str, snapshot: bytes | None = None) -> list[dict]:
    """Send to every active contact on every chosen channel in parallel."""
    jobs = []
    for c in contacts:
        if not c.get("active", True):
            continue
        if c.get("via_whatsapp") and c.get("phone"):
            jobs.append((c, "whatsapp", lambda c=c: send_whatsapp(settings, c, body)))
        if c.get("via_sms") and c.get("phone"):
            jobs.append((c, "sms", lambda c=c: send_sms(settings, c["phone"], body)))
        if c.get("via_email") and c.get("email"):
            jobs.append((c, "email", lambda c=c: send_email(settings, c["email"], body, snapshot)))

    def run(job):
        contact, channel, fn = job
        base = {"id": contact.get("id"), "contact": contact["name"], "channel": channel}
        try:
            fn()
            return {**base, "ok": True, "detail": "sent"}
        except Exception as e:  # report every failure on the dashboard
            return {**base, "ok": False, "detail": str(e)[:300]}

    if not jobs:
        return []
    with ThreadPoolExecutor(max_workers=min(8, len(jobs))) as pool:
        return list(pool.map(run, jobs))


# ------------------------------------------------------------------ manual fallback (no keys)
def fallback_links(settings: dict, contacts: list[dict], body: str, results: list[dict]) -> list[dict]:
    """Click-to-send links for every contact whose automatic message failed.

    Needs no API key: WhatsApp (wa.me) and Gmail open in the browser with the
    alert (and location link) already typed; the user only presses Send.
    """
    failed: dict[str, set] = {}
    for r in results:
        if not r.get("ok"):
            failed.setdefault(r.get("id") or r.get("contact"), set()).add(r.get("channel"))
    text = quote(body, safe="")
    subject = quote(email_subject(settings), safe="")
    links = []
    for c in contacts:
        bad = failed.get(c.get("id") or c.get("name"), set())
        item = {"name": c["name"]}
        if c.get("phone") and bad & {"whatsapp", "sms"}:
            item["whatsapp"] = f"https://wa.me/{c['phone'].lstrip('+')}?text={text}"
        if c.get("email") and "email" in bad:
            to = quote(c["email"], safe="@")
            item["gmail"] = f"https://mail.google.com/mail/?view=cm&fs=1&to={to}&su={subject}&body={text}"
            item["mailto"] = f"mailto:{to}?subject={subject}&body={text}"   # phone: opens the mail app
        if len(item) > 1:
            links.append(item)
    return links
