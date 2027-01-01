"""Multi-Source All-Time Equity Research Reports Aggregator & Persistent Archive.

Aggregates equity research reports from accessible public sources across India, US & Global:
  1. Historical Firm-by-Firm Analyst Actions (`yfinance.upgrades_downgrades`) — years of real
     firm history (Firm, Action, From->To Grade, Prior->New Price Target, Date).
  2. Multi-Publisher Brokerage Report Feeds (Google News RSS across en-IN & en-US covering
     Economic Times, Moneycontrol, LiveMint, Business Standard, CNBC-TV18, Trendlyne public
     research pages, Reuters, Yahoo Finance, MarketWatch, Nasdaq, Seeking Alpha, Barron's).
  3. Direct Public Research PDF & Initiating Coverage Discovery (public PDF/report queries).
  4. Official Company Filings / Investor Presentations / Earnings Decks (public web links).
  5. Permanent Deduplicated All-Time Archive (`data/research_reports_archive.json`), thread-safe
     with RLock so every fetched report grows your searchable historical library permanently.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import threading
import time
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote_plus

import requests
import yfinance as yf

ARCHIVE_PATH = Path(__file__).resolve().parent.parent / "data" / "research_reports_archive.json"
_MAX_ARCHIVE = 15_000
_DASH_TTL = 900.0
_STOCK_TTL = 900.0
_LOCK = threading.RLock()
_ARCHIVE_MEM: Optional[Dict[str, dict]] = None
_DASH_CACHE: Dict[str, Any] = {"ts": 0.0, "data": None}
_STOCK_CACHE: Dict[str, Dict[str, Any]] = {}

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
    "Accept": "application/xml,text/xml,application/json",
}

# 45+ Indian & Global Institutional Research Firms (canonical normalization)
_FIRM_ALIASES: List[tuple] = [
    ("motilal oswal", "Motilal Oswal"),
    ("mofsl", "Motilal Oswal"),
    ("icici direct", "ICICI Direct"),
    ("icici securities", "ICICI Securities"),
    ("hdfc securities", "HDFC Securities"),
    ("hdfc sec", "HDFC Securities"),
    ("kotak institutional", "Kotak Institutional"),
    ("kotak securities", "Kotak Securities"),
    ("axis securities", "Axis Securities"),
    ("axis direct", "Axis Direct"),
    ("emkay", "Emkay Global"),
    ("nuvama", "Nuvama Institutional"),
    ("edelweiss", "Nuvama Institutional"),
    ("jm financial", "JM Financial"),
    ("prabhudas lilladher", "Prabhudas Lilladher"),
    ("pl capital", "Prabhudas Lilladher"),
    ("sharekhan", "Sharekhan"),
    ("mirae asset", "Mirae Asset"),
    ("geojit", "Geojit Financial"),
    ("anand rathi", "Anand Rathi"),
    ("elara", "Elara Capital"),
    ("antique", "Antique Stock Broking"),
    ("phillip capital", "PhillipCapital"),
    ("phillipcapital", "PhillipCapital"),
    ("bobcaps", "BOBCAPS"),
    ("systematix", "Systematix"),
    ("choice broking", "Choice Broking"),
    ("choice equity", "Choice Broking"),
    ("yes securities", "YES Securities"),
    ("sbi securities", "SBI Securities"),
    ("sbicaps", "SBICAP Securities"),
    ("dolat capital", "Dolat Capital"),
    ("nirmal bang", "Nirmal Bang"),
    ("goldman sachs", "Goldman Sachs"),
    ("morgan stanley", "Morgan Stanley"),
    ("jpmorgan", "JPMorgan"),
    ("jp morgan", "JPMorgan"),
    ("j.p. morgan", "JPMorgan"),
    ("jefferies", "Jefferies"),
    ("clsa", "CLSA"),
    ("nomura", "Nomura"),
    ("bernstein", "Bernstein"),
    ("citigroup", "Citi"),
    ("citi", "Citi"),
    ("macquarie", "Macquarie"),
    ("ubs", "UBS"),
    ("bank of america", "BofA Securities"),
    ("bofa", "BofA Securities"),
    ("hsbc", "HSBC"),
    ("barclays", "Barclays"),
    ("wells fargo", "Wells Fargo"),
    ("wedbush", "Wedbush"),
    ("mizuho", "Mizuho"),
    ("keybanc", "KeyBanc"),
    ("piper sandler", "Piper Sandler"),
    ("raymond james", "Raymond James"),
    ("needham", "Needham"),
    ("stifel", "Stifel"),
    ("deutsche bank", "Deutsche Bank"),
    ("rbc capital", "RBC Capital"),
    ("td cowen", "TD Cowen"),
    ("bmo capital", "BMO Capital"),
    ("evercore", "Evercore ISI"),
    ("truist", "Truist Securities"),
    ("oppenheimer", "Oppenheimer"),
    ("investec", "Investec"),
    ("avendus", "Avendus Spark"),
    ("ambit", "Ambit Capital"),
    ("iifl", "IIFL Securities"),
    ("dam capital", "DAM Capital"),
    ("spark capital", "Avendus Spark"),
]

_DASHBOARD_FEEDS: List[tuple] = [
    # (query, market, default_source_type, hl, gl, ceid)
    ("India brokerage research report buy target price", "INDIA", "Brokerage Report", "en-IN", "IN", "IN:en"),
    ("initiating coverage report India stock Motilal OR Jefferies OR Kotak OR Nuvama", "INDIA", "Brokerage Report", "en-IN", "IN", "IN:en"),
    ("ICICI Direct OR HDFC Securities OR Axis Securities research report target", "INDIA", "Brokerage Report", "en-IN", "IN", "IN:en"),
    ("site:trendlyne.com/research-reports India stock target", "INDIA", "Brokerage Report", "en-IN", "IN", "IN:en"),
    ("India equity strategy outlook report Nifty target CLSA OR Goldman OR Morgan Stanley", "INDIA", "Brokerage Report", "en-IN", "IN", "IN:en"),
    ("Wall Street equity research report initiating coverage price target", "US", "Brokerage Report", "en-US", "US", "US:en"),
    ("analyst upgrade downgrade price target Goldman Sachs OR Morgan Stanley OR JPMorgan", "US", "Brokerage Report", "en-US", "US", "US:en"),
    ("global equity strategy outlook report S&P 500 UBS OR BofA OR Citi", "GLOBAL", "Brokerage Report", "en-US", "US", "US:en"),
]

_FEATURED_HISTORY_SYMS: List[tuple] = [
    ("NVDA", "NVIDIA Corp", "US"),
    ("AAPL", "Apple Inc", "US"),
    ("MSFT", "Microsoft Corp", "US"),
    ("TSLA", "Tesla Inc", "US"),
    ("AMZN", "Amazon.com Inc", "US"),
    ("META", "Meta Platforms", "US"),
    ("GOOGL", "Alphabet Inc", "US"),
]


def _make_id(title: str, firm: str, date_iso: str, url: str) -> str:
    base = (url or "").strip().lower() or f"{title.strip().lower()}|{firm.strip().lower()}|{date_iso[:10]}"
    return hashlib.sha1(base.encode("utf-8", errors="ignore")).hexdigest()[:16]


def _norm_firm(raw_text: str) -> str:
    if not raw_text:
        return ""
    low = raw_text.lower()
    for alias, canon in _FIRM_ALIASES:
        if alias in low:
            return canon
    return raw_text.strip() if len(raw_text.strip()) <= 36 else ""


def _num(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        x = float(v)
        return None if (math.isnan(x) or math.isinf(x)) else x
    except Exception:
        return None


def classify_report_text(title: str, url: str = "", default_firm: str = "") -> dict:
    """Extract canonical firm, publisher, rating, category, target price & upside hint."""
    raw = (title or "").strip()
    publisher = ""
    headline = raw
    if " - " in raw:
        parts = raw.rsplit(" - ", 1)
        headline, publisher = parts[0].strip(), parts[1].strip()

    low = headline.lower()
    firm = _norm_firm(default_firm) or _norm_firm(headline) or _norm_firm(publisher)

    # Category classification
    if any(k in low for k in ("initiating coverage", "initiates coverage", "initiate coverage", "initiate buy", "initiate")):
        category = "Initiating Coverage"
    elif any(k in low for k in ("investor presentation", "earnings deck", "earnings presentation", "annual report", "transcript")):
        category = "Investor Deck"
    elif any(k in low for k in ("upgrade", "upgrades", "upgraded")):
        category = "Upgrade"
    elif any(k in low for k in ("downgrade", "downgrades", "downgraded")):
        category = "Downgrade"
    elif any(k in low for k in ("raises target", "target raised", "hikes target", "lifts target", "raises pt", "boosts target")):
        category = "Target Raised"
    elif any(k in low for k in ("cuts target", "slashes target", "lowers target", "trims target", "target cut")):
        category = "Target Cut"
    elif any(k in low for k in ("strategy", "outlook", "sector report", "nifty", "sensex", "s&p 500")):
        category = "Sector / Strategy"
    else:
        category = "Brokerage Report"

    # Rating classification
    if any(k in low for k in ("strong buy", "top pick", "conviction buy", "outperform", "overweight", "'buy'", "buy rating", "buy call", "upgrade to buy", "maintains buy", "retains buy", "reiterates buy", "buy:", "buy on")):
        rating = "BUY"
    elif any(k in low for k in ("strong sell", "underperform", "underweight", "'sell'", "sell rating", "sell call", "downgrade to sell", "reduce", "avoid")):
        rating = "SELL"
    elif any(k in low for k in ("neutral", "hold", "equal-weight", "equal weight", "market perform", "sector perform", "add")):
        rating = "HOLD"
    elif category in ("Upgrade", "Target Raised"):
        rating = "BUY"
    elif category in ("Downgrade", "Target Cut"):
        rating = "SELL"
    else:
        rating = "OUTLOOK"

    # Target price extraction (₹ / Rs / INR / $)
    target_price = None
    m_rs = re.search(r"(?:rs\.?|inr|₹)\s*([0-9][0-9,]*(?:\.\d{1,2})?)", low)
    if m_rs and any(k in low for k in ("target", "tp", "pt", "price")):
        try:
            target_price = f"₹{m_rs.group(1).rstrip(',')}"
        except Exception:
            pass
    if target_price is None:
        m_usd = re.search(r"\$([0-9][0-9,]*(?:\.\d{1,2})?)", headline)
        if m_usd and any(k in low for k in ("target", "tp", "pt", "price")):
            target_price = f"${m_usd.group(1).rstrip(',')}"

    m_pct = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%\s*(?:upside|rally|gain|jump|potential)", low)
    upside_hint = f"+{m_pct.group(1)}%" if m_pct else None
    is_pdf = (".pdf" in (url or "").lower()) or ("pdf" in low and "download" in low)

    return {
        "headline": headline,
        "publisher": publisher or "Public Research Feed",
        "firm": firm or (publisher if publisher and len(publisher) <= 28 else "Institutional Desk"),
        "category": category,
        "rating": rating,
        "target_price": target_price,
        "upside_hint": upside_hint,
        "is_pdf": is_pdf,
    }


def _load_archive() -> Dict[str, dict]:
    global _ARCHIVE_MEM
    with _LOCK:
        if _ARCHIVE_MEM is not None:
            return _ARCHIVE_MEM
        data: Dict[str, dict] = {}
        try:
            if ARCHIVE_PATH.exists():
                raw = json.loads(ARCHIVE_PATH.read_text(encoding="utf-8"))
                if isinstance(raw, list):
                    for item in raw:
                        if isinstance(item, dict) and item.get("id"):
                            data[item["id"]] = item
        except Exception:
            data = {}
        _ARCHIVE_MEM = data
        return data


def _save_to_archive(items: List[dict]) -> int:
    """Merge new items into the permanent all-time JSON archive (deduped, newest first)."""
    if not items:
        return 0
    added = 0
    with _LOCK:
        arch = _load_archive()
        for it in items:
            rid = it.get("id")
            if not rid:
                continue
            if rid not in arch:
                added += 1
            arch[rid] = {**arch.get(rid, {}), **it}
        if added > 0:
            sorted_items = sorted(arch.values(), key=lambda x: x.get("date_iso") or "", reverse=True)[:_MAX_ARCHIVE]
            _ARCHIVE_MEM.clear()
            for x in sorted_items:
                _ARCHIVE_MEM[x["id"]] = x
            try:
                ARCHIVE_PATH.parent.mkdir(parents=True, exist_ok=True)
                ARCHIVE_PATH.write_text(json.dumps(sorted_items, ensure_ascii=False), encoding="utf-8")
            except Exception:
                pass
    return added


def _fetch_google_news_rss(
    query: str,
    market: str,
    source_type: str,
    hl: str,
    gl: str,
    ceid: str,
    symbol: str = "",
    max_items: int = 35,
) -> List[dict]:
    url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl={hl}&gl={gl}&ceid={ceid}"
    out: List[dict] = []
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=10)
        if resp.status_code != 200 or not resp.text.strip():
            return []
        root = ET.fromstring(resp.content)
        for item in root.findall(".//item")[:max_items]:
            title = (item.findtext("title") or "").strip()
            link = (item.findtext("link") or "").strip()
            pub_raw = (item.findtext("pubDate") or "").strip()
            if not title or not link:
                continue
            try:
                dt = parsedate_to_datetime(pub_raw)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                date_iso = dt.astimezone(timezone.utc).isoformat()
                date_display = dt.strftime("%Y-%m-%d")
            except Exception:
                date_iso = datetime.now(timezone.utc).isoformat()
                date_display = date_iso[:10]

            meta = classify_report_text(title, url=link)
            rid = _make_id(meta["headline"], meta["firm"], date_iso, link)
            out.append(
                {
                    "id": rid,
                    "title": meta["headline"],
                    "url": link,
                    "symbol": symbol,
                    "firm": meta["firm"],
                    "publisher": meta["publisher"],
                    "market": market,
                    "category": meta["category"],
                    "rating": meta["rating"],
                    "target_price": meta["target_price"],
                    "prior_target": None,
                    "upside_hint": meta["upside_hint"],
                    "date_iso": date_iso,
                    "date_display": date_display,
                    "source_type": source_type,
                    "is_pdf": meta["is_pdf"],
                }
            )
    except Exception:
        return []
    return out


def _fetch_yf_history_reports(symbol: str, company_name: str = "", market: str = "US", max_rows: int = 80) -> List[dict]:
    """Pull years of real firm-by-firm analyst research actions (Grade + Target Price changes)."""
    out: List[dict] = []
    sym = (symbol or "").strip().upper()
    if not sym:
        return []
    cur = "₹" if (sym.endswith(".NS") or sym.endswith(".BO")) else "$"
    try:
        tk = yf.Ticker(sym)
        ud = tk.upgrades_downgrades
        if ud is not None and len(ud) > 0:
            ud = ud.sort_index(ascending=False).head(max_rows)
            for ts, row in ud.iterrows():
                firm_raw = str(row.get("Firm") or "").strip()
                firm = _norm_firm(firm_raw) or firm_raw or "Research Desk"
                action = str(row.get("Action") or "").strip().lower()
                to_g = str(row.get("ToGrade") or "").strip()
                from_g = str(row.get("FromGrade") or "").strip()
                cur_pt = _num(row.get("currentPriceTarget"))
                pri_pt = _num(row.get("priorPriceTarget"))
                try:
                    dt = ts.to_pydatetime() if hasattr(ts, "to_pydatetime") else datetime.fromisoformat(str(ts)[:19])
                    if dt.tzinfo is None:
                        dt = dt.replace(tzinfo=timezone.utc)
                    date_iso = dt.astimezone(timezone.utc).isoformat()
                    date_display = dt.strftime("%Y-%m-%d")
                except Exception:
                    date_iso = datetime.now(timezone.utc).isoformat()
                    date_display = date_iso[:10]

                if action == "up":
                    category = "Upgrade"
                elif action == "down":
                    category = "Downgrade"
                elif action == "init":
                    category = "Initiating Coverage"
                elif cur_pt and pri_pt and cur_pt > pri_pt:
                    category = "Target Raised"
                elif cur_pt and pri_pt and cur_pt < pri_pt:
                    category = "Target Cut"
                else:
                    category = "Brokerage Report"

                tl = to_g.lower()
                if any(k in tl for k in ("buy", "outperform", "overweight", "strong buy", "top pick")):
                    rating = "BUY"
                elif any(k in tl for k in ("sell", "underperform", "underweight", "reduce")):
                    rating = "SELL"
                elif any(k in tl for k in ("hold", "neutral", "equal", "market perform", "sector perform")):
                    rating = "HOLD"
                else:
                    rating = "BUY" if category == "Upgrade" else ("SELL" if category == "Downgrade" else "OUTLOOK")

                lbl = company_name or sym
                grade_txt = f"{from_g} → {to_g}" if (from_g and from_g != "nan" and to_g) else (to_g or "Update")
                pt_txt = f" | Target {cur}{pri_pt:,.2f} → {cur}{cur_pt:,.2f}" if (cur_pt and pri_pt) else (f" | Target {cur}{cur_pt:,.2f}" if cur_pt else "")
                headline = f"{firm}: {lbl} ({sym}) — {grade_txt}{pt_txt}"
                yahoo_url = f"https://finance.yahoo.com/quote/{quote_plus(sym)}/analysis/"
                rid = _make_id(headline, firm, date_iso, f"yf|{sym}|{firm}|{date_display}|{to_g}|{cur_pt}")
                out.append(
                    {
                        "id": rid,
                        "title": headline,
                        "url": yahoo_url,
                        "symbol": sym,
                        "firm": firm,
                        "publisher": "Yahoo Finance Analyst History",
                        "market": market,
                        "category": category,
                        "rating": rating,
                        "target_price": f"{cur}{cur_pt:,.2f}" if cur_pt else None,
                        "prior_target": f"{cur}{pri_pt:,.2f}" if pri_pt else None,
                        "upside_hint": None,
                        "date_iso": date_iso,
                        "date_display": date_display,
                        "source_type": "Analyst History",
                        "is_pdf": False,
                    }
                )
    except Exception:
        pass
    return out


def _filter_reports(
    items: List[dict],
    market: str = "ALL",
    firm: str = "ALL",
    rating: str = "ALL",
    category: str = "ALL",
    range_days: int = 0,
    q: str = "",
) -> List[dict]:
    mk = (market or "ALL").upper().strip()
    fm = (firm or "ALL").strip().lower()
    rt = (rating or "ALL").upper().strip()
    ct = (category or "ALL").strip().lower()
    ql = (q or "").strip().lower()
    cutoff_iso = ""
    if range_days and range_days > 0:
        cutoff_iso = (datetime.now(timezone.utc) - timedelta(days=range_days)).isoformat()

    out = []
    for it in items:
        if mk != "ALL" and (it.get("market") or "").upper() != mk:
            continue
        if fm != "all" and fm not in (it.get("firm") or "").lower():
            continue
        if rt != "ALL" and (it.get("rating") or "").upper() != rt:
            continue
        if ct != "all":
            if ct == "pdf":
                if not it.get("is_pdf"):
                    continue
            elif ct not in (it.get("category") or "").lower():
                continue
        if cutoff_iso and (it.get("date_iso") or "") < cutoff_iso:
            continue
        if ql:
            blob = f"{it.get('title','')} {it.get('firm','')} {it.get('symbol','')} {it.get('publisher','')} {it.get('category','')}".lower()
            if ql not in blob:
                continue
        out.append(it)
    out.sort(key=lambda x: x.get("date_iso") or "", reverse=True)
    return out


def _summarize(items: List[dict]) -> dict:
    firms = sorted({it.get("firm") for it in items if it.get("firm")})
    categories = sorted({it.get("category") for it in items if it.get("category")})
    return {
        "total": len(items),
        "firms_count": len(firms),
        "firms": firms[:60],
        "categories": categories,
        "buy_count": sum(1 for it in items if it.get("rating") == "BUY"),
        "hold_count": sum(1 for it in items if it.get("rating") == "HOLD"),
        "sell_count": sum(1 for it in items if it.get("rating") == "SELL"),
        "india_count": sum(1 for it in items if it.get("market") == "INDIA"),
        "us_count": sum(1 for it in items if it.get("market") == "US"),
        "global_count": sum(1 for it in items if it.get("market") == "GLOBAL"),
        "pdf_count": sum(1 for it in items if it.get("is_pdf")),
        "history_count": sum(1 for it in items if it.get("source_type") == "Analyst History"),
    }


def get_research_dashboard(
    force_refresh: bool = False,
    market: str = "ALL",
    firm: str = "ALL",
    rating: str = "ALL",
    category: str = "ALL",
    range_days: int = 0,
    q: str = "",
    limit: int = 250,
) -> dict:
    """Return full aggregated All-Time Equity Research Reports library + live multi-source refresh."""
    now = time.time()
    need_fetch = force_refresh or (now - _DASH_CACHE["ts"]) >= _DASH_TTL or _DASH_CACHE["data"] is None
    if need_fetch:
        fetched: List[dict] = []
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = [
                pool.submit(_fetch_google_news_rss, qry, mkt, stype, hl, gl, ceid, "", 35)
                for (qry, mkt, stype, hl, gl, ceid) in _DASHBOARD_FEEDS
            ]
            for sym, nm, mkt in _FEATURED_HISTORY_SYMS:
                futs.append(pool.submit(_fetch_yf_history_reports, sym, nm, mkt, 25))
            for f in as_completed(futs):
                try:
                    fetched.extend(f.result() or [])
                except Exception:
                    pass
        _save_to_archive(fetched)
        _DASH_CACHE["ts"] = now
        _DASH_CACHE["data"] = True

    with _LOCK:
        all_items = list(_load_archive().values())
    all_items.sort(key=lambda x: x.get("date_iso") or "", reverse=True)
    filtered = _filter_reports(all_items, market=market, firm=firm, rating=rating, category=category, range_days=range_days, q=q)

    return {
        "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "archive_total": len(all_items),
        "summary": _summarize(all_items),
        "filtered_count": len(filtered),
        "reports": filtered[: max(1, min(limit, 500))],
        "sources": [
            "Google News Research RSS (India & US)",
            "Economic Times · Moneycontrol · LiveMint · Business Standard · CNBC-TV18",
            "Trendlyne Public Research Reports",
            "Yahoo Finance Historical Analyst Actions (Years of History)",
            "Official Company Investor Presentations & Filings",
            "AbhayQuant Persistent All-Time Archive",
        ],
    }


def search_stock_research_reports(
    symbol: str,
    name: str = "",
    force_refresh: bool = False,
) -> dict:
    """Deep all-time equity research report search for ANY Indian or US stock."""
    raw_sym = (symbol or "").strip().upper()
    if not raw_sym:
        raise ValueError("Please provide a stock symbol.")

    is_india = raw_sym.endswith(".NS") or raw_sym.endswith(".BO")
    market = "INDIA" if is_india else "US"
    hl, gl, ceid = ("en-IN", "IN", "IN:en") if is_india else ("en-US", "US", "US:en")
    clean_base = raw_sym.replace(".NS", "").replace(".BO", "")
    search_label = (name or clean_base).strip()
    cache_key = raw_sym

    now = time.time()
    cached = _STOCK_CACHE.get(cache_key)
    if force_refresh or not cached or (now - cached["ts"]) >= _STOCK_TTL:
        queries = [
            (f"{search_label} brokerage research report target price", market, "Brokerage Report", 40),
            (f"{search_label} {clean_base} initiating coverage OR upgrade OR downgrade target", market, "Brokerage Report", 30),
            (f"{search_label} Motilal OR ICICI OR HDFC OR Kotak OR Jefferies OR Goldman OR Morgan Stanley" if is_india else f"{search_label} {clean_base} Goldman Sachs OR Morgan Stanley OR JPMorgan OR Citi OR UBS target", market, "Brokerage Report", 30),
            (f"{search_label} investor presentation OR earnings deck OR annual report pdf", market, "Investor Deck", 20),
            (f"site:trendlyne.com {clean_base} research report" if is_india else f"{clean_base} equity research report pdf", market, "Brokerage Report", 20),
        ]
        fetched: List[dict] = []
        with ThreadPoolExecutor(max_workers=6) as pool:
            futs = [
                pool.submit(_fetch_google_news_rss, qry, mkt, stype, hl, gl, ceid, raw_sym, mx)
                for (qry, mkt, stype, mx) in queries
            ]
            futs.append(pool.submit(_fetch_yf_history_reports, raw_sym, search_label, market, 120))
            for f in as_completed(futs):
                try:
                    fetched.extend(f.result() or [])
                except Exception:
                    pass
        _save_to_archive(fetched)
        _STOCK_CACHE[cache_key] = {"ts": now, "fetched_count": len(fetched)}

    # Combine all archived reports matching symbol OR company name (true all-time history!)
    with _LOCK:
        arch_all = list(_load_archive().values())
    b_low = clean_base.lower()
    n_low = search_label.lower()
    matched = []
    for it in arch_all:
        sym_m = (it.get("symbol") or "").upper() == raw_sym
        blob = f"{it.get('title','')} {it.get('symbol','')}".lower()
        txt_m = (len(b_low) >= 3 and b_low in blob) or (len(n_low) >= 4 and n_low in blob)
        if sym_m or txt_m:
            matched.append(it)
    matched.sort(key=lambda x: x.get("date_iso") or "", reverse=True)

    return {
        "symbol": raw_sym,
        "name": search_label,
        "market": market,
        "as_of": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "summary": _summarize(matched),
        "reports": matched[:300],
    }
