"""Secure SQLite User Auth, Email OTP Verification, Preferences, Chat History & Admin Notifications.

Security highlights:
  - Password hashing: stdlib hashlib.scrypt with random 16-byte salt + hmac.compare_digest
  - OTPs: 6-digit CSPRNG (secrets.randbelow), stored hashed with 10-min expiry & single-use
  - Sessions: 32-byte URL-safe random tokens with 30-day expiry (HttpOnly cookie supported)
  - Zero hardcoded passwords — admin (Abhaythakur093@gmail.com) registers/resets securely via OTP
    or optional ADMIN_INIT_PASSWORD env variable.
  - Admin signup alerts trigger BOTH in-app Admin Notifications AND the existing Telegram bot
    (when configured in data/whatsapp_config.json).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import smtplib
import sqlite3
import ssl
import threading
import time
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

from src.notifier import load_whatsapp_config, send_whatsapp_message

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "abhayquant.db"
ADMIN_EMAIL = "abhaythakur093@gmail.com"
_DB_LOCK = threading.RLock()
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_OTP_TTL = 600           # 10 minutes
_SESSION_TTL = 86400 * 30  # 30 days

DEFAULT_PREFS = {
    "theme": "dark",
    "home_tab": "stocks",
    "horizon": "Positional",
    "risk_profile": "moderate",
    "watchlist": ["RELIANCE.NS", "TCS.NS", "HDFCBANK.NS", "NVDA"],
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _conn() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(DB_PATH), timeout=10.0, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def init_db() -> None:
    with _DB_LOCK:
        con = _conn()
        try:
            con.executescript(
                """
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    name TEXT NOT NULL,
                    email TEXT NOT NULL UNIQUE,
                    password_hash TEXT NOT NULL,
                    role TEXT NOT NULL DEFAULT 'user',
                    verified INTEGER NOT NULL DEFAULT 1,
                    prefs_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    last_login_at TEXT
                );
                CREATE TABLE IF NOT EXISTS otps (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    email TEXT NOT NULL,
                    purpose TEXT NOT NULL,
                    code_hash TEXT NOT NULL,
                    pending_name TEXT,
                    pending_pw_hash TEXT,
                    expires_at REAL NOT NULL,
                    consumed INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    token TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL,
                    expires_at REAL NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS chat_messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER,
                    role TEXT NOT NULL,
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS admin_notifications (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_type TEXT NOT NULL,
                    user_name TEXT NOT NULL,
                    user_email TEXT NOT NULL,
                    message TEXT NOT NULL,
                    is_read INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS app_settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            # Optional env-based admin bootstrap (never hardcoded!)
            init_pw = os.environ.get("ADMIN_INIT_PASSWORD", "").strip()
            if init_pw:
                row = con.execute("SELECT id FROM users WHERE email = ?", (ADMIN_EMAIL,)).fetchone()
                if not row:
                    con.execute(
                        "INSERT INTO users (name, email, password_hash, role, verified, prefs_json, created_at) VALUES (?, ?, ?, 'admin', 1, ?, ?)",
                        ("Abhay Thakur", ADMIN_EMAIL, hash_password(init_pw), json.dumps(DEFAULT_PREFS), _now_iso()),
                    )
            con.commit()
        finally:
            con.close()


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
    return f"{salt.hex()}:{dk.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        salt_hex, dk_hex = stored_hash.split(":", 1)
        salt = bytes.fromhex(salt_hex)
        expected = bytes.fromhex(dk_hex)
        actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1)
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _hash_otp(email: str, code: str) -> str:
    return hashlib.sha256(f"{email.lower().strip()}:{code.strip()}".encode("utf-8")).hexdigest()


def _normalize_email(email: str) -> str:
    e = (email or "").strip().lower()
    if not _EMAIL_RE.match(e):
        raise ValueError("Please enter a valid email address.")
    return e


def get_setting(key: str, env_fallback: str = "") -> str:
    if env_fallback:
        ev = os.environ.get(env_fallback, "").strip()
        if ev:
            return ev
    with _DB_LOCK:
        con = _conn()
        try:
            row = con.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
            return str(row["value"]).strip() if row else ""
        finally:
            con.close()


def set_setting(key: str, value: str) -> None:
    with _DB_LOCK:
        con = _conn()
        try:
            con.execute(
                "INSERT INTO app_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                (key, (value or "").strip()),
            )
            con.commit()
        finally:
            con.close()


def _mask_secret(val: str) -> str:
    if not val:
        return ""
    return f"••••{val[-4:]}" if len(val) > 4 else "••••"


def get_admin_config_status() -> dict:
    provider = (get_setting("email_provider", "EMAIL_PROVIDER") or "preview").lower()
    brevo_key = get_setting("brevo_api_key", "BREVO_API_KEY")
    resend_key = get_setting("resend_api_key", "RESEND_API_KEY")
    sender_email = get_setting("sender_email", "SENDER_EMAIL") or ADMIN_EMAIL
    gemini_key = get_setting("gemini_api_key", "GEMINI_API_KEY")
    wa_cfg = load_whatsapp_config()
    email_ready = (provider == "brevo" and bool(brevo_key and sender_email)) or (
        provider == "resend" and bool(resend_key and sender_email)
    )
    return {
        "email_provider": provider,
        "email_configured": email_ready,
        "smtp_configured": email_ready,
        "sender_email": sender_email,
        "brevo_configured": bool(brevo_key),
        "brevo_api_key_masked": _mask_secret(brevo_key),
        "resend_configured": bool(resend_key),
        "resend_api_key_masked": _mask_secret(resend_key),
        "gemini_configured": bool(gemini_key),
        "gemini_api_key_masked": _mask_secret(gemini_key),
        "telegram_configured": bool(wa_cfg.get("telegram_bot_token") and wa_cfg.get("telegram_chat_id")),
    }


def _send_email_api(to_email: str, subject: str, body: str) -> bool:
    """Send email over HTTPS via Brevo or Resend API — zero Gmail password needed."""
    provider = (get_setting("email_provider", "EMAIL_PROVIDER") or "preview").lower()
    sender_email = get_setting("sender_email", "SENDER_EMAIL") or ADMIN_EMAIL

    if provider == "brevo":
        key = get_setting("brevo_api_key", "BREVO_API_KEY")
        if not key or not sender_email:
            return False
        try:
            r = requests.post(
                "https://api.brevo.com/v3/smtp/email",
                headers={"api-key": key, "Content-Type": "application/json", "Accept": "application/json"},
                json={
                    "sender": {"name": "AbhayQuant", "email": sender_email},
                    "to": [{"email": to_email}],
                    "subject": subject,
                    "textContent": body,
                },
                timeout=12,
            )
            return 200 <= r.status_code < 300
        except Exception:
            return False

    if provider == "resend":
        key = get_setting("resend_api_key", "RESEND_API_KEY")
        if not key:
            return False
        frm = sender_email if "@" in sender_email and not sender_email.endswith("@gmail.com") else "onboarding@resend.dev"
        try:
            r = requests.post(
                "https://api.resend.com/emails",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "from": f"AbhayQuant <{frm}>",
                    "to": [to_email],
                    "subject": subject,
                    "text": body,
                },
                timeout=12,
            )
            return 200 <= r.status_code < 300
        except Exception:
            return False

    return False


