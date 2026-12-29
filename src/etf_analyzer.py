"""Multi-source Indian ETF Deep Analyzer & Quant Engine.

Clean live public sources (parallel fetch + RAM/12h disk cache, zero API keys):
  1. NSE India Live ETF Feed (nseindia.com/api/etf) : All ~373 live NSE ETFs, LTP, iNAV,
                                                      Premium/Discount %, Volume, Traded Value, 52W range
  2. Groww ETF & MF APIs                            : ISIN-verified AUM, Expense Ratio, Holdings,
                                                      Sector/Asset split, Alpha/Beta/Sharpe/Sortino,
                                                      Category Averages/Ranks, Fund Manager, Benchmark
  3. AMFI (api.mfapi.in)                            : Official daily NAV history for exact
                                                      Market-vs-NAV Tracking Difference & Spread stats
  4. Yahoo Finance ({SYMBOL}.NS)                    : Daily OHLCV history for Lightweight Charts,
                                                      EMA50/200, RSI-14, Fibonacci, CPR, Liquidity,
                                                      Max Drawdown, Calmar & Rolling 3Y Consistency
"""

from __future__ import annotations

import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter

from src.cpr import attach_cpr, summarize_latest_cpr
from src.data_loader import fetch_ohlcv
from src.mutual_funds import _f, _fetch_groww_detail, _fetch_mfapi, compute_nav_quant


def _parse_groww_allocations(groww_d: dict) -> dict:
    raw_holdings = (groww_d or {}).get("holdings") or []
    holdings: List[dict] = []
    sec_map: Dict[str, float] = {}
    asset_map: Dict[str, float] = {}
    for h in raw_holdings:
        wt = _f(h.get("corpus_per")) or 0.0
        nm = str(h.get("company_name") or "").strip()
        sec = str(h.get("sector_name") or "Others").strip() or "Others"
        nat = str(h.get("nature_name") or "Other").strip() or "Other"
        if wt > 0:
            asset_map[nat] = asset_map.get(nat, 0.0) + wt
            if "equity" in nat.lower() or "foreign" in nat.lower():
                sec_map[sec] = sec_map.get(sec, 0.0) + wt
        holdings.append(
            {
                "name": nm,
                "sector": sec,
                "asset": nat,
                "weight_pct": round(wt, 2),
                "rating": h.get("rating") or "",
            }
        )
    holdings.sort(key=lambda x: x["weight_pct"], reverse=True)
    sectors = [{"sector": k, "weight_pct": round(v, 2)} for k, v in sorted(sec_map.items(), key=lambda x: x[1], reverse=True)[:12]]
    assets = [{"asset": k, "weight_pct": round(v, 2)} for k, v in sorted(asset_map.items(), key=lambda x: x[1], reverse=True)]
    return {"holdings": holdings[:40], "total_holdings": len(holdings), "sectors": sectors, "assets": assets}

ETF_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "etf_cache"
ETF_CACHE_TTL = 12 * 3600
NSE_LIST_TTL = 300  # 5 min for live NSE ETF table
_ETF_MEM: Dict[str, dict] = {}
_NSE_LIST_MEM: Dict[str, Any] = {"ts": 0.0, "timestamp": "", "rows": []}
_CACHE_V = 1

_SESSION = requests.Session()
_SESSION.mount("https://", HTTPAdapter(pool_connections=12, pool_maxsize=12))
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
    "Accept": "application/json",
    "Referer": "https://www.nseindia.com/market-data/exchange-traded-funds-etf",
}

