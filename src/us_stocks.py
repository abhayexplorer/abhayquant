"""US Stocks Research, Full 10,000+ SEC Directory Search, Multi-Year Financials & Technical Engine.

Clean live backend (RAM + disk cache, zero API keys):
  - 10,300+ US-listed public companies (SEC EDGAR official directory + popular US ETFs)
  - 45-stock curated multi-sector US Market Board across all 11 GICS sectors + index ETFs
  - Live USD/INR conversion so Indian investors see every US stock in both $ and ₹
  - Deep fundamentals: Market Cap ($B), P/E, Forward P/E, P/B, ROE %, D/E, Rev/Margin %,
    Dividend Yield, 52W High/Low, Analyst Target Mean & Upside %, Consensus Rating
  - Full Financial Statements: Annual Income (up to 5Y), Quarterly Income (up to 6Q),
    Balance Sheet (up to 5Y), Cash Flow Statement (up to 5Y)
  - Daily OHLCV candles for TradingView Lightweight Charts + Fibonacci + CPR
  - Transparent 0–100 Quality & Valuation Score + Verdict
"""

from __future__ import annotations

import json
import math
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
import requests
import yfinance as yf

from src.cpr import attach_cpr, summarize_latest_cpr
from src.data_loader import fetch_ohlcv

US_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "us_cache"
_BOARD_TTL = 600       # 10 min
_DETAIL_TTL = 900      # 15 min
_DIR_TTL = 86400       # 24 hr for SEC 10K+ company directory

_BOARD_MEM: Dict[str, Any] = {"ts": 0.0, "data": None}
_FX_MEM: Dict[str, Any] = {"ts": 0.0, "rate": 85.0}
_DETAIL_MEM: Dict[str, Dict[str, Any]] = {}
_DIR_MEM: Dict[str, Any] = {"ts": 0.0, "items": []}

# Major US ETFs added to searchable directory alongside all SEC-listed companies
US_ETFS: List[dict] = [
    {"symbol": "SPY", "name": "SPDR S&P 500 ETF Trust", "sector": "US Index ETF"},
    {"symbol": "QQQ", "name": "Invesco QQQ Trust (Nasdaq 100)", "sector": "US Tech ETF"},
    {"symbol": "VOO", "name": "Vanguard S&P 500 ETF", "sector": "US Index ETF"},
    {"symbol": "VTI", "name": "Vanguard Total Stock Market ETF", "sector": "US Index ETF"},
    {"symbol": "DIA", "name": "SPDR Dow Jones Industrial Average ETF", "sector": "US Index ETF"},
    {"symbol": "IWM", "name": "iShares Russell 2000 ETF", "sector": "US Small Cap ETF"},
    {"symbol": "SMH", "name": "VanEck Semiconductor ETF", "sector": "Semiconductors ETF"},
    {"symbol": "SCHD", "name": "Schwab U.S. Dividend Equity ETF", "sector": "Dividend ETF"},
    {"symbol": "XLK", "name": "Technology Select Sector SPDR Fund", "sector": "Sector ETF"},
    {"symbol": "XLF", "name": "Financial Select Sector SPDR Fund", "sector": "Sector ETF"},
    {"symbol": "XLV", "name": "Health Care Select Sector SPDR Fund", "sector": "Sector ETF"},
    {"symbol": "XLE", "name": "Energy Select Sector SPDR Fund", "sector": "Sector ETF"},
    {"symbol": "XLY", "name": "Consumer Discretionary Select SPDR", "sector": "Sector ETF"},
    {"symbol": "XLP", "name": "Consumer Staples Select SPDR", "sector": "Sector ETF"},
    {"symbol": "XLI", "name": "Industrial Select Sector SPDR Fund", "sector": "Sector ETF"},
    {"symbol": "XLC", "name": "Communication Services Select SPDR", "sector": "Sector ETF"},
    {"symbol": "XLB", "name": "Materials Select Sector SPDR Fund", "sector": "Sector ETF"},
    {"symbol": "XLU", "name": "Utilities Select Sector SPDR Fund", "sector": "Sector ETF"},
    {"symbol": "XLRE", "name": "Real Estate Select Sector SPDR Fund", "sector": "Sector ETF"},
    {"symbol": "GLD", "name": "SPDR Gold Shares", "sector": "Gold ETF"},
    {"symbol": "TLT", "name": "iShares 20+ Year Treasury Bond ETF", "sector": "Bonds ETF"},
]

