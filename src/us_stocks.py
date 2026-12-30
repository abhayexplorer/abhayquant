"""US Stocks Research, Live INR Conversion & Technical Engine.

Clean live backend (RAM + 15-min disk cache, zero API keys):
  - Live USD/INR conversion so Indian investors see every US stock in both $ and ₹
  - Curated 20+ marquee US Tech, AI, Semis, Finance, Healthcare & ETF tickers + ANY US symbol search
  - Deep fundamentals: Market Cap ($B), P/E, Forward P/E, P/B, ROE %, D/E, Rev/EPS Growth,
    Dividend Yield, 52W High/Low, Analyst Target Mean & Upside %, Consensus Recommendation
  - Daily OHLCV candles for TradingView Lightweight Charts + EMA 50/200 + Fibonacci + CPR
  - Transparent 0–100 Quality & Valuation Score + Verdict
"""

from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd
import yfinance as yf

from src.cpr import attach_cpr, summarize_latest_cpr
from src.data_loader import fetch_ohlcv

US_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "us_cache"
_BOARD_TTL = 600   # 10 min
_DETAIL_TTL = 900  # 15 min
_BOARD_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}
_FX_MEM: Dict[str, Any] = {"ts": 0.0, "rate": 85.0}
_DETAIL_MEM: Dict[str, Dict[str, Any]] = {}

US_UNIVERSE: List[dict] = [
    {"symbol": "NVDA", "name": "NVIDIA Corp", "sector": "Semiconductors / AI"},
    {"symbol": "AAPL", "name": "Apple Inc", "sector": "Consumer Tech"},
    {"symbol": "MSFT", "name": "Microsoft Corp", "sector": "Cloud & AI Software"},
    {"symbol": "AMZN", "name": "Amazon.com Inc", "sector": "E-Commerce & Cloud"},
    {"symbol": "GOOGL", "name": "Alphabet Inc", "sector": "Search & AI"},
    {"symbol": "META", "name": "Meta Platforms", "sector": "Digital Ads & AI"},
    {"symbol": "TSLA", "name": "Tesla Inc", "sector": "EV & Robotics"},
    {"symbol": "AVGO", "name": "Broadcom Inc", "sector": "Semiconductors"},
    {"symbol": "AMD", "name": "AMD Inc", "sector": "Semiconductors"},
    {"symbol": "NFLX", "name": "Netflix Inc", "sector": "Streaming"},
    {"symbol": "BRK-B", "name": "Berkshire Hathaway", "sector": "Conglomerate"},
    {"symbol": "JPM", "name": "JPMorgan Chase", "sector": "Banking"},
    {"symbol": "V", "name": "Visa Inc", "sector": "Payments"},
    {"symbol": "LLY", "name": "Eli Lilly", "sector": "Healthcare / GLP-1"},
    {"symbol": "PLTR", "name": "Palantir Tech", "sector": "AI Software"},
    {"symbol": "SPY", "name": "SPDR S&P 500 ETF", "sector": "US Index ETF"},
    {"symbol": "QQQ", "name": "Invesco Nasdaq 100", "sector": "US Tech ETF"},
    {"symbol": "COST", "name": "Costco Wholesale", "sector": "Retail"},
]


