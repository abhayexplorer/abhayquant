"""Multi-source Indian Mutual Fund Analyzer & Quant Risk Engine.

Clean public sources (parallel fetch + RAM/12h disk cache, zero API keys):
  1. AMFI / mfapi.in       : Complete Indian scheme directory, ISIN, full daily NAV history
  2. Groww Public MF API   : Stock holdings, sector/asset allocation, Alpha/Beta/Sharpe/Sortino,
                             Category averages & ranks, AUM, Expense Ratio, Exit Load, Rating
  3. Kuvera (captnemo.in)  : Independent cross-verification & fallback for AUM/ER/Rating/Volatility
"""

from __future__ import annotations

import json
import math
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from html import unescape
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus, urlparse

import numpy as np
import pandas as pd
import requests
from requests.adapters import HTTPAdapter

MF_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "mf_cache"
MF_CACHE_TTL = 12 * 3600
_MF_MEM: Dict[str, dict] = {}
_MF_INTEL_MEM: Dict[str, dict] = {}
_CACHE_V = 2

_SESSION = requests.Session()
_SESSION.mount("https://", HTTPAdapter(pool_connections=12, pool_maxsize=12))
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
    "Accept": "application/json",
}

POPULAR_FUNDS: List[dict] = [
    {"code": "122639", "name": "Parag Parikh Flexi Cap Direct Growth", "cat": "Flexi Cap"},
    {"code": "120503", "name": "Axis ELSS Tax Saver Direct Growth", "cat": "ELSS Tax Saver"},
    {"code": "120716", "name": "UTI Nifty 50 Index Direct Growth", "cat": "Nifty 50 Index"},
    {"code": "118989", "name": "HDFC Mid-Cap Opportunities Direct Growth", "cat": "Mid Cap"},
    {"code": "125354", "name": "Axis Small Cap Direct Growth", "cat": "Small Cap"},
    {"code": "125497", "name": "SBI Small Cap Direct Growth", "cat": "Small Cap"},
    {"code": "119551", "name": "Aditya Birla Sun Life Frontline Equity Direct", "cat": "Large Cap"},
    {"code": "118834", "name": "Mirae Asset Large Cap Direct Growth", "cat": "Large Cap"},
    {"code": "120586", "name": "ICICI Prudential Bluechip Direct Growth", "cat": "Large Cap"},
    {"code": "119598", "name": "SBI Magnum Gilt Direct Growth", "cat": "Debt / Gilt"},
]


