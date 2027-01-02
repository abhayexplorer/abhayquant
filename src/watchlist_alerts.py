"""Watchlist Enrichment & Smart Alert Engine.

Pure fundamental, valuation & price-action alerts — zero algo/CPR clutter.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from typing import Callable, Dict, List, Optional

from src.fundamentals import get_stock_fundamentals
from src.portfolio_xray import normalize_holding_symbol


def _default_fetch(symbol: str) -> dict:
    try:
        return get_stock_fundamentals(symbol, use_screener=False, force_refresh=False) or {}
    except Exception:
        return {}


def evaluate_watchlist_alerts(
    items: List[dict],
    fetcher: Optional[Callable[[str], dict]] = None,
) -> dict:
    fn = fetcher or _default_fetch
    cleaned: List[dict] = []
    for it in items or []:
        sym = normalize_holding_symbol(it.get("symbol") or "")
        if not sym:
            continue
        cleaned.append({
            "symbol": sym,
            "buy_below": it.get("buy_below"),
            "sell_above": it.get("sell_above"),
            "note": str(it.get("note") or "")[:120],
        })

    if not cleaned:
        return {"rows": [], "alerts": [], "summary": {"total": 0, "triggered": 0, "undervalued": 0}}

    syms = [x["symbol"] for x in cleaned]
    with ThreadPoolExecutor(max_workers=min(6, max(1, len(syms)))) as pool:
        fetched = list(pool.map(fn, syms))

    rows: List[dict] = []
    alerts: List[dict] = []
    undervalued_cnt = 0

    for cfg, d in zip(cleaned, fetched):
        sym = cfg["symbol"]
        f = (d or {}).get("fundamentals") or {}
        v = (d or {}).get("valuation") or {}
        price = f.get("price")
        chg = f.get("day_change_pct")
        lo52 = f.get("low_52w")
        hi52 = f.get("high_52w")
        fv = v.get("median_fair_value") or v.get("composite_fair_value")
        up_pct = v.get("upside_downside_pct")
        tgt = f.get("analyst_target")
        cur = (d or {}).get("currency") or "INR"
        name = (d or {}).get("name") or sym

        pos_52w = None
        if price is not None and lo52 is not None and hi52 is not None and hi52 > lo52:
            pos_52w = round(((float(price) - float(lo52)) / (float(hi52) - float(lo52))) * 100.0, 1)

        if up_pct is not None and float(up_pct) >= 15.0:
            undervalued_cnt += 1

        row_alerts: List[dict] = []
        if price is not None:
            p = float(price)
            bb = cfg.get("buy_below")
            sa = cfg.get("sell_above")
            if bb not in (None, "") and float(bb) > 0 and p <= float(bb):
                al = {"symbol": sym, "severity": "BUY", "rule": f"Price <= {float(bb):,.2f}", "detail": f"{name} hit your target buy price ({p:,.2f})."}
                row_alerts.append(al); alerts.append(al)
            if sa not in (None, "") and float(sa) > 0 and p >= float(sa):
                al = {"symbol": sym, "severity": "SELL", "rule": f"Price >= {float(sa):,.2f}", "detail": f"{name} reached your target sell price ({p:,.2f})."}
                row_alerts.append(al); alerts.append(al)
        if up_pct is not None and float(up_pct) >= 20.0:
            al = {"symbol": sym, "severity": "BUY", "rule": "Deep Value Zone (+20%+)", "detail": f"Trades {float(up_pct):.1f}% below median fair value."}
            row_alerts.append(al); alerts.append(al)
        if pos_52w is not None and pos_52w <= 12.0:
            al = {"symbol": sym, "severity": "WATCH", "rule": "Near 52W Low", "detail": f"Trading near bottom {pos_52w:.0f}% of 52-week range."}
            row_alerts.append(al); alerts.append(al)
        if pos_52w is not None and pos_52w >= 95.0:
            al = {"symbol": sym, "severity": "WATCH", "rule": "Near 52W High", "detail": f"Trading at top {pos_52w:.0f}% of 52-week range."}
            row_alerts.append(al); alerts.append(al)
        if chg is not None and abs(float(chg)) >= 3.0:
            al = {"symbol": sym, "severity": "MOVE", "rule": f"Sharp Move ({float(chg):+.2f}%)", "detail": f"Unusual single-day move of {float(chg):+.2f}%."}
            row_alerts.append(al); alerts.append(al)

        rows.append({
            "symbol": sym,
            "name": name,
            "sector": (d or {}).get("sector") or "—",
            "currency": cur,
            "price": price,
            "day_change_pct": chg,
            "pe": f.get("pe"),
            "fair_value": fv,
            "upside_pct": up_pct,
            "analyst_target": tgt,
            "pos_52w": pos_52w,
            "low_52w": lo52,
            "high_52w": hi52,
            "quality_score": v.get("quality_score"),
            "verdict": v.get("verdict") or "—",
            "buy_below": cfg.get("buy_below"),
            "sell_above": cfg.get("sell_above"),
            "note": cfg.get("note"),
            "triggered_count": len(row_alerts),
            "alerts": row_alerts,
        })

    return {
        "rows": rows,
        "alerts": alerts,
        "summary": {
            "total": len(rows),
            "triggered": len(alerts),
            "undervalued": undervalued_cnt,
        },
    }