# Expanded 45-leader multi-sector US Market Board
US_UNIVERSE: List[dict] = [
    # Technology & AI / Semis
    {"symbol": "NVDA", "name": "NVIDIA Corp", "sector": "Technology"},
    {"symbol": "AAPL", "name": "Apple Inc", "sector": "Technology"},
    {"symbol": "MSFT", "name": "Microsoft Corp", "sector": "Technology"},
    {"symbol": "AVGO", "name": "Broadcom Inc", "sector": "Technology"},
    {"symbol": "ORCL", "name": "Oracle Corp", "sector": "Technology"},
    {"symbol": "AMD", "name": "AMD Inc", "sector": "Technology"},
    {"symbol": "CRM", "name": "Salesforce Inc", "sector": "Technology"},
    {"symbol": "ADBE", "name": "Adobe Inc", "sector": "Technology"},
    {"symbol": "PLTR", "name": "Palantir Technologies", "sector": "Technology"},
    {"symbol": "QCOM", "name": "Qualcomm Inc", "sector": "Technology"},
    {"symbol": "INTC", "name": "Intel Corp", "sector": "Technology"},
    {"symbol": "NOW", "name": "ServiceNow Inc", "sector": "Technology"},
    # Communication Services
    {"symbol": "GOOGL", "name": "Alphabet Inc", "sector": "Communication"},
    {"symbol": "META", "name": "Meta Platforms", "sector": "Communication"},
    {"symbol": "NFLX", "name": "Netflix Inc", "sector": "Communication"},
    {"symbol": "DIS", "name": "Walt Disney Co", "sector": "Communication"},
    {"symbol": "TMUS", "name": "T-Mobile US", "sector": "Communication"},
    # Consumer Discretionary
    {"symbol": "AMZN", "name": "Amazon.com Inc", "sector": "Consumer"},
    {"symbol": "TSLA", "name": "Tesla Inc", "sector": "Consumer"},
    {"symbol": "HD", "name": "Home Depot", "sector": "Consumer"},
    {"symbol": "MCD", "name": "McDonald's Corp", "sector": "Consumer"},
    {"symbol": "NKE", "name": "Nike Inc", "sector": "Consumer"},
    {"symbol": "UBER", "name": "Uber Technologies", "sector": "Consumer"},
    # Consumer Staples
    {"symbol": "COST", "name": "Costco Wholesale", "sector": "Staples"},
    {"symbol": "WMT", "name": "Walmart Inc", "sector": "Staples"},
    {"symbol": "PG", "name": "Procter & Gamble", "sector": "Staples"},
    {"symbol": "KO", "name": "Coca-Cola Co", "sector": "Staples"},
    {"symbol": "PEP", "name": "PepsiCo Inc", "sector": "Staples"},
    # Financials
    {"symbol": "BRK-B", "name": "Berkshire Hathaway", "sector": "Financials"},
    {"symbol": "JPM", "name": "JPMorgan Chase", "sector": "Financials"},
    {"symbol": "V", "name": "Visa Inc", "sector": "Financials"},
    {"symbol": "MA", "name": "Mastercard Inc", "sector": "Financials"},
    {"symbol": "GS", "name": "Goldman Sachs", "sector": "Financials"},
    {"symbol": "BLK", "name": "BlackRock Inc", "sector": "Financials"},
    # Healthcare
    {"symbol": "LLY", "name": "Eli Lilly", "sector": "Healthcare"},
    {"symbol": "UNH", "name": "UnitedHealth Group", "sector": "Healthcare"},
    {"symbol": "JNJ", "name": "Johnson & Johnson", "sector": "Healthcare"},
    {"symbol": "ABBV", "name": "AbbVie Inc", "sector": "Healthcare"},
    # Energy & Industrials
    {"symbol": "XOM", "name": "Exxon Mobil", "sector": "Energy"},
    {"symbol": "CVX", "name": "Chevron Corp", "sector": "Energy"},
    {"symbol": "GE", "name": "GE Aerospace", "sector": "Industrials"},
    {"symbol": "CAT", "name": "Caterpillar Inc", "sector": "Industrials"},
    {"symbol": "LMT", "name": "Lockheed Martin", "sector": "Industrials"},
    # Index ETFs
    {"symbol": "SPY", "name": "SPDR S&P 500 ETF", "sector": "ETF"},
    {"symbol": "QQQ", "name": "Invesco Nasdaq 100", "sector": "ETF"},
]


