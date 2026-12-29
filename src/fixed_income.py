"""Fixed Income, Sovereign Gold Bonds (SGB), Post-Tax FD Calculator & Earnings Calendar.

Clean live public sources (RAM + disk cache, zero API keys):
  1. NSE India Live SGB Feed (nseindia.com/api/sovereign-gold-bonds) : All ~42 live SGB series
  2. NSE India Live Debt/Liquid/Gilt ETFs (reuses src/etf_analyzer.py)
  3. Yahoo Finance Gold Futures (GC=F) + USD/INR (USDINR=X) + US 10Y (^TNX)
  4. Yahoo Finance Quarterly Earnings Calendar & Last-Quarter EPS Surprise
  5. NSE Live Corporate Actions (dividends, splits, bonuses)
"""

from __future__ import annotations

import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests
import yfinance as yf
from requests.adapters import HTTPAdapter

from src.etf_analyzer import fetch_nse_etf_universe
from src.mutual_funds import _f
from src.universes import UNIVERSES

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "fixed_income_cache"
_SGB_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}
_EARN_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}
_SGB_TTL = 300       # 5 min
_EARN_TTL = 6 * 3600 # 6 hours

_SESSION = requests.Session()
_SESSION.mount("https://", HTTPAdapter(pool_connections=10, pool_maxsize=10))
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
    "Accept": "application/json",
    "Referer": "https://www.nseindia.com/",
}

_MONTHS = {
    "JAN": 1, "JA": 1, "FEB": 2, "FE": 2, "MAR": 3, "MR": 3, "APR": 4, "AP": 4,
    "MAY": 5, "MY": 5, "JUN": 6, "JU": 6, "JUL": 7, "JL": 7, "AUG": 8, "AU": 8,
    "SEP": 9, "SE": 9, "S": 9, "OCT": 10, "OC": 10, "O": 10, "NOV": 11, "NO": 11, "NV": 11, "N": 11, "DEC": 12, "DE": 12, "DC": 12, "D": 12,
}
_MONTH_NAMES = {1: "Jan", 2: "Feb", 3: "Mar", 4: "Apr", 5: "May", 6: "Jun", 7: "Jul", 8: "Aug", 9: "Sep", 10: "Oct", 11: "Nov", 12: "Dec"}

# Top 20 Nifty heavyweights for fast, reliable default Earnings Calendar
DEFAULT_EARNINGS_SYMS: List[tuple] = UNIVERSES["nifty50"]["items"][:25]


def parse_sgb_maturity(symbol: str) -> Dict[str, Any]:
    """Parse approximate maturity date & years left from NSE SGB symbol (e.g. SGBFEB32IV, SGBJU29III, SGBD29VIII)."""
    m = re.match(r"^SGB([A-Z]{1,3})(\d{2})", (symbol or "").upper())
    if not m:
        return {"label": "—", "years_left": None, "maturity_iso": None}
    mon_s, yr_s = m.group(1), m.group(2)
    mon = _MONTHS.get(mon_s)
    if not mon:
        return {"label": "—", "years_left": None, "maturity_iso": None}
    yr = 2000 + int(yr_s)
    mat_dt = date(yr, mon, 15)
    yrs_left = round(max(0.0, (mat_dt - date.today()).days / 365.25), 2)
    return {"label": f"{_MONTH_NAMES[mon]} {yr}", "years_left": yrs_left, "maturity_iso": mat_dt.isoformat()}


