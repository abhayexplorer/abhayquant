"""Multi-Source Analyst Recommendations, Target Prices & Brokerage Calls Aggregator.

Merges live institutional data across multiple public sources (RAM + 15-min disk cache):
  1. Consensus Ratings & Price Targets (Low / Mean / Median / High) for Indian & US stocks
  2. Named Brokerage Upgrades / Downgrades (Firm, Grade Change, Prior -> New Target)
  3. Live Multi-Publisher Brokerage Call Feeds (Livemint, Economic Times, Business Standard,
     Moneycontrol, CNBC-TV18, Reuters, Yahoo Finance, MarketWatch via Google News RSS)
     covering:
       - Indian Stock Calls (Motilal Oswal, Jefferies, HSBC, CLSA, Kotak, ICICI, Axis, etc.)
       - India Market & Index Targets (Nifty 50, Sensex, Bank Nifty)
       - US Stock Calls (Wall Street upgrades / downgrades / targets)
       - Global Market Outlook (S&P 500, Gold, Fed, Crude)
"""

from __future__ import annotations

import json
import math
import re
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

import requests
import yfinance as yf

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "analyst_cache"
_TTL = 900       # 15 min
_STOCK_TTL = 900
_DASH_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}
_STOCK_MEM: Dict[str, Dict[str, Any]] = {}

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
    "Accept": "application/xml,text/xml,application/json",
}

INDIA_LEADERS: List[tuple] = [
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
    ("HCLTECH.NS", "HCL Technologies"),
    ("BEL.NS", "Bharat Electronics"),
    ("POWERGRID.NS", "Power Grid"),
]

US_LEADERS: List[tuple] = [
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
]

_BROKERS = [
    "Motilal Oswal", "MOFSL", "Jefferies", "Goldman Sachs", "Morgan Stanley",
    "JPMorgan", "JP Morgan", "HSBC", "CLSA", "Nomura", "Bernstein", "Citi",
    "Citigroup", "Macquarie", "UBS", "BofA", "Bank of America", "ICICI Direct",
    "ICICI Securities", "HDFC Securities", "Axis Securities", "Axis Direct",
    "Kotak Institutional", "Kotak Securities", "Emkay", "Nuvama", "Sharekhan",
    "JM Financial", "Prabhudas Lilladher", "Antique", "Anand Rathi", "Elara",
    "Wedbush", "Barclays", "Wells Fargo", "Mizuho", "KeyBanc", "Piper Sandler",
]

_RSS_QUERIES: Dict[str, tuple] = {
    "india_stocks": ("India stock brokerage buy sell target price when:7d", "en-IN", "IN", "IN:en"),
    "india_market": ("Nifty 50 Sensex target 2027 brokerage market outlook when:14d", "en-IN", "IN", "IN:en"),
    "us_stocks": ("stock analyst price target upgrade OR downgrade when:7d", "en-US", "US", "US:en"),
    "global_market": ("S&P 500 gold price forecast 2027 Wall Street outlook when:14d", "en-US", "US", "US:en"),
}


def _num(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        x = float(v)
        return None if (math.isnan(x) or math.isinf(x)) else x
    except Exception:
        return None


def classify_call_headline(title: str) -> dict:
    """Detect brokerage firm name, rating bias, and publisher from any call headline."""
    raw = (title or "").strip()
    publisher = ""
    headline = raw
    if " - " in raw:
        parts = raw.rsplit(" - ", 1)
        headline, publisher = parts[0].strip(), parts[1].strip()

    low = headline.lower()
    firm = ""
    for b in _BROKERS:
        if b.lower() in low:
            firm = "Motilal Oswal" if b == "MOFSL" else b
            break

    if any(w in low for w in ("strong buy", "top pick", "initiate buy", "'buy'", "buy rating", "upgrade to buy", "upside", "outperform", "overweight")):
        call, tag = "BUY / BULLISH", "BUY"
    elif any(w in low for w in ("sell rating", "'sell'", "downgrade", "underperform", "underweight", "reduce", "downside", "avoid")):
        call, tag = "SELL / BEARISH", "AVOID"
    elif any(w in low for w in ("neutral", "hold", "equal-weight", "market perform")):
        call, tag = "HOLD / NEUTRAL", "HOLD"
    else:
        call, tag = "OUTLOOK", "HOLD"

    # Extract any mentioned percentage upside/downside
    m_pct = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:upside|rally|gain|jump|potential)", low)
    upside_hint = f"+{m_pct.group(1)}%" if m_pct else None

    return {
        "headline": headline,
        "publisher": publisher or "Market Feed",
        "firm": firm,
        "call": call,
        "tag": tag,
        "upside_hint": upside_hint,
    }