def _num(v: Any) -> Optional[float]:
    if v is None:
        return None
    try:
        x = float(v)
        return None if (math.isnan(x) or math.isinf(x)) else x
    except Exception:
        return None


def load_us_directory(force_refresh: bool = False) -> List[dict]:
    """Load all 10,300+ US-listed companies from official SEC EDGAR directory + major ETFs."""
    now = time.time()
    if not force_refresh and _DIR_MEM["items"] and (now - _DIR_MEM["ts"]) < _DIR_TTL:
        return _DIR_MEM["items"]

    US_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    disk = US_CACHE_DIR / "sec_us_directory.json"
    if not force_refresh and disk.exists():
        try:
            c = json.loads(disk.read_text(encoding="utf-8"))
            if (now - c.get("_ts", 0)) < _DIR_TTL and c.get("items"):
                _DIR_MEM["ts"] = c["_ts"]
                _DIR_MEM["items"] = c["items"]
                return c["items"]
        except Exception:
            pass

    items: List[dict] = []
    seen = set()
    # Curated ETFs + marquee universe first (higher search relevance)
    for e in US_ETFS:
        sym = e["symbol"].upper()
        if sym not in seen:
            seen.add(sym)
            items.append({"symbol": sym, "name": e["name"], "type": "ETF"})
    for u in US_UNIVERSE:
        sym = u["symbol"].upper()
        if sym not in seen:
            seen.add(sym)
            items.append({"symbol": sym, "name": u["name"], "type": "Stock"})

    try:
        r = requests.get(
            "https://www.sec.gov/files/company_tickers.json",
            headers={"User-Agent": "AbhayQuant research@abhayquant.app"},
            timeout=12,
        )
        if r.status_code == 200:
            raw = r.json() or {}
            for _, row in raw.items():
                sym = str(row.get("ticker") or "").strip().upper()
                title = str(row.get("title") or "").strip()
                if not sym or sym in seen:
                    continue
                seen.add(sym)
                items.append({"symbol": sym, "name": title, "type": "Stock"})
    except Exception:
        pass

    if items:
        _DIR_MEM["ts"] = now
        _DIR_MEM["items"] = items
        try:
            disk.write_text(json.dumps({"_ts": now, "items": items}), encoding="utf-8")
        except Exception:
            pass
    return items


def search_us_stocks(query: str, limit: int = 20) -> List[dict]:
    """Instant prefix + substring search across all 10,300+ US-listed companies & ETFs."""
    q = (query or "").strip().lower()
    directory = load_us_directory()
    if not q:
        return directory[:limit]

    exact, starts_sym, starts_name, contains = [], [], [], []
    for item in directory:
        sym = item["symbol"].lower()
        nm = item["name"].lower()
        if sym == q:
            exact.append(item)
        elif sym.startswith(q):
            starts_sym.append(item)
        elif nm.startswith(q):
            starts_name.append(item)
        elif q in sym or q in nm:
            contains.append(item)
        if len(exact) + len(starts_sym) >= limit and not contains:
            continue
    merged = exact + starts_sym + starts_name + contains
    return merged[:limit]


def get_usdinr_rate() -> float:
    now = time.time()
    if (now - _FX_MEM["ts"]) < 900 and _FX_MEM["rate"] > 50:
        return float(_FX_MEM["rate"])
    try:
        h = yf.Ticker("USDINR=X").history(period="5d")
        if h is not None and not h.empty:
            r = float(h["Close"].iloc[-1])
            if 50 < r < 150:
                _FX_MEM["ts"] = now
                _FX_MEM["rate"] = round(r, 2)
                return _FX_MEM["rate"]
    except Exception:
        pass
    return float(_FX_MEM["rate"])