def fetch_gold_and_yield_bench() -> dict:
    """Compute live international & Indian landed 24K Gold price/gram + USD/INR + US 10Y yield."""
    out: Dict[str, Any] = {
        "gold_usd_oz": None,
        "usdinr": None,
        "gold_spot_inr_g": None,
        "gold_india_landed_inr_g": None,
        "goldbees_ltp": None,
        "us_10y_yield_pct": None,
    }
    def _last(sym: str) -> Optional[float]:
        try:
            h = yf.Ticker(sym).history(period="5d")
            if h is not None and not h.empty:
                return round(float(h["Close"].iloc[-1]), 2)
        except Exception:
            pass
        return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        fg = pool.submit(_last, "GC=F")
        fx = pool.submit(_last, "USDINR=X")
        fb = pool.submit(_last, "GOLDBEES.NS")
        fy = pool.submit(_last, "^TNX")
        g_usd, usdinr, gb, us10 = fg.result(), fx.result(), fb.result(), fy.result()

    out["gold_usd_oz"] = g_usd
    out["usdinr"] = usdinr
    out["goldbees_ltp"] = gb
    out["us_10y_yield_pct"] = us10
    if g_usd and usdinr:
        spot_g = (g_usd * usdinr) / 31.1034768
        # India landed benchmark includes ~6% customs duty + 3% GST approximation
        landed_g = spot_g * 1.0918
        out["gold_spot_inr_g"] = round(spot_g, 2)
        out["gold_india_landed_inr_g"] = round(landed_g, 2)
    return out


