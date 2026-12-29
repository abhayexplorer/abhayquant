"""Alternative Markets & Institutional Product Intelligence Engine.

Covers SEBI-regulated Indian wealth & market products for AbhayQuant's Markets hub:
  1. AIF (Alternative Investment Funds) : Category I, II & III, ₹1 Cr ticket, fee waterfall simulator
  2. SIF (Specialized Investment Funds) : SEBI's ₹10 Lakh bridge between MF & PMS (7 approved strategies)
  3. Market Products                    : Live REITs, InvITs, Commodities, FX, India VIX, PMS, NPS, G-Secs
"""

from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import yfinance as yf

_PROD_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}
_PROD_TTL = 300  # 5 min cache

# SEBI AIF framework & Indian strategy catalog
AIF_CATEGORIES: List[dict] = [
    {
        "category": "Category I AIF",
        "focus": "Startups (VC), SMEs, Social Venture & Infrastructure",
        "min_ticket": "₹1 Crore (₹25L employees)",
        "leverage": "No leverage (except temporary funding)",
        "tenure": "7–10 yrs (Closed-ended)",
        "taxation": "Pass-through (except business income) — taxed in investor hands",
        "typical_irr": "18%–28% (high dispersion, illiquid)",
        "typical_fee": "1.5%–2.0% Mgmt + 20% Carry (above 8–10% hurdle)",
        "ideal_for": "UHNI / Family Offices seeking early-stage growth & infra exposure.",
        "examples": ["Early-stage Venture Capital", "Impact / Climate Tech Funds", "SEBI Infrastructure Debt Funds"],
    },
    {
        "category": "Category II AIF",
        "focus": "Private Equity, Private Credit, Real Estate & Pre-IPO",
        "min_ticket": "₹1 Crore (₹25L employees)",
        "leverage": "No leverage (except day-to-day ops)",
        "tenure": "4–8 yrs (Closed-ended)",
        "taxation": "Pass-through on capital gains & interest; STCG/LTCG applies",
        "typical_irr": "13%–22% (PE) · 12%–16% (Performing Credit)",
        "typical_fee": "1.25%–2.0% Mgmt + 15%–20% Carry (above 8–12% hurdle)",
        "ideal_for": "Consistent yield (Private Credit) or unlisted alpha (PE / Pre-IPO).",
        "examples": ["Private Credit / Structured Debt", "Growth Private Equity", "Commercial Real Estate PE"],
    },
    {
        "category": "Category III AIF",
        "focus": "Hedge Funds, Long-Short Equity, Arbitrage & Quant Strategies",
        "min_ticket": "₹1 Crore (₹25L employees)",
        "leverage": "Permitted (up to 2× gross exposure via F&O)",
        "tenure": "Open-ended or Closed-ended (monthly/quarterly liquidity)",
        "taxation": "Taxed at fund level (MMR up to ~39%–42.7% on business income)",
        "typical_irr": "12%–19% post-tax (lower drawdowns in bear markets)",
        "typical_fee": "1.5%–2.0% Mgmt + 20% Perf Fee (High-Water Mark)",
        "ideal_for": "Downside protection & uncorrelated alpha using long/short F&O.",
        "examples": ["Absolute Return Long-Short", "Equity + Derivatives Market-Neutral", "Systematic Quant Momentum"],
    },
]

# SEBI Specialized Investment Funds (SIF) — ₹10 Lakh minimum ticket framework
SIF_STRATEGIES: List[dict] = [
    {"bucket": "Equity-Oriented", "name": "Equity Long-Short Fund", "mandate": "Min 80% Equity; up to 25% unhedged short via derivatives", "risk": "High", "best_for": "Volatile / sideways markets where pure long MFs stall"},
    {"bucket": "Equity-Oriented", "name": "Equity Ex-Top 100 Long-Short", "mandate": "Min 65% Mid/Small-Cap stocks outside Nifty 100; up to 25% short", "risk": "Very High", "best_for": "Mid/small-cap alpha with tactical downside hedge"},
    {"bucket": "Equity-Oriented", "name": "Sector Rotation Long-Short", "mandate": "Min 80% in max 4 sectors; up to 25% short on weak sectors", "risk": "Very High", "best_for": "High-conviction cycle rotation without 100% cash drag"},
    {"bucket": "Hybrid-Oriented", "name": "Active Asset Allocator Long-Short", "mandate": "Dynamic Equity, Debt, REITs/InvITs & Commodities; up to 25% short", "risk": "Moderate–High", "best_for": "All-weather core wealth compounding"},
    {"bucket": "Hybrid-Oriented", "name": "Hybrid Long-Short Fund", "mandate": "Min 25% Equity + 25% Debt; up to 25% unhedged short", "risk": "Moderate", "best_for": "Smoother ride than aggressive hybrid MFs"},
    {"bucket": "Debt-Oriented", "name": "Debt Long-Short Fund", "mandate": "Duration & credit positioning across debt + rate derivatives", "risk": "Low–Moderate", "best_for": "Enhanced fixed-income yield vs traditional debt funds"},
    {"bucket": "Debt-Oriented", "name": "Sectoral Debt Long-Short", "mandate": "Min 2 sectors (max 75% per sector) in corporate/credit debt", "risk": "Moderate", "best_for": "Tactical credit-spread opportunities"},
]