# Pre-verified popular Indian ETFs across all major asset classes for instant loads
POPULAR_ETFS: List[dict] = [
    {"symbol": "NIFTYBEES", "name": "Nippon India ETF Nifty 50 BeES", "cat": "Equity Index", "mf_slug": "nippon-india-etf-nifty-bees", "amfi_code": "140084"},
    {"symbol": "SETFNIF50", "name": "SBI Nifty 50 ETF", "cat": "Equity Index", "mf_slug": "sbi-etf-nifty-50", "amfi_code": "135106"},
    {"symbol": "JUNIORBEES", "name": "Nippon India ETF Nifty Next 50", "cat": "Equity Index", "mf_slug": "nippon-india-etf-junior-bees", "amfi_code": "140085"},
    {"symbol": "BANKBEES", "name": "Nippon India ETF Nifty Bank BeES", "cat": "Sectoral", "mf_slug": "nippon-india-etf-bank-bees", "amfi_code": "140087"},
    {"symbol": "MID150BEES", "name": "Nippon India ETF Nifty Midcap 150", "cat": "Mid/Small Cap", "mf_slug": "nippon-india-etf-nifty-midcap-150-growth", "amfi_code": "146271"},
    {"symbol": "HDFCSML250", "name": "HDFC Nifty Smallcap 250 ETF", "cat": "Mid/Small Cap", "mf_slug": "hdfc-nifty-smallcap-250-etf-growth", "amfi_code": "151375"},
    {"symbol": "GOLDBEES", "name": "Nippon India ETF Gold BeES", "cat": "Gold", "mf_slug": "nippon-india-etf-gold-bees", "amfi_code": "140088"},
    {"symbol": "SILVERBEES", "name": "Nippon India Silver ETF", "cat": "Silver", "mf_slug": "nippon-india-silver-etf-growth", "amfi_code": "149758"},
    {"symbol": "MON100", "name": "Motilal Oswal Nasdaq 100 ETF", "cat": "International", "mf_slug": "motilal-oswal-most-shares-nasdaq-100-etf", "amfi_code": "114984"},
    {"symbol": "ITBEES", "name": "Nippon India ETF Nifty IT", "cat": "Sectoral", "mf_slug": "nippon-india-etf-nifty-it-growth", "amfi_code": "148408"},
    {"symbol": "PHARMABEES", "name": "Nippon India Nifty Pharma ETF", "cat": "Sectoral", "mf_slug": "nippon-india-nifty-pharma-etf-growth", "amfi_code": "149008"},
    {"symbol": "AUTOBEES", "name": "Nippon India Nifty Auto ETF", "cat": "Sectoral", "mf_slug": "nippon-india-nifty-auto-etf-growth", "amfi_code": "149465"},
    {"symbol": "PSUBNKBEES", "name": "Nippon India ETF PSU Bank BeES", "cat": "Sectoral", "mf_slug": "nippon-india-etf-psu-bank-bees", "amfi_code": "140089"},
    {"symbol": "CPSEETF", "name": "CPSE ETF", "cat": "PSU / Thematic", "mf_slug": "cpse-etf", "amfi_code": "140107"},
    {"symbol": "ICICIB22", "name": "BHARAT 22 ETF", "cat": "PSU / Thematic", "mf_slug": "bharat-22-etf-growth", "amfi_code": "141957"},
    {"symbol": "MODEFENCE", "name": "Motilal Oswal Nifty India Defence ETF", "cat": "PSU / Thematic", "mf_slug": "motilal-oswal-nifty-india-defence-etf", "amfi_code": "152846"},
    {"symbol": "LIQUIDBEES", "name": "Nippon India ETF Liquid BeES", "cat": "Debt / Liquid", "mf_slug": "", "amfi_code": ""},
]
_POPULAR_BY_SYM = {x["symbol"]: x for x in POPULAR_ETFS}


def classify_etf_category(symbol: str, assets: str = "", name: str = "") -> str:
    txt = f"{symbol} {assets} {name}".lower()
    if any(k in txt for k in ("liquid", "1d rate", "gilt", "g-sec", "gsec", "bharat bond", "sdl", "treasury", "govt sec", "government sec", "corporate bond", "debt")):
        return "Debt / Liquid"
    if "gold" in txt and "silver" not in txt:
        return "Gold"
    if "silver" in txt:
        return "Silver"
    if any(k in txt for k in ("nasdaq", "s&p 500", "fang", "hang seng", "msci", "us tech", "mon100", "mafang", "hngsn", "international")):
        return "International"
    if any(k in txt for k in ("midcap", "mid cap", "smallcap", "small cap", "microcap")):
        return "Mid/Small Cap"
    if any(k in txt for k in ("momentum", "alpha", "low vol", "value 20", "quality 30", "equal weight", "smart beta", "multifactor")):
        return "Factor / Smart Beta"
    if any(k in txt for k in ("cpse", "bharat 22", "bharat22", "defence", "defense", "infra", "rail", "ev ", "new age", "manufacturing", "psu ", "psubnk")):
        return "PSU / Thematic"
    if any(k in txt for k in ("bank", "it ", "nifty it", "pharma", "auto", "fmcg", "metal", "realty", "health", "energy", "oil", "media", "consumer", "financial", "finserv")):
        return "Sectoral"
    return "Equity Index"


def fetch_nse_etf_universe(force_refresh: bool = False) -> Dict[str, Any]:
    """Fetch all ~373 live NSE ETFs with LTP, iNAV, Premium/Discount %, Volume & Traded Value."""
    now = time.time()
    if not force_refresh and _NSE_LIST_MEM["rows"] and (now - _NSE_LIST_MEM["ts"]) < NSE_LIST_TTL:
        return _NSE_LIST_MEM

    disk_path = ETF_CACHE_DIR / "_nse_etf_universe.json"
    rows: List[dict] = []
    ts_str = ""
    try:
        r = _SESSION.get("https://www.nseindia.com/api/etf", headers=_HEADERS, timeout=10)
        if r.status_code == 200:
            payload = r.json() or {}
            ts_str = str(payload.get("timestamp") or "")
            for item in (payload.get("data") or []):
                sym = str(item.get("symbol") or "").strip().upper()
                if not sym:
                    continue
                ltp = _f(item.get("ltP"))
                inav = _f(item.get("nav"))
                prem_pct = round(((ltp - inav) / inav) * 100.0, 2) if (ltp and inav and inav > 0) else None
                trd_val_raw = _f(item.get("trdVal"))
                trd_val_cr = round(trd_val_raw / 1e7, 2) if trd_val_raw is not None else None
                assets = str(item.get("assets") or "").strip()
                pop = _POPULAR_BY_SYM.get(sym)
                cat = pop["cat"] if pop else classify_etf_category(sym, assets, pop["name"] if pop else "")
                rows.append(
                    {
                        "symbol": sym,
                        "name": pop["name"] if pop else assets or sym,
                        "assets": assets,
                        "category": cat,
                        "ltp": ltp,
                        "inav": round(inav, 4) if inav else None,
                        "premium_pct": prem_pct,
                        "open": _f(item.get("open")),
                        "high": _f(item.get("high")),
                        "low": _f(item.get("low")),
                        "prev_close": _f(item.get("prevClose")),
                        "change": _f(item.get("chn")),
                        "change_pct": _f(item.get("per")),
                        "volume": int(_f(item.get("qty")) or 0),
                        "traded_val_cr": trd_val_cr,
                        "week52_high": _f(item.get("wkhi")),
                        "week52_low": _f(item.get("wklo")),
                        "near_wkh_pct": round(_f(item.get("nearWKH")), 2) if _f(item.get("nearWKH")) is not None else None,
                        "near_wkl_pct": round(_f(item.get("nearWKL")), 2) if _f(item.get("nearWKL")) is not None else None,
                        "ret_30d": _f(item.get("perChange30d")),
                        "ret_365d": _f(item.get("perChange365d")),
                        "ex_date": str(item.get("xDt") or "").strip(),
                        "corp_action": str(item.get("cAct") or "").strip(),
                    }
                )
            if rows:
                ETF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
                try:
                    disk_path.write_text(json.dumps({"timestamp": ts_str, "rows": rows}), encoding="utf-8")
                except Exception:
                    pass
    except Exception:
        pass

    if not rows and disk_path.exists():
        try:
            cached = json.loads(disk_path.read_text(encoding="utf-8"))
            rows = cached.get("rows") or []
            ts_str = cached.get("timestamp") or ""
        except Exception:
            pass

    if rows:
        rows.sort(key=lambda x: x.get("traded_val_cr") or 0.0, reverse=True)
        _NSE_LIST_MEM["ts"] = now
        _NSE_LIST_MEM["timestamp"] = ts_str
        _NSE_LIST_MEM["rows"] = rows
    return _NSE_LIST_MEM


