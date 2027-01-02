"""Portfolio X-Ray, Overlap Analyzer & FY Tax-Loss Harvesting Engine.

Pure fundamental portfolio diagnostics — zero algo/CPR dependencies.
Supports manual holdings, Zerodha/Groww CSV import, sector concentration,
expense-ratio drag estimation, LTCG ₹1.25L tax-free harvesting, and quality flags.
"""

from __future__ import annotations

import csv
import io
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, List, Optional

from src.fundamentals import get_stock_fundamentals
from src.indian_stocks import resolve_symbol_alias


SECTOR_ETFS = {
    "BANKBEES.NS": "Banking & Financials",
    "PSUBNKBEES.NS": "Banking & Financials",
    "ITBEES.NS": "Information Technology",
    "PHARMABEES.NS": "Healthcare & Pharma",
    "AUTOBEES.NS": "Automobile",
    "NIFTYBEES.NS": "Broad Market Index",
    "JUNIORBEES.NS": "Broad Market Index",
    "GOLDBEES.NS": "Gold / Commodities",
    "SILVERBEES.NS": "Silver / Commodities",
    "MON100.NS": "US Tech Index",
}

US_KNOWN = {
    "NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "GOOG", "META", "TSLA",
    "AVGO", "AMD", "NFLX", "JPM", "LLY", "ORCL", "CRM", "COST", "V", "MA",
    "WMT", "BRK-B", "SPY", "QQQ", "VOO",
}


def normalize_holding_symbol(raw: str) -> str:
    s = (raw or "").strip().upper()
    s = re.sub(r"\s+", "", s)
    if not s:
        return ""
    if s in US_KNOWN:
        return s
    try:
        resolved = resolve_symbol_alias(s)
        if resolved:
            s = resolved.upper()
    except Exception:
        pass
    if not (s.endswith(".NS") or s.endswith(".BO") or s.startswith("^") or "-" in s or "=" in s):
        if s in US_KNOWN:
            return s
        return f"{s}.NS"
    return s


def parse_portfolio_csv(csv_text: str) -> List[dict]:
    """Parse Zerodha Console, Groww, or generic `symbol,qty,avg_price` CSV text."""
    text = (csv_text or "").strip()
    if not text:
        return []
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return []

    def _pick(row: dict, keys: tuple) -> str:
        low_map = {str(k or "").strip().lower(): str(v or "").strip() for k, v in row.items()}
        for k in keys:
            if k in low_map and low_map[k] != "":
                return low_map[k]
        return ""

    holdings: List[dict] = []
    for row in reader:
        sym = _pick(row, ("instrument", "symbol", "ticker", "stock", "stock symbol", "trading symbol", "code"))
        qty_s = _pick(row, ("qty.", "qty", "quantity", "quantity available", "units", "shares"))
        avg_s = _pick(row, ("avg. cost", "avg cost", "avg_price", "average price", "buy price", "cost price", "avg price"))
        if not sym:
            continue
        def _clean_num(val: str) -> float:
            s = str(val or "").replace("INR", "").replace("Rs.", "").replace("Rs", "").replace("₹", "").replace("$", "").replace(",", "").strip()
            s = re.sub(r"\s+", "", s)
            try:
                return float(s)
            except Exception:
                return 0.0

        qty = _clean_num(qty_s)
        avg_price = _clean_num(avg_s)
        if qty <= 0:
            continue
        plan_s = _pick(row, ("plan", "type")).lower()
        holdings.append({
            "symbol": normalize_holding_symbol(sym),
            "qty": qty,
            "avg_price": avg_price,
            "plan": "regular" if "regular" in plan_s else "direct",
        })
    return holdings


def _canonical_sector(raw: str) -> str:
    s = (raw or "").strip()
    low = s.lower()
    if any(k in low for k in ("bank", "financ", "nbfc", "insurance", "credit", "capital market")):
        return "Banking & Financials"
    if any(k in low for k in ("technology", "software", "it ", "it-", "computer", "semiconductor")) or low == "it":
        return "Information Technology"
    if any(k in low for k in ("oil", "gas", "petroleum", "energy", "refin")):
        return "Energy & Oil/Gas"
    if any(k in low for k in ("consumer defensive", "fmcg", "staple", "food", "beverage", "tobacco")):
        return "FMCG & Consumer"
    if any(k in low for k in ("auto", "vehicle", "tyre")):
        return "Automobile"
    if any(k in low for k in ("pharma", "health", "hospital", "biotech")):
        return "Healthcare & Pharma"
    if any(k in low for k in ("metal", "steel", "alumin", "mining")):
        return "Metals & Mining"
    if any(k in low for k in ("gold", "silver", "commodit")):
        return "Gold / Commodities"
    return s or "Other / Unclassified"


