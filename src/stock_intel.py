"""Stock Intelligence Engine: Corporate Actions, Analyst Targets, Upcoming Events,
Stock News, Government Policy / Regulation News, and Automatic Peer Detection.

Uses clean public feeds (zero API keys, zero CAPTCHAs):
  - Yahoo Finance : Corporate Actions (Dividends, Splits/Bonus), Earnings Calendar, Analyst Targets
  - Google News RSS: Real-time Stock News + Sector-specific India Govt Policy / Regulation News
"""

from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

import requests
from requests.adapters import HTTPAdapter

from src.universes import UNIVERSES

INTEL_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "intel_cache"
INTEL_TTL_SEC = 15 * 60  # 15-minute cache for news/events
_INTEL_MEM: Dict[str, dict] = {}

_SESSION = requests.Session()
_SESSION.mount("https://", HTTPAdapter(pool_connections=12, pool_maxsize=12))
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
    "Accept": "application/rss+xml,application/xml,text/xml,*/*",
}

# Custom sector peer groups when built-in index lists are too narrow
EXTRA_PEERS: Dict[str, Tuple[str, List[Tuple[str, str]]]] = {
    "energy_oil": (
        "Energy, Oil & Gas Peers",
        [
            ("RELIANCE.NS", "Reliance Industries"),
            ("ONGC.NS", "ONGC"),
            ("BPCL.NS", "BPCL"),
            ("IOC.NS", "Indian Oil"),
            ("NTPC.NS", "NTPC"),
            ("POWERGRID.NS", "Power Grid"),
            ("COALINDIA.NS", "Coal India"),
            ("GAIL.NS", "GAIL India"),
        ],
    ),
    "telecom": (
        "Telecom & Digital Peers",
        [
            ("BHARTIARTL.NS", "Bharti Airtel"),
            ("IDEA.NS", "Vodafone Idea"),
            ("INDUSTOWER.NS", "Indus Towers"),
            ("TATACOMM.NS", "Tata Communications"),
            ("RELIANCE.NS", "Reliance Industries"),
        ],
    ),
    "infra_cap": (
        "Infrastructure & Engineering Peers",
        [
            ("LT.NS", "Larsen & Toubro"),
            ("SIEMENS.NS", "Siemens India"),
            ("ABB.NS", "ABB India"),
            ("CGPOWER.NS", "CG Power"),
            ("HAL.NS", "Hindustan Aeronautics"),
            ("BEL.NS", "Bharat Electronics"),
            ("ADANIENT.NS", "Adani Enterprises"),
        ],
    ),
    "cement": (
        "Cement & Construction Peers",
        [
            ("ULTRATECH.NS", "UltraTech Cement"),
            ("AMBUJACEM.NS", "Ambuja Cements"),
            ("SHREECEM.NS", "Shree Cement"),
            ("GRASIM.NS", "Grasim Industries"),
            ("ACC.NS", "ACC"),
        ],
    ),
}

# Policy search query automatically tailored to stock's sector/industry
POLICY_QUERY_MAP = [
    (("bank", "financ", "nbfc", "insur", "capital"), "India RBI SEBI government policy banking NBFC finance interest rate"),
    (("energy", "oil", "gas", "refin", "petrol", "fuel", "power", "coal"), "India government policy oil gas refinery energy GST excise subsidy"),
    (("tech", "software", "it ", "information technology"), "India government policy IT sector AI digital semiconductor visa export"),
    (("pharma", "health", "drug", "biotech", "hospital"), "India government policy pharma USFDA healthcare PLI drug pricing"),
    (("auto", "vehicle", "motor", "ev ", "tyre"), "India government policy auto EV FAME subsidy emission tariff"),
    (("metal", "steel", "alumin", "copper", "mining"), "India government policy steel metals mining import duty export"),
    (("fmcg", "consumer", "food", "beverage", "tobacco"), "India government policy FMCG GST consumer inflation agriculture"),
    (("telecom", "communicat"), "India government policy TRAI telecom spectrum tariff 5G"),
    (("defen", "aero", "infra", "construct", "cement", "engineer"), "India government policy infrastructure defence capex budget PLI"),
    (("real estate", "realty", "property"), "India government policy real estate RERA housing interest rate GST"),
    (("chemical", "fertiliz"), "India government policy chemicals fertilizers subsidy import duty"),
]

BLOCKED_NEWS_SOURCES = {"facebook", "instagram", "twitter", "x", "youtube", "reddit", "pinterest"}

