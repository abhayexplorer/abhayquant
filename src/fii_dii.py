"""Daily FII / DII Institutional Money Flow Engine (Live NSE + Multi-Day History).

Sources (silently merged in background, zero API keys):
  1. NSE Official API (fiidiiTradeReact) : Latest official provisional FII/FPI & DII cash flow
  2. Groww FII/DII Data Page             : Multi-day daily historical cash flow table + __NEXT_DATA__
  3. Persistent local history store      : Accumulates daily rows cleanly across sessions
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

import requests
from bs4 import BeautifulSoup

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "fii_dii_cache"
HIST_FILE = CACHE_DIR / "history.json"
_TTL = 600  # 10 min
_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}

_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
    "Accept": "application/json,text/html",
    "Accept-Language": "en-US,en;q=0.9",
}


def _num(v: Any) -> Optional[float]:
    if v is None:
        return None
    s = str(v).replace(",", "").replace("₹", "").replace("Cr", "").replace("+", "").replace("−", "-").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        x = float(m.group(0))
        return None if (math.isnan(x) or math.isinf(x)) else round(x, 2)
    except Exception:
        return None


def _parse_date_key(dt_str: str) -> str:
    """Normalize dates like '31-Dec-2026' or '31 Dec 2026' to 'YYYY-MM-DD' for sorting."""
    s = (dt_str or "").strip()
    for fmt in ("%d-%b-%Y", "%d %b %Y", "%Y-%m-%d", "%d %B %Y"):
        try:
            return datetime.strptime(s, fmt).strftime("%Y-%m-%d")
        except Exception:
            continue
    return s


def _display_date(iso_key: str) -> str:
    try:
        return datetime.strptime(iso_key, "%Y-%m-%d").strftime("%d %b %Y")
    except Exception:
        return iso_key


def _fetch_nse_latest() -> Optional[dict]:
    try:
        s = requests.Session()
        s.get("https://www.nseindia.com", headers=_HEADERS, timeout=8)
        r = s.get(
            "https://www.nseindia.com/api/fiidiiTradeReact",
            headers={**_HEADERS, "Referer": "https://www.nseindia.com/reports/fii-dii"},
            timeout=8,
        )
        if r.status_code != 200:
            return None
        rows = r.json() or []
        fii, dii, dt_raw = {}, {}, ""
        for item in rows:
            cat = str(item.get("category") or "").upper()
            dt_raw = dt_raw or str(item.get("date") or "")
            if "FII" in cat or "FPI" in cat:
                fii = {"buy": _num(item.get("buyValue")), "sell": _num(item.get("sellValue")), "net": _num(item.get("netValue"))}
            elif "DII" in cat:
                dii = {"buy": _num(item.get("buyValue")), "sell": _num(item.get("sellValue")), "net": _num(item.get("netValue"))}
        if not dt_raw or (fii.get("net") is None and dii.get("net") is None):
            return None
        dk = _parse_date_key(dt_raw)
        return {
            "date_key": dk,
            "date": _display_date(dk),
            "fii_buy": fii.get("buy") or 0.0,
            "fii_sell": fii.get("sell") or 0.0,
            "fii_net": fii.get("net") or 0.0,
            "dii_buy": dii.get("buy") or 0.0,
            "dii_sell": dii.get("sell") or 0.0,
            "dii_net": dii.get("net") or 0.0,
        }
    except Exception:
        return None


def _fetch_groww_history() -> List[dict]:
    out: List[dict] = []
    try:
        r = requests.get("https://groww.in/fii-dii-data", headers=_HEADERS, timeout=10)
        if r.status_code != 200:
            return out
        # 1. Try __NEXT_DATA__ first for richer history
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
        if m:
            try:
                blob = json.loads(m.group(1))
                pp = blob.get("props", {}).get("pageProps", {})
                # Walk common keys holding daily arrays
                def _walk(obj):
                    if isinstance(obj, list) and obj and isinstance(obj[0], dict):
                        k0 = {k.lower() for k in obj[0].keys()}
                        if any("fii" in k for k in k0) and any("dii" in k for k in k0):
                            return obj
                    if isinstance(obj, dict):
                        for v in obj.values():
                            hit = _walk(v)
                            if hit:
                                return hit
                    return None
                arr = _walk(pp) or []
                for it in arr:
                    dt_raw = str(it.get("date") or it.get("tradeDate") or "").strip()
                    if not dt_raw:
                        continue
                    dk = _parse_date_key(dt_raw)
                    # Nested or flat
                    fii_o = it.get("fii") if isinstance(it.get("fii"), dict) else {}
                    dii_o = it.get("dii") if isinstance(it.get("dii"), dict) else {}
                    fb = _num(fii_o.get("grossBuy") or it.get("fiiBuy") or it.get("fiiGrossBuy"))
                    fs = _num(fii_o.get("grossSell") or it.get("fiiSell") or it.get("fiiGrossSell"))
                    fn = _num(fii_o.get("netBuySell") or fii_o.get("net") or it.get("fiiNet"))
                    db = _num(dii_o.get("grossBuy") or it.get("diiBuy") or it.get("diiGrossBuy"))
                    ds = _num(dii_o.get("grossSell") or it.get("diiSell") or it.get("diiGrossSell"))
                    dn = _num(dii_o.get("netBuySell") or dii_o.get("net") or it.get("diiNet"))
                    if fn is not None or dn is not None:
                        out.append(
                            {
                                "date_key": dk,
                                "date": _display_date(dk),
                                "fii_buy": fb or 0.0,
                                "fii_sell": fs or 0.0,
                                "fii_net": fn or 0.0,
                                "dii_buy": db or 0.0,
                                "dii_sell": ds or 0.0,
                                "dii_net": dn or 0.0,
                            }
                        )
            except Exception:
                pass

        # 2. Always parse HTML table as reliable fallback/merge
        soup = BeautifulSoup(r.text, "lxml")
        for tbl in soup.find_all("table"):
            for tr in tbl.find_all("tr"):
                tds = [c.get_text(" ", strip=True) for c in tr.find_all("td")]
                if len(tds) < 7:
                    continue
                dk = _parse_date_key(tds[0])
                if not re.match(r"^\d{4}-\d{2}-\d{2}$", dk):
                    continue
                fb, fs, fn = _num(tds[1]), _num(tds[2]), _num(tds[3])
                db, ds, dn = _num(tds[4]), _num(tds[5]), _num(tds[6])
                if fn is None and dn is None:
                    continue
                out.append(
                    {
                        "date_key": dk,
                        "date": _display_date(dk),
                        "fii_buy": fb or 0.0,
                        "fii_sell": fs or 0.0,
                        "fii_net": fn or 0.0,
                        "dii_buy": db or 0.0,
                        "dii_sell": ds or 0.0,
                        "dii_net": dn or 0.0,
                    }
                )
    except Exception:
        pass
    return out


def _streak(values: List[float]) -> dict:
    """Given newest-first net flow values, compute consecutive buying/selling streak."""
    if not values:
        return {"days": 0, "direction": "FLAT"}
    d = "BUY" if values[0] > 0 else ("SELL" if values[0] < 0 else "FLAT")
    if d == "FLAT":
        return {"days": 0, "direction": "FLAT"}
    cnt = 0
    for v in values:
        if (d == "BUY" and v > 0) or (d == "SELL" and v < 0):
            cnt += 1
        else:
            break
    return {"days": cnt, "direction": d}


def compute_fii_dii_summary(rows_newest_first: List[dict]) -> dict:
    """Compute latest session, 5D/Period totals, streaks, cumulative series & regime label."""
    if not rows_newest_first:
        return {}
    latest = rows_newest_first[0]
    last5 = rows_newest_first[:5]
    f5 = round(sum(r["fii_net"] for r in last5), 2)
    d5 = round(sum(r["dii_net"] for r in last5), 2)
    ft = round(sum(r["fii_net"] for r in rows_newest_first), 2)
    dt = round(sum(r["dii_net"] for r in rows_newest_first), 2)
    comb = round(latest["fii_net"] + latest["dii_net"], 2)

    if latest["fii_net"] > 0 and latest["dii_net"] > 0:
        regime, tag, note = "DOUBLE BUYING", "BUY", "Both foreign and domestic institutions are net buyers — strong liquidity tailwind."
    elif latest["fii_net"] < 0 and latest["dii_net"] > 0:
        regime, tag, note = (
            "DII ABSORBING FIIs" if comb >= 0 else "FII OUTFLOW LED",
            "HOLD" if comb >= 0 else "AVOID",
            "Foreign investors are selling while domestic funds are buying dips.",
        )
    elif latest["fii_net"] > 0 and latest["dii_net"] < 0:
        regime, tag, note = "FII LED RALLY", "BUY", "Foreign inflows driving market while domestic institutions book profits."
    else:
        regime, tag, note = "DOUBLE SELLING", "AVOID", "Both FII and DII are net sellers — stay cautious on breakout leverage."

    # Build chronological cumulative flow series for chart
    chrono = list(reversed(rows_newest_first))
    cum_f, cum_d = 0.0, 0.0
    series = []
    for r in chrono:
        cum_f = round(cum_f + r["fii_net"], 2)
        cum_d = round(cum_d + r["dii_net"], 2)
        series.append(
            {
                "date": r["date"],
                "short_date": r["date"][:6],
                "fii_net": r["fii_net"],
                "dii_net": r["dii_net"],
                "combined_net": round(r["fii_net"] + r["dii_net"], 2),
                "cum_fii": cum_f,
                "cum_dii": cum_d,
            }
        )

    return {
        "latest": {**latest, "combined_net": comb},
        "last_5d": {"fii_net": f5, "dii_net": d5, "combined_net": round(f5 + d5, 2), "sessions": len(last5)},
        "period": {"fii_net": ft, "dii_net": dt, "combined_net": round(ft + dt, 2), "sessions": len(rows_newest_first)},
        "fii_streak": _streak([r["fii_net"] for r in rows_newest_first]),
        "dii_streak": _streak([r["dii_net"] for r in rows_newest_first]),
        "regime": regime,
        "regime_tag": tag,
        "regime_note": note,
        "chart_series": series,
    }


def get_fii_dii_dashboard(force_refresh: bool = False) -> dict:
    """Return merged live NSE + historical daily FII/DII cash flow dashboard."""
    now = time.time()
    if not force_refresh and _MEM["data"] and (now - _MEM["ts"]) < _TTL:
        return _MEM["data"]

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    merged: Dict[str, dict] = {}
    if HIST_FILE.exists():
        try:
            for row in json.loads(HIST_FILE.read_text(encoding="utf-8")):
                if row.get("date_key"):
                    merged[row["date_key"]] = row
        except Exception:
            pass

    with ThreadPoolExecutor(max_workers=2) as pool:
        fn = pool.submit(_fetch_nse_latest)
        fg = pool.submit(_fetch_groww_history)
        nse_latest = fn.result()
        groww_hist = fg.result() or []

    for row in groww_hist:
        merged[row["date_key"]] = row
    if nse_latest:
        merged[nse_latest["date_key"]] = nse_latest  # Official NSE overrides latest day

    rows = sorted(merged.values(), key=lambda r: r["date_key"], reverse=True)[:90]
    if rows:
        try:
            HIST_FILE.write_text(json.dumps(rows), encoding="utf-8")
        except Exception:
            pass

    summary = compute_fii_dii_summary(rows)
    payload = {
        "_ts": now,
        "count": len(rows),
        **summary,
        "rows": rows,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if rows:
        _MEM["ts"] = now
        _MEM["data"] = payload
    return payload
