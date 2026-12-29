"""Full NSE & BSE equity directory with fast local search cache.

Downloads NSE's official EQUITY_L.csv (~2,000+ active listed stocks) into
`data/nse_master.json` (gitignored), with clean fallback to our built-in universes.
"""

from __future__ import annotations

import csv
import io
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

import requests

from src.universes import UNIVERSES

MASTER_PATH = Path(__file__).resolve().parent.parent / "data" / "nse_master.json"
NSE_CSV_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"

_MEM_CACHE: List[dict] = []

ALIASES: Dict[str, str] = {
    "RIL": "RELIANCE.NS",
    "RELIANCE": "RELIANCE.NS",
    "SBI": "SBIN.NS",
    "HDFC": "HDFCBANK.NS",
    "HDFCBANK": "HDFCBANK.NS",
    "ICICI": "ICICIBANK.NS",
    "KOTAK": "KOTAKBANK.NS",
    "L&T": "LT.NS",
    "HUL": "HINDUNILVR.NS",
    "AIRTEL": "BHARTIARTL.NS",
    "M&M": "M&M.NS",
    "BAJAJ": "BAJFINANCE.NS",
    "INFY": "INFY.NS",
    "TCS": "TCS.NS",
    "TATAMOTORS": "TMPV.NS",
    "NIFTY": "^NSEI",
    "BANKNIFTY": "^NSEBANK",
}


def resolve_symbol_alias(raw: str) -> str:
    s = (raw or "").upper().strip()
    if s in ALIASES:
        return ALIASES[s]
    if s.isdigit() and 5 <= len(s) <= 6:
        return f"{s}.BO"
    return s


def _seed_from_universes() -> List[dict]:
    seen = set()
    rows: List[dict] = []
    for gid, grp in UNIVERSES.items():
        for sym, name in grp["items"]:
            if sym in seen:
                continue
            seen.add(sym)
            exch = "NSE" if sym.endswith(".NS") else ("BSE" if sym.endswith(".BO") else ("INDEX" if sym.startswith("^") else "GLOBAL"))
            rows.append(
                {
                    "symbol": sym,
                    "nse_code": sym.replace(".NS", "").replace(".BO", ""),
                    "name": name,
                    "exchange": exch,
                    "isin": "",
                    "group": gid,
                }
            )
    return rows


def sync_nse_master() -> dict:
    """Download the official NSE EQUITY_L.csv containing all active NSE stocks."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "text/csv,text/plain,*/*",
        "Referer": "https://www.nseindia.com/",
    }
    r = requests.get(NSE_CSV_URL, headers=headers, timeout=20)
    r.raise_for_status()

    reader = csv.DictReader(io.StringIO(r.text))
    rows: List[dict] = []
    seen = set()
    for row in reader:
        # Clean whitespace in NSE header keys
        clean = {str(k).strip().upper(): str(v).strip() for k, v in row.items() if k is not None}
        code = clean.get("SYMBOL", "")
        name = clean.get("NAME OF COMPANY", code)
        series = clean.get("SERIES", "")
        isin = clean.get("ISIN NUMBER", "")
        if not code or (series and series not in ("EQ", "BE", "SM", "ST", "BZ")):
            continue
        sym = f"{code}.NS"
        if sym in seen:
            continue
        seen.add(sym)
        rows.append(
            {
                "symbol": sym,
                "nse_code": code,
                "name": name,
                "exchange": "NSE",
                "series": series,
                "isin": isin,
                "listed_on": clean.get("DATE OF LISTING", ""),
            }
        )

    # Also append major indices & built-in global stocks
    for item in _seed_from_universes():
        if item["symbol"] not in seen:
            rows.append(item)
            seen.add(item["symbol"])

    payload = {
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "total": len(rows),
        "nse_count": sum(1 for x in rows if x["exchange"] == "NSE"),
        "stocks": rows,
    }
    MASTER_PATH.parent.mkdir(parents=True, exist_ok=True)
    MASTER_PATH.write_text(json.dumps(payload), encoding="utf-8")
    _MEM_CACHE.clear()
    _MEM_CACHE.extend(rows)
    return {
        "ok": True,
        "updated_at": payload["updated_at"],
        "total": payload["total"],
        "nse_count": payload["nse_count"],
    }


def load_master_stocks() -> List[dict]:
    if _MEM_CACHE:
        return _MEM_CACHE
    if MASTER_PATH.exists():
        try:
            data = json.loads(MASTER_PATH.read_text(encoding="utf-8"))
            stocks = data.get("stocks", [])
            if stocks:
                _MEM_CACHE.extend(stocks)
                return _MEM_CACHE
        except Exception:
            pass
    seeded = _seed_from_universes()
    _MEM_CACHE.extend(seeded)
    return _MEM_CACHE


def get_master_stats() -> dict:
    stocks = load_master_stocks()
    updated_at = None
    if MASTER_PATH.exists():
        try:
            updated_at = json.loads(MASTER_PATH.read_text(encoding="utf-8")).get("updated_at")
        except Exception:
            pass
    return {
        "total": len(stocks),
        "nse_count": sum(1 for x in stocks if x.get("exchange") == "NSE"),
        "bse_supported": True,
        "updated_at": updated_at,
        "synced": MASTER_PATH.exists(),
    }


def search_stocks(query: str, limit: int = 25, exchange: str = "ALL") -> List[dict]:
    """Instant case-insensitive search across all NSE/BSE/global stocks."""
    q = (query or "").strip().lower()
    ex = (exchange or "ALL").upper()
    stocks = load_master_stocks()

    if not q:
        filtered = [s for s in stocks if ex == "ALL" or s.get("exchange") == ex]
        return filtered[:limit]

    alias_sym = ALIASES.get(q.upper())
    exact_hits = []
    prefix_hits = []
    sub_hits = []
    for s in stocks:
        if ex != "ALL" and s.get("exchange") != ex:
            continue
        code = str(s.get("nse_code", "")).lower()
        sym = str(s.get("symbol", "")).lower()
        name = str(s.get("name", "")).lower()
        if (alias_sym and s.get("symbol") == alias_sym) or code == q or sym == q:
            exact_hits.append(s)
        elif code.startswith(q) or name.startswith(q):
            prefix_hits.append(s)
        elif q in code or q in name or q in sym:
            sub_hits.append(s)

    out = (exact_hits + prefix_hits + sub_hits)[:limit]
    # If user typed a raw BSE numeric scrip code (e.g., 500325), offer it directly
    if not out and q.isdigit() and 5 <= len(q) <= 6:
        out.append(
            {
                "symbol": f"{q}.BO",
                "nse_code": q,
                "name": f"BSE Scrip {q}",
                "exchange": "BSE",
                "isin": "",
            }
        )
    return out