def compute_consensus_summary(rec_row: Optional[dict], price: Optional[float], target_mean: Optional[float]) -> dict:
    """Compute transparent Buy % / Hold % / Sell %, verdict & upside % from analyst counts."""
    sb = int((rec_row or {}).get("strongBuy") or 0)
    b = int((rec_row or {}).get("buy") or 0)
    h = int((rec_row or {}).get("hold") or 0)
    s = int((rec_row or {}).get("sell") or 0)
    ss = int((rec_row or {}).get("strongSell") or 0)
    total = sb + b + h + s + ss

    buy_pct = round(((sb + b) / total) * 100.0, 1) if total > 0 else 0.0
    hold_pct = round((h / total) * 100.0, 1) if total > 0 else 0.0
    sell_pct = round(((s + ss) / total) * 100.0, 1) if total > 0 else 0.0

    upside = (
        round(((target_mean - price) / price) * 100.0, 1)
        if (target_mean is not None and price is not None and price > 0)
        else None
    )

    if total == 0:
        rating, tag = "NO COVERAGE", "HOLD"
    elif buy_pct >= 75 and (upside is None or upside >= 8):
        rating, tag = "STRONG BUY", "BUY"
    elif buy_pct >= 55:
        rating, tag = "BUY", "BUY"
    elif sell_pct >= 35:
        rating, tag = "SELL", "AVOID"
    else:
        rating, tag = "HOLD", "HOLD"

    return {
        "total_analysts": total,
        "strong_buy": sb,
        "buy": b,
        "hold": h,
        "sell": s,
        "strong_sell": ss,
        "buy_pct": buy_pct,
        "hold_pct": hold_pct,
        "sell_pct": sell_pct,
        "upside_pct": upside,
        "rating": rating,
        "tag": tag,
    }


def _fetch_stock_consensus(symbol: str, fallback_name: str = "", market: str = "IN") -> Optional[dict]:
    try:
        t = yf.Ticker(symbol)
        pt = t.analyst_price_targets or {}
        rs = t.recommendations_summary
        rec_row = rs.iloc[0].to_dict() if (rs is not None and not rs.empty) else None

        cur = _num(pt.get("current"))
        low = _num(pt.get("low"))
        mean = _num(pt.get("mean"))
        med = _num(pt.get("median"))
        high = _num(pt.get("high"))
        if cur is None and mean is None and rec_row is None:
            return None

        c = compute_consensus_summary(rec_row, cur, mean)
        return {
            "symbol": symbol,
            "name": fallback_name or symbol,
            "market": market,
            "currency": "INR" if (market == "IN" or symbol.endswith((".NS", ".BO"))) else "USD",
            "price": round(cur, 2) if cur is not None else None,
            "target_low": round(low, 2) if low is not None else None,
            "target_mean": round(mean, 2) if mean is not None else None,
            "target_median": round(med, 2) if med is not None else None,
            "target_high": round(high, 2) if high is not None else None,
            **c,
        }
    except Exception:
        return None