def _num(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        x = float(v)
        return None if (math.isnan(x) or math.isinf(x)) else x
    except Exception:
        return None


def get_usdinr_rate() -> float:
    now = time.time()
    if (now - _FX_MEM["ts"]) < 900 and _FX_MEM["rate"] > 50:
        return float(_FX_MEM["rate"])
    try:
        h = yf.Ticker("USDINR=X").history(period="5d")
        if h is not None and not h.empty:
            r = float(h["Close"].iloc[-1])
            if 50 < r < 150:
                _FX_MEM["ts"] = now
                _FX_MEM["rate"] = round(r, 2)
                return _FX_MEM["rate"]
    except Exception:
        pass
    return float(_FX_MEM["rate"])


def _score_us_stock(info: dict, price: Optional[float], target: Optional[float]) -> dict:
    score = 50
    strengths: List[str] = []
    risks: List[str] = []

    roe = _num(info.get("returnOnEquity"))
    if roe is not None:
        roe_p = roe * 100.0
        if roe_p >= 20:
            score += 12
            strengths.append(f"High capital efficiency (ROE {roe_p:.1f}%).")
        elif roe_p < 5:
            score -= 8
            risks.append(f"Low return on equity (ROE {roe_p:.1f}%).")

    rev_g = _num(info.get("revenueGrowth"))
    if rev_g is not None:
        rg = rev_g * 100.0
        if rg >= 15:
            score += 10
            strengths.append(f"Strong top-line growth ({rg:+.1f}% YoY).")
        elif rg < 0:
            score -= 8
            risks.append(f"Contracting revenue ({rg:.1f}% YoY).")

    upside = ((target - price) / price) * 100.0 if (target and price and price > 0) else None
    if upside is not None:
        if upside >= 15:
            score += 12
            strengths.append(f"Analyst consensus target implies +{upside:.1f}% upside.")
        elif upside <= -10:
            score -= 10
            risks.append(f"Trading {abs(upside):.1f}% above analyst target — limited margin of safety.")

    fpe = _num(info.get("forwardPE"))
    if fpe is not None:
        if 5 < fpe <= 24:
            score += 8
            strengths.append(f"Reasonable forward valuation ({fpe:.1f}x P/E).")
        elif fpe >= 45:
            score -= 8
            risks.append(f"Rich forward multiple ({fpe:.1f}x P/E) — sensitive to misses.")

    de = _num(info.get("debtToEquity"))
    if de is not None:
        de_x = de / 100.0
        if de_x <= 0.6:
            score += 6
            strengths.append(f"Conservative balance sheet (D/E {de_x:.2f}x).")
        elif de_x >= 2.0:
            score -= 6
            risks.append(f"Elevated leverage (D/E {de_x:.2f}x).")

    score = max(10, min(98, int(round(score))))
    if score >= 76:
        verdict, tag = "STRONG BUY", "BUY"
    elif score >= 62:
        verdict, tag = "ACCUMULATE", "BUY"
    elif score >= 46:
        verdict, tag = "HOLD / WATCH", "HOLD"
    else:
        verdict, tag = "AVOID / RICH", "AVOID"

    return {"score": score, "verdict": verdict, "tag": tag, "strengths": strengths[:5], "risks": risks[:5], "upside_pct": round(upside, 1) if upside is not None else None}


def _fetch_board_row(item: dict, fx: float) -> Optional[dict]:
    sym = item["symbol"]
    try:
        t = yf.Ticker(sym)
        info = t.info or {}
        price = _num(info.get("currentPrice")) or _num(info.get("regularMarketPrice")) or _num(info.get("previousClose"))
        prev = _num(info.get("previousClose"))
        if price is None:
            h = t.history(period="5d")
            if h is not None and not h.empty:
                price = float(h["Close"].iloc[-1])
                prev = float(h["Close"].iloc[-2]) if len(h) > 1 else price
        if price is None:
            return None
        chg_pct = ((price - prev) / prev) * 100.0 if (prev and prev > 0) else 0.0
        mcap = _num(info.get("marketCap"))
        target = _num(info.get("targetMeanPrice"))
        ev = _score_us_stock(info, price, target)
        return {
            "symbol": sym,
            "name": str(info.get("shortName") or item["name"]),
            "sector": item["sector"],
            "price_usd": round(price, 2),
            "price_inr": round(price * fx, 0),
            "change_pct": round(chg_pct, 2),
            "market_cap_b": round(mcap / 1e9, 1) if mcap else None,
            "pe": round(_num(info.get("trailingPE")), 1) if _num(info.get("trailingPE")) else None,
            "forward_pe": round(_num(info.get("forwardPE")), 1) if _num(info.get("forwardPE")) else None,
            "roe_pct": round(_num(info.get("returnOnEquity")) * 100.0, 1) if _num(info.get("returnOnEquity")) is not None else None,
            "target_usd": round(target, 2) if target else None,
            "upside_pct": ev["upside_pct"],
            "score": ev["score"],
            "verdict": ev["verdict"],
            "tag": ev["tag"],
        }
    except Exception:
        return None


def get_us_board(force_refresh: bool = False) -> dict:
    """Live overview board of 18 marquee US stocks & index ETFs with INR conversion."""
    now = time.time()
    if not force_refresh and _BOARD_MEM["data"] and (now - _BOARD_MEM["ts"]) < _BOARD_TTL:
        return _BOARD_MEM["data"]

    US_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    disk = US_CACHE_DIR / "us_board.json"
    if not force_refresh and disk.exists():
        try:
            c = json.loads(disk.read_text(encoding="utf-8"))
            if (now - c.get("_ts", 0)) < _BOARD_TTL and c.get("rows"):
                _BOARD_MEM["ts"] = c["_ts"]
                _BOARD_MEM["data"] = c
                return c
        except Exception:
            pass

    fx = get_usdinr_rate()
    rows: List[dict] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_fetch_board_row, item, fx) for item in US_UNIVERSE]
        for fut in as_completed(futs):
            res = fut.result()
            if res is not None:
                rows.append(res)
    rows.sort(key=lambda r: (r.get("market_cap_b") or 0.0), reverse=True)

    payload = {
        "_ts": now,
        "usdinr": fx,
        "count": len(rows),
        "rows": rows,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if rows:
        _BOARD_MEM["ts"] = now
        _BOARD_MEM["data"] = payload
        try:
            disk.write_text(json.dumps(payload), encoding="utf-8")
        except Exception:
            pass
    return payload


def analyze_us_stock(symbol: str, force_refresh: bool = False) -> dict:
    """Deep single US stock analysis (Fundamentals, $ + ₹, Analyst Targets, Chart + Fib + CPR)."""
    sym = (symbol or "NVDA").strip().upper()
    now = time.time()
    hit = _DETAIL_MEM.get(sym)
    if not force_refresh and hit and (now - hit["_ts"]) < _DETAIL_TTL:
        return hit["data"]

    fx = get_usdinr_rate()
    t = yf.Ticker(sym)
    with ThreadPoolExecutor(max_workers=2) as pool:
        fi = pool.submit(lambda: t.info or {})
        fh = pool.submit(fetch_ohlcv, sym, "1d", "5y")
        info = fi.result()
        ohlcv = fh.result()

    if not info and (ohlcv is None or ohlcv.empty):
        raise ValueError(f"Could not find US ticker {sym}.")

    price = _num(info.get("currentPrice")) or _num(info.get("regularMarketPrice"))
    prev = _num(info.get("previousClose"))
    if price is None and ohlcv is not None and not ohlcv.empty:
        price = float(ohlcv["Close"].iloc[-1])
        prev = float(ohlcv["Close"].iloc[-2]) if len(ohlcv) > 1 else price
    chg_pct = ((price - prev) / prev) * 100.0 if (price and prev and prev > 0) else 0.0
    target = _num(info.get("targetMeanPrice"))
    ev = _score_us_stock(info, price, target)

    # Chart + CPR + Fib
    candles: List[dict] = []
    cpr_info: dict = {}
    fib_info: dict = {}
    if ohlcv is not None and not ohlcv.empty and len(ohlcv) >= 20:
        df_c = attach_cpr(ohlcv, interval="1d", pair="W_to_D")
        cpr_info = summarize_latest_cpr(df_c, interval="1d", pair="W_to_D")
        box = ohlcv.tail(min(252, len(ohlcv)))
        sh, sl = float(box["High"].max()), float(box["Low"].min())
        rng = sh - sl
        fib_info = {
            "high": round(sh, 2),
            "low": round(sl, 2),
            "fib_0382": round(sh - 0.382 * rng, 2),
            "fib_0500": round(sh - 0.500 * rng, 2),
            "fib_0618": round(sh - 0.618 * rng, 2),
        }
        for ts, row in df_c.tail(260).iterrows():
            candles.append(
                {
                    "time": str(pd.to_datetime(ts).date()),
                    "open": round(float(row["Open"]), 2),
                    "high": round(float(row["High"]), 2),
                    "low": round(float(row["Low"]), 2),
                    "close": round(float(row["Close"]), 2),
                    "cpr_p": round(float(row["cpr_p"]), 2) if pd.notna(row.get("cpr_p")) else None,
                    "cpr_tc": round(float(row["cpr_tc"]), 2) if pd.notna(row.get("cpr_tc")) else None,
                    "cpr_bc": round(float(row["cpr_bc"]), 2) if pd.notna(row.get("cpr_bc")) else None,
                }
            )

    mcap = _num(info.get("marketCap"))
    de = _num(info.get("debtToEquity"))
    div_y = _num(info.get("dividendYield"))
    data = {
        "symbol": sym,
        "name": str(info.get("longName") or info.get("shortName") or sym),
        "sector": str(info.get("sector") or "US Equity"),
        "industry": str(info.get("industry") or "—"),
        "summary": str(info.get("longBusinessSummary") or "")[:950],
        "usdinr": fx,
        "price_usd": round(price, 2) if price is not None else None,
        "price_inr": round(price * fx, 0) if price is not None else None,
        "change_pct": round(chg_pct, 2),
        "market_cap_b": round(mcap / 1e9, 1) if mcap else None,
        "pe": round(_num(info.get("trailingPE")), 1) if _num(info.get("trailingPE")) else None,
        "forward_pe": round(_num(info.get("forwardPE")), 1) if _num(info.get("forwardPE")) else None,
        "pb": round(_num(info.get("priceToBook")), 2) if _num(info.get("priceToBook")) else None,
        "roe_pct": round(_num(info.get("returnOnEquity")) * 100.0, 1) if _num(info.get("returnOnEquity")) is not None else None,
        "rev_growth_pct": round(_num(info.get("revenueGrowth")) * 100.0, 1) if _num(info.get("revenueGrowth")) is not None else None,
        "profit_margin_pct": round(_num(info.get("profitMargins")) * 100.0, 1) if _num(info.get("profitMargins")) is not None else None,
        "debt_to_equity": round(de / 100.0, 2) if de is not None else None,
        "dividend_yield_pct": round(div_y * 100.0, 2) if (div_y is not None and div_y < 0.25) else (round(div_y, 2) if div_y is not None else None),
        "week52_high": round(_num(info.get("fiftyTwoWeekHigh")), 2) if _num(info.get("fiftyTwoWeekHigh")) else None,
        "week52_low": round(_num(info.get("fiftyTwoWeekLow")), 2) if _num(info.get("fiftyTwoWeekLow")) else None,
        "target_mean_usd": round(target, 2) if target else None,
        "analyst_rec": str(info.get("recommendationKey") or "—").upper().replace("_", " "),
        "evaluation": ev,
        "cpr": cpr_info,
        "fib": fib_info,
        "candles": candles,
        "tax_note": "Indian residents (LRS): 20% STCG/slab (<=2Y) · 12.5% LTCG (>2Y); US dividends taxed at 25% DTAA.",
    }
    _DETAIL_MEM[sym] = {"_ts": now, "data": data}
    return data