LADDER_MATRIX: List[dict] = [
    {"product": "Mutual Fund (MF)", "min_ticket": "₹100 – ₹500", "shorting": "No (hedging only)", "liquidity": "Daily (T+1/T+2)", "fee": "0.1% – 2.0%", "tax": "Pass-through (Equity 20%/12.5%)", "regulator": "SEBI MF Regs"},
    {"product": "SIF (New Bridge)", "min_ticket": "₹10 Lakh", "shorting": "Yes (up to 25% unhedged)", "liquidity": "Daily to Weekly/Fortnightly", "fee": "1.0% – 2.0% TER", "tax": "Fund-level MF-like structure", "regulator": "SEBI SIF (2025)"},
    {"product": "PMS", "min_ticket": "₹50 Lakh", "shorting": "No (direct stocks)", "liquidity": "High (own demat)", "fee": "1.5%–2.5% or 10–20% Perf", "tax": "Direct investor level", "regulator": "SEBI PMS Regs"},
    {"product": "AIF (Cat I / II / III)", "min_ticket": "₹1 Crore", "shorting": "Cat III up to 2× leverage", "liquidity": "Low (Lock-in 3–10 yrs)", "fee": "1.5%–2% + 20% Carry", "tax": "Pass-through (Cat I/II); Fund (Cat III)", "regulator": "SEBI AIF Regs"},
]

# Placeholder lists — updated right after live ticker probe finishes
REIT_TICKERS: List[tuple] = [
    ("EMBASSY.NS", "Embassy Office Parks REIT", "Commercial Office · ~7.0%–7.8% est. yield"),
    ("MINDSPACE.NS", "Mindspace Business Parks REIT", "Commercial Office · ~6.5%–7.2% est. yield"),
    ("BIRET.NS", "Brookfield India Real Estate Trust", "Grade-A Office · ~7.0%–7.6% est. yield"),
    ("NXST.NS", "Nexus Select Trust REIT", "Retail Malls · ~6.2%–6.8% est. yield"),
]

INVIT_TICKERS: List[tuple] = [
    ("INDIGRID.NS", "IndiGrid Infrastructure Trust", "Power Transmission & Solar · ~8.5%–9.5% yield"),
    ("PGINVIT.NS", "POWERGRID Infrastructure Trust", "Power Grid Assets · ~9.0%–10.5% yield"),
    ("IRBINVIT.NS", "IRB InvIT Fund", "Toll Roads · ~9.0%–11.0% yield"),
]

COMMODITY_TICKERS: List[tuple] = [
    ("GC=F", "Gold Futures (COMEX)", "USD / oz"),
    ("SI=F", "Silver Futures (COMEX)", "USD / oz"),
    ("CL=F", "Crude Oil (WTI)", "USD / bbl"),
    ("USDINR=X", "USD / INR", "FX Rate"),
    ("^TNX", "US 10Y Treasury Yield", "% Yield"),
    ("^INDIAVIX", "India VIX", "Volatility Index"),
]

OTHER_PRODUCTS: List[dict] = [
    {"name": "Portfolio Management Services (PMS)", "min_ticket": "₹50 Lakh", "risk": "High", "yield_or_ret": "Concentrated 15–25 stock equity alpha", "tax": "Direct stock STCG 20% / LTCG 12.5%", "edge": "Direct share ownership in your own demat; customizable"},
    {"name": "National Pension System (NPS)", "min_ticket": "₹500", "risk": "Low–Moderate", "yield_or_ret": "9%–12% long-term Equity/Corp/G-Sec mix", "tax": "Extra ₹50k u/s 80CCD(1B) (old regime) + 60% tax-free exit", "edge": "Ultra-low 0.09% fund management fee — lowest in India"},
    {"name": "Market-Linked Debentures (MLD)", "min_ticket": "₹10 Lakh", "risk": "Moderate–High", "yield_or_ret": "Payoff linked to Nifty / G-Sec", "tax": "Taxed at slab rate (post Finance Act 2023)", "edge": "Structured principal-protected or enhanced-coupon payoffs"},
    {"name": "Treasury Bills (T-Bills)", "min_ticket": "₹10,000", "risk": "Sovereign (Zero Credit)", "yield_or_ret": "91 / 182 / 364 day Govt yield", "tax": "Short-term gain taxed at slab rate", "edge": "Ideal safe parking via RBI Retail Direct or NSE goBID"},
    {"name": "Corporate Bonds (AAA / AA)", "min_ticket": "₹10,000 – ₹1 Lakh", "risk": "Moderate", "yield_or_ret": "7.5% – 10.5% fixed coupon", "tax": "Interest taxed at income-tax slab", "edge": "Higher yield than bank FDs from rated NBFCs & PSUs"},
    {"name": "Index Futures & Options (F&O)", "min_ticket": "~₹1.2L+ margin", "risk": "Very High", "yield_or_ret": "Leveraged hedging & tactical strategies", "tax": "Non-speculative business income (slab + audit rules)", "edge": "Used inside AbhayQuant Algo (Fib + CPR) & SIF hedging"},
]


