"""Alternative Markets & Institutional Product Intelligence Engine.

Live public sources (RAM + 6h disk cache, zero API keys):
  1. Groww Public API (SIF)       : ALL ~40+ live SEBI-registered Indian SIF schemes
                                    (real NAV, 1D/1W/1M/3M/6M/1Y/Since-Launch returns,
                                     ER %, AUM, ISIN, Launch Date, Fund Manager, Risk, Exit Load)
  2. SEBI Official AIF Registry   : Live total count (2,100+ registered AIFs) + parsed
                                    IN/AIF[123] registration records (sebi.gov.in)
  3. Flagship Indian AIF Catalog  : Curated Cat I / II / III managers (PMSBazaar / AMC links;
                                    zero fabricated returns)
  4. Google News RSS (AIF & SIF)  : Live launches, NFOs & SEBI regulatory updates
  5. Yahoo Finance                : Live Indian REITs, InvITs, Commodities, FX, US 10Y & India VIX
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

import requests
import yfinance as yf
from bs4 import BeautifulSoup
from requests.adapters import HTTPAdapter

from src.mutual_funds import _f

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "alt_cache"
_PROD_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}
_SIF_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}
_AIF_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}
_PROD_TTL = 300        # 5 min
_SIF_TTL = 6 * 3600    # 6 hours
_AIF_TTL = 6 * 3600    # 6 hours

_SESSION = requests.Session()
_SESSION.mount("https://", HTTPAdapter(pool_connections=14, pool_maxsize=14))
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
    "Accept": "application/json,text/html,application/xml",
}

AIF_CATEGORIES: List[dict] = [
    {
        "category": "Category I AIF",
        "focus": "Startups (VC), SMEs, Social Venture & Infrastructure",
        "min_ticket": "₹1 Crore (₹25L employees)",
        "leverage": "No leverage (except temporary funding)",
        "tenure": "7–10 yrs (Closed-ended)",
        "taxation": "Pass-through (except business income) — taxed in investor hands",
        "typical_irr": "18%–28% (high dispersion, illiquid)",
        "typical_fee": "1.5%–2.0% Mgmt + 20% Carry (above 8–10% hurdle)",
        "ideal_for": "UHNI / Family Offices seeking early-stage growth & infra exposure.",
        "examples": ["Early-stage Venture Capital", "Impact / Climate Tech Funds", "SEBI Infrastructure Debt Funds"],
    },
    {
        "category": "Category II AIF",
        "focus": "Private Equity, Private Credit, Real Estate & Pre-IPO",
        "min_ticket": "₹1 Crore (₹25L employees)",
        "leverage": "No leverage (except day-to-day ops)",
        "tenure": "4–8 yrs (Closed-ended)",
        "taxation": "Pass-through on capital gains & interest; STCG/LTCG applies",
        "typical_irr": "13%–22% (PE) · 12%–16% (Performing Credit)",
        "typical_fee": "1.25%–2.0% Mgmt + 15%–20% Carry (above 8–12% hurdle)",
        "ideal_for": "Consistent yield (Private Credit) or unlisted alpha (PE / Pre-IPO).",
        "examples": ["Private Credit / Structured Debt", "Growth Private Equity", "Commercial Real Estate PE"],
    },
    {
        "category": "Category III AIF",
        "focus": "Hedge Funds, Long-Short Equity, Arbitrage & Quant Strategies",
        "min_ticket": "₹1 Crore (₹25L employees)",
        "leverage": "Permitted (up to 2× gross exposure via F&O)",
        "tenure": "Open-ended or Closed-ended (monthly/quarterly liquidity)",
        "taxation": "Taxed at fund level (MMR up to ~39%–42.7% on business income)",
        "typical_irr": "12%–19% post-tax (lower drawdowns in bear markets)",
        "typical_fee": "1.5%–2.0% Mgmt + 20% Perf Fee (High-Water Mark)",
        "ideal_for": "Downside protection & uncorrelated alpha using long/short F&O.",
        "examples": ["Absolute Return Long-Short", "Equity + Derivatives Market-Neutral", "Systematic Quant Momentum"],
    },
]

# Well-known SEBI-registered Indian AIF platforms / schemes across Cat I, II & III
# (Returns are privately disclosed by AMCs to accredited investors; no fabricated numbers!)
FLAGSHIP_AIFS: List[dict] = [
    {"manager": "Blume Ventures", "scheme": "Blume Ventures Fund IV / V", "category": "Cat I", "sub_type": "Venture Capital", "focus": "Seed & Early-stage Indian Tech Startups", "structure": "Closed-ended", "min_ticket": "₹1 Cr", "link": "https://blume.vc/"},
    {"manager": "Peak XV Partners", "scheme": "Peak XV India & SEA Growth", "category": "Cat I", "sub_type": "Venture Capital", "focus": "Early-to-Growth Tech, Consumer & SaaS", "structure": "Closed-ended", "min_ticket": "₹1 Cr+", "link": "https://www.peakxv.com/"},
    {"manager": "Accel India", "scheme": "Accel India VII / VIII", "category": "Cat I", "sub_type": "Venture Capital", "focus": "Seed & Series A SaaS, Fintech & Consumer", "structure": "Closed-ended", "min_ticket": "₹1 Cr+", "link": "https://www.accel.com/"},
    {"manager": "Fireside Ventures", "scheme": "Fireside Consumer Fund III", "category": "Cat I", "sub_type": "Venture Capital", "focus": "Digital-first Indian Consumer Brands (D2C)", "structure": "Closed-ended", "min_ticket": "₹1 Cr", "link": "https://firesideventures.com/"},
    {"manager": "NIIF", "scheme": "National Investment & Infrastructure Fund", "category": "Cat I", "sub_type": "Infrastructure", "focus": "Ports, Roads, Renewables & Digital Infra", "structure": "Closed-ended", "min_ticket": "Institutional", "link": "https://niifindia.in/"},
    {"manager": "Kotak Alternate", "scheme": "Kotak Special Situations & Strategic Credit", "category": "Cat II", "sub_type": "Private Credit", "focus": "Senior Secured Performing & Special Credit", "structure": "Closed-ended", "min_ticket": "₹1 Cr", "link": "https://alternateassets.kotak.com/"},
    {"manager": "Edelweiss Alternatives", "scheme": "Edelweiss Special Opportunities / ISAF", "category": "Cat II", "sub_type": "Private Credit", "focus": "Structured Credit & Infra Yield", "structure": "Closed-ended", "min_ticket": "₹1 Cr", "link": "https://www.edelweissalternatives.com/"},
    {"manager": "360 ONE Asset", "scheme": "360 ONE High Yield / Credit Opportunities", "category": "Cat II", "sub_type": "Private Credit", "focus": "Performing Credit & Unlisted Growth Equity", "structure": "Closed-ended", "min_ticket": "₹1 Cr", "link": "https://www.360.one/asset/"},
    {"manager": "HDFC Capital", "scheme": "HDFC Capital Affordable Real Estate Fund", "category": "Cat II", "sub_type": "Real Estate PE", "focus": "Residential & Mid-Income Housing Projects", "structure": "Closed-ended", "min_ticket": "₹1 Cr", "link": "https://www.hdfccapital.com/"},
    {"manager": "Multiples PE", "scheme": "Multiples Private Equity Fund IV", "category": "Cat II", "sub_type": "Private Equity", "focus": "Control & Growth Mid-Market Buyouts", "structure": "Closed-ended", "min_ticket": "₹1 Cr+", "link": "https://www.multiplesequity.com/"},
    {"manager": "Kedaara Capital", "scheme": "Kedaara Capital Fund IV", "category": "Cat II", "sub_type": "Private Equity", "focus": "Buyouts & Growth in Consumer, Tech & BFSI", "structure": "Closed-ended", "min_ticket": "₹1 Cr+", "link": "https://www.kedaara.com/"},
    {"manager": "Carnelian Asset Mgmt", "scheme": "Carnelian Private Growth & Innovation", "category": "Cat II", "sub_type": "Growth / Pre-IPO", "focus": "Late-stage Growth & Pre-IPO Leaders", "structure": "Closed-ended", "min_ticket": "₹1 Cr", "link": "https://www.carnelianasset.com/"},
    {"manager": "InCred Asset Mgmt", "scheme": "InCred Growth Partners / Credit Fund", "category": "Cat II", "sub_type": "PE & Private Credit", "focus": "Mid-market Growth Equity & Secured Debt", "structure": "Closed-ended", "min_ticket": "₹1 Cr", "link": "https://www.incredassetmanagement.com/"},
    {"manager": "Avendus Capital", "scheme": "Avendus Absolute Return Fund", "category": "Cat III", "sub_type": "Long-Short Hedge", "focus": "Market-neutral & Long-Short Indian Equity", "structure": "Open-ended", "min_ticket": "₹1 Cr", "link": "https://www.avendus.com/"},
    {"manager": "Abakkus Asset Manager", "scheme": "Abakkus Emerging Opportunities Fund", "category": "Cat III", "sub_type": "Long-Only Equity", "focus": "Mid & Small-Cap High-Alpha Discovery", "structure": "Closed / Open", "min_ticket": "₹1 Cr", "link": "https://www.abakkusinvest.com/"},
    {"manager": "WhiteOak Capital", "scheme": "WhiteOak India Equity Fund (AIF)", "category": "Cat III", "sub_type": "Long-Only Equity", "focus": "Bottom-up Large/Mid/Small Core Equity", "structure": "Open-ended", "min_ticket": "₹1 Cr", "link": "https://www.whiteoakamc.com/"},
    {"manager": "Carnelian Asset Mgmt", "scheme": "Carnelian Structural Shift / Bharat Amritkaal", "category": "Cat III", "sub_type": "Long-Only Equity", "focus": "Structural Manufacturing & Domestic Themes", "structure": "Open-ended", "min_ticket": "₹1 Cr", "link": "https://www.carnelianasset.com/"},
    {"manager": "Alchemy Capital", "scheme": "Alchemy Leaders of Tomorrow / Emerging Leaders", "category": "Cat III", "sub_type": "Long-Only Equity", "focus": "Concentrated Growth Equity", "structure": "Open-ended", "min_ticket": "₹1 Cr", "link": "https://www.alchemycapital.com/"},
    {"manager": "360 ONE Asset", "scheme": "360 ONE Equity / Long-Short Opportunity", "category": "Cat III", "sub_type": "Long-Short & Long-Only", "focus": "Tactical Derivatives + Core Equity", "structure": "Open-ended", "min_ticket": "₹1 Cr", "link": "https://www.360.one/asset/"},
    {"manager": "Motilal Oswal AMC", "scheme": "Motilal Oswal Founders / Hedged Equity", "category": "Cat III", "sub_type": "Long-Only / Hedged", "focus": "Promoter-led Compounders & QGLP", "structure": "Open-ended", "min_ticket": "₹1 Cr", "link": "https://www.motilaloswalmf.com/"},
    {"manager": "ICICI Prudential AIF", "scheme": "ICICI Prudential Growth & Long-Short Series", "category": "Cat III", "sub_type": "Long-Short Hedge", "focus": "Active F&O Hedging + Value/Growth Equity", "structure": "Open-ended", "min_ticket": "₹1 Cr", "link": "https://www.icicipruamc.com/"},
    {"manager": "DSP Alternate", "scheme": "DSP India Enhanced Equity Fund", "category": "Cat III", "sub_type": "Long-Short / Enh.", "focus": "Quant + Fundamental Long-Short Overlay", "structure": "Open-ended", "min_ticket": "₹1 Cr", "link": "https://www.dspim.com/"},
    {"manager": "Nippon India AIF", "scheme": "Nippon India Equity Opportunities / Yield", "category": "Cat III", "sub_type": "Long-Only Equity", "focus": "Multi-cap Thematic & High-Conviction Alpha", "structure": "Open / Closed", "min_ticket": "₹1 Cr", "link": "https://mf.nipponindiaim.com/"},
    {"manager": "ASK Investment", "scheme": "ASK Emerging Opportunities / Growth AIF", "category": "Cat III", "sub_type": "Long-Only Equity", "focus": "Quality Compounders & High ROCE Businesses", "structure": "Closed / Open", "min_ticket": "₹1 Cr", "link": "https://www.askfinancials.com/"},
]

SIF_STRATEGIES: List[dict] = [
    {"bucket": "Equity-Oriented", "name": "Equity Long-Short Fund", "mandate": "Min 80% Equity; up to 25% unhedged short via derivatives", "risk": "High", "best_for": "Volatile / sideways markets where pure long MFs stall"},
    {"bucket": "Equity-Oriented", "name": "Equity Ex-Top 100 Long-Short", "mandate": "Min 65% Mid/Small-Cap stocks outside Nifty 100; up to 25% short", "risk": "Very High", "best_for": "Mid/small-cap alpha with tactical downside hedge"},
    {"bucket": "Equity-Oriented", "name": "Sector Rotation Long-Short", "mandate": "Min 80% in max 4 sectors; up to 25% short on weak sectors", "risk": "Very High", "best_for": "High-conviction cycle rotation without 100% cash drag"},
    {"bucket": "Hybrid-Oriented", "name": "Active Asset Allocator Long-Short", "mandate": "Dynamic Equity, Debt, REITs/InvITs & Commodities; up to 25% short", "risk": "Moderate–High", "best_for": "All-weather core wealth compounding"},
    {"bucket": "Hybrid-Oriented", "name": "Hybrid Long-Short Fund", "mandate": "Min 25% Equity + 25% Debt; up to 25% unhedged short", "risk": "Moderate", "best_for": "Smoother ride than aggressive hybrid MFs"},
    {"bucket": "Debt-Oriented", "name": "Debt Long-Short Fund", "mandate": "Duration & credit positioning across debt + rate derivatives", "risk": "Low–Moderate", "best_for": "Enhanced fixed-income yield vs traditional debt funds"},
    {"bucket": "Debt-Oriented", "name": "Sectoral Debt Long-Short", "mandate": "Min 2 sectors (max 75% per sector) in corporate/credit debt", "risk": "Moderate", "best_for": "Tactical credit-spread opportunities"},
]

LADDER_MATRIX: List[dict] = [
    {"product": "Mutual Fund (MF)", "min_ticket": "₹100 – ₹500", "shorting": "No (hedging only)", "liquidity": "Daily (T+1/T+2)", "fee": "0.1% – 2.0%", "tax": "Pass-through (Equity 20%/12.5%)", "regulator": "SEBI MF Regs"},
    {"product": "SIF (New Bridge)", "min_ticket": "₹10 Lakh", "shorting": "Yes (up to 25% unhedged)", "liquidity": "Daily to Weekly/Fortnightly", "fee": "0.6% – 2.0% TER", "tax": "Fund-level MF-like structure", "regulator": "SEBI SIF (2025)"},
    {"product": "PMS", "min_ticket": "₹50 Lakh", "shorting": "No (direct stocks)", "liquidity": "High (own demat)", "fee": "1.5%–2.5% or 10–20% Perf", "tax": "Direct investor level", "regulator": "SEBI PMS Regs"},
    {"product": "AIF (Cat I / II / III)", "min_ticket": "₹1 Crore", "shorting": "Cat III up to 2× leverage", "liquidity": "Low (Lock-in 3–10 yrs)", "fee": "1.5%–2% + 20% Carry", "tax": "Pass-through (Cat I/II); Fund (Cat III)", "regulator": "SEBI AIF Regs"},
]

REIT_TICKERS: List[tuple] = [
    ("EMBASSY.NS", "Embassy Office Parks REIT", "Commercial Office · ~7.0%–7.8% est. yield"),
    ("MINDSPACE.NS", "Mindspace Business Parks REIT", "Commercial Office · ~6.5%–7.2% est. yield"),
    ("BIRET.NS", "Brookfield India Real Estate Trust", "Grade-A Office · ~7.0%–7.6% est. yield"),
    ("NXST.NS", "Nexus Select Trust REIT", "Retail Malls · ~6.2%–6.8% est. yield"),
]

INVIT_TICKERS: List[tuple] = [
    ("INDIGRID.NS", "IndiGrid Infrastructure Trust", "Power Transmission & Solar · ~8.5%–9.5% yield"),
    ("PGINVIT.NS", "POWERGRID Infrastructure Trust", "Power Grid Assets · ~9.0%–10.5% yield"),
    ("IRBINVIT.NS", "IRB InvIT Fund", "Toll Roads · ~9.0%–11.0% yield"),
]

COMMODITY_TICKERS: List[tuple] = [
    ("GC=F", "Gold Futures (COMEX)", "USD / oz"),
    ("SI=F", "Silver Futures (COMEX)", "USD / oz"),
    ("CL=F", "Crude Oil (WTI)", "USD / bbl"),
    ("USDINR=X", "USD / INR", "FX Rate"),
    ("^TNX", "US 10Y Treasury Yield", "% Yield"),
    ("^INDIAVIX", "India VIX", "Volatility Index"),
]

OTHER_PRODUCTS: List[dict] = [
    {"name": "Portfolio Management Services (PMS)", "min_ticket": "₹50 Lakh", "risk": "High", "yield_or_ret": "Concentrated 15–25 stock equity alpha", "tax": "Direct stock STCG 20% / LTCG 12.5%", "edge": "Direct share ownership in your own demat; customizable"},
    {"name": "National Pension System (NPS)", "min_ticket": "₹500", "risk": "Low–Moderate", "yield_or_ret": "9%–12% long-term Equity/Corp/G-Sec mix", "tax": "Extra ₹50k u/s 80CCD(1B) (old regime) + 60% tax-free exit", "edge": "Ultra-low 0.09% fund management fee — lowest in India"},
    {"name": "Market-Linked Debentures (MLD)", "min_ticket": "₹10 Lakh", "risk": "Moderate–High", "yield_or_ret": "Payoff linked to Nifty / G-Sec", "tax": "Taxed at slab rate (post Finance Act 2023)", "edge": "Structured principal-protected or enhanced-coupon payoffs"},
    {"name": "Treasury Bills (T-Bills)", "min_ticket": "₹10,000", "risk": "Sovereign (Zero Credit)", "yield_or_ret": "91 / 182 / 364 day Govt yield", "tax": "Short-term gain taxed at slab rate", "edge": "Ideal safe parking via RBI Retail Direct or NSE goBID"},
    {"name": "Corporate Bonds (AAA / AA)", "min_ticket": "₹10,000 – ₹1 Lakh", "risk": "Moderate", "yield_or_ret": "7.5% – 10.5% fixed coupon", "tax": "Interest taxed at income-tax slab", "edge": "Higher yield than bank FDs from rated NBFCs & PSUs"},
    {"name": "Index Futures & Options (F&O)", "min_ticket": "~₹1.2L+ margin", "risk": "Very High", "yield_or_ret": "Leveraged hedging & tactical strategies", "tax": "Non-speculative business income (slab + audit rules)", "edge": "Used inside AbhayQuant Algo (Fib + CPR) & SIF hedging"},
]


def _classify_sif_bucket(name: str) -> str:
    n = (name or "").lower()
    if "active asset" in n or "hybrid" in n:
        return "Hybrid-Oriented"
    if "debt" in n:
        return "Debt-Oriented"
    return "Equity-Oriented"


def _classify_sif_strategy(name: str) -> str:
    n = (name or "").lower()
    if "ex top 100" in n or "ex-top 100" in n or "ex-top-100" in n:
        return "Equity Ex-Top 100 L-S"
    if "sector rotation" in n:
        return "Sector Rotation L-S"
    if "active asset" in n:
        return "Active Asset Allocator L-S"
    if "hybrid" in n:
        return "Hybrid Long-Short"
    if "sectoral debt" in n:
        return "Sectoral Debt L-S"
    if "debt" in n:
        return "Debt Long-Short"
    return "Equity Long-Short"


def _fetch_google_news(query: str, limit: int = 8) -> List[dict]:
    items: List[dict] = []
    try:
        r = _SESSION.get(
            f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en",
            headers=_HEADERS,
            timeout=7,
        )
        if r.status_code != 200:
            return []
        root = ET.fromstring(r.text)
        for el in root.findall(".//item")[:limit]:
            title = (el.findtext("title") or "").strip()
            link = (el.findtext("link") or "").strip()
            pub = (el.findtext("pubDate") or "").strip()[:16]
            src = el.find("source")
            source_nm = src.text.strip() if (src is not None and src.text) else "News"
            if title:
                items.append({"title": title, "link": link, "date": pub, "source": source_nm})
    except Exception:
        pass
    return items


def _fetch_one_groww_sif(meta: dict) -> dict:
    sc = str(meta.get("scheme_code") or "")
    sid = str(meta.get("search_id") or "")
    title = str(meta.get("title") or "")
    d: dict = {}
    if sid:
        try:
            r = _SESSION.get(
                f"https://groww.in/v1/api/data/mf/web/v4/scheme/search/{sid}",
                headers=_HEADERS,
                timeout=7,
            )
            if r.status_code == 200:
                d = r.json() or {}
        except Exception:
            d = {}
    rs = (d.get("return_stats") or [{}])[0] if isinstance(d.get("return_stats"), list) and d.get("return_stats") else {}
    full_name = str(d.get("scheme_name") or title or sc)
    return {
        "scheme_code": sc,
        "search_id": sid,
        "name": full_name,
        "fund_house": str(d.get("fund_house") or full_name.split(" ")[0] or "—"),
        "bucket": _classify_sif_bucket(full_name),
        "strategy": _classify_sif_strategy(full_name),
        "isin": str(d.get("isin") or ""),
        "nav": _f(d.get("nav")),
        "nav_date": str(d.get("nav_date") or ""),
        "launch_date": str(d.get("launch_date") or "—"),
        "aum_cr": round(_f(d.get("aum")) or _f(rs.get("aum")), 1) if (_f(d.get("aum")) or _f(rs.get("aum"))) else None,
        "expense_ratio": _f(d.get("expense_ratio")),
        "min_investment": _f(d.get("min_investment_amount")) or 1_000_000.0,
        "fund_manager": str(d.get("fund_manager") or "—"),
        "risk": str(rs.get("risk") or "High"),
        "exit_load": str(d.get("exit_load") or "Check SID"),
        "ret_1d": _f(rs.get("return1d")),
        "ret_1w": _f(rs.get("return1w")),
        "ret_1m": _f(rs.get("return1m")),
        "ret_3m": _f(rs.get("return3m")),
        "ret_6m": _f(rs.get("return6m")),
        "ret_1y": _f(rs.get("return1y")),
        "ret_since_launch": _f(rs.get("return_since_created")),
        "holdings_count": len(d.get("holdings") or []),
        "source": "Groww Live SIF",
        "url": f"https://groww.in/mutual-funds/{sid}" if sid else "https://www.amfiindia.com/sif",
    }


def fetch_live_sif_catalog(force_refresh: bool = False) -> dict:
    """Fetch ALL live Indian SIF schemes from Groww + live news from Google News RSS."""
    now = time.time()
    if not force_refresh and _SIF_MEM["data"] and (now - _SIF_MEM["ts"]) < _SIF_TTL:
        return _SIF_MEM["data"]

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    disk_path = CACHE_DIR / "live_sifs.json"
    if not force_refresh and disk_path.exists():
        try:
            cached = json.loads(disk_path.read_text(encoding="utf-8"))
            if (now - cached.get("_ts", 0)) < _SIF_TTL and cached.get("schemes"):
                _SIF_MEM["ts"] = cached["_ts"]
                _SIF_MEM["data"] = cached
                return cached
        except Exception:
            pass

    brands = [
        "SIF", "Long Short", "qsif", "Altiva", "Magnum", "iSIF", "Apex SIF",
        "DynaSIF", "H SIF", "Infinity SIF", "Platinum SIF", "Titanium SIF",
        "Arudha", "Arthaya", "Sapphire", "Numa", "Prism", "Summit", "Diviniti",
        "Sector Rotation", "Debt Long Short",
    ]
    found: Dict[str, dict] = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        def _srch(q: str) -> list:
            try:
                r = _SESSION.get(
                    f"https://groww.in/v1/api/search/v1/entity?app=false&entity_type=scheme&page=0&q={quote_plus(q)}&size=25",
                    headers=_HEADERS,
                    timeout=7,
                )
                return (r.json().get("content") or []) if r.status_code == 200 else []
            except Exception:
                return []

        for arr in pool.map(_srch, brands):
            for x in arr:
                sc = str(x.get("scheme_code") or "")
                if sc.startswith("SIF-") and sc not in found:
                    found[sc] = x

    schemes: List[dict] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        futs = [pool.submit(_fetch_one_groww_sif, meta) for meta in found.values()]
        for fut in as_completed(futs):
            try:
                schemes.append(fut.result())
            except Exception:
                pass

    # Sort: highest AUM first, then schemes with live 1M/Since-Launch returns, then name
    schemes.sort(
        key=lambda s: (
            -(s.get("aum_cr") or 0.0),
            0 if s.get("nav") is not None else 1,
            s.get("name", ""),
        )
    )
    news = _fetch_google_news("India SEBI SIF Specialized Investment Fund launch", limit=8)
    payload = {
        "_ts": now,
        "count": len(schemes),
        "amc_count": len(set(s["fund_house"] for s in schemes if s.get("fund_house"))),
        "schemes": schemes,
        "news": news,
        "sources": ["Groww Live SIF API", "AMFI SIF Portal", "Google News RSS"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if schemes:
        _SIF_MEM["ts"] = now
        _SIF_MEM["data"] = payload
        try:
            disk_path.write_text(json.dumps(payload), encoding="utf-8")
        except Exception:
            pass
    return payload


def _fetch_sebi_aif_registry() -> dict:
    """Scrape live official SEBI Registered AIF list page 1 (2,100+ total count + latest rows)."""
    url = "https://www.sebi.gov.in/sebiweb/other/OtherAction.do?doRecognisedFpi=yes&intmId=16"
    total_count = 0
    rows: List[dict] = []
    try:
        r = _SESSION.get(url, headers=_HEADERS, timeout=10)
        if r.status_code != 200:
            return {"total_registered": 0, "rows": []}
        soup = BeautifulSoup(r.text, "lxml")
        txt = soup.get_text(" ", strip=True)
        m = re.search(r"of\s+([\d,]+)\s+records", txt, re.I)
        if m:
            total_count = int(m.group(1).replace(",", ""))
        for b in soup.select(".fixed-table-body .card-table-left"):
            kv = {}
            for row in b.select(".card-view"):
                t = row.select_one(".title")
                v = row.select_one(".value")
                if t and v:
                    kv[t.get_text(" ", strip=True).rstrip(":")] = v.get_text(" ", strip=True)
            reg = kv.get("Registration No.", "") or kv.get("Registration No", "")
            cat = "Cat I" if "/AIF1/" in reg else ("Cat II" if "/AIF2/" in reg else ("Cat III" if "/AIF3/" in reg else "AIF"))
            addr = kv.get("Address", "")
            parts = [p.strip() for p in addr.split(",") if p.strip()]
            city = parts[-3] if len(parts) >= 3 else (parts[0] if parts else "—")
            rows.append(
                {
                    "name": kv.get("Name") or kv.get("Contact Person") or reg,
                    "reg_no": reg,
                    "category": cat,
                    "contact": kv.get("Contact Person") or "—",
                    "city": city,
                    "validity": kv.get("Validity") or "—",
                    "email": kv.get("E-mail") or "",
                }
            )
    except Exception:
        pass
    return {"total_registered": total_count, "rows": rows, "source_url": url}


def fetch_live_aif_catalog(force_refresh: bool = False) -> dict:
    """Combine official SEBI live AIF registry + Flagship Indian AIF catalog + live news."""
    now = time.time()
    if not force_refresh and _AIF_MEM["data"] and (now - _AIF_MEM["ts"]) < _AIF_TTL:
        return _AIF_MEM["data"]

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    disk_path = CACHE_DIR / "live_aifs.json"
    if not force_refresh and disk_path.exists():
        try:
            cached = json.loads(disk_path.read_text(encoding="utf-8"))
            if (now - cached.get("_ts", 0)) < _AIF_TTL and cached.get("flagship_aifs"):
                _AIF_MEM["ts"] = cached["_ts"]
                _AIF_MEM["data"] = cached
                return cached
        except Exception:
            pass

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_sebi = pool.submit(_fetch_sebi_aif_registry)
        f_news = pool.submit(_fetch_google_news, "India AIF Alternative Investment Fund launch SEBI", 8)
        sebi = f_sebi.result()
        news = f_news.result()

    payload = {
        "_ts": now,
        "sebi_total_registered": sebi.get("total_registered") or 0,
        "sebi_registry_url": sebi.get("source_url") or "https://www.sebi.gov.in/sebiweb/other/OtherAction.do?doRecognisedFpi=yes&intmId=16",
        "sebi_latest_rows": sebi.get("rows") or [],
        "flagship_count": len(FLAGSHIP_AIFS),
        "flagship_aifs": FLAGSHIP_AIFS,
        "news": news,
        "sources": ["SEBI Official Registry (sebi.gov.in)", "PMSBazaar / AMC Disclosures", "Google News RSS"],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _AIF_MEM["ts"] = now
    _AIF_MEM["data"] = payload
    try:
        disk_path.write_text(json.dumps(payload), encoding="utf-8")
    except Exception:
        pass
    return payload


def simulate_aif_waterfall(
    capital_cr: float = 1.0,
    gross_irr_pct: float = 18.0,
    years: int = 5,
    mgmt_fee_pct: float = 2.0,
    hurdle_pct: float = 10.0,
    carry_pct: float = 20.0,
) -> dict:
    """Institutional AIF 2/20 fee waterfall simulator (management fee + hurdle + carry)."""
    cap = max(0.1, float(capital_cr))
    yrs = max(1, min(15, int(years)))
    g = float(gross_irr_pct) / 100.0
    mf = max(0.0, float(mgmt_fee_pct)) / 100.0
    h = max(0.0, float(hurdle_pct)) / 100.0
    cy = max(0.0, float(carry_pct)) / 100.0

    gross_fv = cap * ((1.0 + g) ** yrs)
    after_mgmt_fv = cap * ((1.0 + g - mf) ** yrs)
    mgmt_fees_drag = gross_fv - after_mgmt_fv

    hurdle_fv = cap * ((1.0 + h) ** yrs)
    excess_profit = max(0.0, after_mgmt_fv - hurdle_fv)
    carry_fee = excess_profit * cy
    net_fv = after_mgmt_fv - carry_fee
    net_irr = ((net_fv / cap) ** (1.0 / yrs) - 1.0) * 100.0
    total_fee_drag = gross_fv - net_fv

    return {
        "capital_cr": round(cap, 2),
        "years": yrs,
        "gross_fv_cr": round(gross_fv, 3),
        "mgmt_fee_drag_cr": round(mgmt_fees_drag, 3),
        "carry_fee_cr": round(carry_fee, 3),
        "total_fee_drag_cr": round(total_fee_drag, 3),
        "net_fv_cr": round(net_fv, 3),
        "net_profit_cr": round(net_fv - cap, 3),
        "net_irr_pct": round(net_irr, 2),
        "gross_irr_pct": round(float(gross_irr_pct), 2),
        "hurdle_cleared": after_mgmt_fv > hurdle_fv,
    }


def _fetch_quote_row(sym: str, name: str, desc: str) -> dict:
    try:
        h = yf.Ticker(sym).history(period="5d")
        if h is not None and not h.empty:
            ltp = float(h["Close"].iloc[-1])
            prev = float(h["Close"].iloc[-2]) if len(h) > 1 else ltp
            chg_pct = ((ltp - prev) / prev) * 100.0 if prev else 0.0
            return {
                "symbol": sym,
                "name": name,
                "desc": desc,
                "price": round(ltp, 2),
                "change_pct": round(chg_pct, 2),
                "live": True,
            }
    except Exception:
        pass
    return {"symbol": sym, "name": name, "desc": desc, "price": None, "change_pct": None, "live": False}


def get_alt_markets_dashboard(force_refresh: bool = False) -> dict:
    now = time.time()
    if not force_refresh and _PROD_MEM["data"] and (now - _PROD_MEM["ts"]) < _PROD_TTL:
        return _PROD_MEM["data"]

    with ThreadPoolExecutor(max_workers=8) as pool:
        f_reits = [pool.submit(_fetch_quote_row, *x) for x in REIT_TICKERS]
        f_invits = [pool.submit(_fetch_quote_row, *x) for x in INVIT_TICKERS]
        f_comms = [pool.submit(_fetch_quote_row, *x) for x in COMMODITY_TICKERS]
        reits = [f.result() for f in f_reits]
        invits = [f.result() for f in f_invits]
        commodities = [f.result() for f in f_comms]

    payload = {
        "aif_categories": AIF_CATEGORIES,
        "sif_strategies": SIF_STRATEGIES,
        "ladder_matrix": LADDER_MATRIX,
        "reits": reits,
        "invits": invits,
        "commodities": commodities,
        "other_products": OTHER_PRODUCTS,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _PROD_MEM["ts"] = now
    _PROD_MEM["data"] = payload
    return payload
