"""Phone alert sender supporting ntfy.sh (free, no signup), Telegram (free bot), and WhatsApp.

Credentials are stored locally in `data/whatsapp_config.json` (gitignored) and never logged.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict

import requests

WA_CONFIG_PATH = Path(__file__).resolve().parent.parent / "data" / "whatsapp_config.json"


def load_whatsapp_config() -> dict:
    WA_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if WA_CONFIG_PATH.exists():
        try:
            return json.loads(WA_CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {
        "enabled": False,
        "provider": "ntfy",       # ntfy | telegram | callmebot | meta_cloud | twilio
        "ntfy_topic": "",         # e.g. my-fib-alerts-9283
        "telegram_bot_token": "",
        "telegram_chat_id": "",
        "phone": "",              # e.g. 919876543210 (country code + number, no +)
        "callmebot_apikey": "",
        "meta_phone_number_id": "",
        "meta_access_token": "",
        "twilio_sid": "",
        "twilio_token": "",
        "twilio_from": "whatsapp:+14155238886",
    }


def save_whatsapp_config(cfg: dict) -> dict:
    WA_CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    WA_CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    return cfg


def _mask(val: str) -> str:
    if not val:
        return ""
    return f"••••{val[-4:]}" if len(val) > 4 else "••••"


def masked_whatsapp_config() -> dict:
    cfg = load_whatsapp_config()
    return {
        "enabled": bool(cfg.get("enabled", False)),
        "provider": cfg.get("provider", "ntfy"),
        "ntfy_topic": cfg.get("ntfy_topic", ""),
        "telegram_bot_token_masked": _mask(cfg.get("telegram_bot_token", "")),
        "telegram_chat_id": cfg.get("telegram_chat_id", ""),
        "phone": cfg.get("phone", ""),
        "callmebot_apikey_masked": _mask(cfg.get("callmebot_apikey", "")),
        "meta_phone_number_id": cfg.get("meta_phone_number_id", ""),
        "meta_access_token_masked": _mask(cfg.get("meta_access_token", "")),
        "twilio_sid_masked": _mask(cfg.get("twilio_sid", "")),
        "twilio_token_masked": _mask(cfg.get("twilio_token", "")),
        "twilio_from": cfg.get("twilio_from", "whatsapp:+14155238886"),
        "configured": _is_configured(cfg),
    }


def _is_configured(cfg: dict) -> bool:
    p = cfg.get("provider", "ntfy")
    if p == "ntfy":
        return bool(str(cfg.get("ntfy_topic", "")).strip())
    if p == "telegram":
        return bool(
            str(cfg.get("telegram_bot_token", "")).strip()
            and str(cfg.get("telegram_chat_id", "")).strip()
        )
    phone = str(cfg.get("phone", "")).strip()
    if not phone:
        return False
    if p == "callmebot":
        return bool(cfg.get("callmebot_apikey", "").strip())
    if p == "meta_cloud":
        return bool(cfg.get("meta_phone_number_id", "").strip() and cfg.get("meta_access_token", "").strip())
    if p == "twilio":
        return bool(cfg.get("twilio_sid", "").strip() and cfg.get("twilio_token", "").strip())
    return False


def format_alert_message(alert: Dict[str, Any]) -> str:
    side = "▲ BUY" if alert.get("direction") == "LONG" else "▼ SELL"
    tag = " [TEST]" if alert.get("is_test") else ""
    trade_type = alert.get("trade_type", "POSITIONAL")
    hold = alert.get("holding_time", "2 – 8 weeks")
    tp1 = alert.get("tp1")
    tp2 = alert.get("tp2")
    qty = alert.get("qty", 0)
    lot_size = alert.get("lot_size", 1)
    lots = alert.get("lots")
    cap_used = alert.get("capital_used")
    exp_loss = alert.get("expected_loss")
    exp_prof = alert.get("expected_profit_total")
    ep1 = alert.get("expected_profit_tp1")
    ep2 = alert.get("expected_profit_tp2")
    rr = alert.get("rr_ratio")
    reason = alert.get("reason", "Fib 0.382/0.618 rule triggered.")

    qty_line = f"{qty}"
    if lot_size and float(lot_size) > 1 and lots is not None:
        qty_line = f"{qty} ({lots} lot × {int(float(lot_size))})"
    if cap_used is not None:
        qty_line += f" | Cash: ₹{float(cap_used):,.0f}"

    lines = [
        f"*{side} SIGNAL{tag} — Fib 0.382/0.618*",
        f"Type: {trade_type} ({alert.get('interval', '1d')})",
        f"Market: {alert.get('name', alert.get('symbol'))} ({alert.get('symbol')})",
        f"Holding Time: {hold}",
        f"Bar: {alert.get('bar_date', '')} | Regime: {alert.get('regime', 'UNKNOWN')}",
        "",
        f"Entry: {alert.get('entry')}",
        f"Stop Loss (1.0): {alert.get('stop_loss')}",
        f"TP1 (65%): {tp1 if tp1 is not None else '-'}",
        f"TP2 (35%): {tp2 if tp2 is not None else '-'}",
        f"Qty: {qty_line}",
    ]
    if exp_loss is not None:
        lines.append(f"Expected Loss (SL): ₹{float(exp_loss):,.0f}")
    if exp_prof is not None:
        split = ""
        if ep1 is not None and ep2 is not None and float(ep2) != 0:
            split = f" (TP1: +₹{float(ep1):,.0f} / TP2: +₹{float(ep2):,.0f})"
        ret_pct = alert.get("expected_return_pct")
        acct_pct = alert.get("account_return_pct")
        pct_txt = ""
        if ret_pct is not None:
            pct_txt = f" [+{float(ret_pct):.2f}% on trade"
            if acct_pct is not None:
                pct_txt += f" / +{float(acct_pct):.2f}% on capital"
            pct_txt += "]"
        lines.append(f"Total Exp. Return: +₹{float(exp_prof):,.0f}{pct_txt}{split}")
    if rr is not None:
        lines.append(f"Risk : Reward: 1 : {rr}")
    lines += ["", f"Reason: {reason}"]
    return "\n".join(lines)


def send_whatsapp_message(text: str, cfg: dict | None = None) -> Dict[str, Any]:
    """Send a phone alert via ntfy.sh, Telegram, or WhatsApp. Never raises on caller side."""
    c = cfg if cfg is not None else load_whatsapp_config()
    provider = c.get("provider", "ntfy")

    try:
        if provider == "ntfy":
            topic = str(c.get("ntfy_topic", "")).strip().strip("/")
            if not topic:
                return {"ok": False, "provider": provider, "error": "ntfy topic name is missing"}
            r = requests.post(
                f"https://ntfy.sh/{topic}",
                data=text.encode("utf-8"),
                headers={"Title": "Fib Trading Alert", "Priority": "high", "Tags": "chart_with_upwards_trend"},
                timeout=10,
            )
            r.raise_for_status()
            return {"ok": True, "provider": provider, "status_code": r.status_code}

        if provider == "telegram":
            tok = str(c.get("telegram_bot_token", "")).strip()
            chat_id = str(c.get("telegram_chat_id", "")).strip()
            if not tok or not chat_id:
                return {"ok": False, "provider": provider, "error": "Telegram bot token or chat ID missing"}
            r = requests.post(
                f"https://api.telegram.org/bot{tok}/sendMessage",
                json={"chat_id": chat_id, "text": text},
                timeout=10,
            )
            r.raise_for_status()
            return {"ok": True, "provider": provider, "status_code": r.status_code}

        phone = "".join(ch for ch in str(c.get("phone", "")) if ch.isdigit())
        if not phone:
            return {"ok": False, "provider": provider, "error": "Recipient WhatsApp number is missing"}

        if provider == "callmebot":
            apikey = str(c.get("callmebot_apikey", "")).strip()
            if not apikey:
                return {"ok": False, "provider": provider, "error": "CallMeBot API key is missing"}
            r = requests.get(
                "https://api.callmebot.com/whatsapp.php",
                params={"phone": phone, "text": text, "apikey": apikey},
                timeout=10,
            )
            r.raise_for_status()
            return {"ok": True, "provider": provider, "status_code": r.status_code}

        if provider == "meta_cloud":
            pid = str(c.get("meta_phone_number_id", "")).strip()
            tok = str(c.get("meta_access_token", "")).strip()
            if not pid or not tok:
                return {"ok": False, "provider": provider, "error": "Meta phone_number_id or access_token missing"}
            r = requests.post(
                f"https://graph.facebook.com/v20.0/{pid}/messages",
                headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json"},
                json={
                    "messaging_product": "whatsapp",
                    "to": phone,
                    "type": "text",
                    "text": {"body": text},
                },
                timeout=10,
            )
            r.raise_for_status()
            return {"ok": True, "provider": provider, "status_code": r.status_code}

        if provider == "twilio":
            sid = str(c.get("twilio_sid", "")).strip()
            tok = str(c.get("twilio_token", "")).strip()
            frm = str(c.get("twilio_from", "whatsapp:+14155238886")).strip()
            if not sid or not tok:
                return {"ok": False, "provider": provider, "error": "Twilio SID or Auth Token missing"}
            r = requests.post(
                f"https://api.twilio.com/2010-04-01/Accounts/{sid}/Messages.json",
                auth=(sid, tok),
                data={"From": frm, "To": f"whatsapp:+{phone}", "Body": text},
                timeout=10,
            )
            r.raise_for_status()
            return {"ok": True, "provider": provider, "status_code": r.status_code}

        return {"ok": False, "provider": provider, "error": f"Unknown provider: {provider}"}
    except Exception as exc:
        return {"ok": False, "provider": provider, "error": str(exc)}
