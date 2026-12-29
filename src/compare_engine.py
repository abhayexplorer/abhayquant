"""Universal Side-by-Side Comparison Engine (Stocks + Mutual Funds + ETFs).

Supports comparing ANY 2–4 assets head-to-head — e.g.:
  - NIFTYBEES (ETF) vs UTI Nifty 50 Index Direct (MF) vs RELIANCE.NS (Stock)
  - GOLDBEES (ETF) vs SILVERBEES (ETF) vs MON100 (ETF)
  - Parag Parikh Flexi Cap (MF) vs HDFC Mid-Cap Opportunities (MF)
Computes aligned ₹10,000 growth curves, trailing CAGRs, risk ratios, fees/valuation,
real Stock/MF/ETF holdings overlap X-ray, Indian tax profile, and head-to-head winners.
"""

from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.data_loader import fetch_ohlcv
from src.etf_analyzer import analyze_etf
from src.fundamentals import get_stock_fundamentals
from src.mutual_funds import analyze_mutual_fund, compute_nav_quant

POPULAR_BATTLES: List[dict] = [
    {
        "title": "Nifty 50 ETF vs Index MF",
        "subtitle": "NIFTYBEES vs UTI Nifty 50 Direct",
        "items": [
            {"kind": "etf", "id": "NIFTYBEES"},
            {"kind": "mf", "id": "120716"},
        ],
    },
    {
        "title": "Gold vs Silver vs Nifty 50",
        "subtitle": "Asset-class battle (3 ETFs)",
        "items": [
            {"kind": "etf", "id": "GOLDBEES"},
            {"kind": "etf", "id": "SILVERBEES"},
            {"kind": "etf", "id": "NIFTYBEES"},
        ],
    },
    {
        "title": "Top 3 Equity Mutual Funds",
        "subtitle": "Flexi Cap vs Mid Cap vs Large Cap",
        "items": [
            {"kind": "mf", "id": "122639"},
            {"kind": "mf", "id": "118989"},
            {"kind": "mf", "id": "120586"},
        ],
    },
    {
        "title": "IT Giants vs IT ETF",
        "subtitle": "TCS vs INFY vs ITBEES",
        "items": [
            {"kind": "stock", "id": "TCS.NS"},
            {"kind": "stock", "id": "INFY.NS"},
            {"kind": "etf", "id": "ITBEES"},
        ],
    },
    {
        "title": "Reliance vs HDFC Bank vs Nifty",
        "subtitle": "Heavyweights vs Index ETF",
        "items": [
            {"kind": "stock", "id": "RELIANCE.NS"},
            {"kind": "stock", "id": "HDFCBANK.NS"},
            {"kind": "etf", "id": "NIFTYBEES"},
        ],
    },
]