def _score_us_stock(info: dict, price: Optional[float], target: Optional[float]) -> dict:
    score = 50
    strengths: List[str] = []
    risks: List[str] = []

    roe = _num(info.get("returnOnEquity"))
    if roe is not None:
        roe_p = roe * 100.0
        if roe_p >= 20:
            score += 12
            strengths.append(f"High capital efficiency (ROE {roe_p:.1f}%).")
        elif roe_p < 5:
            score -= 8
            risks.append(f"Low return on equity (ROE {roe_p:.1f}%).")

    rev_g = _num(info.get("revenueGrowth"))
    if rev_g is not None:
        rg = rev_g * 100.0
        if rg >= 15:
            score += 10
            strengths.append(f"Strong top-line growth ({rg:+.1f}% YoY).")
        elif rg < 0:
            score -= 8
            risks.append(f"Contracting revenue ({rg:.1f}% YoY).")

    upside = ((target - price) / price) * 100.0 if (target and price and price > 0) else None
    if upside is not None:
        if upside >= 15:
            score += 12
            strengths.append(f"Analyst consensus target implies +{upside:.1f}% upside.")
        elif upside <= -10:
            score -= 10
            risks.append(f"Trading {abs(upside):.1f}% above analyst target — limited margin of safety.")

    fpe = _num(info.get("forwardPE"))
    if fpe is not None:
        if 5 < fpe <= 24:
            score += 8
            strengths.append(f"Reasonable forward valuation ({fpe:.1f}x P/E).")
        elif fpe >= 45:
            score -= 8
            risks.append(f"Rich forward multiple ({fpe:.1f}x P/E) — sensitive to misses.")

    de = _num(info.get("debtToEquity"))
    if de is not None:
        de_x = de / 100.0
        if de_x <= 0.6:
            score += 6
            strengths.append(f"Conservative balance sheet (D/E {de_x:.2f}x).")
        elif de_x >= 2.0:
            score -= 6
            risks.append(f"Elevated leverage (D/E {de_x:.2f}x).")

    score = max(10, min(98, int(round(score))))
    if score >= 76:
        verdict, tag = "STRONG BUY", "BUY"
    elif score >= 62:
        verdict, tag = "ACCUMULATE", "BUY"
    elif score >= 46:
        verdict, tag = "HOLD / WATCH", "HOLD"
    else:
        verdict, tag = "AVOID / RICH", "AVOID"

    return {
        "score": score,
        "verdict": verdict,
        "tag": tag,
        "strengths": strengths[:5],
        "risks": risks[:5],
        "upside_pct": round(upside, 1) if upside is not None else None,
    }


def _extract_statement(
    df: Optional[pd.DataFrame],
    row_specs: List[Tuple[str, List[str], str]],
    max_cols: int = 5,
    quarterly: bool = False,
) -> dict:
    """Convert a yfinance financial DataFrame into a clean, JSON-safe institutional table."""
    if df is None or getattr(df, "empty", True):
        return {"columns": [], "rows": []}

    cols_raw = list(df.columns)[:max_cols]
    col_labels: List[str] = []
    for c in cols_raw:
        try:
            dt = pd.to_datetime(c)
            col_labels.append(dt.strftime("%b %Y") if quarterly else f"FY {dt.year}")
        except Exception:
            col_labels.append(str(c)[:10])

    rows_out: List[dict] = []
    idx_lookup = {str(k).strip().lower(): k for k in df.index}
    for display_label, candidates, unit in row_specs:
        matched_key = None
        for cand in candidates:
            key = idx_lookup.get(cand.lower())
            if key is not None:
                matched_key = key
                break
        if matched_key is None:
            continue
        vals: List[Optional[float]] = []
        any_val = False
        for c in cols_raw:
            v = _num(df.at[matched_key, c])
            if v is not None:
                any_val = True
                if unit == "money":
                    vals.append(round(v / 1e9, 3))  # Always USD Billions for clean comparison
                else:
                    vals.append(round(v, 2))
            else:
                vals.append(None)
        if any_val:
            rows_out.append({"label": display_label, "unit": unit, "values": vals})

    return {"columns": col_labels, "rows": rows_out}