POS_WORDS = ("surge", "rally", "jump", "profit", "beat", "upgrade", "buy", "win", "order", "approval", "boost", "dividend", "bonus", "expand", "record", "growth", "strong", "positive", "relief", "cut duty", "incentive", "pli")
NEG_WORDS = ("fall", "drop", "slump", "loss", "miss", "downgrade", "sell", "penalty", "fine", "probe", "notice", "tax", "ban", "restrict", "weak", "concern", "warning", "debt", "crash", "delay", "investigation", "tariff")


def _sentiment_and_category(title: str, default_cat: str) -> Tuple[str, str]:
    tl = title.lower()
    cat = default_cat
    if default_cat == "Stock News":
        if any(k in tl for k in ("dividend", "bonus", "split", "buyback", "rights issue", "agm")):
            cat = "Corporate Action"
        elif any(k in tl for k in ("q1", "q2", "q3", "q4", "earnings", "result", "profit", "revenue")):
            cat = "Earnings"
        elif any(k in tl for k in ("rbi", "sebi", "govt", "government", "ministry", "policy", "gst", "tax", "duty", "pli", "budget", "trai", "usfda")):
            cat = "Govt Policy"

    pos = sum(1 for w in POS_WORDS if w in tl)
    neg = sum(1 for w in NEG_WORDS if w in tl)
    if pos > neg:
        sent = "Positive"
    elif neg > pos:
        sent = "Negative"
    else:
        sent = "Neutral"
    return sent, cat


def _parse_google_news_rss(query: str, default_cat: str, limit: int = 8) -> List[dict]:
    url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-IN&gl=IN&ceid=IN:en"
    r = _SESSION.get(url, headers=_HEADERS, timeout=8)
    if r.status_code != 200:
        return []
    root = ET.fromstring(r.content)
    out: List[dict] = []
    seen_titles = set()
    for it in root.findall(".//item"):
        raw_title = (it.findtext("title") or "").strip()
        link = (it.findtext("link") or "").strip()
        pub = (it.findtext("pubDate") or "").strip()
        src = (it.findtext("source") or "").strip()
        if not raw_title or not link:
            continue
        if src.lower() in BLOCKED_NEWS_SOURCES:
            continue
        # Strip trailing " - Source Name" from Google News titles
        clean_title = re.sub(r"\s*-\s*[^-]+$", "", raw_title).strip() if " - " in raw_title else raw_title
        key = clean_title.lower()[:60]
        if key in seen_titles:
            continue
        seen_titles.add(key)

        # Format date cleanly
        date_short = pub
        try:
            dt = datetime.strptime(pub, "%a, %d %b %Y %H:%M:%S %Z")
            date_short = dt.strftime("%d %b %Y")
        except Exception:
            pass

        sent, cat = _sentiment_and_category(clean_title, default_cat)
        out.append(
            {
                "title": clean_title,
                "url": link,
                "source": src or "News",
                "published": date_short,
                "category": cat,
                "sentiment": sent,
            }
        )
        if len(out) >= limit:
            break
    return out


def _policy_query_for(sector: str, industry: str, name: str) -> Tuple[str, str]:
    si_blob = f"{sector} {industry}".lower()
    full_blob = f"{si_blob} {name}".lower()
    for target in (si_blob, full_blob):
        for keywords, query in POLICY_QUERY_MAP:
            if any(k in target for k in keywords):
                label = (sector or industry or "Sector").strip()
                return f"{label} Policy & Regulation", query
    return "India Market Policy & Regulation", "India government policy SEBI RBI GST budget stock market"