def search_etfs(query: str = "", category: str = "", sort_by: str = "traded_val_cr", limit: int = 30) -> List[dict]:
    """Search & filter across all live NSE ETFs."""
    uni = fetch_nse_etf_universe()
    rows = list(uni.get("rows") or [])
    q = (query or "").strip().lower()
    cat = (category or "").strip()

    if cat and cat.lower() != "all":
        rows = [r for r in rows if r.get("category", "").lower() == cat.lower()]

    if q:
        rows = [
            r for r in rows
            if q in r["symbol"].lower() or q in r.get("name", "").lower() or q in r.get("assets", "").lower() or q in r.get("category", "").lower()
        ]
        # Exact symbol matches first, then prefix, then traded value
        rows.sort(
            key=lambda r: (
                0 if r["symbol"].lower() == q else (1 if r["symbol"].lower().startswith(q) else 2),
                -(r.get("traded_val_cr") or 0.0),
            )
        )
    else:
        if sort_by == "ret_365d":
            rows.sort(key=lambda r: r.get("ret_365d") if r.get("ret_365d") is not None else -9999.0, reverse=True)
        elif sort_by == "ret_30d":
            rows.sort(key=lambda r: r.get("ret_30d") if r.get("ret_30d") is not None else -9999.0, reverse=True)
        elif sort_by == "discount":
            rows = [r for r in rows if r.get("premium_pct") is not None and (r.get("traded_val_cr") or 0) >= 0.2]
            rows.sort(key=lambda r: r["premium_pct"])
        elif sort_by == "near_low":
            rows = [r for r in rows if r.get("near_wkl_pct") is not None and (r.get("traded_val_cr") or 0) >= 0.5]
            rows.sort(key=lambda r: abs(r["near_wkl_pct"]))
        else:
            rows.sort(key=lambda r: r.get("traded_val_cr") or 0.0, reverse=True)

    return rows[:limit]


def _slugify(s: str) -> str:
    s = re.sub(r"\s*-\s*(direct|regular).*$", "", s or "", flags=re.I)
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def _resolve_groww_etf_meta(symbol: str) -> dict:
    """Resolve ETF name, ISIN, BSE code, Groww search_id via Groww entity_type=etf search."""
    try:
        r = _SESSION.get(
            f"https://groww.in/v1/api/search/v1/entity?app=false&entity_type=etf&page=0&q={quote_plus(symbol)}&size=5",
            headers=_HEADERS,
            timeout=7,
        )
        if r.status_code != 200:
            return {}
        items = r.json().get("content") or []
        exact = next((x for x in items if str(x.get("nse_scrip_code") or "").upper() == symbol.upper()), None)
        pick = exact or (items[0] if items else None)
        if not pick:
            return {}
        out = {
            "search_id": str(pick.get("id") or ""),
            "isin": str(pick.get("isin") or ""),
            "bse_code": str(pick.get("bse_scrip_code") or ""),
            "display_name": str(pick.get("company_short_name") or ""),
        }
        # Fetch stock-side header for full displayName & industryName
        if out["search_id"]:
            try:
                rh = _SESSION.get(
                    f"https://groww.in/v1/api/stocks_data/v1/company/search_id/{out['search_id']}?page=0&size=2",
                    headers=_HEADERS,
                    timeout=6,
                )
                if rh.status_code == 200:
                    hdr = (rh.json() or {}).get("header") or {}
                    out["display_name"] = str(hdr.get("displayName") or out["display_name"])
                    out["industry"] = str(hdr.get("industryName") or "")
                    out["isin"] = str(hdr.get("isin") or out["isin"])
            except Exception:
                pass
        return out
    except Exception:
        return {}


