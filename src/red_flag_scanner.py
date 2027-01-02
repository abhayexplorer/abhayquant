"""Governance, Earnings Quality & Forensic Red-Flag Scanner.

Pure fundamental quality moat built on reported financials & shareholding trends:
  1. Cash Flow vs Net Profit (Paper Profit / CFO-to-PAT Check)
  2. Debt & Leverage Trajectory
  3. Promoter Skin-in-the-Game Trend
  4. Share Dilution (Equity Capital Check)
  5. Interest Coverage & Financing Stress
  6. Margin & Return Stability (ROE / ROCE)
  7. Institutional Confidence (FII + DII Trend)
"""

from __future__ import annotations

import re
from typing import Callable, Dict, List, Optional

from src.fundamentals import get_stock_fundamentals
from src.indian_stocks import resolve_symbol_alias


def _parse_num(raw) -> Optional[float]:
    if raw is None:
        return None
    s = str(raw).strip().replace(",", "").replace("%", "").replace("₹", "").replace("$", "")
    if not s or s in ("-", "—", "NA", "N/A"):
        return None
    m = re.search(r"-?\d+(?:\.\d+)?", s)
    if not m:
        return None
    try:
        return float(m.group(0))
    except Exception:
        return None


def _find_row_values(table: dict, needles: tuple) -> List[float]:
    rows = (table or {}).get("rows") or []
    for r in rows:
        lbl = str(r.get("label") or "").strip().lower()
        if any(n in lbl for n in needles):
            vals = [_parse_num(v) for v in (r.get("values") or [])]
            return [v for v in vals if v is not None]
    return []


def _norm_sym(symbol: str) -> str:
    raw = (symbol or "RELIANCE.NS").strip().upper()
    if raw in ("NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA", "JPM", "LLY", "ORCL"):
        return raw
    try:
        s = resolve_symbol_alias(raw)
    except Exception:
        s = raw
    if not (s.endswith(".NS") or s.endswith(".BO") or s.startswith("^") or "-" in s):
        return f"{s}.NS"
    return s