def send_otp_email(to_email: str, code: str, purpose: str, name: str = "") -> dict:
    label = "Verify your AbhayQuant account" if purpose == "register" else "Reset your AbhayQuant password"
    greeting = f"Hi {name}," if name else "Hello,"
    body = (
        f"{greeting}\n\n"
        f"Your 6-digit AbhayQuant verification code is: {code}\n\n"
        f"This code expires in 10 minutes. Do not share it with anyone.\n\n"
        f"— AbhayQuant · Equity Research & Algo"
    )
    sent = _send_email_api(to_email, f"{label} — OTP {code}", body)
    return {
        "email_sent": sent,
        "delivery_mode": "email" if sent else "preview",
        "preview_code": None if sent else code,
    }


def notify_admin_new_user(name: str, email: str) -> dict:
    ts = datetime.now().strftime("%d %b %Y %H:%M")
    msg = f"New user signed up: {name} ({email}) at {ts}."
    with _DB_LOCK:
        con = _conn()
        try:
            con.execute(
                "INSERT INTO admin_notifications (event_type, user_name, user_email, message, is_read, created_at) VALUES ('new_signup', ?, ?, ?, 0, ?)",
                (name, email, msg, _now_iso()),
            )
            con.commit()
        finally:
            con.close()

    tg_sent = False
    try:
        wa_cfg = load_whatsapp_config()
        if wa_cfg.get("telegram_bot_token") and wa_cfg.get("telegram_chat_id"):
            tg_cfg = dict(wa_cfg)
            tg_cfg["enabled"] = True
            tg_cfg["provider"] = "telegram"
            res = send_whatsapp_message(f"AbhayQuant — New Signup\nName: {name}\nEmail: {email}\nTime: {ts}", cfg=tg_cfg)
            tg_sent = bool(res.get("ok"))
    except Exception:
        pass

    mail_sent = _send_email_api(
        ADMIN_EMAIL,
        f"AbhayQuant New Signup: {name}",
        f"A new investor just registered on AbhayQuant:\n\nName: {name}\nEmail: {email}\nTime: {ts}\n",
    )
    return {"telegram_sent": tg_sent, "email_sent": mail_sent}