def get_fixed_income_dashboard(force_refresh: bool = False) -> dict:
    """Live NSE SGBs (42 series) + Gold Spot INR + Debt/Liquid/Gilt ETFs + Corp Actions."""
    now = time.time()
    if not force_refresh and _SGB_MEM["data"] and (now - _SGB_MEM["ts"]) < _SGB_TTL:
        return _SGB_MEM["data"]

    with ThreadPoolExecutor(max_workers=3) as pool:
        f_bench = pool.submit(fetch_gold_and_yield_bench)
        f_etf = pool.submit(fetch_nse_etf_universe, force_refresh)
        f_sgb = pool.submit(_SESSION.get, "https://www.nseindia.com/api/sovereign-gold-bonds", headers=_HEADERS, timeout=10)
        bench = f_bench.result()
        etf_uni = f_etf.result() or {}
        try:
            rsgb = f_sgb.result()
            sgb_json = rsgb.json() if rsgb.status_code == 200 else {}
        except Exception:
            sgb_json = {}

    landed_g = bench.get("gold_india_landed_inr_g")
    sgbs: List[dict] = []
    sgb_ts = str(sgb_json.get("timestamp") or "")
    for item in (sgb_json.get("data") or []):
        sym = str(item.get("symbol") or "").strip().upper()
        if not sym:
            continue
        ltp = _f(item.get("ltP"))
        issue = _f(item.get("issue_price"))
        trd_raw = _f(item.get("trdVal"))
        trd_cr = round(trd_raw / 1e7, 2) if trd_raw is not None else 0.0
        mat = parse_sgb_maturity(sym)
        # RBI pays 2.5% p.a. on original issue price, NOT market price
        eff_coupon = round(((issue * 0.025) / ltp) * 100.0, 2) if (issue and ltp and ltp > 0) else None
        prem_vs_gold = round(((ltp - landed_g) / landed_g) * 100.0, 2) if (ltp and landed_g and landed_g > 0) else None
        # Total gain if held to maturity: 0% LTCG tax + 2.5%/yr coupon
        status = "FAIR / GOOD" if (prem_vs_gold is not None and prem_vs_gold <= 2.0) else ("HIGH PREMIUM" if (prem_vs_gold is not None and prem_vs_gold >= 6.0) else "MODERATE PREM")
        sgbs.append(
            {
                "symbol": sym,
                "maturity": mat["label"],
                "years_left": mat["years_left"],
                "ltp": ltp,
                "issue_price": issue,
                "change_pct": _f(item.get("per")),
                "eff_coupon_pct": eff_coupon,
                "prem_vs_gold_pct": prem_vs_gold,
                "status": status,
                "volume": int(_f(item.get("qty")) or 0),
                "traded_val_cr": trd_cr,
                "ret_30d": _f(item.get("perChange30d")),
                "ret_365d": _f(item.get("perChange365d")),
                "week52_high": _f(item.get("wkhi")),
                "week52_low": _f(item.get("wklo")),
            }
        )
    sgbs.sort(key=lambda x: x.get("traded_val_cr") or 0.0, reverse=True)

    debt_etfs = [
        {
            "symbol": r["symbol"],
            "name": r["name"],
            "assets": r["assets"],
            "ltp": r["ltp"],
            "inav": r["inav"],
            "premium_pct": r["premium_pct"],
            "traded_val_cr": r["traded_val_cr"],
            "ret_30d": r["ret_30d"],
            "ret_365d": r["ret_365d"],
        }
        for r in (etf_uni.get("rows") or [])
        if r.get("category") == "Debt / Liquid"
    ][:25]

    payload = {
        "benchmark": bench,
        "sgb_timestamp": sgb_ts,
        "sgb_count": len(sgbs),
        "sgbs": sgbs,
        "debt_etfs": debt_etfs,
        "best_sgb_pick": min([s for s in sgbs if (s.get("traded_val_cr") or 0) >= 0.05 and s.get("prem_vs_gold_pct") is not None], key=lambda x: x["prem_vs_gold_pct"], default=None),
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if sgbs:
        _SGB_MEM["ts"] = now
        _SGB_MEM["data"] = payload
    return payload


def compare_fixed_income_post_tax(
    principal: float = 100_000.0,
    years: int = 5,
    tax_slab_pct: float = 30.0,
    fd_rate_pct: float = 7.0,
    debt_etf_pct: float = 7.2,
    gold_cagr_pct: float = 10.0,
    sgb_coupon_pct: float = 1.2,
) -> dict:
    """Compare Post-Tax Corpus across Indian FD, Debt MF/ETF, Gold ETF, and SGB (held to maturity)."""
    p = max(1000.0, float(principal))
    yrs = max(1, min(30, int(years)))
    t = max(0.0, min(42.74, float(tax_slab_pct))) / 100.0

    def _pack(name: str, gross_fv: float, tax_paid: float, note: str) -> dict:
        net_fv = gross_fv - tax_paid
        net_gain = net_fv - p
        post_cagr = ((net_fv / p) ** (1.0 / yrs) - 1.0) * 100.0
        return {
            "name": name,
            "gross_fv": round(gross_fv, 0),
            "tax_paid": round(tax_paid, 0),
            "net_fv": round(net_fv, 0),
            "net_gain": round(net_gain, 0),
            "post_tax_cagr_pct": round(post_cagr, 2),
            "note": note,
        }

    # 1. Bank FD (interest taxed every year at slab rate -> annual drag!)
    fd_eff = (fd_rate_pct / 100.0) * (1.0 - t)
    fd_gross = p * ((1.0 + fd_rate_pct / 100.0) ** yrs)
    fd_net = p * ((1.0 + fd_eff) ** yrs)

    # 2. Debt MF / Gilt ETF (tax deferred until redemption at slab rate -> better compounding!)
    dm_gross = p * ((1.0 + debt_etf_pct / 100.0) ** yrs)
    dm_tax = max(0.0, dm_gross - p) * t

    # 3. Gold ETF (post-Budget 2024: >2Y = 12.5% LTCG, <=2Y = slab)
    g_gross = p * ((1.0 + gold_cagr_pct / 100.0) ** yrs)
    g_tax_rate = 0.125 if yrs > 2 else t
    g_tax = max(0.0, g_gross - p) * g_tax_rate

    # 4. SGB held to maturity (0% LTCG on gold gain! Coupon taxed yearly at slab)
    sgb_gold_fv = p * ((1.0 + gold_cagr_pct / 100.0) ** yrs)
    sgb_gross_coupon = p * (sgb_coupon_pct / 100.0) * yrs
    sgb_coupon_tax = sgb_gross_coupon * t

    rows = [
        _pack("Bank Fixed Deposit", fd_gross, fd_gross - fd_net, f"Annual TDS/tax at {tax_slab_pct:.0f}% slab reduces compounding"),
        _pack("Debt / Gilt ETF", dm_gross, dm_tax, f"Tax deferred till exit ({tax_slab_pct:.0f}% slab)"),
        _pack("Gold ETF (GOLDBEES)", g_gross, g_tax, f"{'12.5% LTCG (>2Y)' if yrs > 2 else f'{tax_slab_pct:.0f}% slab (≤2Y)'} on capital gain"),
        _pack("Sovereign Gold Bond", sgb_gold_fv + sgb_gross_coupon, sgb_coupon_tax, "0% tax on capital gain if held to maturity; coupon taxed"),
    ]
    rows.sort(key=lambda x: x["net_fv"], reverse=True)
    return {"principal": p, "years": yrs, "tax_slab_pct": tax_slab_pct, "rows": rows}


def _fetch_one_earning(sym: str, name: str) -> Optional[dict]:
    try:
        tk = yf.Ticker(sym)
        cal = tk.calendar or {}
        ed_list = cal.get("Earnings Date") or []
        next_dt = ed_list[0].isoformat() if ed_list else None
        is_est = bool(cal.get("Is Earnings Date Estimate", True))
        eps_est = _f(cal.get("Earnings Average"))
        rev_est = _f(cal.get("Revenue Average"))
        rev_est_cr = round(rev_est / 1e7, 0) if rev_est else None

        last_rep_eps, last_est_eps, last_surprise_pct, last_dt = None, None, None, None
        try:
            ed = tk.get_earnings_dates(limit=4)
            if ed is not None and not ed.empty:
                for ts, row in ed.iterrows():
                    rep = _f(row.get("Reported EPS"))
                    if rep is not None:
                        last_rep_eps = round(rep, 2)
                        last_est_eps = round(_f(row.get("EPS Estimate")), 2) if _f(row.get("EPS Estimate")) is not None else None
                        last_surprise_pct = round(_f(row.get("Surprise(%)")), 2) if _f(row.get("Surprise(%)")) is not None else None
                        last_dt = str(ts.date())
                        break
        except Exception:
            pass

        return {
            "symbol": sym,
            "name": name,
            "next_earnings_date": next_dt,
            "is_estimate": is_est,
            "eps_estimate": round(eps_est, 2) if eps_est is not None else None,
            "rev_estimate_cr": rev_est_cr,
            "last_report_date": last_dt,
            "last_reported_eps": last_rep_eps,
            "last_eps_estimate": last_est_eps,
            "last_surprise_pct": last_surprise_pct,
        }
    except Exception:
        return None


def fetch_earnings_and_actions(extra_symbols: Optional[List[str]] = None, force_refresh: bool = False) -> dict:
    """Upcoming Nifty earnings calendar + EPS surprises + live NSE Corporate Actions."""
    now = time.time()
    use_cache = not force_refresh and not extra_symbols and _EARN_MEM["data"] and (now - _EARN_MEM["ts"]) < _EARN_TTL
    if use_cache:
        return _EARN_MEM["data"]

    targets = list(DEFAULT_EARNINGS_SYMS)
    if extra_symbols:
        existing = {s for s, _ in targets}
        for raw in extra_symbols:
            s = raw.strip().upper()
            if not s:
                continue
            if "." not in s and not s.startswith("^"):
                s = f"{s}.NS"
            if s not in existing:
                targets.append((s, s.replace(".NS", "")))
                existing.add(s)

    rows: List[dict] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_fetch_one_earning, s, nm) for s, nm in targets]
        for fut in as_completed(futs):
            res = fut.result()
            if res is not None:
                rows.append(res)

    # Sort upcoming dates soonest first, missing dates last
    rows.sort(key=lambda r: (0 if r["next_earnings_date"] else 1, r["next_earnings_date"] or "9999-99-99"))

    corp_actions: List[dict] = []
    try:
        rc = _SESSION.get("https://www.nseindia.com/api/corporates-corporateActions?index=equities", headers=_HEADERS, timeout=8)
        if rc.status_code == 200:
            for item in (rc.json() or [])[:30]:
                corp_actions.append(
                    {
                        "symbol": str(item.get("symbol") or ""),
                        "company": str(item.get("comp") or ""),
                        "ex_date": str(item.get("exDate") or ""),
                        "subject": str(item.get("subject") or ""),
                        "series": str(item.get("series") or ""),
                    }
                )
    except Exception:
        pass

    payload = {
        "earnings_count": len(rows),
        "earnings": rows,
        "corp_actions": corp_actions,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if not extra_symbols and rows:
        _EARN_MEM["ts"] = now
        _EARN_MEM["data"] = payload
    return payload
