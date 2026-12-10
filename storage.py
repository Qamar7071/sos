"""Small JSON storage for settings, emergency contacts and the alert log.

Everything lives in ./data (ignored by git) on the user's own computer.
"""
from __future__ import annotations

import copy
import json
import re
import secrets
import threading
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
SETTINGS_PATH = DATA_DIR / "settings.json"
CONTACTS_PATH = DATA_DIR / "contacts.json"
LOG_PATH = DATA_DIR / "alerts_log.json"
PHONE_KEY_PATH = DATA_DIR / "phone_access_key.txt"
PHONE_CERT_BASE = DATA_DIR / "phone_cert"   # -> phone_cert.crt / phone_cert.key

SECRET_FIELDS = ("smtp_password", "twilio_auth_token")

DEFAULT_SETTINGS = {
    "user_name": "Silent Signal user",
    "custom_message": "I need help. Please contact me or call emergency services.",
    "auto_send": True,
    "countdown_seconds": 5,
    "cooldown_seconds": 60,
    "trigger_hand_signal": True,
    "trigger_model": True,
    "trigger_labels": ["help", "danger"],
    "model_confidence": 0.70,
    "model_consecutive": 3,
    "share_location": True,
    # Email (SMTP) — e.g. Gmail: smtp.gmail.com:587 with an App Password
    "smtp_host": "smtp.gmail.com",
    "smtp_port": 587,
    "smtp_user": "",
    "smtp_password": "",
    "smtp_from": "",
    # Twilio (SMS + WhatsApp)
    "twilio_account_sid": "",
    "twilio_auth_token": "",
    "twilio_sms_from": "",
    "twilio_whatsapp_from": "whatsapp:+14155238886",
    # WhatsApp provider: "twilio" or "callmebot" (free, per-contact API key)
    "whatsapp_provider": "twilio",
}

PHONE_RE = re.compile(r"^\+[1-9]\d{7,14}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

_lock = threading.Lock()


def _read(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return copy.deepcopy(default)


def _write(path: Path, data):
    DATA_DIR.mkdir(exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


# ---------------------------------------------------------------- settings
def load_settings() -> dict:
    with _lock:
        s = copy.deepcopy(DEFAULT_SETTINGS)
        s.update(_read(SETTINGS_PATH, {}))
        return s


def public_settings() -> dict:
    """Settings safe to send to the browser: secrets replaced by a flag."""
    s = load_settings()
    for key in SECRET_FIELDS:
        s[key + "_set"] = bool(s.get(key))
        s[key] = ""
    return s


def save_settings(update: dict) -> dict:
    with _lock:
        s = copy.deepcopy(DEFAULT_SETTINGS)
        s.update(_read(SETTINGS_PATH, {}))
        for key, default in DEFAULT_SETTINGS.items():
            if key not in update:
                continue
            value = update[key]
            if key in SECRET_FIELDS and not value:
                continue  # empty secret field = keep the stored one
            if isinstance(default, bool):
                value = bool(value)
            elif isinstance(default, int):
                value = int(value)
            elif isinstance(default, float):
                value = float(value)
            elif isinstance(default, list):
                if isinstance(value, str):
                    value = [v.strip() for v in value.split(",") if v.strip()]
                value = list(value)
            else:
                value = str(value).strip()
            s[key] = value
        s["countdown_seconds"] = max(0, min(60, s["countdown_seconds"]))
        s["cooldown_seconds"] = max(10, s["cooldown_seconds"])
        s["model_confidence"] = max(0.3, min(0.99, s["model_confidence"]))
        s["model_consecutive"] = max(1, min(20, s["model_consecutive"]))
        _write(SETTINGS_PATH, s)
    return public_settings()


# ---------------------------------------------------------------- contacts
def load_contacts() -> list[dict]:
    with _lock:
        return _read(CONTACTS_PATH, [])


def validate_contact(c: dict) -> dict:
    name = str(c.get("name", "")).strip()
    phone = re.sub(r"[\s\-()]", "", str(c.get("phone", "")))
    email = str(c.get("email", "")).strip()
    if not name:
        raise ValueError("Name is required.")
    if phone and not PHONE_RE.match(phone):
        raise ValueError("Phone must be in international format, e.g. +923001234567")
    if email and not EMAIL_RE.match(email):
        raise ValueError("Email address is not valid.")
    if not phone and not email:
        raise ValueError("Add at least a phone number or an email.")
    return {
        "name": name,
        "phone": phone,
        "email": email,
        "relation": str(c.get("relation", "")).strip(),
        "callmebot_key": str(c.get("callmebot_key", "")).strip(),
        "via_whatsapp": bool(c.get("via_whatsapp", True)) and bool(phone),
        "via_sms": bool(c.get("via_sms", True)) and bool(phone),
        "via_email": bool(c.get("via_email", True)) and bool(email),
        "active": bool(c.get("active", True)),
    }


def add_contact(c: dict) -> dict:
    contact = validate_contact(c)
    contact["id"] = uuid.uuid4().hex[:10]
    contact["created"] = time.time()
    with _lock:
        contacts = _read(CONTACTS_PATH, [])
        contacts.append(contact)
        _write(CONTACTS_PATH, contacts)
    return contact


def update_contact(cid: str, c: dict) -> dict:
    with _lock:
        contacts = _read(CONTACTS_PATH, [])
        for i, old in enumerate(contacts):
            if old["id"] == cid:
                merged = {**old, **c}
                new = validate_contact(merged)
                new["id"], new["created"] = cid, old.get("created", time.time())
                contacts[i] = new
                _write(CONTACTS_PATH, contacts)
                return new
    raise KeyError(cid)


def delete_contact(cid: str) -> bool:
    with _lock:
        contacts = _read(CONTACTS_PATH, [])
        kept = [c for c in contacts if c["id"] != cid]
        _write(CONTACTS_PATH, kept)
        return len(kept) != len(contacts)


# ---------------------------------------------------------------- alert log
def append_log(entry: dict):
    with _lock:
        log = _read(LOG_PATH, [])
        log.insert(0, entry)
        _write(LOG_PATH, log[:200])


def load_log(limit: int = 50) -> list[dict]:
    with _lock:
        return _read(LOG_PATH, [])[:limit]


# ---------------------------------------------------------------- phone mode
def phone_access_key() -> str:
    """Secret that a phone needs once (in the link) to open the dashboard over Wi-Fi."""
    try:
        key = PHONE_KEY_PATH.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        key = ""
    if not key:
        key = secrets.token_urlsafe(6)
        DATA_DIR.mkdir(exist_ok=True)
        PHONE_KEY_PATH.write_text(key, encoding="utf-8")
    return key


def phone_cert() -> tuple[str, str]:
    """Self-signed HTTPS certificate: phone browsers only share GPS location over HTTPS."""
    crt, key = PHONE_CERT_BASE.with_suffix(".crt"), PHONE_CERT_BASE.with_suffix(".key")
    if not (crt.exists() and key.exists()):
        from werkzeug.serving import make_ssl_devcert  # needs the 'cryptography' package
        DATA_DIR.mkdir(exist_ok=True)
        make_ssl_devcert(str(PHONE_CERT_BASE), host="silent-signal.local")
    return str(crt), str(key)
