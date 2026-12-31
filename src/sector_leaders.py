"""Best Performing Products by Sector Engine (Cross-Asset, Live Returns).

Identifies the top live performer inside every major sector/category across:
  1. Indian Equity Sectors  (IT, Banking, Auto, Pharma, FMCG, Energy, Metals, Realty, Infra)
  2. US Equity Sectors      (XLK, SMH, XLC, XLY, XLV, XLF, XLE, XLI, XLP, XLU, XLRE, XLB)
  3. Mutual Fund Categories (Flexi Cap, Large Cap, Mid Cap, Small Cap, ELSS, Balanced Advantage)
  4. ETF Categories         (Nifty 50, Midcap, Bank, Gold, Silver, Liquid — excludes high iNAV traps)
  5. REITs & InvITs         (Commercial Office, Retail Mall, Power Transmission)

Zero fake numbers — computes real 1M / 3M / 1Y trailing returns from live market history.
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

from src.etf_analyzer import analyze_etf
from src.mutual_funds import analyze_mutual_fund

SL_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "sector_cache"
_SL_TTL = 900  # 15 min
_SL_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}

# Indian Equity Sector Baskets (liquid leaders per sector)
INDIA_SECTOR_BASKETS: Dict[str, List[tuple]] = {
    "IT Services": [("TCS.NS", "TCS"), ("INFY.NS", "Infosys"), ("HCLTECH.NS", "HCL Tech"), ("WIPRO.NS", "Wipro")],
    "Banking": [("HDFCBANK.NS", "HDFC Bank"), ("ICICIBANK.NS", "ICICI Bank"), ("SBIN.NS", "SBI"), ("AXISBANK.NS", "Axis Bank")],
    "Auto": [("M&M.NS", "M&M"), ("MARUTI.NS", "Maruti Suzuki"), ("BAJAJ-AUTO.NS", "Bajaj Auto"), ("EICHERMOT.NS", "Eicher Motors")],
    "Pharma & Healthcare": [("SUNPHARMA.NS", "Sun Pharma"), ("DRREDDY.NS", "Dr. Reddy's"), ("CIPLA.NS", "Cipla"), ("APOLLOHOSP.NS", "Apollo Hospitals")],
    "FMCG": [("ITC.NS", "ITC"), ("HINDUNILVR.NS", "HUL"), ("NESTLEIND.NS", "Nestle India"), ("BRITANNIA.NS", "Britannia")],
    "Energy & Oil": [("RELIANCE.NS", "Reliance"), ("ONGC.NS", "ONGC"), ("NTPC.NS", "NTPC"), ("POWERGRID.NS", "Power Grid")],
    "Metals & Mining": [("TATASTEEL.NS", "Tata Steel"), ("HINDALCO.NS", "Hindalco"), ("JSWSTEEL.NS", "JSW Steel"), ("COALINDIA.NS", "Coal India")],
    "Realty": [("DLF.NS", "DLF"), ("GODREJPROP.NS", "Godrej Properties"), ("OBEROIRLTY.NS", "Oberoi Realty"), ("PRESTIGE.NS", "Prestige Estates")],
    "Infra & Capital Goods": [("LT.NS", "L&T"), ("SIEMENS.NS", "Siemens"), ("ABB.NS", "ABB India"), ("BEL.NS", "Bharat Electronics")],
}

# US Sector Benchmark ETFs
US_SECTOR_ETFS: List[tuple] = [
    ("Semiconductors", "SMH", "VanEck Semiconductor ETF"),
    ("Technology", "XLK", "Technology Select Sector SPDR"),
    ("Communication", "XLC", "Communication Services SPDR"),
    ("Financials", "XLF", "Financial Select Sector SPDR"),
    ("Healthcare", "XLV", "Health Care Select Sector SPDR"),
    ("Consumer Discretionary", "XLY", "Consumer Discretionary SPDR"),
    ("Industrials", "XLI", "Industrial Select Sector SPDR"),
    ("Energy", "XLE", "Energy Select Sector SPDR"),
    ("Consumer Staples", "XLP", "Consumer Staples SPDR"),
    ("Utilities", "XLU", "Utilities Select Sector SPDR"),
    ("Materials", "XLB", "Materials Select Sector SPDR"),
    ("Real Estate", "XLRE", "Real Estate Select Sector SPDR"),
]

# Indian Mutual Fund Category Candidates (Direct Plan Growth)
MF_CATEGORY_BASKETS: Dict[str, List[str]] = {
    "Flexi Cap": ["122639", "120503"],
    "Large Cap": ["120586", "118989"],
    "Mid Cap": ["127042", "119551"],
    "Small Cap": ["125497", "118778"],
    "ELSS Tax Saver": ["120841", "119018"],
}

# ETF Category Candidates
ETF_CATEGORY_BASKETS: Dict[str, List[str]] = {
    "Nifty 50": ["NIFTYBEES", "SETFNIF50"],
    "Midcap": ["MID150BEES", "MOM100"],
    "Banking": ["BANKBEES", "PSUBNKBEES"],
    "Gold": ["GOLDBEES", "GOLDCASE"],
    "Silver": ["SILVERBEES"],
    "Liquid / Cash": ["LIQUIDBEES"],
}

# REITs & InvITs
REIT_INVIT_ITEMS: List[tuple] = [
    ("Commercial Office REIT", "EMBASSY.NS", "Embassy Office Parks REIT"),
    ("IT Park REIT", "MINDSPACE.NS", "Mindspace Business Parks REIT"),
    ("Retail Mall REIT", "NXST.NS", "Nexus Select Trust REIT"),
    ("Power Transmission InvIT", "INDIGRID.NS", "IndiGrid Infrastructure Trust"),
    ("Power Grid InvIT", "PGINVIT.NS", "PowerGrid Infrastructure InvIT"),
]


def _calc_returns(ticker_sym: str) -> Optional[dict]:
    try:
        h = yf.Ticker(ticker_sym).history(period="1y", auto_adjust=True)
        if h is None or h.empty or len(h) < 15:
            return None
        closes = h["Close"].dropna()
        if len(closes) < 15:
            return None
        last = float(closes.iloc[-1])
        r1m = ((last / float(closes.iloc[-22])) - 1.0) * 100.0 if len(closes) > 22 else None
        r3m = ((last / float(closes.iloc[-63])) - 1.0) * 100.0 if len(closes) > 63 else None
        r1y = ((last / float(closes.iloc[0])) - 1.0) * 100.0
        for v in (last, r1y):
            if math.isnan(v) or math.isinf(v):
                return None
        return {
            "price": round(last, 2),
            "ret_1m": round(r1m, 2) if r1m is not None else None,
            "ret_3m": round(r3m, 2) if r3m is not None else None,
            "ret_1y": round(r1y, 2),
        }
    except Exception:
        return None


def _pick_india_sector_leaders() -> List[dict]:
    def _one_sector(sec: str, items: List[tuple]) -> Optional[dict]:
        best = None
        for sym, nm in items:
            rt = _calc_returns(sym)
            if not rt:
                continue
            cand = {
                "group": "India Equity",
                "sector": sec,
                "symbol": sym,
                "name": nm,
                "price_display": f"₹{rt['price']:,.2f}",
                "ret_1m": rt["ret_1m"],
                "ret_3m": rt["ret_3m"],
                "ret_1y": rt["ret_1y"],
                "ret_3y": None,
                "metric": f"1M {rt['ret_1m']:+.1f}% · 3M {rt['ret_3m']:+.1f}%" if (rt["ret_1m"] is not None and rt["ret_3m"] is not None) else "Live NSE stock",
                "jump_tab": "stocks",
                "jump_id": sym,
            }
            if best is None or (cand["ret_1y"] > best["ret_1y"]):
                best = cand
        return best

    out = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_one_sector, s, items) for s, items in INDIA_SECTOR_BASKETS.items()]
        for f in as_completed(futs):
            res = f.result()
            if res:
                out.append(res)
    out.sort(key=lambda x: x["ret_1y"] if x["ret_1y"] is not None else -999, reverse=True)
    return out


def _pick_us_sector_leaders() -> List[dict]:
    def _one(sec: str, sym: str, nm: str) -> Optional[dict]:
        rt = _calc_returns(sym)
        if not rt:
            return None
        return {
            "group": "US Sectors",
            "sector": sec,
            "symbol": sym,
            "name": nm,
            "price_display": f"${rt['price']:,.2f}",
            "ret_1m": rt["ret_1m"],
            "ret_3m": rt["ret_3m"],
            "ret_1y": rt["ret_1y"],
            "ret_3y": None,
            "metric": f"1M {rt['ret_1m']:+.1f}% · 3M {rt['ret_3m']:+.1f}%" if (rt["ret_1m"] is not None and rt["ret_3m"] is not None) else "US Sector ETF",
            "jump_tab": "us",
            "jump_id": sym,
        }

    out = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_one, sec, sym, nm) for sec, sym, nm in US_SECTOR_ETFS]
        for f in as_completed(futs):
            res = f.result()
            if res:
                out.append(res)
    out.sort(key=lambda x: x["ret_1y"] if x["ret_1y"] is not None else -999, reverse=True)
    return out


def _pick_mf_category_leaders() -> List[dict]:
    def _one_cat(cat: str, codes: List[str]) -> Optional[dict]:
        best = None
        for code in codes:
            try:
                d = analyze_mutual_fund(code)
                tr = d.get("trailing") or {}
                r1 = tr.get("1y")
                r3 = tr.get("3y")
                r5 = tr.get("5y")
                if r1 is None and r3 is None:
                    continue
                cand = {
                    "group": "Mutual Funds",
                    "sector": cat,
                    "symbol": str(d["scheme_code"]),
                    "name": d["name"],
                    "price_display": f"NAV ₹{d['latest_nav']:,.2f}",
                    "ret_1m": None,
                    "ret_3m": None,
                    "ret_1y": round(float(r1), 2) if r1 is not None else None,
                    "ret_3y": round(float(r3), 2) if r3 is not None else None,
                    "metric": f"3Y {r3 or '—'}% · 5Y {r5 or '—'}% · ER {d.get('expense_ratio') or '—'}%",
                    "jump_tab": "mf",
                    "jump_id": str(d["scheme_code"]),
                    "_rank": r3 if r3 is not None else (r1 or -999),
                }
                if best is None or cand["_rank"] > best["_rank"]:
                    best = cand
            except Exception:
                continue
        if best:
            best.pop("_rank", None)
        return best

    out = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(_one_cat, c, codes) for c, codes in MF_CATEGORY_BASKETS.items()]
        for f in as_completed(futs):
            res = f.result()
            if res:
                out.append(res)
    out.sort(key=lambda x: (x["ret_3y"] if x["ret_3y"] is not None else (x["ret_1y"] or -999)), reverse=True)
    return out


def _pick_etf_category_leaders() -> List[dict]:
    def _one_cat(cat: str, syms: List[str]) -> Optional[dict]:
        best = None
        for sym in syms:
            try:
                d = analyze_etf(sym)
                prem = d.get("premium_pct")
                if prem is not None and prem >= 2.5:
                    continue
                tr = d.get("trailing") or {}
                r1 = tr.get("1y")
                prem_s = f"{prem:+.2f}%" if prem is not None else "—"
                cand = {
                    "group": "ETFs",
                    "sector": cat,
                    "symbol": d["symbol"],
                    "name": d["name"],
                    "price_display": f"₹{d['ltp']:,.2f}",
                    "ret_1m": None,
                    "ret_3m": None,
                    "ret_1y": round(float(r1), 2) if r1 is not None else None,
                    "ret_3y": round(float(tr.get("3y")), 2) if tr.get("3y") is not None else None,
                    "metric": f"iNAV {prem_s} · ER {d.get('expense_ratio') or '—'}%",
                    "jump_tab": "etf",
                    "jump_id": d["symbol"],
                    "_rank": r1 if r1 is not None else -999,
                }
                if best is None or cand["_rank"] > best["_rank"]:
                    best = cand
            except Exception:
                continue
        if best:
            best.pop("_rank", None)
        return best

    out = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(_one_cat, c, syms) for c, syms in ETF_CATEGORY_BASKETS.items()]
        for f in as_completed(futs):
            res = f.result()
            if res:
                out.append(res)
    out.sort(key=lambda x: x["ret_1y"] if x["ret_1y"] is not None else -999, reverse=True)
    return out


def _pick_reit_invit_leaders() -> List[dict]:
    out = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        futs = {pool.submit(_calc_returns, sym): (sec, sym, nm) for sec, sym, nm in REIT_INVIT_ITEMS}
        for f, (sec, sym, nm) in futs.items():
            rt = f.result()
            if not rt:
                continue
            out.append(
                {
                    "group": "REITs & InvITs",
                    "sector": sec,
                    "symbol": sym,
                    "name": nm,
                    "price_display": f"₹{rt['price']:,.2f}",
                    "ret_1m": rt["ret_1m"],
                    "ret_3m": rt["ret_3m"],
                    "ret_1y": rt["ret_1y"],
                    "ret_3y": None,
                    "metric": f"1M {rt['ret_1m']:+.1f}% · 3M {rt['ret_3m']:+.1f}%" if (rt["ret_1m"] is not None and rt["ret_3m"] is not None) else "Yield Trust",
                    "jump_tab": "products",
                    "jump_id": sym,
                }
            )
    out.sort(key=lambda x: x["ret_1y"] if x["ret_1y"] is not None else -999, reverse=True)
    return out


def get_sector_leaders(force_refresh: bool = False) -> dict:
    """Unified live best-performing product per sector across India, US, MFs, ETFs & REITs/InvITs."""
    now = time.time()
    if not force_refresh and _SL_MEM["data"] and (now - _SL_MEM["ts"]) < _SL_TTL:
        return _SL_MEM["data"]

    SL_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    disk = SL_CACHE_DIR / "sector_leaders.json"
    if not force_refresh and disk.exists():
        try:
            c = json.loads(disk.read_text(encoding="utf-8"))
            if (now - c.get("_ts", 0)) < _SL_TTL and c.get("rows"):
                _SL_MEM["ts"] = c["_ts"]
                _SL_MEM["data"] = c
                return c
        except Exception:
            pass

    with ThreadPoolExecutor(max_workers=5) as pool:
        f_in = pool.submit(_pick_india_sector_leaders)
        f_us = pool.submit(_pick_us_sector_leaders)
        f_mf = pool.submit(_pick_mf_category_leaders)
        f_etf = pool.submit(_pick_etf_category_leaders)
        f_re = pool.submit(_pick_reit_invit_leaders)
        in_rows = f_in.result()
        us_rows = f_us.result()
        mf_rows = f_mf.result()
        etf_rows = f_etf.result()
        re_rows = f_re.result()

    all_rows = in_rows + us_rows + mf_rows + etf_rows + re_rows
    top_overall = max(
        [r for r in all_rows if r.get("ret_1y") is not None],
        key=lambda r: r["ret_1y"],
        default=None,
    )
    payload = {
        "_ts": now,
        "count": len(all_rows),
        "groups": ["India Equity", "US Sectors", "Mutual Funds", "ETFs", "REITs & InvITs"],
        "top_overall": top_overall,
        "top_india": in_rows[0] if in_rows else None,
        "top_us": us_rows[0] if us_rows else None,
        "top_mf": mf_rows[0] if mf_rows else None,
        "rows": all_rows,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if all_rows:
        _SL_MEM["ts"] = now
        _SL_MEM["data"] = payload
        try:
            disk.write_text(json.dumps(payload), encoding="utf-8")
        except Exception:
            pass
    return payload