def simulate_aif_waterfall(
    capital_cr: float = 1.0,
    gross_irr_pct: float = 18.0,
    years: int = 5,
    mgmt_fee_pct: float = 2.0,
    hurdle_pct: float = 10.0,
    carry_pct: float = 20.0,
) -> dict:
    """Institutional AIF 2/20 fee waterfall simulator (management fee + hurdle + carry)."""
    cap = max(0.1, float(capital_cr))
    yrs = max(1, min(15, int(years)))
    g = float(gross_irr_pct) / 100.0
    mf = max(0.0, float(mgmt_fee_pct)) / 100.0
    h = max(0.0, float(hurdle_pct)) / 100.0
    cy = max(0.0, float(carry_pct)) / 100.0

    gross_fv = cap * ((1.0 + g) ** yrs)
    after_mgmt_fv = cap * ((1.0 + g - mf) ** yrs)
    mgmt_fees_drag = gross_fv - after_mgmt_fv

    hurdle_fv = cap * ((1.0 + h) ** yrs)
    excess_profit = max(0.0, after_mgmt_fv - hurdle_fv)
    carry_fee = excess_profit * cy
    net_fv = after_mgmt_fv - carry_fee
    net_irr = ((net_fv / cap) ** (1.0 / yrs) - 1.0) * 100.0
    total_fee_drag = gross_fv - net_fv

    return {
        "capital_cr": round(cap, 2),
        "years": yrs,
        "gross_fv_cr": round(gross_fv, 3),
        "mgmt_fee_drag_cr": round(mgmt_fees_drag, 3),
        "carry_fee_cr": round(carry_fee, 3),
        "total_fee_drag_cr": round(total_fee_drag, 3),
        "net_fv_cr": round(net_fv, 3),
        "net_profit_cr": round(net_fv - cap, 3),
        "net_irr_pct": round(net_irr, 2),
        "gross_irr_pct": round(float(gross_irr_pct), 2),
        "hurdle_cleared": after_mgmt_fv > hurdle_fv,
    }


def _fetch_quote_row(sym: str, name: str, desc: str) -> dict:
    try:
        h = yf.Ticker(sym).history(period="5d")
        if h is not None and not h.empty:
            ltp = float(h["Close"].iloc[-1])
            prev = float(h["Close"].iloc[-2]) if len(h) > 1 else ltp
            chg_pct = ((ltp - prev) / prev) * 100.0 if prev else 0.0
            return {
                "symbol": sym,
                "name": name,
                "desc": desc,
                "price": round(ltp, 2),
                "change_pct": round(chg_pct, 2),
                "live": True,
            }
    except Exception:
        pass
    return {"symbol": sym, "name": name, "desc": desc, "price": None, "change_pct": None, "live": False}


def get_alt_markets_dashboard(force_refresh: bool = False) -> dict:
    now = time.time()
    if not force_refresh and _PROD_MEM["data"] and (now - _PROD_MEM["ts"]) < _PROD_TTL:
        return _PROD_MEM["data"]

    reits: List[dict] = []
    invits: List[dict] = []
    commodities: List[dict] = []
    with ThreadPoolExecutor(max_workers=8) as pool:
        f_reits = [pool.submit(_fetch_quote_row, *x) for x in REIT_TICKERS]
        f_invits = [pool.submit(_fetch_quote_row, *x) for x in INVIT_TICKERS]
        f_comms = [pool.submit(_fetch_quote_row, *x) for x in COMMODITY_TICKERS]
        reits = [f.result() for f in f_reits]
        invits = [f.result() for f in f_invits]
        commodities = [f.result() for f in f_comms]

    payload = {
        "aif_categories": AIF_CATEGORIES,
        "sif_strategies": SIF_STRATEGIES,
        "ladder_matrix": LADDER_MATRIX,
        "reits": reits,
        "invits": invits,
        "commodities": commodities,
        "other_products": OTHER_PRODUCTS,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    _PROD_MEM["ts"] = now
    _PROD_MEM["data"] = payload
    return payload
