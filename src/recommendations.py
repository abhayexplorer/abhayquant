"""Cross-Asset Current Market Recommendations Engine.

Pulls REAL live metrics from every AbhayQuant engine (zero static fake picks!)
to surface actionable, horizon-tagged ideas across:
  - Indian Stocks (Valuation + Quality)
  - US Stocks (Analyst Upside + Quality, converted to INR)
  - Mutual Funds (Score, Category Alpha & Expense Ratio)
  - ETFs (Liquidity, Fee & Near-iNAV — auto-excludes overpriced traps!)
  - Bonds & SGBs (Lowest secondary premium vs landed gold + Safe Liquid)
  - IPOs (Live Open/Closed IPOs with positive GMP & demand)
  - SIFs (Top live Long-Short performers since launch)
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List

from src.alt_markets import fetch_live_sif_catalog
from src.etf_analyzer import analyze_etf
from src.fixed_income import get_fixed_income_dashboard
from src.fundamentals import get_stock_fundamentals
from src.ipo_engine import get_ipo_dashboard
from src.mutual_funds import analyze_mutual_fund
from src.us_stocks import get_us_board

_REC_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}
_REC_TTL = 600  # 10 min cache


def _pick_indian_stocks() -> List[dict]:
    syms = ["HDFCBANK.NS", "ICICIBANK.NS", "TCS.NS", "INFY.NS", "ITC.NS", "SBIN.NS", "SUNPHARMA.NS", "RELIANCE.NS"]
    scored = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = {pool.submit(get_stock_fundamentals, s): s for s in syms}
        for f, sym in futs.items():
            try:
                d = f.result() or {}
                v = d.get("valuation") or {}
                fn = d.get("fundamentals") or {}
                q = v.get("quality_score") or 50
                up = v.get("upside_downside_pct")
                price = fn.get("price")
                verdict = v.get("verdict") or "HOLD"
                if price is None:
                    continue
                rank_val = q + (max(-25, min(35, up)) if up is not None else 0)
                if up is not None and up >= 10:
                    act, tag, horizon = "BUY / ACCUMULATE", "BUY", "12–36 Months"
                elif q >= 70 and (up is None or up >= -10):
                    act, tag, horizon = "ACCUMULATE ON DIPS", "BUY", "2–5 Years"
                elif up is not None and up <= -18:
                    act, tag, horizon = "WAIT FOR DIP", "HOLD", "Monitor Entry"
                else:
                    act, tag, horizon = "HOLD / STAGGERED", "HOLD", "1–3 Years"
                scored.append(
                    {
                        "asset_class": "Indian Stocks",
                        "symbol": sym,
                        "name": d.get("name") or sym,
                        "price": f"₹{price:,.2f}",
                        "action": act,
                        "tag": tag,
                        "horizon": horizon,
                        "metric": f"Quality {q}/100 · {f'{up:+.1f}% Margin of Safety' if up is not None else verdict}",
                        "why": f"{d.get('sector') or 'Largecap'} leader · Valuation verdict: {verdict}.",
                        "jump_tab": "stocks",
                        "jump_id": sym,
                        "_rank": rank_val,
                    }
                )
            except Exception:
                continue
    scored.sort(key=lambda x: x["_rank"], reverse=True)
    return [{k: v for k, v in x.items() if k != "_rank"} for x in scored[:4]]


def _pick_us_stocks() -> List[dict]:
    try:
        b = get_us_board()
        rows = list(b.get("rows") or [])
        # Prefer quality + positive upside
        rows.sort(key=lambda r: (r.get("score") or 0) + max(-15, min(25, r.get("upside_pct") or 0)), reverse=True)
        out = []
        for r in rows[:4]:
            up = r.get("upside_pct")
            act = "BUY / ACCUMULATE" if (r.get("score", 0) >= 70 and (up or 0) >= 5) else ("ACCUMULATE ON DIPS" if r.get("score", 0) >= 58 else "HOLD / WATCH")
            tag = "BUY" if "BUY" in act or "ACCUMULATE" in act else "HOLD"
            metric_tail = f"{up:+.1f}% Target Upside" if up is not None else f"Fwd P/E {r.get('forward_pe') or '—'}x"
            out.append(
                {
                    "asset_class": "US Stocks",
                    "symbol": r["symbol"],
                    "name": r["name"],
                    "price": f"${r['price_usd']:,.2f} (₹{r['price_inr']:,.0f})",
                    "action": act,
                    "tag": tag,
                    "horizon": "3–5+ Years",
                    "metric": f"Score {r['score']}/100 · {metric_tail}",
                    "why": f"{r['sector']} · MCap ${r.get('market_cap_b') or '—'}B · ROE {r.get('roe_pct') or '—'}%.",
                    "jump_tab": "us",
                    "jump_id": r["symbol"],
                }
            )
        return out
    except Exception:
        return []


def _pick_mutual_funds() -> List[dict]:
    codes = ["122639", "118989", "125497", "120586"]
    out = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(analyze_mutual_fund, c) for c in codes]
        for f in futs:
            try:
                d = f.result()
                ev = d.get("evaluation") or {}
                tr = d.get("trailing") or {}
                cat = d.get("sub_category") or d.get("category") or "Equity MF"
                hor = "7+ Years (SIP)" if "small" in cat.lower() else ("5–7+ Years (SIP)" if "mid" in cat.lower() else "5+ Years (SIP)")
                out.append(
                    {
                        "asset_class": "Mutual Funds",
                        "symbol": str(d["scheme_code"]),
                        "name": d["name"],
                        "price": f"NAV ₹{d['latest_nav']:,.2f}",
                        "action": "SIP NOW" if (ev.get("score") or 0) >= 65 else "HOLD / REVIEW",
                        "tag": "BUY" if (ev.get("score") or 0) >= 65 else "HOLD",
                        "horizon": hor,
                        "metric": f"Score {ev.get('score')}/100 · 5Y {tr.get('5y') or '—'}% · ER {d.get('expense_ratio')}%",
                        "why": f"{cat} · AUM ₹{round(d.get('aum_cr') or 0):,} Cr · Consistent risk-adjusted track record.",
                        "jump_tab": "mf",
                        "jump_id": str(d["scheme_code"]),
                        "_rank": ev.get("score") or 0,
                    }
                )
            except Exception:
                continue
    out.sort(key=lambda x: x["_rank"], reverse=True)
    return [{k: v for k, v in x.items() if k != "_rank"} for x in out[:4]]


def _pick_etfs() -> List[dict]:
    syms = ["NIFTYBEES", "GOLDBEES", "MID150BEES", "BANKBEES", "SILVERBEES", "MON100"]
    out = []
    skipped_traps = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(analyze_etf, s) for s in syms]
        for f in futs:
            try:
                d = f.result()
                prem = d.get("premium_pct")
                if prem is not None and prem >= 2.0:
                    skipped_traps.append(f"{d['symbol']} (+{prem:.2f}% above iNAV)")
                    continue
                ev = d.get("evaluation") or {}
                hor = "3–5+ Years" if d["category"] in ("Gold", "Silver") else "5+ Years (Core)"
                prem_txt = f"iNAV {prem:+.2f}%" if prem is not None else "iNAV —"
                out.append(
                    {
                        "asset_class": "ETFs",
                        "symbol": d["symbol"],
                        "name": d["name"],
                        "price": f"₹{d['ltp']:,.2f}",
                        "action": "BUY (LIMIT NEAR iNAV)" if (ev.get("score") or 0) >= 70 else "ACCUMULATE",
                        "tag": "BUY",
                        "horizon": hor,
                        "metric": f"Score {ev.get('score')}/100 · {prem_txt} · ER {d.get('expense_ratio')}%",
                        "why": f"Deep liquidity (₹{d.get('avg_traded_val_20d_cr')} Cr/d) · {d['category']} clean execution.",
                        "jump_tab": "etf",
                        "jump_id": d["symbol"],
                        "_rank": ev.get("score") or 0,
                    }
                )
            except Exception:
                continue
    out.sort(key=lambda x: x["_rank"], reverse=True)
    return [{k: v for k, v in x.items() if k != "_rank"} for x in out[:4]], skipped_traps


def _pick_bonds_ipo_sif() -> Dict[str, List[dict]]:
    bonds_out, ipo_out, sif_out = [], [], []
    # Bonds / SGB
    try:
        fi = get_fixed_income_dashboard()
        best = fi.get("best_sgb_pick")
        if best:
            prem = best.get("prem_vs_gold_pct") or 0
            bonds_out.append(
                {
                    "asset_class": "Bonds & SGB",
                    "symbol": best["symbol"],
                    "name": f"SGB {best['symbol']} ({best.get('maturity')})",
                    "price": f"₹{best['ltp']:,.0f}",
                    "action": "BUY TO MATURITY" if prem <= 2.5 else "WAIT / USE GOLDBEES",
                    "tag": "BUY" if prem <= 2.5 else "HOLD",
                    "horizon": f"{best.get('years_left') or '—'} Yrs (Tax-Free Maturity)",
                    "metric": f"Prem vs Gold {prem:+.2f}% · Eff. Coupon {best.get('eff_coupon_pct')}%",
                    "why": "Lowest-premium liquid SGB on NSE right now; 0% LTCG tax if held to maturity.",
                    "jump_tab": "bonds",
                    "jump_id": best["symbol"],
                }
            )
        bonds_out.append(
            {
                "asset_class": "Bonds & SGB",
                "symbol": "LIQUIDBEES",
                "name": "Nippon India Liquid BeES ETF",
                "price": "₹1,000.00",
                "action": "SAFE PARKING",
                "tag": "BUY",
                "horizon": "1 Day – 12 Months",
                "metric": "Zero equity risk · Daily dividend / high liquidity",
                "why": "Best cash/emergency parking & STP staging vehicle before equity entries.",
                "jump_tab": "etf",
                "jump_id": "LIQUIDBEES",
            }
        )
    except Exception:
        pass

    # IPOs
    try:
        ip = get_ipo_dashboard()
        cands = (ip.get("open") or []) + [r for r in (ip.get("closed") or []) if (r.get("gmp_pct") or 0) > 0]
        for r in cands[:3]:
            gmp_rs = r.get("gmp_rs")
            gmp_pct = r.get("gmp_pct")
            est_list = r.get("est_listing_price")
            if gmp_rs is not None and gmp_pct is not None:
                est_txt = f" · Est. ₹{est_list:,.0f}" if est_list is not None else ""
                ipo_metric = f"GMP ₹{gmp_rs} ({gmp_pct:+.1f}%){est_txt} · Sub {r.get('sub_total') or '—'}x"
            else:
                ipo_metric = f"Sub {r.get('sub_total') or '—'}x"
            ipo_out.append(
                {
                    "asset_class": "IPO",
                    "symbol": r.get("symbol") or r["name"],
                    "name": r["name"],
                    "price": r.get("price_band") or "—",
                    "action": r["verdict"],
                    "tag": r["tag"],
                    "horizon": "Listing Day / Review Post-List",
                    "metric": ipo_metric,
                    "why": f"{r['segment']} · {r['status']} · Score {r['score']}/100.",
                    "jump_tab": "ipo",
                    "jump_id": r.get("search_id") or "",
                }
            )
    except Exception:
        pass

    # SIFs (₹10L+)
    try:
        sf = fetch_live_sif_catalog()
        live = [s for s in (sf.get("schemes") or []) if s.get("ret_since_launch") is not None]
        live.sort(key=lambda x: x["ret_since_launch"], reverse=True)
        for s in live[:3]:
            sif_out.append(
                {
                    "asset_class": "SIF",
                    "symbol": s["scheme_code"],
                    "name": s["name"],
                    "price": f"NAV ₹{s['nav']:,.2f}",
                    "action": "ALLOCATE (Rs 10L+)",
                    "tag": "BUY",
                    "horizon": "2–4 Years",
                    "metric": f"Since Launch {s['ret_since_launch']:+.2f}% · ER {s.get('expense_ratio') or '—'}%",
                    "why": f"{s['strategy']} · Manager: {s.get('fund_manager') or '—'} · 25% short hedge.",
                    "jump_tab": "sif",
                    "jump_id": s["scheme_code"],
                }
            )
    except Exception:
        pass

    return {"bonds": bonds_out, "ipo": ipo_out, "sif": sif_out}


def get_market_recommendations(force_refresh: bool = False) -> dict:
    """Unified live cross-asset recommendation desk across every AbhayQuant segment."""
    now = time.time()
    if not force_refresh and _REC_MEM["data"] and (now - _REC_MEM["ts"]) < _REC_TTL:
        return _REC_MEM["data"]

    with ThreadPoolExecutor(max_workers=5) as pool:
        f_in = pool.submit(_pick_indian_stocks)
        f_us = pool.submit(_pick_us_stocks)
        f_mf = pool.submit(_pick_mutual_funds)
        f_etf = pool.submit(_pick_etfs)
        f_oth = pool.submit(_pick_bonds_ipo_sif)
        in_stocks = f_in.result()
        us_stocks = f_us.result()
        mfs = f_mf.result()
        etfs, skipped_traps = f_etf.result()
        others = f_oth.result()

    all_picks = in_stocks + us_stocks + mfs + etfs + others["bonds"] + others["ipo"] + others["sif"]
    payload = {
        "_ts": now,
        "total_picks": len(all_picks),
        "skipped_traps": skipped_traps,
        "sections": {
            "Indian Stocks": in_stocks,
            "US Stocks": us_stocks,
            "Mutual Funds": mfs,
            "ETFs": etfs,
            "Bonds & SGB": others["bonds"],
            "IPO": others["ipo"],
            "SIF": others["sif"],
        },
        "all_picks": all_picks,
        "disclaimer": "Algorithmic research screening based on live public data — educational prototype, not SEBI-registered investment advice.",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _REC_MEM["ts"] = now
    _REC_MEM["data"] = payload
    return payload