def _fetch_yf_actions_and_events(symbol: str) -> dict:
    import yfinance as yf

    t = yf.Ticker(symbol)
    actions: List[dict] = []
    try:
        df = t.actions
        if df is not None and not df.empty:
            for ts, row in df.tail(15).iloc[::-1].iterrows():
                dt_str = str(ts.date()) if hasattr(ts, "date") else str(ts)[:10]
                div = float(row.get("Dividends", 0.0) or 0.0)
                spl = float(row.get("Stock Splits", 0.0) or 0.0)
                if div > 0:
                    actions.append({"date": dt_str, "type": "Dividend", "detail": f"₹{div:.2f} / share" if symbol.endswith((".NS", ".BO")) else f"${div:.2f} / share"})
                if spl > 0:
                    ratio_txt = f"{int(spl)}:1" if spl >= 1 and float(spl).is_integer() else f"{spl:.2f}:1"
                    actions.append({"date": dt_str, "type": "Split / Bonus", "detail": f"Ratio {ratio_txt}"})
    except Exception:
        pass

    events: Dict[str, Any] = {}
    try:
        cal = t.calendar or {}
        if isinstance(cal, dict):
            ed = cal.get("Earnings Date")
            if isinstance(ed, list) and ed:
                events["next_earnings_date"] = str(ed[0])
            elif ed:
                events["next_earnings_date"] = str(ed)
            exd = cal.get("Ex-Dividend Date")
            if exd:
                events["ex_dividend_date"] = str(exd)
            if cal.get("Earnings Average") is not None:
                events["eps_estimate_avg"] = round(float(cal["Earnings Average"]), 2)
                events["eps_estimate_low"] = round(float(cal["Earnings Low"]), 2) if cal.get("Earnings Low") is not None else None
                events["eps_estimate_high"] = round(float(cal["Earnings High"]), 2) if cal.get("Earnings High") is not None else None
            if cal.get("Revenue Average") is not None:
                rev = float(cal["Revenue Average"])
                events["revenue_estimate_cr"] = round(rev / 1e7, 0) if symbol.endswith((".NS", ".BO")) else round(rev / 1e9, 2)
    except Exception:
        pass

    analyst: Dict[str, Any] = {}
    try:
        inf = t.info or {}
        rec = inf.get("recommendationKey")
        analyst = {
            "recommendation": str(rec).replace("_", " ").upper() if rec else None,
            "analyst_count": int(inf["numberOfAnalystOpinions"]) if inf.get("numberOfAnalystOpinions") else None,
            "target_low": round(float(inf["targetLowPrice"]), 2) if inf.get("targetLowPrice") else None,
            "target_mean": round(float(inf["targetMeanPrice"]), 2) if inf.get("targetMeanPrice") else None,
            "target_high": round(float(inf["targetHighPrice"]), 2) if inf.get("targetHighPrice") else None,
            "last_split_factor": inf.get("lastSplitFactor"),
        }
    except Exception:
        pass

    return {"corporate_actions": actions[:12], "events": events, "analyst": analyst}


def detect_peer_group(symbol: str, sector: str = "", industry: str = "") -> Dict[str, Any]:
    """Automatically choose the best peer comparison list for the stock being watched."""
    sym = symbol.upper().strip()
    blob = f"{sector} {industry}".lower()

    # 1. Exact sector/industry smart mapping first (most accurate peer set!)
    if sym in ("RELIANCE.NS", "ONGC.NS", "BPCL.NS", "IOC.NS", "GAIL.NS", "NTPC.NS", "POWERGRID.NS", "COALINDIA.NS") or any(k in blob for k in ("oil", "gas", "refin", "petrol", "energy", "power", "coal")):
        lbl, items = EXTRA_PEERS["energy_oil"]
        gid = "auto_energy"
    elif sym in ("BHARTIARTL.NS", "IDEA.NS", "INDUSTOWER.NS", "TATACOMM.NS") or "telecom" in blob:
        lbl, items = EXTRA_PEERS["telecom"]
        gid = "auto_telecom"
    elif any(k in blob for k in ("cement",)):
        lbl, items = EXTRA_PEERS["cement"]
        gid = "auto_cement"
    elif any(k in blob for k in ("software", "information technology", "it services", "tech")) and sym.endswith(".NS"):
        gid, lbl, items = "nifty_it", "NIFTY IT Peers", UNIVERSES["nifty_it"]["items"]
    elif any(k in blob for k in ("bank",)) and sym.endswith(".NS"):
        gid, lbl, items = "banknifty", "BANK NIFTY Peers", UNIVERSES["banknifty"]["items"]
    elif any(k in blob for k in ("financ", "nbfc", "lending", "insurance")) and sym.endswith(".NS"):
        gid, lbl, items = "nifty_fin", "Financial Services Peers", UNIVERSES["nifty_fin"]["items"]
    elif any(k in blob for k in ("auto", "vehicle", "motor")) and sym.endswith(".NS"):
        gid, lbl, items = "nifty_auto", "NIFTY Auto Peers", UNIVERSES["nifty_auto"]["items"]
    elif any(k in blob for k in ("pharma", "drug", "health", "biotech")) and sym.endswith(".NS"):
        gid, lbl, items = "nifty_pharma", "NIFTY Pharma Peers", UNIVERSES["nifty_pharma"]["items"]
    elif any(k in blob for k in ("fmcg", "consumer", "food", "beverage", "tobacco")) and sym.endswith(".NS"):
        gid, lbl, items = "nifty_fmcg", "NIFTY FMCG Peers", UNIVERSES["nifty_fmcg"]["items"]
    elif any(k in blob for k in ("metal", "steel", "alumin", "mining")) and sym.endswith(".NS"):
        gid, lbl, items = "nifty_metal", "NIFTY Metal Peers", UNIVERSES["nifty_metal"]["items"]
    elif any(k in blob for k in ("construct", "engineer", "aerospace", "defen", "infra")):
        lbl, items = EXTRA_PEERS["infra_cap"]
        gid = "auto_infra"
    elif not sym.endswith((".NS", ".BO")):
        gid, lbl, items = "global_us", "Global Leaders Peers", UNIVERSES["global_us"]["items"]
    else:
        # 2. Check which built-in sector index contains the stock
        matched = None
        for key in ("nifty_it", "banknifty", "nifty_auto", "nifty_pharma", "nifty_fmcg", "nifty_metal", "nifty_fin"):
            syms_in = [s for s, _ in UNIVERSES[key]["items"]]
            if sym in syms_in:
                matched = (key, UNIVERSES[key]["label"], UNIVERSES[key]["items"])
                break
        if matched:
            gid, lbl, items = matched
        else:
            gid, lbl, items = "nifty50_top", "Indian Large-Cap Benchmarks", UNIVERSES["nifty50"]["items"][:10]

    # Ensure watched stock is ALWAYS included in the peer table
    final_items = list(items[:10])
    if not any(s == sym for s, _ in final_items):
        final_items.insert(0, (sym, sym.replace(".NS", "").replace(".BO", "")))

    return {"group_id": gid, "label": lbl, "items": final_items}