def _normalize_stock_series(df: pd.DataFrame) -> List[dict]:
    if df is None or df.empty or "Close" not in df.columns:
        return []
    close = df["Close"].astype(float).dropna()
    # Clean rare unadjusted split drops/jumps on Yahoo NSE series
    pct = close.pct_change()
    jumps = [i for i in range(1, len(close)) if (pct.iloc[i] <= -0.45) or (pct.iloc[i] >= 0.85)]
    if jumps:
        adj = pd.Series(1.0, index=close.index)
        for i in jumps:
            r = float(close.iloc[i] / close.iloc[i - 1])
            if 0.005 <= r <= 0.55 or 1.85 <= r <= 200.0:
                adj.iloc[:i] *= r
        close = close * adj
    step = max(1, len(close) // 600)
    sub = close.iloc[::step]
    if sub.index[-1] != close.index[-1]:
        sub = pd.concat([sub, close.iloc[-1:]])
    return [{"t": str(pd.to_datetime(dt).date()), "v": round(float(v), 4)} for dt, v in sub.items()]


def _stock_tax_note() -> str:
    return "Equity: STCG 20% (<1Y) · LTCG 12.5% (>1Y, ₹1.25L exempt)"


def _fund_tax_note(category: str, name: str) -> str:
    txt = f"{category} {name}".lower()
    if any(k in txt for k in ("gold", "silver", "international", "nasdaq", "fang", "debt", "liquid", "gilt", "bond")):
        if "gold" in txt or "silver" in txt or "international" in txt or "nasdaq" in txt or "fang" in txt:
            return "Non-Equity ETF/MF: Slab (<2Y) · 12.5% LTCG (>2Y, post Budget 2024)"
        return "Debt / Liquid: Taxed at income-tax slab rate"
    return "Equity: STCG 20% (<1Y) · LTCG 12.5% (>1Y, ₹1.25L exempt)"


def _load_one(kind: str, item_id: str) -> dict:
    k = (kind or "").strip().lower()
    raw_id = (item_id or "").strip()
    if k == "mf":
        d = analyze_mutual_fund(raw_id)
        return {
            "key": f"mf:{raw_id}",
            "kind": "MF",
            "id": str(d["scheme_code"]),
            "name": d["name"],
            "subtitle": f"{d.get('sub_category') or d.get('category') or 'Mutual Fund'} · AMFI {d['scheme_code']}",
            "price_label": "NAV",
            "price": d.get("latest_nav"),
            "size_label": "AUM",
            "size_display": f"₹{round(d['aum_cr']):,} Cr" if d.get("aum_cr") else "—",
            "fee_label": "Expense Ratio",
            "fee_value": d.get("expense_ratio"),
            "fee_display": f"{d['expense_ratio']:.2f}%" if d.get("expense_ratio") is not None else "—",
            "liquidity_display": "T+1 / T+2 AMC",
            "premium_pct": None,
            "trailing": d.get("trailing") or {},
            "risk": d.get("risk") or {},
            "rolling_3y": d.get("rolling_3y") or {},
            "score": (d.get("evaluation") or {}).get("score"),
            "verdict": (d.get("evaluation") or {}).get("verdict") or "—",
            "tag": "BUY" if ((d.get("evaluation") or {}).get("score") or 0) >= 60 else ("HOLD" if ((d.get("evaluation") or {}).get("score") or 0) >= 45 else "AVOID"),
            "exit_load": d.get("exit_load") or "Check scheme",
            "tax_note": _fund_tax_note(d.get("category") or "", d.get("name") or ""),
            "holdings": d.get("holdings") or [],
            "series": d.get("nav_series") or [],
        }

    if k == "etf":
        sym = raw_id.upper().replace(".NS", "").replace(".BO", "")
        d = analyze_etf(sym)
        return {
            "key": f"etf:{sym}",
            "kind": "ETF",
            "id": d["symbol"],
            "name": d["name"],
            "subtitle": f"{d.get('category') or 'ETF'} · NSE:{d['symbol']}",
            "price_label": "LTP",
            "price": d.get("ltp"),
            "size_label": "AUM",
            "size_display": f"₹{round(d['aum_cr']):,} Cr" if d.get("aum_cr") else "—",
            "fee_label": "Expense Ratio",
            "fee_value": d.get("expense_ratio"),
            "fee_display": f"{d['expense_ratio']:.2f}%" if d.get("expense_ratio") is not None else "—",
            "liquidity_display": f"₹{d['avg_traded_val_20d_cr']:.1f} Cr/d" if d.get("avg_traded_val_20d_cr") is not None else "—",
            "premium_pct": d.get("premium_pct"),
            "trailing": d.get("trailing") or {},
            "risk": d.get("risk") or {},
            "rolling_3y": d.get("rolling_3y") or {},
            "score": (d.get("evaluation") or {}).get("score"),
            "verdict": (d.get("evaluation") or {}).get("verdict") or "—",
            "tag": (d.get("evaluation") or {}).get("tag") or "HOLD",
            "exit_load": "Nil (exchange traded)",
            "tax_note": _fund_tax_note(d.get("category") or "", d.get("name") or ""),
            "holdings": (d.get("allocations") or {}).get("holdings") or [],
            "series": d.get("nav_series") or [{"t": c["time"], "v": c["close"]} for c in (d.get("candles") or [])],
        }

    # Stock
    sym = raw_id.upper()
    if "." not in sym and not sym.startswith("^"):
        sym = f"{sym}.NS"
    with ThreadPoolExecutor(max_workers=2) as pool:
        ff = pool.submit(get_stock_fundamentals, sym)
        fh = pool.submit(fetch_ohlcv, sym, "1d", "10y")
        fund = ff.result() or {}
        ohlcv = fh.result()

    series = _normalize_stock_series(ohlcv)
    nav_like = [{"date": datetime.strptime(pt["t"], "%Y-%m-%d").strftime("%d-%m-%Y"), "nav": pt["v"]} for pt in series]
    q = compute_nav_quant(nav_like) if len(nav_like) >= 20 else {"trailing": {}, "risk": {}, "rolling_3y": {}}
    mcap = fund.get("market_cap_cr")
    pe = fund.get("pe")
    pb = fund.get("pb")
    q_score = fund.get("quality_score") or 50
    val_verdict = (fund.get("valuation") or {}).get("verdict") or "STOCK"
    tag = "BUY" if "UNDERVALUED" in val_verdict.upper() else ("AVOID" if "OVERVALUED" in val_verdict.upper() else "HOLD")

    return {
        "key": f"stock:{sym}",
        "kind": "STOCK",
        "id": sym,
        "name": fund.get("name") or sym,
        "subtitle": f"{fund.get('sector') or 'Equity'} · {sym}",
        "price_label": "Price",
        "price": fund.get("price") or (series[-1]["v"] if series else None),
        "size_label": "Market Cap",
        "size_display": f"₹{round(mcap):,} Cr" if mcap else "—",
        "fee_label": "P/E Ratio",
        "fee_value": None,  # stocks have no annual expense ratio
        "fee_display": f"{pe:.1f}× (P/B {pb:.1f}×)" if (pe and pb) else (f"{pe:.1f}×" if pe else "—"),
        "liquidity_display": "NSE Direct",
        "premium_pct": None,
        "trailing": q.get("trailing") or {},
        "risk": q.get("risk") or {},
        "rolling_3y": q.get("rolling_3y") or {},
        "score": int(round(q_score)) if q_score is not None else 50,
        "verdict": val_verdict,
        "tag": tag,
        "exit_load": "Nil (brokerage only)",
        "tax_note": _stock_tax_note(),
        "holdings": [{"name": fund.get("name") or sym, "weight_pct": 100.0, "sector": fund.get("sector") or ""}],
        "series": series,
    }


def _norm_holding_name(name: str) -> str:
    s = (name or "").lower()
    for drop in (" limited", " ltd.", " ltd", " india", " corporation", " corp.", " inc.", " plc", " (ind)", "."):
        s = s.replace(drop, "")
    return " ".join(s.split()).strip()


def compute_holdings_overlap(assets: List[dict]) -> List[dict]:
    """Compute pairwise portfolio overlap % between any two compared assets."""
    overlaps: List[dict] = []
    for i in range(len(assets)):
        for j in range(i + 1, len(assets)):
            a, b = assets[i], assets[j]
            ma: Dict[str, Tuple[str, float]] = {}
            mb: Dict[str, Tuple[str, float]] = {}
            for h in a.get("holdings") or []:
                k = _norm_holding_name(h.get("name") or "")
                w = float(h.get("weight_pct") or 0.0)
                if k and w > 0:
                    ma[k] = (h.get("name") or k, ma.get(k, ("", 0.0))[1] + w)
            for h in b.get("holdings") or []:
                k = _norm_holding_name(h.get("name") or "")
                w = float(h.get("weight_pct") or 0.0)
                if k and w > 0:
                    mb[k] = (h.get("name") or k, mb.get(k, ("", 0.0))[1] + w)
            common = []
            tot_overlap = 0.0
            for k, (nm, wa) in ma.items():
                if k in mb:
                    wb = mb[k][1]
                    ov = min(wa, wb)
                    tot_overlap += ov
                    common.append({"name": nm, "w_a": round(wa, 2), "w_b": round(wb, 2), "overlap": round(ov, 2)})
            common.sort(key=lambda x: x["overlap"], reverse=True)
            overlaps.append(
                {
                    "pair": f"{a['name'][:26]} vs {b['name'][:26]}",
                    "a_id": a["id"],
                    "b_id": b["id"],
                    "overlap_pct": round(min(100.0, tot_overlap), 1),
                    "common_count": len(common),
                    "top_common": common[:10],
                }
            )
    return overlaps


def build_normalized_curves(assets: List[dict], years: int = 3) -> dict:
    """Align all assets to the same start date and rebase to ₹10,000."""
    series_map: Dict[str, pd.Series] = {}
    for a in assets:
        pts = a.get("series") or []
        if len(pts) < 10:
            continue
        s = pd.Series(
            {pd.to_datetime(p["t"]): float(p["v"]) for p in pts if p.get("v") and p["v"] > 0},
            dtype=float,
        ).sort_index()
        s = s[~s.index.duplicated(keep="last")]
        # Resample to weekly Friday closes for smooth exact alignment across Stocks/MFs/ETFs
        s = s.resample("W-FRI").last().dropna()
        series_map[a["key"]] = s

    if len(series_map) < 1:
        return {"start_date": None, "end_date": None, "curves": {}}

    df = pd.concat(series_map, axis=1).sort_index().ffill().dropna()
    if df.empty:
        return {"start_date": None, "end_date": None, "curves": {}}

    cutoff = df.index[-1] - pd.Timedelta(days=int(years * 365.25))
    sub = df[df.index >= cutoff]
    if len(sub) < 6:
        sub = df
    base = sub.iloc[0]
    curves = {}
    for col in sub.columns:
        bval = float(base[col])
        if bval <= 0:
            continue
        rebased = (sub[col] / bval) * 10000.0
        curves[col] = [{"time": str(dt.date()), "value": round(float(v), 2)} for dt, v in rebased.items()]
    return {
        "start_date": str(sub.index[0].date()),
        "end_date": str(sub.index[-1].date()),
        "curves": curves,
    }


def _pick_winners(assets: List[dict]) -> dict:
    def _best(fn, higher: bool = True):
        cands = [(a, fn(a)) for a in assets]
        cands = [(a, v) for a, v in cands if v is not None]
        if not cands:
            return None
        best_a, best_v = max(cands, key=lambda x: x[1] if higher else -x[1])
        return {"name": best_a["name"], "id": best_a["id"], "kind": best_a["kind"], "value": round(float(best_v), 2)}

    return {
        "best_1y": _best(lambda a: (a.get("trailing") or {}).get("1y"), True),
        "best_3y": _best(lambda a: (a.get("trailing") or {}).get("3y"), True),
        "best_5y": _best(lambda a: (a.get("trailing") or {}).get("5y"), True),
        "best_sharpe": _best(lambda a: (a.get("risk") or {}).get("sharpe"), True),
        "lowest_drawdown": _best(lambda a: abs((a.get("risk") or {}).get("max_drawdown_pct")) if (a.get("risk") or {}).get("max_drawdown_pct") is not None else None, False),
        "lowest_fee": _best(lambda a: a.get("fee_value"), False),
        "highest_score": _best(lambda a: a.get("score"), True),
    }


def compare_assets(items: List[dict], chart_years: int = 3) -> dict:
    """Compare 2 to 4 assets across Stocks, Mutual Funds, and ETFs."""
    cleaned = [x for x in (items or []) if x.get("kind") and x.get("id")][:4]
    if len(cleaned) < 2:
        raise ValueError("Please pick at least 2 assets to compare.")

    with ThreadPoolExecutor(max_workers=len(cleaned)) as pool:
        futs = [pool.submit(_load_one, x["kind"], x["id"]) for x in cleaned]
        assets = [f.result() for f in futs]

    curves_1y = build_normalized_curves(assets, 1)
    curves_3y = build_normalized_curves(assets, 3)
    curves_5y = build_normalized_curves(assets, 5)
    overlaps = compute_holdings_overlap(assets)
    winners = _pick_winners(assets)

    # Strip bulky raw series before JSON response
    out_assets = [{k: v for k, v in a.items() if k not in ("series", "holdings")} | {"holdings_count": len(a.get("holdings") or [])} for a in assets]

    return {
        "assets": out_assets,
        "curves": {"1y": curves_1y, "3y": curves_3y, "5y": curves_5y},
        "overlaps": overlaps,
        "winners": winners,
        "default_years": chart_years,
    }