def _fetch_upgrades_downgrades(symbol: str, limit: int = 12) -> List[dict]:
    out: List[dict] = []
    try:
        t = yf.Ticker(symbol)
        ud = t.upgrades_downgrades
        if ud is None or ud.empty:
            return out
        for ts, row in ud.head(limit).iterrows():
            dt_s = ""
            try:
                dt_s = str(ts)[:10]
            except Exception:
                dt_s = ""
            to_g = str(row.get("ToGrade") or "").strip()
            low_g = to_g.lower()
            tag = "BUY" if any(x in low_g for x in ("buy", "outperform", "overweight")) else (
                "AVOID" if any(x in low_g for x in ("sell", "underperform", "underweight")) else "HOLD"
            )
            out.append(
                {
                    "symbol": symbol,
                    "date": dt_s,
                    "firm": str(row.get("Firm") or "Brokerage").strip(),
                    "action": str(row.get("Action") or "").strip().title(),
                    "from_grade": str(row.get("FromGrade") or "—").strip() or "—",
                    "to_grade": to_g or "—",
                    "target_action": str(row.get("priceTargetAction") or "").strip(),
                    "prior_target": _num(row.get("priorPriceTarget")),
                    "current_target": _num(row.get("currentPriceTarget")),
                    "tag": tag,
                }
            )
    except Exception:
        pass
    return out


def _fetch_rss_feed(key: str, limit: int = 16) -> List[dict]:
    q, hl, gl, ceid = _RSS_QUERIES[key]
    url = f"https://news.google.com/rss/search?q={quote_plus(q)}&hl={hl}&gl={gl}&ceid={ceid}"
    out: List[dict] = []
    try:
        r = requests.get(url, headers=_HEADERS, timeout=9)
        if r.status_code != 200:
            return out
        root = ET.fromstring(r.text)
        for item in root.findall("./channel/item")[:limit]:
            raw_title = item.findtext("title") or ""
            link = item.findtext("link") or ""
            pub_raw = item.findtext("pubDate") or ""
            pub_fmt = pub_raw[:16]
            try:
                pub_fmt = parsedate_to_datetime(pub_raw).strftime("%d %b %Y")
            except Exception:
                pass
            meta = classify_call_headline(raw_title)
            out.append(
                {
                    "category": key,
                    "date": pub_fmt,
                    "link": link,
                    **meta,
                }
            )
    except Exception:
        pass
    return out


def analyze_stock_analysts(symbol: str, force_refresh: bool = False) -> dict:
    """Deep analyst consensus, price target band, upgrades/downgrades & news calls for ANY stock."""
    raw = (symbol or "RELIANCE.NS").strip().upper()
    # Auto-detect market if user types a bare ticker
    if raw.endswith((".NS", ".BO")):
        sym, market = raw, "IN"
    elif raw in {s for s, _ in US_LEADERS} or raw in ("SPY", "QQQ", "SNOW", "META", "GOOG", "BRK-B"):
        sym, market = raw, "US"
    else:
        sym, market = raw, "US"

    now = time.time()
    hit = _STOCK_MEM.get(sym)
    if not force_refresh and hit and (now - hit["_ts"]) < _STOCK_TTL:
        return hit["data"]

    res = _fetch_stock_consensus(sym, sym, market)
    if res is None and market == "US" and not sym.endswith((".NS", ".BO")):
        # Try NSE suffix automatically if user typed bare Indian symbol like TCS or HDFCBANK
        ns_sym = f"{sym}.NS"
        res = _fetch_stock_consensus(ns_sym, sym, "IN")
        if res is not None:
            sym, market = ns_sym, "IN"
    if res is None:
        raise ValueError(f"No analyst consensus data found for {symbol}.")

    # Also grab firm upgrades/downgrades + fresh brokerage headlines for this stock
    clean_q = sym.replace(".NS", "").replace(".BO", "")
    rss_q = f"{clean_q} share target price brokerage rating when:30d" if market == "IN" else f"{clean_q} stock analyst price target upgrade when:14d"
    hl, gl, ceid = ("en-IN", "IN", "IN:en") if market == "IN" else ("en-US", "US", "US:en")

    def _stock_news() -> List[dict]:
        items: List[dict] = []
        try:
            r = requests.get(
                f"https://news.google.com/rss/search?q={quote_plus(rss_q)}&hl={hl}&gl={gl}&ceid={ceid}",
                headers=_HEADERS,
                timeout=8,
            )
            if r.status_code == 200:
                root = ET.fromstring(r.text)
                for it in root.findall("./channel/item")[:10]:
                    pub_raw = it.findtext("pubDate") or ""
                    try:
                        pub_fmt = parsedate_to_datetime(pub_raw).strftime("%d %b %Y")
                    except Exception:
                        pub_fmt = pub_raw[:16]
                    items.append({"date": pub_fmt, "link": it.findtext("link") or "", **classify_call_headline(it.findtext("title") or "")})
        except Exception:
            pass
        return items

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_ud = pool.submit(_fetch_upgrades_downgrades, sym, 15)
        f_nw = pool.submit(_stock_news)
        upgrades = f_ud.result()
        news_calls = f_nw.result()

    payload = {
        **res,
        "upgrades": upgrades,
        "news_calls": news_calls,
    }
    _STOCK_MEM[sym] = {"_ts": now, "data": payload}
    return payload