def _resolve_groww_mf_detail(symbol: str, display_name: str, isin: str, known_slug: str = "") -> dict:
    """Fetch ISIN-verified Groww MF detail (holdings, sectors, AUM, ER, Alpha/Beta/Sharpe)."""
    candidates: List[str] = []
    if known_slug:
        candidates.append(known_slug)

    base_names = [display_name]
    if display_name and "nippon india" in display_name.lower():
        base_names.append(re.sub(r"nifty\s*50\s*", "nifty ", display_name, flags=re.I))
    for nm in base_names:
        sl = _slugify(nm)
        if not sl:
            continue
        for variant in (sl, f"{sl}-growth", f"{sl}-direct-growth", f"{sl}-idcw"):
            candidates.append(variant)
        if "nifty-50-" in sl:
            s2 = sl.replace("nifty-50-", "nifty-")
            candidates.extend([s2, f"{s2}-growth"])
        if "reliance-" in sl:
            s3 = sl.replace("reliance-", "nippon-india-")
            candidates.extend([s3, f"{s3}-growth"])

    seen = set()
    for slug in candidates:
        if not slug or slug in seen:
            continue
        seen.add(slug)
        try:
            d = _fetch_groww_detail(slug)
            if not d or not d.get("scheme_name"):
                continue
            d_isin = str(d.get("isin") or "").strip().upper()
            # Strictly verify ISIN when both exist so we NEVER show another fund's holdings
            if isin and d_isin and d_isin != isin.upper():
                continue
            return {"slug": slug, "data": d}
        except Exception:
            continue
    return {}