def compute_red_flag_report(fund_data: dict) -> dict:
    """Pure forensic governance scorer — takes dict from get_stock_fundamentals()."""
    sym = fund_data.get("symbol") or ""
    name = fund_data.get("name") or sym
    sector = str(fund_data.get("sector") or "")
    is_fin = any(k in sector.lower() for k in ("bank", "financ", "nbfc", "insurance"))

    f = fund_data.get("fundamentals") or {}
    fin = fund_data.get("financials") or {}
    pl = fin.get("profit_loss") or {}
    bs = fin.get("balance_sheet") or {}
    cf = fin.get("cash_flow") or {}
    sh = fin.get("shareholding") or {}

    checks: List[dict] = []
    score = 100.0

    # 1. Cash Flow vs Net Profit (CFO / PAT Conversion)
    cfo_vals = _find_row_values(cf, ("operating activity", "operating cash"))[-4:]
    pat_vals = _find_row_values(pl, ("net profit", "net income"))[-4:]
    if not is_fin and cfo_vals and pat_vals:
        n = min(len(cfo_vals), len(pat_vals))
        sum_cfo = sum(cfo_vals[-n:])
        sum_pat = sum(pat_vals[-n:])
        if sum_pat > 0:
            ratio = sum_cfo / sum_pat
            if ratio >= 0.90:
                status, pts = "PASS", 0
                detail = f"Strong cash conversion: CFO/PAT = {ratio:.2f}x over last {n} years."
            elif ratio >= 0.65:
                status, pts = "WARN", 9
                detail = f"Moderate cash conversion: CFO/PAT = {ratio:.2f}x — monitor receivables/inventory."
            else:
                status, pts = "FLAG", 22
                detail = f"Paper-profit warning: CFO/PAT = {ratio:.2f}x — reported profits are not converting into cash."
            score -= pts
            checks.append({"check": "Cash Flow vs Net Profit (CFO / PAT)", "status": status, "metric": f"{ratio:.2f}x", "detail": detail, "weight": "High"})
        else:
            checks.append({"check": "Cash Flow vs Net Profit (CFO / PAT)", "status": "WARN", "metric": "Neg. PAT", "detail": f"Cumulative net profit is negative ({sum_pat:,.0f}) over last {n} years.", "weight": "High"})
            score -= 12
    else:
        detail = "Banking/financial balance sheets treat loan disbursals inside operating cash flow — evaluated via ROE/leverage instead." if is_fin else "Multi-year cash flow table unavailable for this ticker."
        checks.append({"check": "Cash Flow vs Net Profit (CFO / PAT)", "status": "INFO", "metric": "N/A" if not is_fin else "Bank", "detail": detail, "weight": "High"})

    # 2. Debt & Leverage Check
    de = _parse_num(f.get("debt_to_equity"))
    borrow_vals = _find_row_values(bs, ("borrowing", "total debt"))[-4:]
    if is_fin:
        checks.append({"check": "Debt & Leverage Trend", "status": "PASS", "metric": "Deposits/Book", "detail": "Financial institution — deposits/borrowings are core raw material; track CAR/GNPA & ROE.", "weight": "High"})
    elif de is not None:
        trend_note = ""
        if len(borrow_vals) >= 2 and borrow_vals[0] > 0:
            chg = ((borrow_vals[-1] / borrow_vals[0]) - 1.0) * 100.0
            trend_note = f" Debt changed {chg:+.0f}% over {len(borrow_vals)} periods."
        if de <= 0.5:
            status, pts = "PASS", 0
            detail = f"Conservative balance sheet (D/E {de:.2f}x).{trend_note}"
        elif de <= 1.2:
            status, pts = "WARN", 7
            detail = f"Moderate leverage (D/E {de:.2f}x) — watch interest rates.{trend_note}"
        else:
            status, pts = "FLAG", 18
            detail = f"Elevated leverage (D/E {de:.2f}x) — debt servicing risk in downturns.{trend_note}"
        score -= pts
        checks.append({"check": "Debt & Leverage Trend", "status": status, "metric": f"{de:.2f}x D/E", "detail": detail, "weight": "High"})
    else:
        checks.append({"check": "Debt & Leverage Trend", "status": "INFO", "metric": "—", "detail": "Debt-to-Equity not reported.", "weight": "High"})

    # 3. Promoter Skin-in-the-Game Trend
    prom_vals = _find_row_values(sh, ("promoters",))
    if len(prom_vals) >= 2:
        p_now = prom_vals[-1]
        p_prev = prom_vals[max(0, len(prom_vals) - 5)]
        delta = p_now - p_prev
        if delta < -2.5:
            status, pts = "FLAG", 16
            detail = f"Promoter stake dropped sharply from {p_prev:.2f}% to {p_now:.2f}% ({delta:+.2f}%)."
        elif delta < -0.5:
            status, pts = "WARN", 6
            detail = f"Slight promoter dilution from {p_prev:.2f}% to {p_now:.2f}% ({delta:+.2f}%)."
        elif p_now >= 45:
            status, pts = "PASS", 0
            detail = f"Strong promoter alignment: {p_now:.2f}% ({delta:+.2f}% trend)."
        else:
            status, pts = "PASS", 0
            detail = f"Professionally held / stable promoter base at {p_now:.2f}% ({delta:+.2f}%)."
        score -= pts
        checks.append({"check": "Promoter Holding Trend", "status": status, "metric": f"{p_now:.1f}% ({delta:+.1f}%)", "detail": detail, "weight": "High"})
    elif prom_vals:
        checks.append({"check": "Promoter Holding Trend", "status": "PASS", "metric": f"{prom_vals[-1]:.1f}%", "detail": f"Latest promoter holding is {prom_vals[-1]:.2f}%.", "weight": "High"})
    else:
        checks.append({"check": "Promoter Holding Trend", "status": "INFO", "metric": "—", "detail": "Promoter shareholding schedule unavailable (common for US/widely held companies).", "weight": "Medium"})

    # 4. Share Dilution Check (Equity Capital — distinguishes clean 1:1 / 1:2 bonus issues!)
    eq_vals = _find_row_values(bs, ("equity capital", "share capital"))
    if len(eq_vals) >= 3 and eq_vals[0] > 0:
        dil = ((eq_vals[-1] / eq_vals[0]) - 1.0) * 100.0
        # Exact round jumps (~+50%, ~+100%, ~+200%, etc.) in large-caps are typically bonus share issues, not dilution
        is_bonus_like = any(abs(dil - b) <= 2.5 for b in (50.0, 100.0, 200.0, 300.0)) and (roe := _parse_num(f.get("roe_pct"))) is not None and roe >= 7.0
        if is_bonus_like:
            status, pts = "PASS", 0
            detail = f"Share capital rose {dil:+.1f}% in a round ratio — likely a bonus share issue rather than dilutive equity raising."
        elif dil > 20.0:
            status, pts = "FLAG", 12
            detail = f"Repeated equity dilution: Share capital expanded {dil:+.1f}% across reported periods."
        elif dil > 5.0:
            status, pts = "WARN", 5
            detail = f"Minor equity issuance: Share capital rose {dil:+.1f}%."
        else:
            status, pts = "PASS", 0
            detail = f"Clean capital discipline: Share capital change {dil:+.1f}%."
        score -= pts
        checks.append({"check": "Equity Dilution Discipline", "status": status, "metric": f"{dil:+.1f}%", "detail": detail, "weight": "Medium"})
    else:
        checks.append({"check": "Equity Dilution Discipline", "status": "INFO", "metric": "—", "detail": "Historical share capital line unavailable.", "weight": "Medium"})

    # 5. Interest Coverage Check
    op_vals = _find_row_values(pl, ("operating profit", "operating income"))
    int_vals = _find_row_values(pl, ("interest",))
    if not is_fin and op_vals and int_vals and int_vals[-1] > 0:
        cov = op_vals[-1] / int_vals[-1]
        if cov >= 5.0:
            status, pts = "PASS", 0
            detail = f"Comfortable interest coverage at {cov:.1f}x operating profit."
        elif cov >= 2.0:
            status, pts = "WARN", 7
            detail = f"Tightening interest coverage ({cov:.1f}x) — monitor debt costs."
        else:
            status, pts = "FLAG", 16
            detail = f"Weak interest coverage ({cov:.1f}x) — profits barely cover finance costs."
        score -= pts
        checks.append({"check": "Interest Coverage Ratio", "status": status, "metric": f"{cov:.1f}x", "detail": detail, "weight": "High"})
    else:
        checks.append({"check": "Interest Coverage Ratio", "status": "PASS" if is_fin else "INFO", "metric": "Bank" if is_fin else "Low/Zero Debt", "detail": "Core interest income business." if is_fin else "Zero/minimal interest burden or unavailable.", "weight": "Medium"})

    # 6. Return on Capital & Margin Quality (ROE / ROCE)
    roe = _parse_num(f.get("roe_pct"))
    roce = _parse_num(f.get("roce_pct"))
    pm = _parse_num(f.get("profit_margin_pct"))
    if roe is not None:
        if roe >= 14.0 and (pm is None or pm >= 6.0):
            status, pts = "PASS", 0
            detail = f"Healthy profitability: ROE {roe:.1f}%" + (f", Margin {pm:.1f}%." if pm is not None else ".")
        elif roe >= 8.0:
            status, pts = "WARN", 5
            detail = f"Average capital efficiency: ROE {roe:.1f}%" + (f", ROCE {roce:.1f}%." if roce is not None else ".")
        else:
            status, pts = "FLAG", 12
            detail = f"Weak return on equity ({roe:.1f}%) — capital may be earning below cost of equity."
        score -= pts
        checks.append({"check": "Profitability & Capital Efficiency", "status": status, "metric": f"ROE {roe:.1f}%", "detail": detail, "weight": "Medium"})
    else:
        checks.append({"check": "Profitability & Capital Efficiency", "status": "INFO", "metric": "—", "detail": "ROE not reported.", "weight": "Medium"})

    # 7. Institutional Flow Trend (FII + DII)
    fii_v = _find_row_values(sh, ("fiis", "fii"))
    dii_v = _find_row_values(sh, ("diis", "dii"))
    if len(fii_v) >= 2 and len(dii_v) >= 2:
        tot_now = fii_v[-1] + dii_v[-1]
        tot_prev = fii_v[max(0, len(fii_v) - 4)] + dii_v[max(0, len(dii_v) - 4)]
        chg = tot_now - tot_prev
        if chg >= -1.0:
            status, pts = "PASS", 0
            detail = f"Institutions steady/accumulating: FII+DII = {tot_now:.1f}% ({chg:+.1f}% trend)."
        elif chg >= -3.5:
            status, pts = "WARN", 5
            detail = f"Mild institutional trimming: FII+DII = {tot_now:.1f}% ({chg:+.1f}% trend)."
        else:
            status, pts = "FLAG", 10
            detail = f"Heavy institutional exit: FII+DII dropped {chg:+.1f}% to {tot_now:.1f}%."
        score -= pts
        checks.append({"check": "Institutional Confidence (FII + DII)", "status": status, "metric": f"{tot_now:.1f}% ({chg:+.1f}%)", "detail": detail, "weight": "Medium"})
    else:
        checks.append({"check": "Institutional Confidence (FII + DII)", "status": "INFO", "metric": "—", "detail": "Institutional trend data unavailable.", "weight": "Low"})

    final_score = max(10, min(100, round(score)))
    flag_count = sum(1 for c in checks if c["status"] == "FLAG")
    warn_count = sum(1 for c in checks if c["status"] == "WARN")
    pass_count = sum(1 for c in checks if c["status"] == "PASS")

    if final_score >= 82 and flag_count == 0:
        rating = "CLEAN"
        verdict = f"{name} passes core governance, leverage, and earnings-quality checks with zero major red flags."
    elif final_score >= 65 and flag_count <= 1:
        rating = "WATCH"
        verdict = f"{name} shows generally sound governance with {warn_count} watch item(s) and {flag_count} red flag(s) to monitor."
    elif final_score >= 45:
        rating = "CAUTION"
        verdict = f"{name} triggers {flag_count} forensic red flag(s) — verify notes to accounts and cash conversion before investing."
    else:
        rating = "HIGH RISK"
        verdict = f"{name} shows multiple serious governance/financial red flags ({flag_count} flagged). Exercise extreme caution."

    return {
        "symbol": sym,
        "name": name,
        "sector": sector or "—",
        "price": f.get("price"),
        "currency": fund_data.get("currency") or "INR",
        "score": final_score,
        "rating": rating,
        "verdict": verdict,
        "counts": {"pass": pass_count, "warn": warn_count, "flag": flag_count},
        "checks": checks,
    }


def scan_governance_red_flags(
    symbol: str,
    fetcher: Optional[Callable[[str], dict]] = None,
) -> dict:
    sym = _norm_sym(symbol)
    if fetcher is not None:
        fd = fetcher(sym) or {}
    else:
        fd = get_stock_fundamentals(sym, use_screener=True, force_refresh=False) or {}
    if not fd:
        return {"symbol": sym, "error": f"Could not fetch fundamentals for {sym}."}
    return compute_red_flag_report(fd)
