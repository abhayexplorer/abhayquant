"""Multi-source Indian IPO & Live GMP Intelligence Engine.

Merges 4 live public sources in parallel (RAM + 10-min disk cache, zero API keys):
  1. Groww Primary Market (groww.in/ipo + /ipo/{searchId}) : Open, Upcoming, Closed & Listed IPOs
                                                             + full deep investor detail (3Y Financials,
                                                             QIB/NII/Retail sub, Strengths/Risks, DRHP, RTA)
  2. Live GMP Tracker (ipomaster.net/ipo-gmp/)             : Live Grey Market Premium (₹ & %), Est. Listing,
                                                             Est. Gain/Lot, Subscription, Price & Dates
  3. NSE Official IPO API (ipo-current-issue)              : Official exchange subscription & Fresh/OFS type
  4. InvestorGain Table (live-ipo-gmp/331)                 : Anchor investor flag, Allotment (BoA Dt) & sub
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
from requests.adapters import HTTPAdapter

from src.mutual_funds import _f

IPO_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "ipo_cache"
_LIST_TTL = 600        # 10 min for live IPO + GMP board
_DETAIL_TTL = 1800     # 30 min for per-IPO deep investor memo
_LIST_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}
_DETAIL_MEM: Dict[str, Dict[str, Any]] = {}

_SESSION = requests.Session()
_SESSION.mount("https://", HTTPAdapter(pool_connections=12, pool_maxsize=12))
_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36",
    "Accept": "text/html,application/json",
}


def norm_ipo_key(name: str) -> str:
    """Fuzzy-normalize company names so GMP rows merge cleanly across all sites."""
    s = (name or "").lower()
    s = re.sub(r"\b(ipo|nse|bse|sme|emerge|limited|ltd|india|mainboard|open|closed|upcoming|listed|book|building|fixed|price|c|u|l)\b", " ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s)
    return " ".join(s.split()).strip()


def _parse_money(txt: str) -> Optional[float]:
    if not txt:
        return None
    s = str(txt).replace("₹", "").replace(",", "").replace("+", "").replace("Cr", "").replace("Rs.", "").replace("Rs", "").strip()
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        v = float(m.group(0))
        return None if (math.isnan(v) or math.isinf(v)) else v
    except Exception:
        return None


def _parse_sub(txt: str) -> Optional[float]:
    if not txt:
        return None
    s = str(txt).replace(",", "").replace("x", "").replace("X", "").strip()
    m = re.search(r"\d+(?:\.\d+)?", s)
    return float(m.group(0)) if m else None


def score_ipo(
    gmp_pct: Optional[float],
    sub_total: Optional[float],
    anchor: Optional[bool],
    is_sme: bool,
    status: str,
) -> dict:
    """Transparent 0–100 Investor IPO Score & Verdict."""
    score = 50
    reasons: List[str] = []

    if gmp_pct is not None:
        if gmp_pct >= 30:
            score += 26
            reasons.append(f"Strong grey market demand (+{gmp_pct:.1f}% GMP).")
        elif gmp_pct >= 12:
            score += 15
            reasons.append(f"Healthy positive GMP (+{gmp_pct:.1f}%).")
        elif gmp_pct >= 2:
            score += 4
            reasons.append(f"Mild positive GMP (+{gmp_pct:.1f}%).")
        elif gmp_pct < 0:
            score -= 20
            reasons.append(f"Negative GMP ({gmp_pct:.1f}%) — listing discount risk.")
        else:
            score -= 4
            reasons.append("Flat GMP (0%) — muted listing pop expected.")

    if sub_total is not None:
        if sub_total >= 40:
            score += 18
            reasons.append(f"Oversubscribed heavily ({sub_total:,.1f}x).")
        elif sub_total >= 8:
            score += 10
            reasons.append(f"Solid institutional/retail demand ({sub_total:,.1f}x).")
        elif sub_total >= 2:
            score += 3
            reasons.append(f"Moderate subscription ({sub_total:,.1f}x).")
        elif sub_total < 1 and status != "Upcoming":
            score -= 14
            reasons.append(f"Undersubscribed ({sub_total:,.2f}x) — weak demand.")

    if anchor is True:
        score += 6
        reasons.append("Anchor investor tranche participated.")
    if is_sme:
        score -= 4
        reasons.append("SME issue: higher volatility & larger minimum lot size.")

    score = max(5, min(98, int(round(score))))
    if score >= 76:
        verdict, tag = "STRONG APPLY", "BUY"
    elif score >= 62:
        verdict, tag = "LISTING GAIN", "BUY"
    elif score >= 46:
        verdict, tag = "NEUTRAL / CHECK", "HOLD"
    else:
        verdict, tag = "AVOID", "AVOID"

    return {"score": score, "verdict": verdict, "tag": tag, "reasons": reasons[:4]}


def _fetch_ipomaster_gmp() -> Dict[str, dict]:
    """Fetch live GMP table from ipomaster.net/ipo-gmp/."""
    out: Dict[str, dict] = {}
    try:
        r = _SESSION.get("https://ipomaster.net/ipo-gmp/", headers=_HEADERS, timeout=9)
        if r.status_code != 200:
            return out
        soup = BeautifulSoup(r.text, "lxml")
        tbls = soup.find_all("table")
        if not tbls:
            return out
        for tr in tbls[0].find_all("tr")[1:]:
            tds = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if len(tds) < 7:
                continue
            raw_name = tds[0]
            # Capture per-IPO daily GMP history link (ipomaster.net/ipo/.../gmp)
            a_el = tr.find("a", href=True)
            gmp_url = ""
            if a_el:
                hf = a_el.get("href", "").strip()
                if hf:
                    gmp_url = hf if hf.startswith("http") else f"https://ipomaster.net{hf}"
            # Strip trailing "IPO Mainboard..." / "IPO SME..." tags
            clean_name = re.sub(r"\s+IPO\b.*$", "", raw_name, flags=re.I).strip()
            k = norm_ipo_key(clean_name)
            if not k:
                continue
            is_sme = "sme" in raw_name.lower() or "emerge" in raw_name.lower()
            gmp_rs = _parse_money(tds[1])
            gmp_pct = _parse_money(tds[2])
            if "−" in tds[1] or tds[1].strip().startswith("-"):
                if gmp_rs is not None:
                    gmp_rs = -abs(gmp_rs)
            if "−" in tds[2] or tds[2].strip().startswith("-"):
                if gmp_pct is not None:
                    gmp_pct = -abs(gmp_pct)
            out[k] = {
                "name": clean_name,
                "is_sme": is_sme,
                "gmp_rs": gmp_rs,
                "gmp_pct": gmp_pct,
                "est_listing_price": _parse_money(tds[3]),
                "gain_per_lot": _parse_money(tds[4]),
                "sub_total": _parse_sub(tds[5]),
                "price": _parse_money(tds[6]),
                "issue_size_cr": _parse_money(tds[7]) if len(tds) > 7 else None,
                "dates": tds[8] if len(tds) > 8 else "",
                "gmp_history_url": gmp_url,
            }
    except Exception:
        pass
    # Backup merge from home table in case /ipo-gmp/ omits a newly opened issue
    try:
        r2 = _SESSION.get("https://ipomaster.net/", headers=_HEADERS, timeout=7)
        if r2.status_code == 200:
            soup2 = BeautifulSoup(r2.text, "lxml")
            for tbl in soup2.find_all("table"):
                hdr = " ".join(c.get_text(" ", strip=True).lower() for c in tbl.find_all("th")[:10])
                if "company" not in hdr or "gmp" not in hdr:
                    continue
                for tr in tbl.find_all("tr")[1:]:
                    tds = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
                    if len(tds) < 6:
                        continue
                    raw_nm = re.sub(r"\b(BSE|NSE|SME|&|Mainboard)\b.*$", "", tds[0], flags=re.I).strip()
                    k = norm_ipo_key(raw_nm)
                    if not k or k in out:
                        continue
                    gtxt = tds[5]
                    parts = gtxt.split()
                    gmp_rs = _parse_money(parts[0]) if parts else None
                    gmp_pct = _parse_money(parts[1]) if len(parts) > 1 else None
                    if gmp_rs is None:
                        continue
                    if "−" in gtxt or gtxt.strip().startswith("-"):
                        gmp_rs = -abs(gmp_rs)
                        if gmp_pct is not None:
                            gmp_pct = -abs(gmp_pct)
                    price = _parse_money(tds[2].split("–")[-1].split("-")[-1])
                    lot = int(_parse_money(tds[3]) or 0) or None
                    est = round(price + gmp_rs, 2) if price else None
                    gain = round(gmp_rs * lot, 0) if lot else None
                    out[k] = {
                        "name": raw_nm,
                        "is_sme": "sme" in tds[0].lower(),
                        "gmp_rs": gmp_rs,
                        "gmp_pct": gmp_pct,
                        "est_listing_price": est,
                        "gain_per_lot": gain,
                        "sub_total": _parse_sub(tds[6]) if len(tds) > 6 else None,
                        "price": price,
                        "issue_size_cr": _parse_money(tds[7]) if len(tds) > 7 else None,
                        "dates": tds[1] if len(tds) > 1 else "",
                    }
    except Exception:
        pass
    return out


def _fetch_nse_current_ipos() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    try:
        r = _SESSION.get("https://www.nseindia.com/api/ipo-current-issue", headers=_HEADERS, timeout=8)
        if r.status_code != 200:
            return out
        for item in (r.json() or []):
            nm = str(item.get("companyName") or "").strip()
            k = norm_ipo_key(nm)
            if not k:
                continue
            out[k] = {
                "symbol": str(item.get("symbol") or ""),
                "name": nm,
                "issue_price_band": str(item.get("issuePrice") or ""),
                "issue_type": str(item.get("issueType") or ""),
                "start_date": str(item.get("issueStartDate") or ""),
                "end_date": str(item.get("issueEndDate") or ""),
                "sub_nse": _f(item.get("noOfTime")),
                "sub_consolidated": _f(item.get("noOfTotalMeantcons")),
                "status": str(item.get("status") or ""),
            }
    except Exception:
        pass
    return out


def _fetch_investorgain_meta() -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    try:
        r = _SESSION.get("https://www.investorgain.com/report/live-ipo-gmp/331/", headers=_HEADERS, timeout=9)
        if r.status_code != 200:
            return out
        soup = BeautifulSoup(r.text, "lxml")
        tbl = soup.find("table")
        if not tbl:
            return out
        for tr in tbl.find_all("tr")[1:]:
            tds = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
            if len(tds) < 10:
                continue
            raw_nm = tds[0]
            clean_nm = re.sub(r"\s+(IPO|NSE|BSE|SME).*$", "", raw_nm, flags=re.I).strip()
            k = norm_ipo_key(clean_nm)
            if not k:
                continue
            anchor_txt = tds[11] if len(tds) > 11 else ""
            rating_raw = tds[1] if len(tds) > 1 else ""
            rating_score = rating_raw.count("🔥")
            out[k] = {
                "name": clean_nm,
                "rating_score": rating_score if rating_score > 0 else None,
                "sub_total": _parse_sub(tds[2]),
                "price": _parse_money(tds[3]),
                "issue_size_cr": _parse_money(tds[4]),
                "lot_size": int(_parse_money(tds[5]) or 0) or None,
                "open_date": tds[6],
                "close_date": tds[7],
                "allotment_date": tds[8],
                "listing_date": tds[9],
                "updated_on": tds[10] if len(tds) > 10 else "",
                "anchor": ("✅" in anchor_txt or "yes" in anchor_txt.lower()) if anchor_txt else None,
            }
    except Exception:
        pass
    return out


def _fetch_groww_ipo_lists() -> dict:
    try:
        r = _SESSION.get("https://groww.in/ipo", headers=_HEADERS, timeout=10)
        if r.status_code != 200:
            return {}
        m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
        if not m:
            return {}
        pp = json.loads(m.group(1)).get("props", {}).get("pageProps", {})
        return {
            "open": pp.get("openDataList") or [],
            "upcoming": pp.get("upcomingDataList") or [],
            "closed": pp.get("closedDataList") or [],
        }
    except Exception:
        return {}


def _match_fuzzy(target_key: str, pool: Dict[str, dict]) -> Optional[dict]:
    if not target_key:
        return None
    if target_key in pool:
        return pool[target_key]
    t_tokens = set(target_key.split())
    best, best_score = None, 0.0
    for k, v in pool.items():
        if target_key in k or k in target_key:
            return v
        kt = set(k.split())
        if not t_tokens or not kt:
            continue
        ov = len(t_tokens & kt) / max(len(t_tokens), len(kt))
        if ov > best_score and ov >= 0.65:
            best_score = ov
            best = v
    return best


def get_ipo_dashboard(force_refresh: bool = False) -> dict:
    """Return merged Open, Upcoming, Closed & Recently Listed Indian IPOs with live GMP."""
    now = time.time()
    if not force_refresh and _LIST_MEM["data"] and (now - _LIST_MEM["ts"]) < _LIST_TTL:
        return _LIST_MEM["data"]

    IPO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    disk_path = IPO_CACHE_DIR / "ipo_dashboard.json"
    if not force_refresh and disk_path.exists():
        try:
            cached = json.loads(disk_path.read_text(encoding="utf-8"))
            if (now - cached.get("_ts", 0)) < _LIST_TTL and cached.get("counts"):
                _LIST_MEM["ts"] = cached["_ts"]
                _LIST_MEM["data"] = cached
                return cached
        except Exception:
            pass

    with ThreadPoolExecutor(max_workers=4) as pool:
        fg = pool.submit(_fetch_groww_ipo_lists)
        fm = pool.submit(_fetch_ipomaster_gmp)
        fn = pool.submit(_fetch_nse_current_ipos)
        fi = pool.submit(_fetch_investorgain_meta)
        groww_lists = fg.result() or {}
        gmp_map = fm.result() or {}
        nse_map = fn.result() or {}
        ig_map = fi.result() or {}

    seen_keys = set()

    def _build_row(item: dict, bucket: str) -> dict:
        name = str(item.get("companyName") or item.get("name") or "").strip()
        k = norm_ipo_key(name)
        seen_keys.add(k)
        gm = _match_fuzzy(k, gmp_map) or {}
        ns = _match_fuzzy(k, nse_map) or {}
        ig = _match_fuzzy(k, ig_map) or {}

        is_sme = bool(item.get("isSme")) or bool(gm.get("is_sme"))
        issue_price = _f(item.get("issuePrice")) or gm.get("price") or ig.get("price")
        listing_price = _f(item.get("listingPrice"))
        is_listed = bool(item.get("isListed")) or (listing_price is not None and listing_price > 0)
        listing_gain_pct = (
            round(((listing_price - issue_price) / issue_price) * 100.0, 2)
            if (listing_price and issue_price and issue_price > 0)
            else None
        )
        sub_total = (
            ns.get("sub_consolidated")
            or _f(item.get("overallSubscription"))
            or gm.get("sub_total")
            or ig.get("sub_total")
            or ns.get("sub_nse")
        )
        if sub_total is not None:
            sub_total = round(float(sub_total), 2)
        gmp_rs = gm.get("gmp_rs")
        gmp_pct = gm.get("gmp_pct")
        if gmp_pct is None and gmp_rs is not None and issue_price and issue_price > 0:
            gmp_pct = round((gmp_rs / issue_price) * 100.0, 2)
        est_list = gm.get("est_listing_price")
        if est_list is None and gmp_rs is not None and issue_price:
            est_list = round(issue_price + gmp_rs, 2)
        lot_size = ig.get("lot_size")
        min_inv = round(lot_size * issue_price, 0) if (lot_size and issue_price) else None
        gain_per_lot = gm.get("gain_per_lot")
        if gain_per_lot is None and gmp_rs is not None and lot_size:
            gain_per_lot = round(gmp_rs * lot_size, 0)
        gmp_accuracy_diff = (
            round(listing_gain_pct - gmp_pct, 2)
            if (listing_gain_pct is not None and gmp_pct is not None)
            else None
        )

        final_bucket = bucket
        if bucket == "closed" and is_listed:
            final_bucket = "listed"

        ev = score_ipo(
            gmp_pct=gmp_pct,
            sub_total=sub_total,
            anchor=ig.get("anchor"),
            is_sme=is_sme,
            status=final_bucket.title(),
        )
        return {
            "symbol": str(item.get("symbol") or ns.get("symbol") or ""),
            "search_id": str(item.get("searchId") or ""),
            "name": name,
            "segment": "SME" if is_sme else "Mainboard",
            "status": final_bucket.title(),
            "issue_price": issue_price,
            "price_band": ns.get("issue_price_band") or (f"₹{issue_price:,.0f}" if issue_price else "TBA"),
            "issue_size_cr": gm.get("issue_size_cr") or ig.get("issue_size_cr"),
            "issue_type": ns.get("issue_type") or "",
            "lot_size": lot_size,
            "min_investment": min_inv,
            "gmp_rs": gmp_rs,
            "gmp_pct": gmp_pct,
            "est_listing_price": est_list,
            "gain_per_lot": gain_per_lot,
            "gmp_accuracy_diff": gmp_accuracy_diff,
            "rating_score": ig.get("rating_score"),
            "gmp_history_url": gm.get("gmp_history_url") or "",
            "sub_total": sub_total,
            "anchor": ig.get("anchor"),
            "open_date": str(item.get("openingDate") or ns.get("start_date") or ig.get("open_date") or "TBA"),
            "close_date": str(item.get("closingDate") or ns.get("end_date") or ig.get("close_date") or "TBA"),
            "allotment_date": str(item.get("allotmentDate") or ig.get("allotment_date") or "TBA"),
            "listing_date": str(ig.get("listing_date") or "TBA"),
            "listing_price": listing_price,
            "listing_gain_pct": listing_gain_pct,
            "is_listed": is_listed,
            "rta_link": str(item.get("rtaLink") or ""),
            "document_url": str(item.get("documentUrl") or ""),
            "updated_on": str(ig.get("updated_on") or ""),
            "score": ev["score"],
            "verdict": ev["verdict"],
            "tag": ev["tag"],
            "reasons": ev["reasons"],
        }

    open_rows = [_build_row(x, "open") for x in (groww_lists.get("open") or [])]
    upcoming_rows = [_build_row(x, "upcoming") for x in (groww_lists.get("upcoming") or [])]
    closed_all = [_build_row(x, "closed") for x in (groww_lists.get("closed") or [])]
    closed_rows = [r for r in closed_all if not r["is_listed"]]
    listed_rows = [r for r in closed_all if r["is_listed"]]

    # Also include any active NSE / GMP rows that Groww hasn't moved yet
    for k, gm in gmp_map.items():
        if k in seen_keys:
            continue
        ns = _match_fuzzy(k, nse_map) or {}
        ig = _match_fuzzy(k, ig_map) or {}
        if ns:
            bkt = "open"
        else:
            bkt = "closed"
        ev = score_ipo(gm.get("gmp_pct"), gm.get("sub_total"), ig.get("anchor"), bool(gm.get("is_sme")), bkt.title())
        row = {
            "symbol": ns.get("symbol") or "",
            "search_id": "",
            "name": gm["name"],
            "segment": "SME" if gm.get("is_sme") else "Mainboard",
            "status": bkt.title(),
            "issue_price": gm.get("price"),
            "price_band": ns.get("issue_price_band") or (f"₹{gm['price']:,.0f}" if gm.get("price") else "TBA"),
            "issue_size_cr": gm.get("issue_size_cr") or ig.get("issue_size_cr"),
            "issue_type": ns.get("issue_type") or "",
            "lot_size": ig.get("lot_size"),
            "min_investment": round(ig["lot_size"] * gm["price"], 0) if (ig.get("lot_size") and gm.get("price")) else None,
            "gmp_rs": gm.get("gmp_rs"),
            "gmp_pct": gm.get("gmp_pct"),
            "est_listing_price": gm.get("est_listing_price"),
            "gain_per_lot": gm.get("gain_per_lot"),
            "gmp_accuracy_diff": None,
            "rating_score": ig.get("rating_score"),
            "gmp_history_url": gm.get("gmp_history_url") or "",
            "sub_total": gm.get("sub_total"),
            "anchor": ig.get("anchor"),
            "open_date": ns.get("start_date") or ig.get("open_date") or gm.get("dates") or "TBA",
            "close_date": ns.get("end_date") or ig.get("close_date") or "TBA",
            "allotment_date": ig.get("allotment_date") or "TBA",
            "listing_date": ig.get("listing_date") or "TBA",
            "listing_price": None,
            "listing_gain_pct": None,
            "is_listed": False,
            "rta_link": "",
            "document_url": "",
            "updated_on": ig.get("updated_on") or "",
            "score": ev["score"],
            "verdict": ev["verdict"],
            "tag": ev["tag"],
            "reasons": ev["reasons"],
        }
        (open_rows if bkt == "open" else closed_rows).append(row)

    # Sort open & closed by GMP % desc then subscription desc
    open_rows.sort(key=lambda r: (r["gmp_pct"] if r["gmp_pct"] is not None else -999, r["sub_total"] or 0), reverse=True)
    closed_rows.sort(key=lambda r: (r["gmp_pct"] if r["gmp_pct"] is not None else -999, r["sub_total"] or 0), reverse=True)

    # Full unified Live GMP Tracker (Open + Closed + Listed + Upcoming with live GMP quoted)
    _status_rank = {"Open": 0, "Closed": 1, "Upcoming": 2, "Listed": 3}
    gmp_tracker = [r for r in (open_rows + closed_rows + upcoming_rows + listed_rows) if r.get("gmp_rs") is not None]
    gmp_tracker.sort(
        key=lambda r: (_status_rank.get(r["status"], 4), -(r["gmp_pct"] if r["gmp_pct"] is not None else -999), -(r["sub_total"] or 0))
    )
    active_with_gmp = [r for r in (open_rows + closed_rows) if r.get("gmp_pct") is not None]
    hot_gmp = max(active_with_gmp or gmp_tracker, key=lambda r: r["gmp_pct"] if r.get("gmp_pct") is not None else -999, default=None)

    payload = {
        "_ts": now,
        "counts": {
            "open": len(open_rows),
            "upcoming": len(upcoming_rows),
            "closed": len(closed_rows),
            "listed": len(listed_rows),
            "with_gmp": len(gmp_tracker),
            "active_gmp": len(active_with_gmp),
        },
        "hot_gmp": hot_gmp,
        "gmp_tracker": gmp_tracker,
        "open": open_rows,
        "upcoming": upcoming_rows,
        "closed": closed_rows[:50],
        "listed": listed_rows[:60],
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _LIST_MEM["ts"] = now
    _LIST_MEM["data"] = payload
    try:
        disk_path.write_text(json.dumps(payload), encoding="utf-8")
    except Exception:
        pass
    return payload


def get_ipo_detail(search_id: str) -> dict:
    """Deep investor-level breakdown for any IPO (3Y Financials, QIB/NII/Retail sub, Pros/Cons, DRHP, RTA)."""
    sid = (search_id or "").strip()
    if not sid:
        raise ValueError("Missing IPO identifier.")
    now = time.time()
    hit = _DETAIL_MEM.get(sid)
    if hit and (now - hit["_ts"]) < _DETAIL_TTL:
        return hit["data"]

    r = _SESSION.get(f"https://groww.in/ipo/{sid}", headers=_HEADERS, timeout=10)
    if r.status_code != 200:
        raise RuntimeError(f"Could not fetch details for {sid}.")
    m = re.search(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', r.text, re.S)
    if not m:
        raise RuntimeError("IPO detail payload unavailable.")
    ipo = json.loads(m.group(1)).get("props", {}).get("pageProps", {}).get("ipoData") or {}
    if not ipo:
        raise RuntimeError("IPO detail not found.")

    about_obj = ipo.get("aboutCompany") or {}
    lot = ipo.get("lotSize")
    max_p = _f(ipo.get("maxPrice")) or _f(ipo.get("issuePrice"))
    min_p = _f(ipo.get("minPrice"))
    issue_sz_raw = _f(ipo.get("issueSize"))
    issue_sz_cr = round(issue_sz_raw / 1e7, 2) if (issue_sz_raw and issue_sz_raw > 1e5) else issue_sz_raw

    subs = []
    for s in (ipo.get("subscriptionRates") or []):
        subs.append(
            {
                "category": str(s.get("category") or ""),
                "name": str(s.get("categoryName") or s.get("category") or ""),
                "rate": round(float(s.get("subscriptionRate") or 0.0), 2),
            }
        )

    financials = []
    for fobj in (ipo.get("financials") or []):
        financials.append(
            {
                "title": str(fobj.get("title") or ""),
                "yearly": fobj.get("yearly") or {},
            }
        )

    detail = {
        "search_id": sid,
        "symbol": str(ipo.get("symbol") or ""),
        "name": str(ipo.get("companyName") or sid),
        "sector": str(ipo.get("sector") or "—"),
        "is_sme": bool(ipo.get("isSme")),
        "status": str(ipo.get("status") or ""),
        "issue_type": str(ipo.get("issueType") or ""),
        "face_value": _f(ipo.get("faceValue")),
        "min_price": min_p,
        "max_price": max_p,
        "issue_price": _f(ipo.get("issuePrice")) or max_p,
        "lot_size": lot,
        "min_investment": round(lot * max_p, 0) if (lot and max_p) else None,
        "issue_size_cr": issue_sz_cr,
        "start_date": str(ipo.get("startDate") or "TBA"),
        "end_date": str(ipo.get("endDate") or "TBA"),
        "allotment_date": str(ipo.get("allotmentDate") or "TBA")[:10],
        "listing_date": str(ipo.get("listingDate") or "TBA")[:10],
        "year_founded": str(about_obj.get("yearFounded") or "—"),
        "managing_director": str(about_obj.get("managingDirector") or "—"),
        "about": str(about_obj.get("aboutCompany") or ""),
        "pros": list(ipo.get("pros") or [])[:8],
        "cons": list(ipo.get("cons") or [])[:8],
        "subscriptions": subs,
        "financials": financials,
        "registrar": str((ipo.get("registrar") or {}).get("name") or "") if isinstance(ipo.get("registrar"), dict) else str(ipo.get("registrar") or ""),
        "rta_link": str(ipo.get("rtaLink") or ""),
        "document_url": str(ipo.get("documentUrl") or ""),
        "isin": str(ipo.get("isin") or ""),
        "listing": ipo.get("listing") or {},
    }
    _DETAIL_MEM[sid] = {"_ts": now, "data": detail}
    return detail


_HIST_MEM: Dict[str, Dict[str, Any]] = {}


def get_ipo_gmp_history(gmp_url: str = "", search_id: str = "", name: str = "") -> dict:
    """Fetch real day-by-day historical GMP trend for a single IPO."""
    url = (gmp_url or "").strip()
    if not url:
        if search_id:
            url = f"https://ipomaster.net/ipo/{search_id.strip('/')}/gmp"
        elif name:
            slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
            if not slug.endswith("-ipo"):
                slug = f"{slug}-ipo"
            url = f"https://ipomaster.net/ipo/{slug}/gmp"
    if not url.startswith("https://ipomaster.net/ipo/"):
        return {"url": "", "points": []}

    now = time.time()
    hit = _HIST_MEM.get(url)
    if hit and (now - hit["_ts"]) < _DETAIL_TTL:
        return hit["data"]

    points: List[dict] = []
    try:
        r = _SESSION.get(url, headers=_HEADERS, timeout=9)
        if r.status_code == 200:
            soup = BeautifulSoup(r.text, "lxml")
            for tbl in soup.find_all("table"):
                hdr = " ".join(c.get_text(" ", strip=True).lower() for c in tbl.find_all("tr")[0].find_all(["th", "td"]))
                if "date" not in hdr or "gmp" not in hdr:
                    continue
                for tr in tbl.find_all("tr")[1:]:
                    tds = [c.get_text(" ", strip=True) for c in tr.find_all(["th", "td"])]
                    if len(tds) < 4:
                        continue
                    dt = re.sub(r"\s*\(latest\)\s*", "", tds[0], flags=re.I).strip()
                    gmp_rs = _parse_money(tds[1])
                    if "−" in tds[1] or tds[1].strip().startswith("-"):
                        gmp_rs = -abs(gmp_rs) if gmp_rs is not None else None
                    chg_txt = tds[2]
                    chg_rs = _parse_money(chg_txt)
                    if "−" in chg_txt or chg_txt.strip().startswith("-"):
                        chg_rs = -abs(chg_rs) if chg_rs is not None else None
                    gmp_pct = _parse_money(tds[3])
                    if "−" in tds[3] or tds[3].strip().startswith("-"):
                        gmp_pct = -abs(gmp_pct) if gmp_pct is not None else None
                    est_list = _parse_money(tds[4]) if len(tds) > 4 else None
                    if gmp_rs is not None:
                        points.append(
                            {
                                "date": dt,
                                "gmp_rs": gmp_rs,
                                "change_rs": chg_rs if chg_rs is not None else 0.0,
                                "gmp_pct": gmp_pct,
                                "est_listing": est_list,
                            }
                        )
                if points:
                    break
    except Exception:
        pass

    # Return chronologically oldest -> latest for smooth left-to-right chart rendering
    points.reverse()
    payload = {"url": url, "count": len(points), "points": points}
    _HIST_MEM[url] = {"_ts": now, "data": payload}
    return payload