def _compute_price_technicals_and_tracking(
    ohlcv: pd.DataFrame,
    nav_rows: List[dict],
) -> dict:
    """Compute Lightweight Charts candles, EMA50/200, RSI-14, Liquidity, Fib, CPR, and NAV Tracking Error."""
    out: Dict[str, Any] = {
        "candles": [],
        "technicals": {},
        "cpr": {},
        "fib": {},
        "tracking": {},
        "avg_traded_val_20d_cr": None,
        "liquidity_grade": "UNKNOWN",
        "quant_fallback": {},
    }
    if ohlcv is None or ohlcv.empty or len(ohlcv) < 20:
        return out

    df = ohlcv.copy()
    df.columns = [str(c).capitalize() if str(c).lower() in ("open", "high", "low", "close", "volume") else str(c) for c in df.columns]
    for col in ("Open", "High", "Low", "Close"):
        if col not in df.columns:
            return out
    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    if len(df) < 20:
        return out
    if "Volume" not in df.columns:
        df["Volume"] = 0.0

    # Fix Yahoo NSE ETF split-transition glitches (e.g., 2019-12-19/20 double-divided 10x then restored 10x)
    raw_c = df["Close"].astype(float)
    pct_jumps = raw_c.pct_change()
    split_locs = [i for i in range(1, len(raw_c)) if (pct_jumps.iloc[i] <= -0.45) or (pct_jumps.iloc[i] >= 0.85)]
    if split_locs:
        adj_factor = pd.Series(1.0, index=df.index)
        for i in split_locs:
            ratio = float(raw_c.iloc[i] / raw_c.iloc[i - 1])
            if 0.005 <= ratio <= 0.55 or 1.85 <= ratio <= 200.0:
                adj_factor.iloc[:i] *= ratio
        for col in ("Open", "High", "Low", "Close"):
            df[col] = df[col].astype(float) * adj_factor

    # Attach strictly causal CPR
    df_cpr = attach_cpr(df)
    cpr_sum = summarize_latest_cpr(df_cpr)
    out["cpr"] = cpr_sum

    close = df["Close"].astype(float)
    last_close = float(close.iloc[-1])

    # EMA 50 / EMA 200 / RSI 14
    ema50 = float(close.ewm(span=50, adjust=False).mean().iloc[-1]) if len(close) >= 50 else None
    ema200 = float(close.ewm(span=200, adjust=False).mean().iloc[-1]) if len(close) >= 120 else None
    delta = close.diff()
    gain = delta.clip(lower=0).rolling(14).mean()
    loss = (-delta.clip(upper=0)).rolling(14).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi_s = 100.0 - (100.0 / (1.0 + rs))
    rsi14 = float(rsi_s.iloc[-1]) if not pd.isna(rsi_s.iloc[-1]) else None

    # 20-day average traded value (₹ Cr)
    tv20 = (df["Close"].astype(float) * df["Volume"].astype(float)).tail(20).mean()
    tv20_cr = round(float(tv20) / 1e7, 2) if (not math.isnan(tv20) and tv20 > 0) else 0.0
    if tv20_cr >= 25.0:
        liq_grade = "EXCELLENT"
    elif tv20_cr >= 5.0:
        liq_grade = "GOOD"
    elif tv20_cr >= 1.0:
        liq_grade = "MODERATE"
    else:
        liq_grade = "LOW (WIDE SPREAD RISK)"
    out["avg_traded_val_20d_cr"] = tv20_cr
    out["liquidity_grade"] = liq_grade

    # 52W (252-bar) Fibonacci retracement box
    box = df.tail(min(252, len(df)))
    sh = float(box["High"].max())
    sl = float(box["Low"].min())
    rng = sh - sl
    out["fib"] = {
        "swing_high": round(sh, 2),
        "swing_low": round(sl, 2),
        "fib_0382": round(sh - 0.382 * rng, 2),
        "fib_0500": round(sh - 0.500 * rng, 2),
        "fib_0618": round(sh - 0.618 * rng, 2),
        "position": (
            "ABOVE 0.382 (BULLISH)" if last_close >= (sh - 0.382 * rng)
            else ("BELOW 0.618 (DISCOUNT / WEAK)" if last_close <= (sh - 0.618 * rng) else "INSIDE GOLDEN ZONE")
        ),
    }

    trend = "NEUTRAL"
    if ema50 and ema200:
        if last_close > ema50 > ema200:
            trend = "STRONG UPTREND"
        elif last_close > ema200:
            trend = "UPTREND"
        elif last_close < ema50 < ema200:
            trend = "DOWNTREND"
        else:
            trend = "SIDEWAYS / RECOVERY"

    out["technicals"] = {
        "last_close": round(last_close, 2),
        "ema50": round(ema50, 2) if ema50 else None,
        "ema200": round(ema200, 2) if ema200 else None,
        "rsi14": round(rsi14, 1) if rsi14 is not None else None,
        "trend": trend,
        "above_ema200": bool(ema200 and last_close > ema200),
    }

    # Chart candles (max ~500 daily bars with CPR TC/P/BC for Lightweight Charts)
    tail_df = df_cpr.tail(500)
    candles = []
    for ts, row in tail_df.iterrows():
        dt_str = str(pd.to_datetime(ts).date())
        candles.append(
            {
                "time": dt_str,
                "open": round(float(row["Open"]), 2),
                "high": round(float(row["High"]), 2),
                "low": round(float(row["Low"]), 2),
                "close": round(float(row["Close"]), 2),
                "volume": int(float(row.get("Volume") or 0)),
                "cpr_p": round(float(row["cpr_p"]), 2) if pd.notna(row.get("cpr_p")) else None,
                "cpr_tc": round(float(row["cpr_tc"]), 2) if pd.notna(row.get("cpr_tc")) else None,
                "cpr_bc": round(float(row["cpr_bc"]), 2) if pd.notna(row.get("cpr_bc")) else None,
            }
        )
    out["candles"] = candles

    # Fallback price-based quant metrics if AMFI NAV history is missing
    nav_like = [{"date": pd.to_datetime(ts).strftime("%d-%m-%Y"), "nav": float(v)} for ts, v in close.items()]
    out["quant_fallback"] = compute_nav_quant(nav_like)

    # Exact Tracking Difference & Market-vs-NAV Premium/Discount history (last 1Y aligned)
    if nav_rows and len(nav_rows) >= 30:
        parsed_nav = []
        for row in nav_rows:
            nv = _f(row.get("nav"))
            ds = row.get("date")
            if ds and nv and nv > 0:
                try:
                    parsed_nav.append((datetime.strptime(ds, "%d-%m-%Y").date(), nv))
                except Exception:
                    continue
        if parsed_nav:
            nav_s = pd.Series({d: v for d, v in parsed_nav}, dtype=float).sort_index()
            px_s = pd.Series(
                {pd.to_datetime(ts).date(): float(v) for ts, v in close.items()},
                dtype=float,
            ).sort_index()
            joined = pd.concat([px_s.rename("px"), nav_s.rename("nav")], axis=1).dropna().tail(252)
            if len(joined) >= 25:
                prem = (joined["px"] / joined["nav"] - 1.0) * 100.0
                # Filter out rare unadjusted split mismatches (> 25%) while keeping real RBI-cap premiums (e.g. MON100 ~10%)
                if prem.abs().median() < 25.0:
                    diff_ret = (joined["px"].pct_change() - joined["nav"].pct_change()).dropna()
                    te_ann = float(diff_ret.std() * math.sqrt(252) * 100.0) if len(diff_ret) > 10 else None
                    out["tracking"] = {
                        "samples": int(len(joined)),
                        "avg_premium_pct": round(float(prem.mean()), 2),
                        "median_premium_pct": round(float(prem.median()), 2),
                        "max_premium_pct": round(float(prem.max()), 2),
                        "min_discount_pct": round(float(prem.min()), 2),
                        "price_nav_tracking_vol_pct": round(te_ann, 2) if te_ann is not None else None,
                    }

    return out


