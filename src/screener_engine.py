"""Custom Multi-Filter Stock Screener (Fundamentals + Analyst Targets + CPR / Fib / Trend).

Unifies three research layers into one fast filterable dataset across Indian & US leaders:
  1. Fundamentals : Price, P/E, P/B, ROE %, Debt/Equity, Valuation Verdict, Quality Score
  2. Analysts     : Consensus Rating, Buy %, Total Analysts, Target Mean & Implied Upside %
  3. Technicals   : Daily/Weekly CPR Position, CPR Width (Narrow/Normal/Wide), CPR Signal,
                    EMA200 Trend, RSI(14), and 52W Fibonacci Zone (0.382 / 0.500 / 0.618)
"""

from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import yfinance as yf

from src.cpr import attach_cpr, summarize_latest_cpr
from src.data_loader import fetch_ohlcv
from src.fundamentals import get_stock_fundamentals

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "screener_cache"
_TTL = 900  # 15 min
_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}

INDIA_POOL: List[tuple] = [
    ("RELIANCE.NS", "Reliance Industries"),
    ("HDFCBANK.NS", "HDFC Bank"),
    ("ICICIBANK.NS", "ICICI Bank"),
    ("TCS.NS", "TCS"),
    ("INFY.NS", "Infosys"),
    ("SBIN.NS", "State Bank of India"),
    ("BHARTIARTL.NS", "Bharti Airtel"),
    ("ITC.NS", "ITC"),
    ("LT.NS", "Larsen & Toubro"),
    ("AXISBANK.NS", "Axis Bank"),
    ("KOTAKBANK.NS", "Kotak Mahindra Bank"),
    ("M&M.NS", "Mahindra & Mahindra"),
    ("SUNPHARMA.NS", "Sun Pharma"),
    ("MARUTI.NS", "Maruti Suzuki"),
    ("BAJFINANCE.NS", "Bajaj Finance"),
    ("TITAN.NS", "Titan Company"),
    ("NTPC.NS", "NTPC"),
    ("HCLTECH.NS", "HCL Tech"),
    ("BEL.NS", "Bharat Electronics"),
    ("POWERGRID.NS", "Power Grid"),
    ("TATASTEEL.NS", "Tata Steel"),
    ("ULTRACEMCO.NS", "UltraTech Cement"),
    ("WIPRO.NS", "Wipro"),
    ("DRREDDY.NS", "Dr. Reddy's"),
]

US_POOL: List[tuple] = [
    ("NVDA", "NVIDIA Corp"),
    ("AAPL", "Apple Inc"),
    ("MSFT", "Microsoft Corp"),
    ("AMZN", "Amazon.com Inc"),
    ("GOOGL", "Alphabet Inc"),
    ("META", "Meta Platforms"),
    ("TSLA", "Tesla Inc"),
    ("AVGO", "Broadcom Inc"),
    ("ORCL", "Oracle Corp"),
    ("AMD", "AMD Inc"),
    ("NFLX", "Netflix Inc"),
    ("JPM", "JPMorgan Chase"),
    ("V", "Visa Inc"),
    ("LLY", "Eli Lilly"),
    ("PLTR", "Palantir Tech"),
    ("CRM", "Salesforce Inc"),
    ("COST", "Costco Wholesale"),
    ("XOM", "Exxon Mobil"),
]