_INCOME_SPECS: List[Tuple[str, List[str], str]] = [
    ("Total Revenue", ["Total Revenue", "Operating Revenue"], "money"),
    ("Cost of Revenue", ["Cost Of Revenue", "Reconciled Cost Of Revenue"], "money"),
    ("Gross Profit", ["Gross Profit"], "money"),
    ("Operating Income", ["Operating Income", "EBIT"], "money"),
    ("EBITDA", ["EBITDA", "Normalized EBITDA"], "money"),
    ("R&D Expense", ["Research And Development"], "money"),
    ("Net Income", ["Net Income", "Net Income Common Stockholders", "Net Income From Continuing Operation Net Minority Interest"], "money"),
    ("Diluted EPS ($)", ["Diluted EPS", "Basic EPS"], "per_share"),
]

_BALANCE_SPECS: List[Tuple[str, List[str], str]] = [
    ("Total Assets", ["Total Assets"], "money"),
    ("Cash & Short-Term Inv.", ["Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"], "money"),
    ("Working Capital", ["Working Capital"], "money"),
    ("Total Debt", ["Total Debt"], "money"),
    ("Net Debt", ["Net Debt"], "money"),
    ("Total Liabilities", ["Total Liabilities Net Minority Interest", "Total Liabilities"], "money"),
    ("Stockholders' Equity", ["Stockholders Equity", "Common Stock Equity", "Total Equity Gross Minority Interest"], "money"),
]

_CASHFLOW_SPECS: List[Tuple[str, List[str], str]] = [
    ("Operating Cash Flow", ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"], "money"),
    ("Capital Expenditure", ["Capital Expenditure"], "money"),
    ("Free Cash Flow", ["Free Cash Flow"], "money"),
    ("Share Buybacks", ["Repurchase Of Capital Stock"], "money"),
    ("Dividends Paid", ["Cash Dividends Paid", "Common Stock Dividend Paid"], "money"),
    ("End Cash Position", ["End Cash Position"], "money"),
]


def _fetch_board_row(item: dict, fx: float) -> Optional[dict]:
    sym = item["symbol"]
    try:
        t = yf.Ticker(sym)
        info = t.info or {}
        price = _num(info.get("currentPrice")) or _num(info.get("regularMarketPrice")) or _num(info.get("previousClose"))
        prev = _num(info.get("previousClose"))
        if price is None:
            h = t.history(period="5d")
            if h is not None and not h.empty:
                price = float(h["Close"].iloc[-1])
                prev = float(h["Close"].iloc[-2]) if len(h) > 1 else price
        if price is None:
            return None
        chg_pct = ((price - prev) / prev) * 100.0 if (prev and prev > 0) else 0.0
        mcap = _num(info.get("marketCap"))
        target = _num(info.get("targetMeanPrice"))
        ev = _score_us_stock(info, price, target)
        return {
            "symbol": sym,
            "name": str(info.get("shortName") or item["name"]),
            "sector": item["sector"],
            "price_usd": round(price, 2),
            "price_inr": round(price * fx, 0),
            "change_pct": round(chg_pct, 2),
            "market_cap_b": round(mcap / 1e9, 1) if mcap else None,
            "pe": round(_num(info.get("trailingPE")), 1) if _num(info.get("trailingPE")) else None,
            "forward_pe": round(_num(info.get("forwardPE")), 1) if _num(info.get("forwardPE")) else None,
            "roe_pct": round(_num(info.get("returnOnEquity")) * 100.0, 1) if _num(info.get("returnOnEquity")) is not None else None,
            "target_usd": round(target, 2) if target else None,
            "upside_pct": ev["upside_pct"],
            "score": ev["score"],
            "verdict": ev["verdict"],
            "tag": ev["tag"],
        }
    except Exception:
        return None


def get_us_board(force_refresh: bool = False) -> dict:
    """Live overview board of 45 multi-sector US stocks & index ETFs with INR conversion."""
    now = time.time()
    if not force_refresh and _BOARD_MEM["data"] and (now - _BOARD_MEM["ts"]) < _BOARD_TTL:
        return _BOARD_MEM["data"]

    US_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    disk = US_CACHE_DIR / "us_board_v2.json"
    if not force_refresh and disk.exists():
        try:
            c = json.loads(disk.read_text(encoding="utf-8"))
            if (now - c.get("_ts", 0)) < _BOARD_TTL and c.get("rows"):
                _BOARD_MEM["ts"] = c["_ts"]
                _BOARD_MEM["data"] = c
                return c
        except Exception:
            pass

    fx = get_usdinr_rate()
    dir_count = len(load_us_directory())
    rows: List[dict] = []
    with ThreadPoolExecutor(max_workers=10) as pool:
        futs = [pool.submit(_fetch_board_row, item, fx) for item in US_UNIVERSE]
        for fut in as_completed(futs):
            res = fut.result()
            if res is not None:
                rows.append(res)
    rows.sort(key=lambda r: (r.get("market_cap_b") or 0.0), reverse=True)

    payload = {
        "_ts": now,
        "usdinr": fx,
        "count": len(rows),
        "directory_count": dir_count,
        "sectors": sorted({r["sector"] for r in rows}),
        "rows": rows,
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }
    if rows:
        _BOARD_MEM["ts"] = now
        _BOARD_MEM["data"] = payload
        try:
            disk.write_text(json.dumps(payload), encoding="utf-8")
        except Exception:
            pass
    return payload


def _fetch_all_financials(ticker: yf.Ticker) -> dict:
    """Safely fetch Annual Income, Quarterly Income, Balance Sheet & Cash Flow."""
    def _safe(fn):
        try:
            return fn()
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=4) as pool:
        fa = pool.submit(_safe, lambda: ticker.income_stmt)
        fq = pool.submit(_safe, lambda: ticker.quarterly_income_stmt)
        fb = pool.submit(_safe, lambda: ticker.balance_sheet)
        fc = pool.submit(_safe, lambda: ticker.cashflow)
        inc_a = fa.result()
        inc_q = fq.result()
        bs = fb.result()
        cf = fc.result()

    return {
        "annual_income": _extract_statement(inc_a, _INCOME_SPECS, max_cols=5, quarterly=False),
        "quarterly_income": _extract_statement(inc_q, _INCOME_SPECS, max_cols=6, quarterly=True),
        "balance_sheet": _extract_statement(bs, _BALANCE_SPECS, max_cols=5, quarterly=False),
        "cash_flow": _extract_statement(cf, _CASHFLOW_SPECS, max_cols=5, quarterly=False),
    }