def get_stock_intel(
    symbol: str,
    name: str = "",
    sector: str = "",
    industry: str = "",
    force_refresh: bool = False,
) -> dict:
    """Fetch corporate actions, upcoming events, analyst consensus, stock news, and govt policy news."""
    sym = symbol.upper().strip()
    if not force_refresh:
        hit = _INTEL_MEM.get(sym)
        if hit and (time.time() - float(hit.get("_ts", 0))) < INTEL_TTL_SEC:
            return hit

    INTEL_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    safe = sym.replace("^", "IDX_").replace("=", "_").replace("/", "_")
    cpath = INTEL_CACHE_DIR / f"{safe}.json"
    if not force_refresh and cpath.exists():
        try:
            cached = json.loads(cpath.read_text(encoding="utf-8"))
            if (time.time() - float(cached.get("_ts", 0))) < INTEL_TTL_SEC:
                _INTEL_MEM[sym] = cached
                return cached
        except Exception:
            pass

    company_q = (name or sym.replace(".NS", "").replace(".BO", "")).replace("Limited", "").replace("Ltd", "").strip()
    stock_query = f"{company_q} share stock India" if sym.endswith((".NS", ".BO")) else f"{company_q} stock"
    policy_label, policy_query = _policy_query_for(sector, industry, company_q)

    yf_res: dict = {"corporate_actions": [], "events": {}, "analyst": {}}
    stock_news: List[dict] = []
    policy_news: List[dict] = []

    with ThreadPoolExecutor(max_workers=3) as pool:
        f_yf = pool.submit(_fetch_yf_actions_and_events, sym)
        f_sn = pool.submit(_parse_google_news_rss, stock_query, "Stock News", 8)
        f_pn = pool.submit(_parse_google_news_rss, policy_query, "Govt Policy", 7)
        try:
            yf_res = f_yf.result()
        except Exception:
            pass
        try:
            stock_news = f_sn.result()
        except Exception:
            pass
        try:
            policy_news = f_pn.result()
        except Exception:
            pass

    # Merge news counts for quick sentiment tally
    all_n = stock_news + policy_news
    pos_c = sum(1 for x in all_n if x["sentiment"] == "Positive")
    neg_c = sum(1 for x in all_n if x["sentiment"] == "Negative")
    neu_c = len(all_n) - pos_c - neg_c

    out = {
        "symbol": sym,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "policy_topic": policy_label,
        "corporate_actions": yf_res["corporate_actions"],
        "events": yf_res["events"],
        "analyst": yf_res["analyst"],
        "stock_news": stock_news,
        "policy_news": policy_news,
        "sentiment_summary": {
            "positive": pos_c,
            "neutral": neu_c,
            "negative": neg_c,
            "overall": "Bullish Tilt" if pos_c > neg_c + 1 else ("Cautious Tilt" if neg_c > pos_c + 1 else "Balanced"),
        },
        "_ts": time.time(),
    }
    try:
        cpath.write_text(json.dumps(out, indent=2), encoding="utf-8")
    except Exception:
        pass
    _INTEL_MEM[sym] = out
    return out