def _num(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        x = float(v)
        return None if (math.isnan(x) or math.isinf(x)) else x
    except Exception:
        return None


def _compute_technicals(symbol: str) -> dict:
    try:
        df = fetch_ohlcv(symbol, "1d", "2y")
        if df is None or df.empty or len(df) < 30:
            return {}
        closes = df["Close"]
        last = float(closes.iloc[-1])
        ema200 = float(closes.ewm(span=200, adjust=False).mean().iloc[-1])
        delta = closes.diff()
        gain = delta.clip(lower=0).rolling(14).mean()
        loss = (-delta.clip(upper=0)).rolling(14).mean()
        rs = gain / loss.replace(0, float("nan"))
        rsi = float((100 - (100 / (1 + rs))).iloc[-1])
        if math.isnan(rsi):
            rsi = 50.0

        box = df.tail(min(252, len(df)))
        sh, sl = float(box["High"].max()), float(box["Low"].min())
        rng = sh - sl
        f382 = sh - 0.382 * rng
        f618 = sh - 0.618 * rng
        if last >= f382:
            fib_zone = "Above 0.382"
        elif last >= f618:
            fib_zone = "0.382–0.618 Zone"
        else:
            fib_zone = "Below 0.618"

        dfc = attach_cpr(df, interval="1d", pair="W_to_D")
        cpr = summarize_latest_cpr(dfc, interval="1d", pair="W_to_D")
        return {
            "ema200": round(ema200, 2),
            "above_ema200": last > ema200,
            "rsi14": round(rsi, 1),
            "fib_0382": round(f382, 2),
            "fib_0618": round(f618, 2),
            "fib_zone": fib_zone,
            "cpr_position": cpr.get("position") or "—",
            "cpr_width_type": cpr.get("width_type") or "—",
            "cpr_signal": cpr.get("signal") or "—",
            "cpr_pivot": cpr.get("pivot"),
        }
    except Exception:
        return {}


def _build_screener_row(symbol: str, fallback_name: str, market: str) -> Optional[dict]:
    try:
        t = yf.Ticker(symbol)
        info = t.info or {}
        pt = t.analyst_price_targets or {}
        rs = t.recommendations_summary
        rec = rs.iloc[0].to_dict() if (rs is not None and not rs.empty) else {}

        price = _num(pt.get("current")) or _num(info.get("currentPrice")) or _num(info.get("regularMarketPrice"))
        if price is None:
            return None
        target_mean = _num(pt.get("mean")) or _num(info.get("targetMeanPrice"))
        an_upside = round(((target_mean - price) / price) * 100.0, 1) if (target_mean and price > 0) else None

        sb = int(rec.get("strongBuy") or 0)
        b = int(rec.get("buy") or 0)
        h = int(rec.get("hold") or 0)
        s = int(rec.get("sell") or 0)
        ss = int(rec.get("strongSell") or 0)
        tot = sb + b + h + s + ss
        buy_pct = round(((sb + b) / tot) * 100.0, 1) if tot > 0 else None
        if tot == 0:
            an_rating = "N/A"
        elif (buy_pct or 0) >= 75 and (an_upside is None or an_upside >= 8):
            an_rating = "STRONG BUY"
        elif (buy_pct or 0) >= 55:
            an_rating = "BUY"
        elif (s + ss) / tot >= 0.35:
            an_rating = "SELL"
        else:
            an_rating = "HOLD"

        pe = _num(info.get("trailingPE"))
        pb = _num(info.get("priceToBook"))
        roe = _num(info.get("returnOnEquity"))
        roe_pct = round(roe * 100.0, 1) if roe is not None else None
        de = _num(info.get("debtToEquity"))
        de_x = round(de / 100.0, 2) if de is not None else None
        rev_g = _num(info.get("revenueGrowth"))
        rev_g_pct = round(rev_g * 100.0, 1) if rev_g is not None else None
        mcap = _num(info.get("marketCap"))
        tech = _compute_technicals(symbol)

        # Quick transparent quality score (0-100)
        q = 50
        if roe_pct is not None:
            q += 15 if roe_pct >= 20 else (6 if roe_pct >= 12 else (-8 if roe_pct < 5 else 0))
        if de_x is not None:
            q += 10 if de_x <= 0.5 else (-8 if de_x >= 1.8 else 0)
        if an_upside is not None:
            q += 12 if an_upside >= 15 else (5 if an_upside >= 5 else (-6 if an_upside <= -10 else 0))
        if tech.get("above_ema200"):
            q += 8
        q = max(10, min(98, int(round(q))))

        return {
            "symbol": symbol,
            "name": str(info.get("shortName") or fallback_name),
            "market": market,
            "currency": "INR" if market == "IN" else "USD",
            "sector": str(info.get("sector") or "Equities"),
            "price": round(price, 2),
            "pe": round(pe, 1) if pe is not None else None,
            "pb": round(pb, 2) if pb is not None else None,
            "roe_pct": roe_pct,
            "debt_to_equity": de_x,
            "rev_growth_pct": rev_g_pct,
            "market_cap_b_usd": round(mcap / 1e9, 1) if (mcap and market == "US") else None,
            "market_cap_cr": round(mcap / 1e7, 0) if (mcap and market == "IN") else None,
            "quality_score": q,
            "target_mean": round(target_mean, 2) if target_mean is not None else None,
            "analyst_upside_pct": an_upside,
            "analyst_buy_pct": buy_pct,
            "analyst_count": tot,
            "analyst_rating": an_rating,
            "cpr_position": tech.get("cpr_position") or "—",
            "cpr_width_type": tech.get("cpr_width_type") or "—",
            "cpr_signal": tech.get("cpr_signal") or "—",
            "above_ema200": tech.get("above_ema200"),
            "rsi14": tech.get("rsi14"),
            "fib_zone": tech.get("fib_zone") or "—",
        }
    except Exception:
        return None


def filter_screener_rows(rows: List[dict], filters: dict) -> List[dict]:
    """Pure reusable multi-filter matcher (tested directly in pytest)."""
    out = []
    mkt = (filters.get("market") or "ALL").upper()
    max_pe = _num(filters.get("max_pe"))
    min_roe = _num(filters.get("min_roe"))
    max_de = _num(filters.get("max_de"))
    min_upside = _num(filters.get("min_upside"))
    min_buy_pct = _num(filters.get("min_buy_pct"))
    cpr_pos = (filters.get("cpr_position") or "ALL").upper()
    cpr_w = (filters.get("cpr_width") or "ALL").upper()
    fib_z = (filters.get("fib_zone") or "ALL").lower()
    trend = (filters.get("trend") or "ALL").upper()

    for r in rows:
        if mkt != "ALL" and r.get("market") != mkt:
            continue
        if max_pe is not None and (r.get("pe") is None or r["pe"] <= 0 or r["pe"] > max_pe):
            continue
        if min_roe is not None and (r.get("roe_pct") is None or r["roe_pct"] < min_roe):
            continue
        if max_de is not None and (r.get("debt_to_equity") is None or r["debt_to_equity"] > max_de):
            continue
        if min_upside is not None and (r.get("analyst_upside_pct") is None or r["analyst_upside_pct"] < min_upside):
            continue
        if min_buy_pct is not None and (r.get("analyst_buy_pct") is None or r["analyst_buy_pct"] < min_buy_pct):
            continue
        if cpr_pos != "ALL" and (r.get("cpr_position") or "").upper() != cpr_pos:
            continue
        if cpr_w != "ALL" and (r.get("cpr_width_type") or "").upper() != cpr_w:
            continue
        if fib_z != "all" and (r.get("fib_zone") or "").lower() != fib_z:
            continue
        if trend == "ABOVE" and r.get("above_ema200") is not True:
            continue
        if trend == "BELOW" and r.get("above_ema200") is not False:
            continue
        out.append(r)
    return out


def get_screener_dataset(force_refresh: bool = False) -> dict:
    """Build or serve cached 42-stock multi-factor dataset (India + US)."""
    now = time.time()
    if not force_refresh and _MEM["data"] and (now - _MEM["ts"]) < _TTL:
        return _MEM["data"]

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    disk = CACHE_DIR / "screener_v1.json"
    if not force_refresh and disk.exists():
        try:
            c = json.loads(disk.read_text(encoding="utf-8"))
            if (now - c.get("_ts", 0)) < _TTL and c.get("rows"):
                _MEM["ts"] = c["_ts"]
                _MEM["data"] = c
                return c
        except Exception:
            pass

    rows: List[dict] = []
    tasks = [(s, n, "IN") for s, n in INDIA_POOL] + [(s, n, "US") for s, n in US_POOL]
    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(_build_screener_row, s, n, m) for s, n, m in tasks]
        for f in as_completed(futs):
            res = f.result()
            if res is not None:
                rows.append(res)

    rows.sort(key=lambda r: (r["quality_score"], r["analyst_upside_pct"] or -999), reverse=True)
    payload = {
        "_ts": now,
        "count": len(rows),
        "india_count": sum(1 for r in rows if r["market"] == "IN"),
        "us_count": sum(1 for r in rows if r["market"] == "US"),
        "rows": rows,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if rows:
        _MEM["ts"] = now
        _MEM["data"] = payload
        try:
            disk.write_text(json.dumps(payload), encoding="utf-8")
        except Exception:
            pass
    return payload
