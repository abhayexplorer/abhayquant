"""Plug-and-play multi-broker live price feed layer.

Supports:
  - yahoo    : FREE default (NSE/BSE indices & stocks, US, Crypto, Gold, Forex)
  - binance  : FREE real-time public REST ticker for crypto pairs (no API key needed)
  - zerodha  : Kite Connect LTP API (api_key + access_token)
  - dhan     : DhanHQ Marketfeed LTP API (client_id + access_token)
  - upstox   : Upstox v2 Market Quote API (access_token)
  - angelone : Angel One SmartAPI LTP (api_key + jwt_token)

Credentials are stored locally in `data/broker_config.json` (gitignored).
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

CONFIG_PATH = Path(__file__).resolve().parent.parent / "data" / "broker_config.json"

PROVIDER_INFO: List[dict] = [
    {
        "id": "yahoo",
        "name": "Yahoo Finance (Free Default)",
        "needs_key": False,
        "markets": "NSE/BSE Indices, All NIFTY 50, US, Crypto, Gold, Forex",
        "fields": [],
        "setup": "No login needed. Works immediately out of the box (15-min delayed on NSE; real-time on Crypto/US/FX).",
    },
    {
        "id": "binance",
        "name": "Binance Public Feed (Free Live Crypto)",
        "needs_key": False,
        "markets": "BTC-USD, ETH-USD, SOL-USD (True live millisecond ticks)",
        "fields": [],
        "setup": "No API key needed for public spot prices. Falls back to Yahoo for Indian/US stocks.",
    },
    {
        "id": "zerodha",
        "name": "Zerodha Kite Connect",
        "needs_key": True,
        "markets": "Real-time NSE / BSE / F&O ticks",
        "fields": ["api_key", "access_token"],
        "setup": "Create app at developers.kite.trade, generate daily access_token, paste below.",
    },
    {
        "id": "dhan",
        "name": "DhanHQ API",
        "needs_key": True,
        "markets": "Real-time NSE / BSE / F&O (free API with Dhan account)",
        "fields": ["client_id", "access_token"],
        "setup": "Enable API at web.dhan.co -> My Profile -> DhanHQ Trading APIs, copy Client ID & Token.",
    },
    {
        "id": "upstox",
        "name": "Upstox v2 API",
        "needs_key": True,
        "markets": "Real-time NSE / BSE / F&O",
        "fields": ["access_token"],
        "setup": "Create app at account.upstox.com/developer/apps, paste your OAuth access_token.",
    },
    {
        "id": "angelone",
        "name": "Angel One SmartAPI",
        "needs_key": True,
        "markets": "Real-time NSE / BSE / F&O",
        "fields": ["api_key", "jwt_token"],
        "setup": "Create app at smartapi.angelbroking.com, paste API Key and session JWT token.",
    },
]

# Simple in-memory quote cache to keep polling snappy (5-second TTL)
_QUOTE_CACHE: Dict[str, tuple[float, dict]] = {}
CACHE_TTL_SEC = 10.0

BINANCE_MAP = {
    "BTC-USD": "BTCUSDT",
    "ETH-USD": "ETHUSDT",
    "SOL-USD": "SOLUSDT",
}


def load_broker_config() -> dict:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    if CONFIG_PATH.exists():
        try:
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"active_provider": "yahoo", "credentials": {}}


def save_broker_config(cfg: dict) -> dict:
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    _QUOTE_CACHE.clear()
    return cfg


def masked_broker_config() -> dict:
    cfg = load_broker_config()
    masked_creds: Dict[str, Dict[str, str]] = {}
    for prov, vals in cfg.get("credentials", {}).items():
        masked_creds[prov] = {
            k: (("••••" + v[-4:]) if isinstance(v, str) and len(v) > 4 else ("••••" if v else ""))
            for k, v in vals.items()
        }
    return {
        "active_provider": cfg.get("active_provider", "yahoo"),
        "configured_providers": [
            p for p, vals in cfg.get("credentials", {}).items() if any(vals.values())
        ],
        "masked_credentials": masked_creds,
        "providers": PROVIDER_INFO,
    }


def _yahoo_quote(symbol: str) -> dict:
    import yfinance as yf

    tk = yf.Ticker(symbol)
    fi = tk.fast_info
    price = float(fi.get("lastPrice") or fi.get("regularMarketPrice") or 0.0)
    prev = float(fi.get("previousClose") or fi.get("regularMarketPreviousClose") or price)
    if price <= 0:
        hist = tk.history(period="5d")
        if hist is None or hist.empty:
            raise ValueError(f"No quote for {symbol}")
        price = float(hist["Close"].iloc[-1])
        prev = float(hist["Close"].iloc[-2]) if len(hist) >= 2 else price
    chg = price - prev
    chg_pct = (chg / prev * 100.0) if prev > 0 else 0.0
    return {
        "symbol": symbol,
        "price": round(price, 4 if price < 10 else 2),
        "prev_close": round(prev, 4 if prev < 10 else 2),
        "change": round(chg, 4 if price < 10 else 2),
        "change_pct": round(chg_pct, 2),
        "source": "yahoo",
        "ts": datetime.now(timezone.utc).isoformat(),
    }


def _binance_quote(symbol: str) -> dict:
    pair = BINANCE_MAP.get(symbol.upper())
    if not pair:
        return _yahoo_quote(symbol)
    r = requests.get(
        "https://api.binance.com/api/v3/ticker/24hr",
        params={"symbol": pair},
        timeout=5,
    )
    r.raise_for_status()
    d = r.json()
    price = float(d["lastPrice"])
    prev = float(d["prevClosePrice"])
    chg = float(d["priceChange"])
    chg_pct = float(d["priceChangePercent"])
    return {
        "symbol": symbol,
        "price": round(price, 2),
        "prev_close": round(prev, 2),
        "change": round(chg, 2),
        "change_pct": round(chg_pct, 2),
        "source": "binance",
        "ts": datetime.now(timezone.utc).isoformat(),
    }


def _zerodha_quote(symbol: str, creds: dict) -> dict:
    api_key = creds.get("api_key", "")
    access_token = creds.get("access_token", "")
    if not api_key or not access_token:
        raise ValueError("Zerodha api_key/access_token missing")
    # Map Yahoo ticker to Kite format (e.g. RELIANCE.NS -> NSE:RELIANCE)
    sym_map = {"^NSEI": "NSE:NIFTY 50", "^NSEBANK": "NSE:NIFTY BANK", "^BSESN": "BSE:SENSEX"}
    k_sym = sym_map.get(symbol, f"NSE:{symbol.replace('.NS', '')}" if symbol.endswith(".NS") else symbol)
    r = requests.get(
        "https://api.kite.trade/quote/ltp",
        params={"i": k_sym},
        headers={"X-Kite-Version": "3", "Authorization": f"token {api_key}:{access_token}"},
        timeout=5,
    )
    r.raise_for_status()
    data = r.json().get("data", {}).get(k_sym)
    if not data:
        raise ValueError(f"Zerodha returned no LTP for {k_sym}")
    price = float(data["last_price"])
    return {
        "symbol": symbol,
        "price": round(price, 2),
        "prev_close": None,
        "change": None,
        "change_pct": None,
        "source": "zerodha",
        "ts": datetime.now(timezone.utc).isoformat(),
    }


def _upstox_quote(symbol: str, creds: dict) -> dict:
    token = creds.get("access_token", "")
    if not token:
        raise ValueError("Upstox access_token missing")
    # Upstox needs instrument_key; gracefully report if unmapped
    r = requests.get(
        "https://api.upstox.com/v2/market-quote/ltp",
        params={"instrument_key": f"NSE_INDEX|Nifty 50" if symbol == "^NSEI" else symbol},
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
        timeout=5,
    )
    r.raise_for_status()
    vals = list(r.json().get("data", {}).values())
    if not vals:
        raise ValueError(f"Upstox returned no LTP for {symbol}")
    price = float(vals[0]["last_price"])
    return {
        "symbol": symbol,
        "price": round(price, 2),
        "prev_close": None,
        "change": None,
        "change_pct": None,
        "source": "upstox",
        "ts": datetime.now(timezone.utc).isoformat(),
    }


def fetch_live_quote(symbol: str, provider_override: Optional[str] = None) -> dict:
    """Fetch live/near-live quote using active broker provider with safe Yahoo fallback."""
    cfg = load_broker_config()
    provider = provider_override or cfg.get("active_provider", "yahoo")
    creds = cfg.get("credentials", {}).get(provider, {})

    cache_key = f"{provider}:{symbol}"
    now = time.time()
    if cache_key in _QUOTE_CACHE and (now - _QUOTE_CACHE[cache_key][0]) < CACHE_TTL_SEC:
        return _QUOTE_CACHE[cache_key][1]

    fallback_reason = None
    try:
        if provider == "binance":
            q = _binance_quote(symbol)
        elif provider == "zerodha":
            q = _zerodha_quote(symbol, creds)
        elif provider == "upstox":
            q = _upstox_quote(symbol, creds)
        elif provider in ("dhan", "angelone"):
            # Requires broker-specific numeric securityId/symbolToken mapping for full LTP
            raise ValueError(f"{provider} configured; security-ID map required — using Yahoo fallback")
        else:
            q = _yahoo_quote(symbol)
    except Exception as exc:
        fallback_reason = str(exc)
        try:
            q = _yahoo_quote(symbol)
            q["fallback_from"] = provider
            q["fallback_reason"] = fallback_reason
        except Exception as exc2:
            # Last-resort: latest cached CSV close so UI never breaks offline
            from src.data_loader import CACHE_DIR, load_csv
            safe = symbol.replace("^", "IDX_").replace("=", "_").replace("/", "_")
            matches = sorted(CACHE_DIR.glob(f"{safe}_*.csv"))
            if matches:
                df = load_csv(matches[0])
                price = float(df["Close"].iloc[-1])
                prev = float(df["Close"].iloc[-2]) if len(df) >= 2 else price
                chg = price - prev
                q = {
                    "symbol": symbol,
                    "price": round(price, 4 if price < 10 else 2),
                    "prev_close": round(prev, 4 if prev < 10 else 2),
                    "change": round(chg, 4 if price < 10 else 2),
                    "change_pct": round((chg / prev * 100.0) if prev > 0 else 0.0, 2),
                    "source": "cache",
                    "fallback_reason": str(exc2),
                    "ts": str(df.index[-1]),
                }
            else:
                raise RuntimeError(f"Could not fetch live quote for {symbol}: {exc2}") from exc2

    _QUOTE_CACHE[cache_key] = (now, q)
    return q


def fetch_bulk_quotes(symbols: List[str], provider_override: Optional[str] = None) -> List[dict]:
    out = []
    for sym in symbols:
        try:
            out.append(fetch_live_quote(sym, provider_override=provider_override))
        except Exception as exc:
            out.append({"symbol": sym, "price": None, "change_pct": None, "source": "error", "error": str(exc)})
    return out