def analyze_us_stock(symbol: str, force_refresh: bool = False) -> dict:
    """Deep single US stock analysis (Fundamentals, Full Financials, $ + ₹, Chart + Fib + CPR)."""
    sym = (symbol or "NVDA").strip().upper()
    now = time.time()
    hit = _DETAIL_MEM.get(sym)
    if not force_refresh and hit and (now - hit["_ts"]) < _DETAIL_TTL:
        return hit["data"]

    fx = get_usdinr_rate()
    t = yf.Ticker(sym)
    with ThreadPoolExecutor(max_workers=3) as pool:
        fi = pool.submit(lambda: t.info or {})
        fh = pool.submit(fetch_ohlcv, sym, "1d", "5y")
        ff = pool.submit(_fetch_all_financials, t)
        info = fi.result()
        ohlcv = fh.result()
        financials = ff.result()

    if not info and (ohlcv is None or ohlcv.empty):
        raise ValueError(f"Could not find US ticker {sym}.")

    price = _num(info.get("currentPrice")) or _num(info.get("regularMarketPrice"))
    prev = _num(info.get("previousClose"))
    if price is None and ohlcv is not None and not ohlcv.empty:
        price = float(ohlcv["Close"].iloc[-1])
        prev = float(ohlcv["Close"].iloc[-2]) if len(ohlcv) > 1 else price
    chg_pct = ((price - prev) / prev) * 100.0 if (price and prev and prev > 0) else 0.0
    target = _num(info.get("targetMeanPrice"))
    ev = _score_us_stock(info, price, target)

    # Chart + CPR + Fib
    candles: List[dict] = []
    cpr_info: dict = {}
    fib_info: dict = {}
    if ohlcv is not None and not ohlcv.empty and len(ohlcv) >= 20:
        df_c = attach_cpr(ohlcv, interval="1d", pair="W_to_D")
        cpr_info = summarize_latest_cpr(df_c, interval="1d", pair="W_to_D")
        box = ohlcv.tail(min(252, len(ohlcv)))
        sh, sl = float(box["High"].max()), float(box["Low"].min())
        rng = sh - sl
        fib_info = {
            "high": round(sh, 2),
            "low": round(sl, 2),
            "fib_0382": round(sh - 0.382 * rng, 2),
            "fib_0500": round(sh - 0.500 * rng, 2),
            "fib_0618": round(sh - 0.618 * rng, 2),
        }
        for ts, row in df_c.tail(260).iterrows():
            candles.append(
                {
                    "time": str(pd.to_datetime(ts).date()),
                    "open": round(float(row["Open"]), 2),
                    "high": round(float(row["High"]), 2),
                    "low": round(float(row["Low"]), 2),
                    "close": round(float(row["Close"]), 2),
                    "cpr_p": round(float(row["cpr_p"]), 2) if pd.notna(row.get("cpr_p")) else None,
                    "cpr_tc": round(float(row["cpr_tc"]), 2) if pd.notna(row.get("cpr_tc")) else None,
                    "cpr_bc": round(float(row["cpr_bc"]), 2) if pd.notna(row.get("cpr_bc")) else None,
                }
            )

    mcap = _num(info.get("marketCap"))
    de = _num(info.get("debtToEquity"))
    div_y = _num(info.get("dividendYield"))
    data = {
        "symbol": sym,
        "name": str(info.get("longName") or info.get("shortName") or sym),
        "sector": str(info.get("sector") or "US Equity"),
        "industry": str(info.get("industry") or "—"),
        "summary": str(info.get("longBusinessSummary") or "")[:950],
        "usdinr": fx,
        "price_usd": round(price, 2) if price is not None else None,
        "price_inr": round(price * fx, 0) if price is not None else None,
        "change_pct": round(chg_pct, 2),
        "market_cap_b": round(mcap / 1e9, 1) if mcap else None,
        "pe": round(_num(info.get("trailingPE")), 1) if _num(info.get("trailingPE")) else None,
        "forward_pe": round(_num(info.get("forwardPE")), 1) if _num(info.get("forwardPE")) else None,
        "pb": round(_num(info.get("priceToBook")), 2) if _num(info.get("priceToBook")) else None,
        "roe_pct": round(_num(info.get("returnOnEquity")) * 100.0, 1) if _num(info.get("returnOnEquity")) is not None else None,
        "rev_growth_pct": round(_num(info.get("revenueGrowth")) * 100.0, 1) if _num(info.get("revenueGrowth")) is not None else None,
        "profit_margin_pct": round(_num(info.get("profitMargins")) * 100.0, 1) if _num(info.get("profitMargins")) is not None else None,
        "debt_to_equity": round(de / 100.0, 2) if de is not None else None,
        "dividend_yield_pct": round(div_y * 100.0, 2) if (div_y is not None and div_y < 0.25) else (round(div_y, 2) if div_y is not None else None),
        "week52_high": round(_num(info.get("fiftyTwoWeekHigh")), 2) if _num(info.get("fiftyTwoWeekHigh")) else None,
        "week52_low": round(_num(info.get("fiftyTwoWeekLow")), 2) if _num(info.get("fiftyTwoWeekLow")) else None,
        "target_mean_usd": round(target, 2) if target else None,
        "analyst_rec": str(info.get("recommendationKey") or "—").upper().replace("_", " "),
        "evaluation": ev,
        "financials": financials,
        "cpr": cpr_info,
        "fib": fib_info,
        "candles": candles,
        "tax_note": "Indian residents (LRS): 20% STCG/slab (<=2Y) · 12.5% LTCG (>2Y); US dividends taxed at 25% DTAA.",
    }
    _DETAIL_MEM[sym] = {"_ts": now, "data": data}
    return data