def _f(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        x = float(str(val).replace(",", "").strip())
        return None if (math.isnan(x) or math.isinf(x)) else x
    except Exception:
        return None


def search_mutual_funds(query: str, limit: int = 18) -> List[dict]:
    """Search across ALL AMFI schemes via Groww + mfapi.in (prioritizing Direct Growth)."""
    q = (query or "").strip()
    if not q:
        return [{"scheme_code": x["code"], "name": x["name"], "category": x["cat"], "plan": "Direct Growth"} for x in POPULAR_FUNDS[:limit]]

    results: List[dict] = []
    seen = set()

    # 1. Groww search (cleanest ranking + scheme_code + search_id)
    try:
        r = _SESSION.get(
            f"https://groww.in/v1/api/search/v1/entity?app=false&entity_type=scheme&page=0&q={quote_plus(q)}&size={min(limit, 15)}",
            headers=_HEADERS,
            timeout=7,
        )
        if r.status_code == 200:
            for item in (r.json().get("content") or []):
                code = str(item.get("scheme_code") or "").strip()
                title = str(item.get("title") or item.get("scheme_name") or item.get("search_id") or "").strip()
                if not code or code in seen:
                    continue
                seen.add(code)
                results.append(
                    {
                        "scheme_code": code,
                        "name": title,
                        "search_id": item.get("search_id") or "",
                        "plan": "Direct" if "direct" in title.lower() else ("Regular" if "regular" in title.lower() else ""),
                        "source": "Groww",
                    }
                )
    except Exception:
        pass

    # 2. mfapi.in full AMFI directory fallback / enrichment
    try:
        r = _SESSION.get(f"https://api.mfapi.in/mf/search?q={quote_plus(q)}", headers=_HEADERS, timeout=7)
        if r.status_code == 200:
            raw = r.json() or []
            # Prioritize Direct Growth plans
            raw.sort(
                key=lambda x: (
                    0 if ("direct" in str(x.get("schemeName", "")).lower() and "growth" in str(x.get("schemeName", "")).lower()) else 1,
                    0 if "growth" in str(x.get("schemeName", "")).lower() else 1,
                )
            )
            for item in raw:
                code = str(item.get("schemeCode") or "").strip()
                nm = str(item.get("schemeName") or "").strip()
                if not code or code in seen:
                    continue
                seen.add(code)
                results.append(
                    {
                        "scheme_code": code,
                        "name": nm,
                        "search_id": "",
                        "plan": "Direct" if "direct" in nm.lower() else ("Regular" if "regular" in nm.lower() else ""),
                        "source": "AMFI",
                    }
                )
                if len(results) >= limit:
                    break
    except Exception:
        pass

    return results[:limit]


def _fetch_mfapi(code: str) -> dict:
    r = _SESSION.get(f"https://api.mfapi.in/mf/{code}", headers=_HEADERS, timeout=10)
    if r.status_code != 200:
        return {}
    return r.json() or {}


def _find_groww_search_id(code: str, name_hint: str) -> str:
    # Try code search first, then name search
    for q in (code, name_hint.replace("- Direct Plan - Growth", "").replace("Direct Plan", "").strip()):
        if not q:
            continue
        try:
            r = _SESSION.get(
                f"https://groww.in/v1/api/search/v1/entity?app=false&entity_type=scheme&page=0&q={quote_plus(q)}&size=5",
                headers=_HEADERS,
                timeout=7,
            )
            if r.status_code != 200:
                continue
            items = r.json().get("content") or []
            exact = next((x for x in items if str(x.get("scheme_code")) == str(code) and x.get("search_id")), None)
            if exact:
                return str(exact["search_id"])
            if items and items[0].get("search_id") and q != code:
                return str(items[0]["search_id"])
        except Exception:
            continue
    return ""


def _fetch_groww_detail(search_id: str) -> dict:
    if not search_id:
        return {}
    r = _SESSION.get(
        f"https://groww.in/v1/api/data/mf/web/v4/scheme/search/{search_id}",
        headers=_HEADERS,
        timeout=10,
    )
    if r.status_code != 200:
        return {}
    return r.json() or {}


def _fetch_kuvera(isin: str) -> dict:
    if not isin:
        return {}
    r = _SESSION.get(f"https://mf.captnemo.in/kuvera/{isin}", headers=_HEADERS, timeout=8)
    if r.status_code != 200:
        return {}
    j = r.json()
    return j[0] if isinstance(j, list) and j else (j if isinstance(j, dict) else {})


def compute_nav_quant(nav_rows: List[dict]) -> dict:
    """Compute real CAGRs, Rolling 3Y stats, Max DD, Volatility, Sharpe, Sortino from full daily NAV."""
    if not nav_rows or len(nav_rows) < 20:
        return {"nav_series": [], "trailing": {}, "risk": {}, "rolling_3y": {}}

    parsed = []
    for row in nav_rows:
        dt_s = row.get("date")
        nv = _f(row.get("nav"))
        if not dt_s or nv is None or nv <= 0:
            continue
        try:
            dt = datetime.strptime(dt_s, "%d-%m-%Y")
            parsed.append((dt, nv))
        except Exception:
            continue
    if len(parsed) < 20:
        return {"nav_series": [], "trailing": {}, "risk": {}, "rolling_3y": {}}

    parsed.sort(key=lambda x: x[0])
    s = pd.Series([v for _, v in parsed], index=pd.DatetimeIndex([d for d, _ in parsed]), dtype=float)
    s = s[~s.index.duplicated(keep="last")]

    end_dt = s.index[-1]
    end_nav = float(s.iloc[-1])

    def _cagr_days(days: int, annualize: bool) -> Optional[float]:
        target_dt = end_dt - pd.Timedelta(days=days)
        sub = s[s.index <= target_dt]
        if sub.empty:
            return None
        start_nav = float(sub.iloc[-1])
        actual_days = (end_dt - sub.index[-1]).days
        if start_nav <= 0 or actual_days <= 0:
            return None
        if not annualize:
            return round((end_nav / start_nav - 1.0) * 100.0, 2)
        yrs = actual_days / 365.25
        return round(((end_nav / start_nav) ** (1.0 / yrs) - 1.0) * 100.0, 2)

    inc_yrs = (end_dt - s.index[0]).days / 365.25
    inc_cagr = round(((end_nav / float(s.iloc[0])) ** (1.0 / inc_yrs) - 1.0) * 100.0, 2) if inc_yrs > 0.5 else None

    trailing = {
        "1m": _cagr_days(30, False),
        "3m": _cagr_days(91, False),
        "6m": _cagr_days(182, False),
        "1y": _cagr_days(365, False),
        "3y": _cagr_days(365 * 3, True),
        "5y": _cagr_days(365 * 5, True),
        "10y": _cagr_days(365 * 10, True),
        "inception": inc_cagr,
    }

    # Risk metrics from last 3Y (or full series if shorter)
    win = s[s.index >= (end_dt - pd.Timedelta(days=365 * 3))]
    if len(win) < 120:
        win = s
    rets = win.pct_change().dropna()
    ann_vol = float(rets.std() * math.sqrt(252) * 100.0) if len(rets) > 10 else None
    ann_ret = float(rets.mean() * 252 * 100.0) if len(rets) > 10 else None
    rf = 6.5  # India ~91-day T-bill risk-free rate
    sharpe = round((ann_ret - rf) / ann_vol, 2) if (ann_ret is not None and ann_vol and ann_vol > 0) else None
    dn_rets = rets[rets < 0]
    dn_vol = float(dn_rets.std() * math.sqrt(252) * 100.0) if len(dn_rets) > 5 else None
    sortino = round((ann_ret - rf) / dn_vol, 2) if (ann_ret is not None and dn_vol and dn_vol > 0) else None

    # Max Drawdown (full history)
    roll_max = s.cummax()
    dd = (s / roll_max - 1.0) * 100.0
    max_dd = round(float(dd.min()), 2)
    dd_3y = round(float((win / win.cummax() - 1.0).min() * 100.0), 2)
    calmar = round((trailing["3y"] or ann_ret or 0.0) / abs(dd_3y), 2) if (dd_3y < 0 and (trailing["3y"] or ann_ret)) else None

    # Annual calendar returns (Best / Worst year)
    yr_s = s.resample("YE").last().pct_change().dropna() * 100.0
    best_yr = {"year": int(yr_s.idxmax().year), "pct": round(float(yr_s.max()), 1)} if not yr_s.empty else None
    worst_yr = {"year": int(yr_s.idxmin().year), "pct": round(float(yr_s.min()), 1)} if not yr_s.empty else None

    # Rolling 3Y CAGR (monthly samples for speed & cleanliness)
    m_s = s.resample("ME").last().dropna()
    rolling_3y = {}
    if len(m_s) >= 42:
        r3 = ((m_s / m_s.shift(36)) ** (1.0 / 3.0) - 1.0).dropna() * 100.0
        if not r3.empty:
            rolling_3y = {
                "samples": int(len(r3)),
                "min": round(float(r3.min()), 2),
                "median": round(float(r3.median()), 2),
                "max": round(float(r3.max()), 2),
                "pct_positive": round(float((r3 > 0).mean() * 100.0), 1),
                "pct_above_12": round(float((r3 >= 12.0).mean() * 100.0), 1),
                "pct_above_15": round(float((r3 >= 15.0).mean() * 100.0), 1),
            }

    # Compact downsampled series for fast chart rendering (max ~600 points)
    step = max(1, len(s) // 600)
    sub_s = s.iloc[::step]
    if sub_s.index[-1] != s.index[-1]:
        sub_s = pd.concat([sub_s, s.iloc[-1:]])
    nav_series = [{"t": str(dt.date()), "v": round(float(val), 4)} for dt, val in sub_s.items()]

    return {
        "latest_nav": round(end_nav, 4),
        "latest_date": str(end_dt.date()),
        "start_date": str(s.index[0].date()),
        "total_days": int(len(s)),
        "trailing": trailing,
        "risk": {
            "volatility_pct": round(ann_vol, 2) if ann_vol is not None else None,
            "sharpe": sharpe,
            "sortino": sortino,
            "max_drawdown_pct": max_dd,
            "max_drawdown_3y_pct": dd_3y,
            "calmar": calmar,
            "best_year": best_yr,
            "worst_year": worst_yr,
        },
        "rolling_3y": rolling_3y,
        "nav_series": nav_series,
    }


def _score_and_verdict(
    trailing: dict,
    cat_returns: dict,
    risk: dict,
    expense_ratio: Optional[float],
    rating: Optional[float],
    rolling_3y: dict,
) -> dict:
    score = 50
    strengths: List[str] = []
    risks: List[str] = []

    if rating is not None:
        if rating >= 5:
            score += 14
            strengths.append(f"Top-rated {int(rating)}-star fund by rating agencies.")
        elif rating >= 4:
            score += 8
            strengths.append(f"Strong {int(rating)}-star consistency rating.")
        elif rating <= 2:
            score -= 10
            risks.append(f"Low {int(rating)}-star rating — compare stronger category peers.")

    # Beat category average?
    for lbl, k in (("3Y", "3y"), ("5Y", "5y"), ("1Y", "1y")):
        fr, cr = trailing.get(k), cat_returns.get(k)
        if fr is not None and cr is not None:
            diff = fr - cr
            if k in ("3y", "5y"):
                if diff >= 1.5:
                    score += 10
                    strengths.append(f"Beat category average over {lbl} by +{diff:.1f}%/yr ({fr:.1f}% vs {cr:.1f}%).")
                elif diff <= -1.5:
                    score -= 10
                    risks.append(f"Lagged category average over {lbl} by {diff:.1f}%/yr ({fr:.1f}% vs {cr:.1f}%).")

    if expense_ratio is not None:
        if expense_ratio <= 0.8:
            score += 8
            strengths.append(f"Very low expense ratio ({expense_ratio:.2f}%) — more return stays with you.")
        elif expense_ratio >= 1.8:
            score -= 8
            risks.append(f"High expense ratio ({expense_ratio:.2f}%) — check Direct Plan or lower-cost index peers.")

    alpha = risk.get("alpha")
    if alpha is not None:
        if alpha >= 2.0:
            score += 10
            strengths.append(f"Strong positive Alpha (+{alpha:.2f}) — manager adds real value above benchmark.")
        elif alpha < -1.0:
            score -= 10
            risks.append(f"Negative Alpha ({alpha:.2f}) — underperformed risk-adjusted benchmark.")

    sharpe = risk.get("sharpe")
    if sharpe is not None:
        if sharpe >= 0.8:
            score += 6
            strengths.append(f"Efficient risk-adjusted returns (Sharpe {sharpe:.2f}).")
        elif sharpe < 0.3:
            score -= 6
            risks.append(f"Weak risk-adjusted returns (Sharpe {sharpe:.2f}).")

    beta = risk.get("beta")
    if beta is not None:
        if beta <= 0.85:
            strengths.append(f"Lower downside sensitivity (Beta {beta:.2f}) than market swings.")
        elif beta >= 1.15:
            risks.append(f"Higher volatility than market (Beta {beta:.2f}) — sharper falls during corrections.")

    r12 = rolling_3y.get("pct_above_12")
    if r12 is not None:
        if r12 >= 75:
            score += 6
            strengths.append(f"Consistent compounder: beat 12%/yr in {r12:.0f}% of rolling 3Y periods.")
        elif r12 < 40:
            risks.append(f"Beat 12%/yr in only {r12:.0f}% of rolling 3Y periods.")

    score = max(0, min(100, int(score)))
    if score >= 75:
        verdict = "STRONG CORE PICK"
        action = "High-quality fund with strong risk-adjusted track record. Well suited for long-term disciplined SIPs."
    elif score >= 60:
        verdict = "GOOD — SIP WORTHY"
        action = "Solid fund in its category. Check overlap with your existing funds before adding."
    elif score >= 45:
        verdict = "AVERAGE — COMPARE PEERS"
        action = "Mixed performance vs peers. Compare top-ranked funds in the same category."
    else:
        verdict = "UNDERPERFORMER — REVIEW"
        action = "Weak risk-adjusted performance or high fees. Consider switching new SIPs to a stronger peer."

    return {
        "score": score,
        "verdict": verdict,
        "action": action,
        "strengths": strengths[:6],
        "risks": risks[:6],
    }


def analyze_mutual_fund(scheme_code: str, search_id: str = "", force_refresh: bool = False) -> dict:
    """Full 3-source in-depth Indian Mutual Fund analysis."""
    code = str(scheme_code).strip()
    if not force_refresh:
        hit = _MF_MEM.get(code)
        if hit and hit.get("_v") == _CACHE_V and (time.time() - float(hit.get("_ts", 0))) < MF_CACHE_TTL:
            return hit

    MF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cpath = MF_CACHE_DIR / f"{code}.json"
    if not force_refresh and cpath.exists():
        try:
            cached = json.loads(cpath.read_text(encoding="utf-8"))
            if cached.get("_v") == _CACHE_V and (time.time() - float(cached.get("_ts", 0))) < MF_CACHE_TTL:
                _MF_MEM[code] = cached
                return cached
        except Exception:
            pass

    sources: List[str] = []
    # 1. Fetch AMFI NAV history + Groww search_id in parallel
    mf_raw = _fetch_mfapi(code)
    if not mf_raw or not mf_raw.get("data"):
        raise RuntimeError(f"No AMFI NAV data found for scheme code {code}")
    sources.append("AMFI (mfapi.in)")
    meta = mf_raw.get("meta") or {}
    scheme_name = meta.get("scheme_name") or f"Scheme {code}"
    isin = meta.get("isin_growth") or ""

    sid = search_id or _find_groww_search_id(code, scheme_name)

    # 2. Fetch Groww full detail + Kuvera in parallel
    groww_d: dict = {}
    kuvera_d: dict = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        fg = pool.submit(_fetch_groww_detail, sid) if sid else None
        fk = pool.submit(_fetch_kuvera, isin) if isin else None
        if fg:
            try:
                groww_d = fg.result() or {}
            except Exception:
                groww_d = {}
        if fk:
            try:
                kuvera_d = fk.result() or {}
            except Exception:
                kuvera_d = {}

    if groww_d:
        sources.append("Groww")
    if kuvera_d:
        sources.append("Kuvera")

    # 3. Quant metrics from full AMFI daily NAV
    quant = compute_nav_quant(mf_raw.get("data") or [])

    # Merge Groww return_stats & Kuvera metadata
    rs = (groww_d.get("return_stats") or [{}])[0] if isinstance(groww_d.get("return_stats"), list) and groww_d.get("return_stats") else {}
    cat_returns = {
        "3m": _f(rs.get("cat_return3m")),
        "6m": _f(rs.get("cat_return6m")),
        "1y": _f(rs.get("cat_return1y")),
        "3y": _f(rs.get("cat_return3y")),
        "5y": _f(rs.get("cat_return5y")),
        "10y": _f(rs.get("cat_return10y")),
        "inception": _f(rs.get("cat_return_since_launch")),
    }
    ranks = {
        "3m": {"rank": rs.get("rank3m"), "of": rs.get("rank_count3m")},
        "6m": {"rank": rs.get("rank6m"), "of": rs.get("rank_count6m")},
        "1y": {"rank": rs.get("rank1yr"), "of": rs.get("rank_count1yr")},
        "3y": {"rank": rs.get("rank3yr"), "of": rs.get("rank_count3yr")},
        "5y": {"rank": rs.get("rank5yr"), "of": rs.get("rank_count5yr")},
        "10y": {"rank": rs.get("rank10yr"), "of": rs.get("rank_count10yr")},
    }

    # Merge risk metrics (prefer Groww Alpha/Beta/Sharpe/Sortino/StdDev, fill from NAV quant)
    risk = {
        **quant["risk"],
        "alpha": _f(rs.get("alpha")),
        "beta": _f(rs.get("beta")),
        "sharpe": _f(rs.get("sharpe_ratio")) if _f(rs.get("sharpe_ratio")) is not None else quant["risk"].get("sharpe"),
        "sortino": _f(rs.get("sortino_ratio")) if _f(rs.get("sortino_ratio")) is not None else quant["risk"].get("sortino"),
        "info_ratio": _f(rs.get("information_ratio")),
        "volatility_pct": _f(rs.get("standard_deviation")) if _f(rs.get("standard_deviation")) is not None else quant["risk"].get("volatility_pct") or _f(kuvera_d.get("volatility")),
    }

    # Holdings, Sector Allocation & Asset Allocation from Groww
    raw_holdings = groww_d.get("holdings") or []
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
    sectors = [{"sector": k, "weight_pct": round(v, 2)} for k, v in sorted(sec_map.items(), key=lambda x: x[1], reverse=True)[:10]]
    assets = [{"asset": k, "weight_pct": round(v, 2)} for k, v in sorted(asset_map.items(), key=lambda x: x[1], reverse=True)]

    aum_cr = _f(groww_d.get("aum"))
    if aum_cr is None and _f(kuvera_d.get("aum")) is not None:
        aum_cr = round(float(kuvera_d["aum"]) / 10.0, 2)  # Kuvera reports in Lakhs
    expense_ratio = _f(groww_d.get("expense_ratio"))
    if expense_ratio is None:
        expense_ratio = _f(kuvera_d.get("expense_ratio"))
    rating = _f(groww_d.get("groww_rating")) or _f(kuvera_d.get("fund_rating"))
    eval_res = _score_and_verdict(quant["trailing"], cat_returns, risk, expense_ratio, rating, quant["rolling_3y"])

    # Clean HTML helper for AMC description
    def _strip_html(raw: str) -> str:
        t = re.sub(r"<[^>]+>", " ", str(raw or ""))
        return re.sub(r"\s+", " ", unescape(t)).strip()

    full_name = groww_d.get("scheme_name") or scheme_name
    amc_info = groww_d.get("amc_info") or {}
    rta_info = groww_d.get("rta_details") or {}
    amc_name = amc_info.get("name") or groww_d.get("fund_house") or meta.get("fund_house") or kuvera_d.get("fund_house") or ""
    amc_web = amc_info.get("vro_website") or groww_d.get("sid_url") or ""
    amc_host = ""
    if amc_web:
        try:
            amc_host = (urlparse(amc_web if amc_web.startswith("http") else f"https://{amc_web}").netloc or "").replace("www.", "")
        except Exception:
            amc_host = ""

    # 1. Fund Manager Dossiers (education, experience, tenure & sibling funds!)
    fund_managers: List[dict] = []
    for fm in (groww_d.get("fund_manager_details") or []):
        if not isinstance(fm, dict) or not fm.get("person_name"):
            continue
        dt_from = str(fm.get("date_from") or "")[:10]
        sibs = []
        for sf in (fm.get("funds_managed") or [])[:8]:
            if isinstance(sf, dict) and sf.get("scheme_code") and str(sf.get("scheme_code")) != str(code):
                sibs.append({
                    "code": str(sf.get("scheme_code")),
                    "name": str(sf.get("scheme_name") or ""),
                    "search_id": str(sf.get("search_id") or ""),
                })
        fund_managers.append({
            "name": str(fm.get("person_name")).strip(),
            "education": str(fm.get("education") or "").strip(),
            "experience": str(fm.get("experience") or "").strip(),
            "managing_since": dt_from,
            "other_funds": sibs,
        })

    # 2. AMC / Fund House & RTA / Custodian Dossier
    amc_dossier = {
        "name": amc_name,
        "aum_cr": round(_f(amc_info.get("aum")), 2) if _f(amc_info.get("aum")) is not None else None,
        "rank": str(amc_info.get("rank") or "").strip(),
        "launch_date": str(amc_info.get("launch_date") or "")[:10],
        "website": amc_web if (not amc_web or amc_web.startswith("http")) else f"https://{amc_web}",
        "phone": str(amc_info.get("phone") or "").strip(),
        "email": str(amc_info.get("email") or "").strip(),
        "address": str(amc_info.get("address") or "").strip(),
        "description": _strip_html(amc_info.get("more_description") or amc_info.get("description") or "")[:700],
        "rta_name": str(groww_d.get("registrar_agent") or rta_info.get("rta_name") or "").strip(),
        "rta_email": str(rta_info.get("email") or "").strip(),
        "rta_website": str(rta_info.get("website") or "").strip(),
        "custodian": str(rta_info.get("custodian_name") or "").strip(),
        "portfolio_turnover_pct": _f(groww_d.get("portfolio_turnover")),
        "stamp_duty": str(groww_d.get("stamp_duty") or "").strip(),
        "min_additional": _f(groww_d.get("mini_additional_investment")),
        "sip_allowed": bool(groww_d.get("sip_allowed")),
        "stp_allowed": bool(groww_d.get("stp_flag")),
        "swp_allowed": bool(groww_d.get("swp_flag")),
        "video_url": f"https://www.youtube.com/watch?v={groww_d['video_url']}" if groww_d.get("video_url") else "",
    }

    # 3. Historical Expense Ratio (TER) Changes Timeline
    exp_hist: List[dict] = []
    last_er_key = None
    for row_e in (groww_d.get("historic_fund_expense") or []):
        if not isinstance(row_e, dict):
            continue
        er_v = _f(row_e.get("expense_ratio"))
        ber_v = _f(row_e.get("base_expense_ratio"))
        dt_e = str(row_e.get("as_on_date") or "")[:10]
        if er_v is None:
            continue
        key_e = (round(er_v, 3), round(ber_v, 3) if ber_v is not None else None)
        if key_e != last_er_key:
            exp_hist.append({"date": dt_e, "expense_ratio": round(er_v, 2), "base_expense_ratio": round(ber_v, 2) if ber_v is not None else None})
            last_er_key = key_e
        if len(exp_hist) >= 12:
            break

    # 4. Historic Exit Load Revisions
    exit_hist: List[dict] = []
    for row_el in (groww_d.get("historic_exit_loads") or [])[:8]:
        if isinstance(row_el, dict) and row_el.get("note"):
            exit_hist.append({
                "date": str(row_el.get("as_on_date") or "")[:10],
                "note": str(row_el.get("note")).strip(),
            })

    # 5. Actual Historical SIP Returns (XIRR)
    sip_raw = groww_d.get("sip_return") or {}
    sip_returns = {
        "3m": _f(sip_raw.get("return3m")),
        "6m": _f(sip_raw.get("return6m")),
        "1y": _f(sip_raw.get("return1y")),
        "3y": _f(sip_raw.get("return3y")),
        "5y": _f(sip_raw.get("return5y")),
        "10y": _f(sip_raw.get("return10y")),
        "since_inception": _f(sip_raw.get("return_since_created")),
    }

    # 6. Official Documents, Statutory PDFs (SID / KIM / Factsheet / Portfolio / SAI / Annual Report) & Research Links
    q_scheme = quote_plus(re.sub(r"\s*-\s*Direct\s*Plan.*", "", full_name, flags=re.IGNORECASE).strip() or full_name)
    site_clause = f"site:{amc_host}+" if amc_host else ""
    stat_docs: List[dict] = []
    if groww_d.get("brochure_link"):
        stat_docs.append({"title": "Official Scheme Brochure / Leaflet (PDF)", "url": groww_d["brochure_link"]})
    if groww_d.get("scheme_info_link"):
        stat_docs.append({"title": "Official Scheme Information Document (SID)", "url": groww_d["scheme_info_link"]})
    stat_docs.extend([
        {"title": "Scheme Information Document (SID) — PDF Search", "url": f"https://www.google.com/search?q={site_clause}%22{q_scheme}%22+SID+filetype:pdf"},
        {"title": "Key Information Memorandum (KIM) — PDF Search", "url": f"https://www.google.com/search?q={site_clause}%22{q_scheme}%22+KIM+filetype:pdf"},
        {"title": "Latest Monthly Factsheet — PDF Search", "url": f"https://www.google.com/search?q={site_clause}%22{quote_plus(amc_name or full_name)}%22+factsheet+filetype:pdf"},
        {"title": "Monthly Portfolio Disclosure — PDF/Excel Search", "url": f"https://www.google.com/search?q={site_clause}%22{q_scheme}%22+%22portfolio+disclosure%22+filetype:pdf+OR+filetype:xlsx"},
        {"title": "Annual / Abridged Scheme Report — PDF Search", "url": f"https://www.google.com/search?q={site_clause}%22{quote_plus(amc_name or full_name)}%22+%22annual+report%22+OR+%22abridged%22+filetype:pdf"},
        {"title": "Statement of Additional Information (SAI) — PDF", "url": f"https://www.google.com/search?q={site_clause}%22{quote_plus(amc_name or full_name)}%22+SAI+filetype:pdf"},
    ])

    amc_reg_docs: List[dict] = []
    if amc_dossier["website"]:
        amc_reg_docs.append({"title": f"{amc_name or 'AMC'} Official Website", "url": amc_dossier["website"]})
    if groww_d.get("amc_page_url"):
        amc_reg_docs.append({"title": f"{amc_name or 'AMC'} — All Schemes Directory", "url": groww_d["amc_page_url"]})
    amc_reg_docs.extend([
        {"title": "AMFI India — Official Scheme NAV & TER Disclosures", "url": "https://www.amfiindia.com/ter-of-mf-schemes"},
        {"title": "SEBI — Mutual Fund Filings & Circulars", "url": f"https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=0&search={q_scheme}"},
        {"title": f"Fund Addenda & Notices — Search ({amc_name or 'AMC'})", "url": f"https://www.google.com/search?q={site_clause}%22{q_scheme}%22+addendum+OR+notice+filetype:pdf"},
    ])
    if amc_dossier["video_url"]:
        amc_reg_docs.append({"title": "Official Scheme Walkthrough Video (YouTube)", "url": amc_dossier["video_url"]})

    portal_docs: List[dict] = [
        {"title": "Groww — Scheme Page & Historic Returns", "url": f"https://groww.in/mutual-funds/{sid}" if sid else f"https://groww.in/mutual-funds/search?q={quote_plus(full_name)}"},
        {"title": "Value Research — Analyst Rating & Portfolio", "url": f"https://www.valueresearchonline.com/funds/?search={quote_plus(full_name)}"},
        {"title": "Morningstar India — X-Ray & Risk Metrics", "url": f"https://www.morningstar.in/search.aspx?q={quote_plus(full_name)}"},
        {"title": "Moneycontrol — Peer Returns & Category Rank", "url": f"https://www.moneycontrol.com/mutual-funds/find-fund/returns?search={quote_plus(full_name)}"},
        {"title": "Kuvera — ISIN & Direct Plan Details", "url": f"https://kuvera.in/explore/all?search={quote_plus(isin or full_name)}"},
        {"title": "Advisorkhoj — Rolling Returns & Dividend History", "url": f"https://www.advisorkhoj.com/mutual-funds-research/scheme-details?scheme={q_scheme}"},
    ]

    documents = {
        "Statutory Documents & Official PDFs (SID / KIM / Factsheet)": stat_docs,
        "AMC Portal, AMFI & SEBI Regulatory Filings": amc_reg_docs,
        "Independent Research & Cross-Verification": portal_docs,
    }

    out = {
        "_v": _CACHE_V,
        "scheme_code": code,
        "isin": isin,
        "name": full_name,
        "fund_house": amc_name,
        "category": groww_d.get("category") or meta.get("scheme_category") or kuvera_d.get("category") or "",
        "sub_category": groww_d.get("sub_category") or kuvera_d.get("fund_category") or "",
        "scheme_type": meta.get("scheme_type") or "",
        "risk_level": rs.get("risk") or groww_d.get("nfo_risk") or kuvera_d.get("crisil_rating") or "",
        "benchmark": groww_d.get("benchmark_name") or groww_d.get("benchmark") or "",
        "fund_manager": groww_d.get("fund_manager") or kuvera_d.get("fund_manager") or "",
        "fund_managers": fund_managers,
        "amc_dossier": amc_dossier,
        "expense_history": exp_hist,
        "exit_load_history": exit_hist,
        "sip_returns": sip_returns,
        "documents": documents,
        "exit_load": groww_d.get("exit_load") or "Check scheme document",
        "description": groww_d.get("description") or "",
        "launch_date": groww_d.get("launch_date") or kuvera_d.get("start_date") or quant.get("start_date"),
        "aum_cr": round(aum_cr, 2) if aum_cr is not None else None,
        "expense_ratio": round(expense_ratio, 2) if expense_ratio is not None else None,
        "rating": int(rating) if rating is not None else None,
        "min_sip": _f(kuvera_d.get("sip_min")) or _f(groww_d.get("min_sip_investment")),
        "min_lumpsum": _f(groww_d.get("min_investment_amount")) or _f(kuvera_d.get("lump_min")),
        "lock_in": kuvera_d.get("lock_in_period") or ("3 Years (ELSS)" if "elss" in scheme_name.lower() else "None"),
        "latest_nav": quant.get("latest_nav"),
        "latest_date": quant.get("latest_date"),
        "return_1d": _f(rs.get("return1d")),
        "trailing": quant["trailing"],
        "cat_returns": cat_returns,
        "ranks": ranks,
        "risk": risk,
        "rolling_3y": quant["rolling_3y"],
        "holdings": holdings[:25],
        "holdings_total_count": len(holdings),
        "sectors": sectors,
        "assets": assets,
        "nav_series": quant["nav_series"],
        "evaluation": eval_res,
        "sources": sources,
        "links": {
            "groww": f"https://groww.in/mutual-funds/{sid}" if sid else f"https://groww.in/mutual-funds/search?q={quote_plus(full_name)}",
            "valueresearch": f"https://www.valueresearchonline.com/funds/?search={quote_plus(full_name)}",
            "morningstar": f"https://www.morningstar.in/search.aspx?q={quote_plus(full_name)}",
            "moneycontrol": f"https://www.moneycontrol.com/mutual-funds/find-fund/returns?search={quote_plus(full_name)}",
            "kuvera": f"https://kuvera.in/explore/all?search={quote_plus(isin or full_name)}",
        },
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "_ts": time.time(),
    }
    try:
        cpath.write_text(json.dumps(out), encoding="utf-8")
    except Exception:
        pass
    _MF_MEM[code] = out
    return out


def fetch_mf_intel(code: str, name: str = "", amc: str = "") -> dict:
    """Fetch live scheme-specific news, regulatory notices, TER/exit-load changes & PDFs via RSS."""
    key = f"{code}|{name}".strip().lower()
    cached = _MF_INTEL_MEM.get(key)
    if cached and (time.time() - cached.get("_ts", 0)) < 1800:
        return cached

    base_name = re.sub(r"\s*-?\s*(Direct|Regular)\s*(Plan)?\s*-?\s*(Growth|IDCW|Dividend)?.*$", "", name or "", flags=re.IGNORECASE).strip() or name
    pos_kw = ("outperform", "surge", "top", "best", "inflow", "record", "milestone", "upgrade", "gain", "rally", "strong", "dividend", "high", "launch", "beat")
    neg_kw = ("drop", "fall", "cut", "outflow", "underperform", "penalty", "exit", "resign", "downgrade", "fine", "warning", "suspend", "halt", "pause", "restrict")

    def _rss(query: str, max_n: int = 10) -> List[dict]:
        items: List[dict] = []
        try:
            url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en"
            r = _SESSION.get(url, headers={"User-Agent": _HEADERS["User-Agent"]}, timeout=8)
            if r.status_code != 200:
                return []
            root = ET.fromstring(r.text)
            for it in root.findall(".//item")[:max_n]:
                ttl = unescape((it.findtext("title") or "").strip())
                link = (it.findtext("link") or "").strip()
                pub = (it.findtext("pubDate") or "").strip()[:16]
                src = (it.findtext("source") or "News").strip()
                low = ttl.lower()
                sent = "Positive" if any(k in low for k in pos_kw) else ("Negative" if any(k in low for k in neg_kw) else "Neutral")
                cat = "Filing / Notice" if any(k in low for k in ("addendum", "ter", "expense ratio", "exit load", "sebi", "sid", "kim", "factsheet", "pdf", "change in", "revision")) else "Fund Update"
                items.append({"title": ttl, "url": link, "published": pub, "source": src, "sentiment": sent, "category": cat})
        except Exception:
            return []
        return items

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_news = pool.submit(_rss, f'"{base_name}" mutual fund', 12)
        f_fil = pool.submit(_rss, f'"{base_name}" (factsheet OR addendum OR "exit load" OR "expense ratio" OR SEBI OR "fund manager" OR PDF)', 10)
        news = f_news.result()
        notices = f_fil.result()

    res = {
        "code": code,
        "scheme_name": base_name,
        "news": news,
        "notices": notices,
        "_ts": time.time(),
    }
    _MF_INTEL_MEM[key] = res
    return res