def _default_fetch(symbol: str) -> dict:
    try:
        return get_stock_fundamentals(symbol, use_screener=False, force_refresh=False) or {}
    except Exception:
        return {}


def analyze_portfolio_xray(
    holdings: List[dict],
    fetcher: Optional[Callable[[str], dict]] = None,
) -> dict:
    """Compute comprehensive Portfolio X-Ray, Overlap, Fee Drag & Tax-Loss Harvesting."""
    fn = fetcher or _default_fetch

    # Clean & merge duplicate tickers cleanly (flag duplicate input lines as overlap!)
    raw_seen: Dict[str, int] = {}
    cleaned: List[dict] = []
    for h in holdings or []:
        raw_sym = str(h.get("symbol") or "").strip()
        is_mf = str(h.get("asset_type") or "").lower() == "mf" or raw_sym.upper().startswith("INF")
        sym = raw_sym.upper() if is_mf else normalize_holding_symbol(raw_sym)
        qty = float(h.get("qty") or 0)
        avg = float(h.get("avg_price") or 0)
        plan = str(h.get("plan") or "direct").lower()
        if not sym or qty <= 0:
            continue
        raw_seen[sym] = raw_seen.get(sym, 0) + 1
        rec = {
            "symbol": sym,
            "qty": qty,
            "avg_price": max(0.0, avg),
            "plan": plan,
            "asset_type": "mf" if is_mf else "equity",
            "name": h.get("name") or "",
            "sector": h.get("sector") or "",
            "price": float(h.get("price") or 0),
            "cost_value": float(h.get("cost_value") or 0),
            "market_value": float(h.get("market_value") or 0),
            "isin": h.get("isin") or "",
            "registrar": h.get("registrar") or "",
            "advisor": h.get("advisor") or "",
            "nav_date": h.get("nav_date") or "",
            "folio_no": h.get("folio_no") or "",
        }
        cleaned.append(rec)

    if not cleaned:
        return {"error": "No valid holdings provided.", "holdings": [], "summary": {}}

    # Merge same ticker quantities using weighted average cost AND SUM cost_value / market_value for multi-folio CAS MFs!
    merged: Dict[str, dict] = {}
    for item in cleaned:
        s = item["symbol"]
        if s not in merged:
            d_item = dict(item)
            d_item["folios"] = [item.get("folio_no")] if item.get("folio_no") else []
            merged[s] = d_item
        else:
            prev = merged[s]
            tot_q = prev["qty"] + item["qty"]
            if item.get("asset_type") == "mf" or prev.get("asset_type") == "mf":
                prev_cost = prev["cost_value"] if prev["cost_value"] > 0 else (prev["qty"] * prev["avg_price"])
                add_cost = item["cost_value"] if item["cost_value"] > 0 else (item["qty"] * item["avg_price"])
                prev_mkt = prev["market_value"] if prev["market_value"] > 0 else (prev["qty"] * (prev["price"] or prev["avg_price"]))
                add_mkt = item["market_value"] if item["market_value"] > 0 else (item["qty"] * (item["price"] or item["avg_price"]))
                prev["cost_value"] = prev_cost + add_cost
                prev["market_value"] = prev_mkt + add_mkt
                prev["qty"] = tot_q
                prev["avg_price"] = (prev["cost_value"] / tot_q) if tot_q > 0 else 0.0
                prev["price"] = (prev["market_value"] / tot_q) if tot_q > 0 else prev["price"]
                if item.get("folio_no"):
                    prev["folios"].append(item["folio_no"])
            else:
                w_avg = ((prev["qty"] * prev["avg_price"]) + (item["qty"] * item["avg_price"])) / tot_q if tot_q > 0 else 0.0
                prev["qty"] = tot_q
                prev["avg_price"] = w_avg
            if item["plan"] == "regular":
                prev["plan"] = "regular"

    # Fetch fundamentals ONLY for equity/ETF rows (CAS Mutual Funds already carry exact NAV & value!)
    eq_syms = [s for s, it in merged.items() if it.get("asset_type") != "mf"]
    if eq_syms:
        with ThreadPoolExecutor(max_workers=min(6, max(1, len(eq_syms)))) as pool:
            fetched_list = list(pool.map(fn, eq_syms))
        meta_map = dict(zip(eq_syms, fetched_list))
    else:
        meta_map = {}

    rows: List[dict] = []
    total_cost = 0.0
    total_value = 0.0
    total_ltcg_gain = 0.0
    total_loss = 0.0
    regular_value = 0.0
    sector_totals: Dict[str, float] = {}
    duplicate_warnings: List[str] = []

    for sym, cnt in raw_seen.items():
        if cnt > 1:
            duplicate_warnings.append(f"Duplicate entry detected for {sym} ({cnt} lines) — automatically merged.")

    for sym, item in merged.items():
        if item.get("asset_type") == "mf":
            qty = item["qty"]
            price = item["price"] if item["price"] > 0 else (item["market_value"] / qty if qty > 0 else item["avg_price"])
            avg = item["avg_price"] if item["avg_price"] > 0 else (item["cost_value"] / qty if qty > 0 else price)
            cost = item["cost_value"] if item["cost_value"] > 0 else qty * avg
            val = item["market_value"] if item["market_value"] > 0 else qty * price
            pnl = val - cost
            pnl_pct = ((val / cost) - 1.0) * 100.0 if cost > 0 else 0.0
            sector = item.get("sector") or "Mutual Funds (Other)"
            currency = "INR"
            name_out = item.get("name") or sym
            f = {}
            v = {}
            total_cost += cost
            total_value += val
            sector_totals[sector] = sector_totals.get(sector, 0.0) + val
            if item["plan"] == "regular":
                regular_value += val
            if pnl > 0:
                total_ltcg_gain += pnl
            elif pnl < 0:
                total_loss += abs(pnl)
            flags = []
            if item["plan"] == "regular":
                flags.append("Regular Plan Fee Drag")
            if pnl_pct <= -20.0:
                flags.append("Steep Loss (-20%+)")
            rows.append({
                "symbol": sym,
                "name": name_out,
                "sector": sector,
                "asset_type": "mf",
                "isin": item.get("isin") or sym,
                "registrar": item.get("registrar") or "CAMS",
                "advisor": item.get("advisor") or "",
                "nav_date": item.get("nav_date") or "",
                "currency": currency,
                "qty": round(qty, 3),
                "avg_price": round(avg, 2),
                "price": round(price, 2),
                "cost": round(cost, 2),
                "value": round(val, 2),
                "pnl": round(pnl, 2),
                "pnl_pct": round(pnl_pct, 2),
                "pe": None,
                "roe_pct": None,
                "debt_to_equity": None,
                "fair_value": None,
                "upside_pct": None,
                "quality_score": 78 if item["plan"] == "direct" else 62,
                "plan": item["plan"],
                "flags": flags,
            })
            continue

        d = meta_map.get(sym) or {}
        f = d.get("fundamentals") or {}
        v = d.get("valuation") or {}
        price = float(f.get("price") or item["avg_price"] or 0.0)
        avg = item["avg_price"] if item["avg_price"] > 0 else price
        qty = item["qty"]
        cost = qty * avg
        val = qty * price
        pnl = val - cost
        pnl_pct = ((val / cost) - 1.0) * 100.0 if cost > 0 else 0.0
        sector = _canonical_sector(SECTOR_ETFS.get(sym) or d.get("sector") or "Other / Unclassified")

        currency = d.get("currency") or ("USD" if sym in US_KNOWN else "INR")
        total_cost += cost
        total_value += val
        sector_totals[sector] = sector_totals.get(sector, 0.0) + val
        if item["plan"] == "regular":
            regular_value += val
        if pnl > 0:
            total_ltcg_gain += pnl
        elif pnl < 0:
            total_loss += abs(pnl)

        flags: List[str] = []
        de = f.get("debt_to_equity")
        roe = f.get("roe_pct")
        up_pct = v.get("upside_downside_pct")
        if de is not None and float(de) > 1.5 and "bank" not in sector.lower() and "financ" not in sector.lower():
            flags.append(f"High Debt (D/E {float(de):.2f}x)")
        if roe is not None and float(roe) < 8.0 and sym not in SECTOR_ETFS:
            flags.append(f"Low ROE ({float(roe):.1f}%)")
        if up_pct is not None and float(up_pct) <= -20.0:
            flags.append("Rich Valuation (Overvalued)")
        if pnl_pct <= -20.0:
            flags.append("Steep Loss (-20%+)")
        if item["plan"] == "regular":
            flags.append("Regular Plan Fee Drag")

        rows.append({
            "symbol": sym,
            "name": d.get("name") or sym,
            "sector": sector,
            "asset_type": "equity",
            "currency": currency,
            "qty": round(qty, 4),
            "avg_price": round(avg, 2),
            "price": round(price, 2),
            "cost": round(cost, 2),
            "value": round(val, 2),
            "pnl": round(pnl, 2),
            "pnl_pct": round(pnl_pct, 2),
            "pe": f.get("pe"),
            "roe_pct": roe,
            "debt_to_equity": de,
            "fair_value": v.get("median_fair_value") or v.get("composite_fair_value"),
            "upside_pct": up_pct,
            "quality_score": v.get("quality_score"),
            "plan": item["plan"],
            "flags": flags,
        })

    # Add weights & sort by value descending
    rows.sort(key=lambda r: r["value"], reverse=True)
    for r in rows:
        r["weight_pct"] = round((r["value"] / total_value) * 100.0, 2) if total_value > 0 else 0.0

    # Sector breakdown & HHI concentration
    sectors = []
    hhi = 0.0
    for sec_name, sec_val in sorted(sector_totals.items(), key=lambda kv: kv[1], reverse=True):
        wt = (sec_val / total_value) * 100.0 if total_value > 0 else 0.0
        hhi += (wt / 100.0) ** 2
        sectors.append({"sector": sec_name, "value": round(sec_val, 2), "weight_pct": round(wt, 2)})

    # Overlap & concentration checks
    overlap_alerts = list(duplicate_warnings)
    for r in rows:
        if r["weight_pct"] >= 20.0 and len(rows) > 2:
            overlap_alerts.append(f"Single-stock concentration: {r['symbol']} is {r['weight_pct']:.1f}% of your portfolio (>20% limit).")
    for sc in sectors:
        if sc["weight_pct"] >= 35.0 and len(sectors) > 1:
            overlap_alerts.append(f"Sector concentration: {sc['sector']} is {sc['weight_pct']:.1f}% of your portfolio (>35% guideline).")

    # Detect Stock + Same-Sector ETF overlap (e.g. HDFCBANK.NS / SBIN.NS + BANKBEES.NS)
    held_etf_sectors = {r["sector"]: r["symbol"] for r in rows if r["symbol"] in SECTOR_ETFS and "Broad Market" not in r["sector"]}
    for r in rows:
        if r["symbol"] not in SECTOR_ETFS:
            e_sym = held_etf_sectors.get(r["sector"])
            if e_sym:
                overlap_alerts.append(f"Sector overlap: {r['symbol']} overlaps with {e_sym} ({r['sector']}).")

    # Tax-Loss Harvesting & ₹1.25L LTCG Exemption Optimizer (India FY Rules)
    ltcg_exempt = 125000.0
    harvestable_profit = min(total_ltcg_gain, ltcg_exempt)
    tax_saved_ltcg_exempt = harvestable_profit * 0.125
    offsettable_loss = min(total_loss, max(0.0, total_ltcg_gain - ltcg_exempt))
    tax_saved_loss_harvest = offsettable_loss * 0.125

    loss_candidates = [
        {"symbol": r["symbol"], "name": r["name"], "loss": round(abs(r["pnl"]), 2), "pnl_pct": r["pnl_pct"]}
        for r in sorted(rows, key=lambda x: x["pnl"]) if r["pnl"] < -500
    ][:5]
    profit_candidates = [
        {"symbol": r["symbol"], "name": r["name"], "gain": round(r["pnl"], 2), "pnl_pct": r["pnl_pct"]}
        for r in sorted(rows, key=lambda x: x["pnl"], reverse=True) if r["pnl"] > 1000
    ][:5]

    # 10Y Direct vs Regular Expense Ratio Drag (assume 0.85% p.a. extra fee on regular holdings)
    annual_fee_drag = regular_value * 0.0085
    drag_10y = (regular_value * ((1.12 ** 10) - ((1.12 - 0.0085) ** 10))) if regular_value > 0 else 0.0

    # Weighted Quality Score
    q_num, q_den = 0.0, 0.0
    for r in rows:
        if r.get("quality_score") is not None:
            q_num += float(r["quality_score"]) * r["value"]
            q_den += r["value"]
    avg_quality = round(q_num / q_den, 1) if q_den > 0 else None

    # Portfolio Health Score (0-100)
    score = 78.0
    if hhi > 0.35:
        score -= 16
    elif hhi > 0.25:
        score -= 8
    score -= min(18, len(overlap_alerts) * 4)
    if regular_value > 0 and total_value > 0:
        score -= round((regular_value / total_value) * 14)
    if avg_quality is not None:
        score += (avg_quality - 65) * 0.35
    score = max(15, min(98, round(score)))
    verdict = "STRONG" if score >= 80 else ("BALANCED" if score >= 62 else ("CONCENTRATED" if score >= 45 else "NEEDS REBALANCE"))

    # Plain-English Action Items
    actions: List[str] = []
    if hhi > 0.28 and len(rows) < 6:
        actions.append("Consider diversifying across at least 6–10 quality stocks or a broad index ETF to lower single-stock risk.")
    if overlap_alerts:
        actions.append(overlap_alerts[0])
    if tax_saved_ltcg_exempt > 0:
        actions.append(f"Book up to ₹{round(harvestable_profit):,} in long-term gains before 31 March to lock in ₹{round(tax_saved_ltcg_exempt):,} tax savings under the ₹1.25L LTCG exemption.")
    if loss_candidates and tax_saved_loss_harvest > 0:
        actions.append(f"Tax-loss harvesting: Offsetting ₹{round(offsettable_loss):,} of unrealized losses can save an extra ₹{round(tax_saved_loss_harvest):,} in LTCG tax.")
    if regular_value > 0:
        actions.append(f"Switch ₹{round(regular_value):,} in Regular plans to Direct plans to save ~₹{round(annual_fee_drag):,}/yr (₹{round(drag_10y):,} over 10Y).")
    if not actions:
        actions.append("Portfolio looks cleanly diversified with no major concentration or fee-drag warnings.")

    total_pnl = total_value - total_cost
    total_pnl_pct = ((total_value / total_cost) - 1.0) * 100.0 if total_cost > 0 else 0.0

    return {
        "summary": {
            "holdings_count": len(rows),
            "total_cost": round(total_cost, 2),
            "total_value": round(total_value, 2),
            "total_pnl": round(total_pnl, 2),
            "total_pnl_pct": round(total_pnl_pct, 2),
            "health_score": score,
            "verdict": verdict,
            "avg_quality_score": avg_quality,
            "hhi_concentration": round(hhi, 3),
            "top_sector": sectors[0]["sector"] if sectors else "—",
            "top_sector_pct": sectors[0]["weight_pct"] if sectors else 0.0,
            "overlap_count": len(overlap_alerts),
            "annual_fee_drag": round(annual_fee_drag, 2),
            "fee_drag_10y": round(drag_10y, 2),
        },
        "tax_optimizer": {
            "total_unrealized_gain": round(total_ltcg_gain, 2),
            "total_unrealized_loss": round(total_loss, 2),
            "ltcg_exemption_limit": ltcg_exempt,
            "harvestable_ltcg_profit": round(harvestable_profit, 2),
            "est_tax_saved_ltcg": round(tax_saved_ltcg_exempt, 2),
            "est_tax_saved_loss_harvest": round(tax_saved_loss_harvest, 2),
            "loss_candidates": loss_candidates,
            "profit_candidates": profit_candidates,
        },
        "sectors": sectors,
        "overlap_alerts": overlap_alerts,
        "actions": actions,
        "holdings": rows,
    }