def get_analyst_dashboard(force_refresh: bool = False) -> dict:
    """Unified dashboard: Indian & US consensus tables, Wall Street broker calls & multi-site feeds."""
    now = time.time()
    if not force_refresh and _DASH_MEM["data"] and (now - _DASH_MEM["ts"]) < _TTL:
        return _DASH_MEM["data"]

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    disk = CACHE_DIR / "analyst_dashboard.json"
    if not force_refresh and disk.exists():
        try:
            c = json.loads(disk.read_text(encoding="utf-8"))
            if (now - c.get("_ts", 0)) < _TTL and (c.get("india_stocks") or c.get("us_stocks")):
                _DASH_MEM["ts"] = c["_ts"]
                _DASH_MEM["data"] = c
                return c
        except Exception:
            pass

    india_rows: List[dict] = []
    us_rows: List[dict] = []
    feeds: Dict[str, List[dict]] = {}
    recent_upgrades: List[dict] = []

    with ThreadPoolExecutor(max_workers=10) as pool:
        in_futs = [pool.submit(_fetch_stock_consensus, sym, nm, "IN") for sym, nm in INDIA_LEADERS]
        us_futs = [pool.submit(_fetch_stock_consensus, sym, nm, "US") for sym, nm in US_LEADERS]
        rss_futs = {k: pool.submit(_fetch_rss_feed, k, 16) for k in _RSS_QUERIES}
        ud_futs = [pool.submit(_fetch_upgrades_downgrades, sym, 4) for sym in ("NVDA", "AAPL", "MSFT", "AMZN", "META", "TSLA", "GOOGL")]

        for f in as_completed(in_futs):
            r = f.result()
            if r:
                india_rows.append(r)
        for f in as_completed(us_futs):
            r = f.result()
            if r:
                us_rows.append(r)
        for k, f in rss_futs.items():
            feeds[k] = f.result() or []
        for f in as_completed(ud_futs):
            recent_upgrades.extend(f.result() or [])

    india_rows.sort(key=lambda r: (r["upside_pct"] if r["upside_pct"] is not None else -999), reverse=True)
    us_rows.sort(key=lambda r: (r["upside_pct"] if r["upside_pct"] is not None else -999), reverse=True)
    recent_upgrades.sort(key=lambda r: r.get("date") or "", reverse=True)

    all_stocks = india_rows + us_rows
    covered = [r for r in all_stocks if r.get("total_analysts", 0) > 0]
    avg_buy = round(sum(r["buy_pct"] for r in covered) / len(covered), 1) if covered else 0.0
    top_upside_in = india_rows[0] if india_rows else None
    top_upside_us = us_rows[0] if us_rows else None
    total_reports = sum(len(v) for v in feeds.values())

    payload = {
        "_ts": now,
        "summary": {
            "stocks_tracked": len(all_stocks),
            "india_count": len(india_rows),
            "us_count": len(us_rows),
            "avg_buy_pct": avg_buy,
            "top_india": top_upside_in,
            "top_us": top_upside_us,
            "total_reports": total_reports,
        },
        "india_stocks": india_rows,
        "us_stocks": us_rows,
        "recent_upgrades": recent_upgrades[:24],
        "feeds": feeds,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if all_stocks or total_reports:
        _DASH_MEM["ts"] = now
        _DASH_MEM["data"] = payload
        try:
            disk.write_text(json.dumps(payload), encoding="utf-8")
        except Exception:
            pass
    return payload