def _safe_user(row: sqlite3.Row) -> dict:
    try:
        prefs = json.loads(row["prefs_json"] or "{}")
    except Exception:
        prefs = {}
    merged = {**DEFAULT_PREFS, **prefs}
    return {
        "id": int(row["id"]),
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "verified": bool(row["verified"]),
        "prefs": merged,
        "created_at": row["created_at"],
        "last_login_at": row["last_login_at"],
    }


def _create_session(con: sqlite3.Connection, user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    con.execute(
        "INSERT INTO sessions (token, user_id, expires_at, created_at) VALUES (?, ?, ?, ?)",
        (token, user_id, time.time() + _SESSION_TTL, _now_iso()),
    )
    return token


def start_registration(name: str, email: str, password: str) -> dict:
    clean_name = (name or "").strip()
    if len(clean_name) < 2:
        raise ValueError("Please enter your full name.")
    e = _normalize_email(email)
    if len(password or "") < 6:
        raise ValueError("Password must be at least 6 characters long.")

    with _DB_LOCK:
        con = _conn()
        try:
            exists = con.execute("SELECT id FROM users WHERE email = ?", (e,)).fetchone()
            if exists:
                raise ValueError("An account with this email already exists. Please log in or reset password.")
            code = f"{secrets.randbelow(1_000_000):06d}"
            con.execute("UPDATE otps SET consumed = 1 WHERE email = ? AND purpose = 'register' AND consumed = 0", (e,))
            con.execute(
                "INSERT INTO otps (email, purpose, code_hash, pending_name, pending_pw_hash, expires_at, consumed, created_at) VALUES (?, 'register', ?, ?, ?, ?, 0, ?)",
                (e, _hash_otp(e, code), clean_name, hash_password(password), time.time() + _OTP_TTL, _now_iso()),
            )
            con.commit()
        finally:
            con.close()

    delivery = send_otp_email(e, code, "register", name=clean_name)
    return {
        "ok": True,
        "email": e,
        "message": (
            f"A 6-digit OTP has been sent to {e}."
            if delivery["email_sent"]
            else f"No email API key set yet — use the instant preview OTP below to verify {e}."
        ),
        **delivery,
    }


def verify_registration(email: str, otp_code: str) -> dict:
    e = _normalize_email(email)
    code = (otp_code or "").strip()
    if len(code) != 6 or not code.isdigit():
        raise ValueError("Please enter the 6-digit OTP.")

    with _DB_LOCK:
        con = _conn()
        try:
            row = con.execute(
                "SELECT * FROM otps WHERE email = ? AND purpose = 'register' AND consumed = 0 ORDER BY id DESC LIMIT 1",
                (e,),
            ).fetchone()
            if not row:
                raise ValueError("No pending registration OTP found for this email.")
            if float(row["expires_at"]) < time.time():
                raise ValueError("OTP expired. Please request a new code.")
            if not hmac.compare_digest(row["code_hash"], _hash_otp(e, code)):
                raise ValueError("Invalid OTP code. Please check and try again.")
            con.execute("UPDATE otps SET consumed = 1 WHERE id = ?", (row["id"],))
            role = "admin" if e == ADMIN_EMAIL else "user"
            cur = con.execute(
                "INSERT INTO users (name, email, password_hash, role, verified, prefs_json, created_at, last_login_at) VALUES (?, ?, ?, ?, 1, ?, ?, ?)",
                (row["pending_name"], e, row["pending_pw_hash"], role, json.dumps(DEFAULT_PREFS), _now_iso(), _now_iso()),
            )
            uid = cur.lastrowid
            token = _create_session(con, uid)
            urow = con.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
            con.commit()
            user = _safe_user(urow)
        finally:
            con.close()

    notify = notify_admin_new_user(user["name"], user["email"])
    return {"ok": True, "token": token, "user": user, "admin_notified": notify}


def login_user(email: str, password: str) -> dict:
    e = _normalize_email(email)
    if not password:
        raise ValueError("Please enter your password.")
    with _DB_LOCK:
        con = _conn()
        try:
            row = con.execute("SELECT * FROM users WHERE email = ?", (e,)).fetchone()
            if not row:
                if e == ADMIN_EMAIL:
                    raise ValueError("Admin account is not initialized yet. Switch to New Registration or Forgot Password to set your password via OTP.")
                raise ValueError("No account found for this email. Please register first.")
            if not verify_password(password, row["password_hash"]):
                raise ValueError("Incorrect password. Try again or use Forgot Password.")
            con.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (_now_iso(), row["id"]))
            token = _create_session(con, row["id"])
            urow = con.execute("SELECT * FROM users WHERE id = ?", (row["id"],)).fetchone()
            con.commit()
            return {"ok": True, "token": token, "user": _safe_user(urow)}
        finally:
            con.close()