def compute_etf_score(
    expense_ratio: Optional[float],
    avg_tv20_cr: Optional[float],
    premium_pct: Optional[float],
    aum_cr: Optional[float],
    risk: dict,
    technicals: dict,
    rolling_3y: dict,
    category: str,
) -> dict:
    """Institutional 0–100 ETF Quality & Execution Score tailored for Indian ETFs."""
    score = 50
    strengths: List[str] = []
    risks: List[str] = []

    # 1. Expense Ratio (ETFs win on ultra-low cost)
    if expense_ratio is not None:
        if expense_ratio <= 0.15:
            score += 14
            strengths.append(f"Ultra-low expense ratio ({expense_ratio:.2f}%) — best-in-class cost efficiency.")
        elif expense_ratio <= 0.40:
            score += 8
            strengths.append(f"Low expense ratio ({expense_ratio:.2f}%) suitable for long-term compounding.")
        elif expense_ratio <= 0.70:
            score += 2
        else:
            score -= 8
            risks.append(f"Relatively high expense ratio ({expense_ratio:.2f}%) for a passive ETF — compare lower-cost peers.")

    # 2. Liquidity (crucial on NSE!)
    if avg_tv20_cr is not None:
        if avg_tv20_cr >= 25.0:
            score += 14
            strengths.append(f"Deep NSE liquidity (₹{avg_tv20_cr:,.1f} Cr avg daily value) — tight bid-ask spreads.")
        elif avg_tv20_cr >= 5.0:
            score += 8
            strengths.append(f"Healthy daily liquidity (₹{avg_tv20_cr:,.1f} Cr/day) — easy to enter & exit.")
        elif avg_tv20_cr >= 1.0:
            score -= 2
            risks.append(f"Moderate liquidity (₹{avg_tv20_cr:,.2f} Cr/day) — always use LIMIT orders, never market orders.")
        else:
            score -= 16
            risks.append(f"Low liquidity (₹{avg_tv20_cr:,.2f} Cr/day) — high impact cost & wide spread trap!")

    # 3. Live Price vs iNAV Premium / Discount
    if premium_pct is not None:
        if abs(premium_pct) <= 0.35:
            score += 8
            strengths.append(f"Trading right near fair iNAV ({premium_pct:+.2f}%) — clean execution pricing.")
        elif premium_pct < -0.50:
            score += 5
            strengths.append(f"Trading at a {abs(premium_pct):.2f}% discount to live iNAV — verify market-maker quotes before buying.")
        elif premium_pct >= 3.00:
            score -= 22
            risks.append(f"HIGH OVERPAY TRAP: Trading +{premium_pct:.2f}% ABOVE live iNAV! Never chase with market orders.")
        elif premium_pct >= 1.50:
            score -= 14
            risks.append(f"CAUTION: Overpriced by +{premium_pct:.2f}% above live iNAV! Avoid chasing with market orders.")
        elif premium_pct >= 0.75:
            score -= 6
            risks.append(f"Trading at a +{premium_pct:.2f}% premium above iNAV — place limit order closer to iNAV.")

    # 4. AUM Stability
    if aum_cr is not None:
        if aum_cr >= 5000:
            score += 8
            strengths.append(f"Institutional scale AUM (₹{aum_cr:,.0f} Cr) — strong market-maker backing.")
        elif aum_cr >= 500:
            score += 4
        elif aum_cr < 100:
            score -= 6
            risks.append(f"Small AUM (₹{aum_cr:,.0f} Cr) — higher closure/tracking drift risk.")

    # 5. Risk-Adjusted Quality & Consistency
    sharpe = risk.get("sharpe")
    if sharpe is not None:
        if sharpe >= 0.75:
            score += 6
            strengths.append(f"Strong risk-adjusted Sharpe Ratio ({sharpe:.2f}).")
        elif sharpe < 0.15 and "Debt" not in category:
            score -= 5
            risks.append(f"Weak Sharpe Ratio ({sharpe:.2f}) — volatility has not been well rewarded recently.")

    pos3y = rolling_3y.get("pct_positive")
    if pos3y is not None and pos3y >= 95.0:
        score += 5
        strengths.append(f"Consistent wealth builder: {pos3y:.0f}% of rolling 3Y periods were positive.")

    # 6. Trend Context
    if technicals.get("above_ema200") and "Debt" not in category:
        score += 4
        strengths.append("Price is trading above its 200-day EMA (long-term uptrend intact).")
    elif technicals.get("ema200") and not technicals.get("above_ema200") and "Debt" not in category:
        risks.append("Price is below its 200-day EMA — consider staggered SIP rather than lumpsum.")

    score = max(10, min(98, int(round(score))))
    if score >= 78:
        verdict, tag = "STRONG CORE ETF", "BUY"
    elif score >= 62:
        verdict, tag = "GOOD / ACCUMULATE", "BUY"
    elif score >= 48:
        verdict, tag = "HOLD / LIMIT ONLY", "HOLD"
    else:
        verdict, tag = "AVOID / CHECK PEER", "AVOID"

    return {
        "score": score,
        "verdict": verdict,
        "tag": tag,
        "strengths": strengths[:6],
        "risks": risks[:6],
    }


