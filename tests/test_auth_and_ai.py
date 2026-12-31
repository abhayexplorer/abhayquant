"""Unit tests for secure User Auth, Email OTP Verification, Admin Notify & AI AskBot."""

from __future__ import annotations

from contextlib import closing
from unittest.mock import patch

import pytest

import src.auth_store as auth_store
from src.ai_assistant import ask_ai_assistant


@pytest.fixture()
def temp_auth_db(tmp_path, monkeypatch):
    db_file = tmp_path / "test_users.db"
    monkeypatch.setattr(auth_store, "DB_PATH", db_file)
    auth_store.init_db()
    return db_file


def _set_otp(email: str, purpose: str, code: str) -> None:
    with closing(auth_store._conn()) as con:
        con.execute(
            "UPDATE otps SET code_hash = ? WHERE email = ? AND purpose = ?",
            (auth_store._hash_otp(email, code), email.lower(), purpose),
        )
        con.commit()


def test_register_verify_login_reset_and_admin_notify(temp_auth_db):
    with (
        patch.object(auth_store, "send_otp_email", return_value={"email_sent": False, "delivery_mode": "preview", "preview_code": "123456"}),
        patch.object(auth_store, "send_whatsapp_message", return_value={"ok": True}) as mock_tg,
        patch.object(auth_store, "load_whatsapp_config", return_value={"telegram_bot_token": "tok", "telegram_chat_id": "123"}),
        patch.object(auth_store, "_send_gmail_smtp", return_value=False),
    ):
        start = auth_store.start_registration("Ravi Sharma", "ravi@example.com", "secret123")
        assert start["ok"] is True

        _set_otp("ravi@example.com", "register", "654321")
        ver = auth_store.verify_registration("ravi@example.com", "654321")
        assert ver["ok"] is True
        assert ver["user"]["email"] == "ravi@example.com"
        assert ver["user"]["role"] == "user"
        assert ver["admin_notified"]["telegram_sent"] is True
        assert mock_tg.called

        ov = auth_store.get_admin_overview()
        assert ov["total_users"] == 1
        assert ov["unread_notifications"] == 1
        assert ov["notifications"][0]["user_email"] == "ravi@example.com"

        lg = auth_store.login_user("ravi@example.com", "secret123")
        assert lg["ok"] is True
        assert auth_store.get_user_by_token(lg["token"])["name"] == "Ravi Sharma"

        with pytest.raises(ValueError):
            auth_store.login_user("ravi@example.com", "wrongpw")

        updated = auth_store.update_user_prefs(ver["user"]["id"], {"theme": "light", "risk_profile": "aggressive", "watchlist": ["NVDA", "tcs.ns"]})
        assert updated["prefs"]["theme"] == "light"
        assert updated["prefs"]["risk_profile"] == "aggressive"
        assert updated["prefs"]["watchlist"] == ["NVDA", "TCS.NS"]

        auth_store.start_password_reset("ravi@example.com")
        _set_otp("ravi@example.com", "reset", "112233")
        rs = auth_store.complete_password_reset("ravi@example.com", "112233", "newpass456")
        assert rs["ok"] is True
        assert auth_store.login_user("ravi@example.com", "newpass456")["ok"] is True


def test_admin_email_gets_admin_role_via_otp(temp_auth_db):
    with (
        patch.object(auth_store, "send_otp_email", return_value={"email_sent": False, "delivery_mode": "preview", "preview_code": "000000"}),
        patch.object(auth_store, "notify_admin_new_user", return_value={"telegram_sent": False, "email_sent": False}),
    ):
        auth_store.start_registration("Abhay Thakur", "Abhaythakur093@gmail.com", "adminpass99")
        _set_otp("abhaythakur093@gmail.com", "register", "998877")
        ver = auth_store.verify_registration("Abhaythakur093@gmail.com", "998877")
        assert ver["user"]["role"] == "admin"


def test_ai_assistant_falls_back_gracefully_without_key(temp_auth_db):
    with patch("src.ai_assistant.get_setting", return_value=""):
        res = ask_ai_assistant("Design a safe plan for 5 lakh", user=None)
        assert res["engine"] == "abhayquant-live"
        assert "Gemini API key" in res["answer"]