def start_password_reset(email: str) -> dict:
    e = _normalize_email(email)
    with _DB_LOCK:
        con = _conn()
        try:
            row = con.execute("SELECT id, name FROM users WHERE email = ?", (e,)).fetchone()
            if not row:
                if e == ADMIN_EMAIL:
                    raise ValueError("Admin account not registered yet. Use New Registration with your email to create it securely.")
                raise ValueError("No account found for this email.")
            code = f"{secrets.randbelow(1_000_000):06d}"
            con.execute("UPDATE otps SET consumed = 1 WHERE email = ? AND purpose = 'reset' AND consumed = 0", (e,))
            con.execute(
                "INSERT INTO otps (email, purpose, code_hash, expires_at, consumed, created_at) VALUES (?, 'reset', ?, ?, 0, ?)",
                (e, _hash_otp(e, code), time.time() + _OTP_TTL, _now_iso()),
            )
            con.commit()
            name = row["name"]
        finally:
            con.close()

    delivery = send_otp_email(e, code, "reset", name=name)
    return {
        "ok": True,
        "email": e,
        "message": (
            f"A 6-digit password reset OTP has been sent to {e}."
            if delivery["email_sent"]
            else f"No email API key set yet — use the instant preview OTP below to reset password for {e}."
        ),
        **delivery,
    }


def complete_password_reset(email: str, otp_code: str, new_password: str) -> dict:
    e = _normalize_email(email)
    code = (otp_code or "").strip()
    if len(code) != 6 or not code.isdigit():
        raise ValueError("Please enter the 6-digit OTP.")
    if len(new_password or "") < 6:
        raise ValueError("New password must be at least 6 characters long.")

    with _DB_LOCK:
        con = _conn()
        try:
            row = con.execute(
                "SELECT * FROM otps WHERE email = ? AND purpose = 'reset' AND consumed = 0 ORDER BY id DESC LIMIT 1",
                (e,),
            ).fetchone()
            if not row:
                raise ValueError("No pending reset OTP found for this email.")
            if float(row["expires_at"]) < time.time():
                raise ValueError("OTP expired. Please request a new code.")
            if not hmac.compare_digest(row["code_hash"], _hash_otp(e, code)):
                raise ValueError("Invalid OTP code.")
            con.execute("UPDATE otps SET consumed = 1 WHERE id = ?", (row["id"],))
            con.execute("UPDATE users SET password_hash = ?, last_login_at = ? WHERE email = ?", (hash_password(new_password), _now_iso(), e))
            urow = con.execute("SELECT * FROM users WHERE email = ?", (e,)).fetchone()
            con.execute("DELETE FROM sessions WHERE user_id = ?", (urow["id"],))
            token = _create_session(con, urow["id"])
            con.commit()
            return {"ok": True, "token": token, "user": _safe_user(urow)}
        finally:
            con.close()