def analyze_etf(symbol: str, force_refresh: bool = False) -> dict:
    """Deep multi-source ETF analysis across NSE + Groww + AMFI + Yahoo Finance."""
    t0 = time.perf_counter()
    sym = (symbol or "NIFTYBEES").strip().upper().replace(".NS", "").replace(".BO", "")
    cache_key = f"v{_CACHE_V}:{sym}"

    if not force_refresh and cache_key in _ETF_MEM:
        hit = _ETF_MEM[cache_key]
        if (time.time() - hit["_ts"]) < ETF_CACHE_TTL:
            return {**hit["data"], "cache": "RAM", "load_ms": round((time.perf_counter() - t0) * 1000, 1)}

    ETF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    disk_path = ETF_CACHE_DIR / f"{sym}.json"
    if not force_refresh and disk_path.exists():
        try:
            cached = json.loads(disk_path.read_text(encoding="utf-8"))
            if cached.get("_v") == _CACHE_V and (time.time() - cached.get("_ts", 0)) < ETF_CACHE_TTL:
                _ETF_MEM[cache_key] = {"_ts": cached["_ts"], "data": cached["data"]}
                return {**cached["data"], "cache": "DISK", "load_ms": round((time.perf_counter() - t0) * 1000, 1)}
        except Exception:
            pass

    pop = _POPULAR_BY_SYM.get(sym) or {}
    known_slug = pop.get("mf_slug", "")
    known_amfi = pop.get("amfi_code", "")

    # Parallel fetch: NSE universe, Groww ETF meta, Yahoo OHLCV, AMFI (if known)
    with ThreadPoolExecutor(max_workers=4) as pool:
        f_nse = pool.submit(fetch_nse_etf_universe, force_refresh)
        f_gmeta = pool.submit(_resolve_groww_etf_meta, sym)
        f_yf = pool.submit(fetch_ohlcv, f"{sym}.NS", "1d", "10y")
        f_amfi = pool.submit(_fetch_mfapi, known_amfi) if known_amfi else None
        f_gmf_known = pool.submit(_fetch_groww_detail, known_slug) if known_slug else None

        nse_uni = f_nse.result() or {}
        gmeta = f_gmeta.result() or {}
        try:
            ohlcv = f_yf.result()
        except Exception:
            ohlcv = pd.DataFrame()
        amfi_data = f_amfi.result() if f_amfi else {}
        gmf_data = f_gmf_known.result() if f_gmf_known else {}

    nse_row = next((r for r in (nse_uni.get("rows") or []) if r["symbol"] == sym), None)
    isin = str((gmf_data or {}).get("isin") or gmeta.get("isin") or "").strip().upper()
    display_name = str(
        (gmf_data or {}).get("scheme_name")
        or pop.get("name")
        or gmeta.get("display_name")
        or (nse_row or {}).get("assets")
        or sym
    )

    # Resolve Groww MF detail dynamically for non-popular ETFs
    if not gmf_data:
        resolved = _resolve_groww_mf_detail(sym, display_name, isin, known_slug)
        if resolved:
            gmf_data = resolved["data"]
            known_slug = resolved["slug"]
            isin = str(gmf_data.get("isin") or isin).upper()
            display_name = str(gmf_data.get("scheme_name") or display_name)

    # Fetch AMFI NAV if Groww returned scheme_code and we didn't have it yet
    rstat = ((gmf_data.get("return_stats") or [{}])[0]) if isinstance(gmf_data.get("return_stats"), list) else {}
    amfi_code = known_amfi or str(rstat.get("scheme_code") or "").strip()
    if not amfi_data and amfi_code:
        try:
            amfi_data = _fetch_mfapi(amfi_code)
        except Exception:
            amfi_data = {}

    # Compute OHLCV technicals, CPR, Fib, Liquidity & Market-vs-NAV Tracking
    nav_rows = (amfi_data or {}).get("data") or []
    px_bundle = _compute_price_technicals_and_tracking(ohlcv, nav_rows)
    # Prefer split-adjusted Yahoo Finance series for ETF quant metrics (AMFI NAV is unadjusted across ETF splits!)
    nav_quant = px_bundle["quant_fallback"] if px_bundle["quant_fallback"].get("nav_series") else compute_nav_quant(nav_rows)

    trailing = dict(nav_quant.get("trailing") or {})
    # Overlay Groww split-adjusted official returns where present
    for tk, gk in (
        ("1m", "return1m"), ("3m", "return3m"), ("6m", "return6m"),
        ("1y", "return1y"), ("3y", "return3y"), ("5y", "return5y"),
        ("10y", "return10y"), ("inception", "return_since_created"),
    ):
        gv = _f(rstat.get(gk))
        if gv is not None:
            trailing[tk] = round(gv, 2)
    # Backfill 1m/1y from NSE if history is very short
    if trailing.get("1y") is None and nse_row and nse_row.get("ret_365d") is not None:
        trailing["1y"] = nse_row["ret_365d"]
    if trailing.get("1m") is None and nse_row and nse_row.get("ret_30d") is not None:
        trailing["1m"] = nse_row["ret_30d"]

    cat_returns = {
        "3m": _f(rstat.get("cat_return3m")),
        "6m": _f(rstat.get("cat_return6m")),
        "1y": _f(rstat.get("cat_return1y")),
        "3y": _f(rstat.get("cat_return3y")),
        "5y": _f(rstat.get("cat_return5y")),
        "10y": _f(rstat.get("cat_return10y")),
    }
    ranks = {
        "3m": f"#{rstat['rank3m']}/{rstat['rank_count3m']}" if rstat.get("rank3m") and rstat.get("rank_count3m") else None,
        "1y": f"#{rstat['rank1yr']}/{rstat['rank_count1yr']}" if rstat.get("rank1yr") and rstat.get("rank_count1yr") else None,
        "3y": f"#{rstat['rank3yr']}/{rstat['rank_count3yr']}" if rstat.get("rank3yr") and rstat.get("rank_count3yr") else None,
        "5y": f"#{rstat['rank5yr']}/{rstat['rank_count5yr']}" if rstat.get("rank5yr") and rstat.get("rank_count5yr") else None,
        "10y": f"#{rstat['rank10yr']}/{rstat['rank_count10yr']}" if rstat.get("rank10yr") and rstat.get("rank_count10yr") else None,
    }

    risk = dict(nav_quant.get("risk") or {})
    if _f(rstat.get("alpha")) is not None:
        risk["alpha"] = round(_f(rstat["alpha"]), 2)
    if _f(rstat.get("beta")) is not None:
        risk["beta"] = round(_f(rstat["beta"]), 2)
    if _f(rstat.get("sharpe_ratio")) is not None:
        risk["sharpe"] = round(_f(rstat["sharpe_ratio"]), 2)
    if _f(rstat.get("sortino_ratio")) is not None:
        risk["sortino"] = round(_f(rstat["sortino_ratio"]), 2)
    if _f(rstat.get("standard_deviation")) is not None:
        risk["volatility_pct"] = round(_f(rstat["standard_deviation"]), 2)
    if _f(rstat.get("information_ratio")) is not None:
        risk["info_ratio"] = round(_f(rstat["information_ratio"]), 2)

    aum_cr = round(_f(gmf_data.get("aum")) or _f(rstat.get("aum")), 1) if (_f(gmf_data.get("aum")) or _f(rstat.get("aum"))) else None
    expense_ratio = _f(gmf_data.get("expense_ratio"))
    assets_str = str((nse_row or {}).get("assets") or gmf_data.get("benchmark_name") or gmeta.get("industry") or "")
    category = pop.get("cat") or classify_etf_category(sym, assets_str, display_name)

    ltp = (nse_row or {}).get("ltp") or px_bundle["technicals"].get("last_close") or nav_quant.get("latest_nav")
    inav = (nse_row or {}).get("inav") or nav_quant.get("latest_nav")
    premium_pct = (nse_row or {}).get("premium_pct")
    if premium_pct is None and ltp and inav and inav > 0:
        premium_pct = round(((ltp - inav) / inav) * 100.0, 2)

    alloc = _parse_groww_allocations(gmf_data) if gmf_data else {"assets": [], "sectors": [], "holdings": [], "total_holdings": 0}
    evaluation = compute_etf_score(
        expense_ratio=expense_ratio,
        avg_tv20_cr=px_bundle.get("avg_traded_val_20d_cr"),
        premium_pct=premium_pct,
        aum_cr=aum_cr,
        risk=risk,
        technicals=px_bundle["technicals"],
        rolling_3y=nav_quant.get("rolling_3y") or {},
        category=category,
    )

    # Same-category live peers from NSE universe (top 10 by traded value)
    peers = [
        {
            "symbol": r["symbol"],
            "name": r["name"],
            "ltp": r["ltp"],
            "inav": r["inav"],
            "premium_pct": r["premium_pct"],
            "traded_val_cr": r["traded_val_cr"],
            "ret_30d": r["ret_30d"],
            "ret_365d": r["ret_365d"],
            "is_current": r["symbol"] == sym,
        }
        for r in (nse_uni.get("rows") or [])
        if r.get("category") == category
    ][:12]

    sources_live = []
    if nse_row:
        sources_live.append("NSE Live ETF")
    if gmf_data or gmeta:
        sources_live.append("Groww")
    if nav_rows:
        sources_live.append("AMFI (mfapi.in)")
    if px_bundle["candles"]:
        sources_live.append("Yahoo Finance")

    result = {
        "symbol": sym,
        "name": display_name,
        "isin": isin,
        "bse_code": gmeta.get("bse_code") or "",
        "amfi_code": amfi_code,
        "category": category,
        "sub_category": gmf_data.get("sub_category") or category,
        "underlying": assets_str or gmf_data.get("benchmark_name") or "—",
        "benchmark": gmf_data.get("benchmark_name") or assets_str or "—",
        "fund_manager": gmf_data.get("fund_manager") or "—",
        "fund_house": gmf_data.get("fund_house") or (display_name.split(" ")[0] if display_name else "—"),
        "launch_date": gmf_data.get("launch_date") or nav_quant.get("start_date") or "—",
        "risk_label": rstat.get("risk") or ("Low" if "Debt" in category else "High"),
        "exit_load": gmf_data.get("exit_load") or "Nil (exchange traded)",
        "ltp": ltp,
        "inav": round(inav, 4) if inav else None,
        "premium_pct": premium_pct,
        "change": (nse_row or {}).get("change"),
        "change_pct": (nse_row or {}).get("change_pct"),
        "volume": (nse_row or {}).get("volume"),
        "traded_val_cr": (nse_row or {}).get("traded_val_cr"),
        "avg_traded_val_20d_cr": px_bundle.get("avg_traded_val_20d_cr"),
        "liquidity_grade": px_bundle.get("liquidity_grade"),
        "week52_high": (nse_row or {}).get("week52_high"),
        "week52_low": (nse_row or {}).get("week52_low"),
        "aum_cr": aum_cr,
        "expense_ratio": expense_ratio,
        "corp_action": (nse_row or {}).get("corp_action") or "",
        "ex_date": (nse_row or {}).get("ex_date") or "",
        "trailing": trailing,
        "cat_returns": cat_returns,
        "ranks": ranks,
        "risk": risk,
        "rolling_3y": nav_quant.get("rolling_3y") or {},
        "tracking": px_bundle.get("tracking") or {},
        "technicals": px_bundle.get("technicals") or {},
        "cpr": px_bundle.get("cpr") or {},
        "fib": px_bundle.get("fib") or {},
        "allocations": alloc,
        "evaluation": evaluation,
        "peers": peers,
        "candles": px_bundle["candles"],
        "nav_series": nav_quant.get("nav_series") or [],
        "sources_live": sources_live,
        "nse_timestamp": nse_uni.get("timestamp") or "",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }

    now = time.time()
    _ETF_MEM[cache_key] = {"_ts": now, "data": result}
    try:
        disk_path.write_text(json.dumps({"_v": _CACHE_V, "_ts": now, "data": result}), encoding="utf-8")
    except Exception:
        pass
    return {**result, "cache": "LIVE", "load_ms": round((time.perf_counter() - t0) * 1000, 1)}