def get_user_by_token(token: Optional[str]) -> Optional[dict]:
    if not token:
        return None
    with _DB_LOCK:
        con = _conn()
        try:
            row = con.execute(
                """
                SELECT u.* FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.token = ? AND s.expires_at > ?
                """,
                (token, time.time()),
            ).fetchone()
            return _safe_user(row) if row else None
        finally:
            con.close()


def logout_token(token: Optional[str]) -> None:
    if not token:
        return
    with _DB_LOCK:
        con = _conn()
        try:
            con.execute("DELETE FROM sessions WHERE token = ?", (token,))
            con.commit()
        finally:
            con.close()


def update_user_prefs(user_id: int, patch: dict) -> dict:
    with _DB_LOCK:
        con = _conn()
        try:
            row = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            if not row:
                raise ValueError("User not found.")
            try:
                cur = json.loads(row["prefs_json"] or "{}")
            except Exception:
                cur = {}
            merged = {**DEFAULT_PREFS, **cur}
            for k in ("theme", "home_tab", "horizon", "risk_profile"):
                if k in patch and patch[k] is not None:
                    merged[k] = str(patch[k]).strip()
            if "watchlist" in patch and isinstance(patch["watchlist"], list):
                cleaned = [str(x).strip().upper() for x in patch["watchlist"] if str(x).strip()]
                merged["watchlist"] = list(dict.fromkeys(cleaned))[:30]
            name_val = str(patch.get("name") or row["name"]).strip() or row["name"]
            con.execute("UPDATE users SET name = ?, prefs_json = ? WHERE id = ?", (name_val, json.dumps(merged), user_id))
            urow = con.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            con.commit()
            return _safe_user(urow)
        finally:
            con.close()


def get_admin_overview() -> dict:
    with _DB_LOCK:
        con = _conn()
        try:
            users = [_safe_user(r) for r in con.execute("SELECT * FROM users ORDER BY id DESC").fetchall()]
            notifs = [
                {
                    "id": int(r["id"]),
                    "event_type": r["event_type"],
                    "user_name": r["user_name"],
                    "user_email": r["user_email"],
                    "message": r["message"],
                    "is_read": bool(r["is_read"]),
                    "created_at": r["created_at"],
                }
                for r in con.execute("SELECT * FROM admin_notifications ORDER BY id DESC LIMIT 50").fetchall()
            ]
            unread = sum(1 for n in notifs if not n["is_read"])
            return {
                "total_users": len(users),
                "verified_users": sum(1 for u in users if u["verified"]),
                "unread_notifications": unread,
                "users": users,
                "notifications": notifs,
                "config": get_admin_config_status(),
            }
        finally:
            con.close()


def mark_notifications_read() -> None:
    with _DB_LOCK:
        con = _conn()
        try:
            con.execute("UPDATE admin_notifications SET is_read = 1 WHERE is_read = 0")
            con.commit()
        finally:
            con.close()


def save_chat_message(user_id: Optional[int], role: str, content: str) -> None:
    if not user_id:
        return
    with _DB_LOCK:
        con = _conn()
        try:
            con.execute(
                "INSERT INTO chat_messages (user_id, role, content, created_at) VALUES (?, ?, ?, ?)",
                (user_id, role, content[:4000], _now_iso()),
            )
            con.commit()
        finally:
            con.close()


def get_chat_history(user_id: int, limit: int = 30) -> List[dict]:
    with _DB_LOCK:
        con = _conn()
        try:
            rows = con.execute(
                "SELECT role, content, created_at FROM chat_messages WHERE user_id = ? ORDER BY id DESC LIMIT ?",
                (user_id, limit),
            ).fetchall()
            return [{"role": r["role"], "content": r["content"], "created_at": r["created_at"]} for r in reversed(rows)]
        finally:
            con.close()


def clear_chat_history(user_id: int) -> None:
    with _DB_LOCK:
        con = _conn()
        try:
            con.execute("DELETE FROM chat_messages WHERE user_id = ?", (user_id,))
            con.commit()
        finally:
            con.close()


init_db()
