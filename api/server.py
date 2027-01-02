"""FastAPI Trading Signal, Backtest & Webhook API for the 0.382 / 0.618 Fibonacci Strategy.

Start locally with:
    uvicorn api.server:app --reload --port 8000

Then open interactive API docs at:
    http://127.0.0.1:8000/docs
"""

from __future__ import annotations

from pathlib import Path
from typing import List, Optional
from datetime import datetime, timezone
import csv
import io
import json
import uuid

import pandas as pd
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.backtester import (
    StrategyConfig,
    evaluate_signal_at_bar,
    prepare_dataframe,
    run_backtest,
)
from src.brokers.base import OrderRequest
from src.brokers.paper import PaperBroker
from src.data_loader import fetch_ohlcv
from src.fib_engine import AnchorConfig, DEFAULT_LEVELS
from src.metrics import compute_metrics, regime_breakdown
from src.risk import RiskConfig, calculate_position_size
from src.universes import (
    TICKER_STRIP,
    UNIVERSES,
    get_symbol_name,
    get_universe_items,
    list_universe_meta,
)
from src.live_feed import (
    fetch_bulk_quotes,
    fetch_live_quote,
    load_broker_config,
    masked_broker_config,
    save_broker_config,
)
from src.notifier import (
    format_alert_message,
    load_whatsapp_config,
    masked_whatsapp_config,
    save_whatsapp_config,
    send_whatsapp_message,
)
from src.trade_plan import (
    build_reason_text,
    build_trade_economics,
    format_avg_bars_hold,
    get_style_meta,
)
from src.mtf_engine import MTFConfig, build_mtf_dataframe, run_mtf_backtest
from src.cpr import attach_cpr, summarize_latest_cpr
from src.cpr_strategy import PivotBossConfig, STRATEGIES as CPR_STRATEGIES, compute_trend_change_radar, evaluate_cpr_5_gates, run_pivot_boss_backtest, select_regime_adaptive_cpr
from src.mutual_funds import POPULAR_FUNDS, analyze_mutual_fund, fetch_mf_intel, search_mutual_funds
from src.etf_analyzer import POPULAR_ETFS, analyze_etf, fetch_nse_etf_universe, search_etfs
from src.compare_engine import POPULAR_BATTLES, compare_assets
from src.fixed_income import compare_fixed_income_post_tax, fetch_earnings_and_actions, get_fixed_income_dashboard
from src.alt_markets import (
    fetch_live_aif_catalog,
    fetch_live_sif_catalog,
    get_alt_markets_dashboard,
    simulate_aif_waterfall,
)
from src.advisor_engine import ask_abhayquant, build_portfolio_plan
from src.ipo_engine import get_ipo_dashboard, get_ipo_detail, get_ipo_gmp_history
from src.us_stocks import analyze_us_stock, get_us_board, search_us_stocks
from src.recommendations import get_market_recommendations
from src.sector_leaders import get_sector_leaders
from src.analyst_hub import analyze_stock_analysts, get_analyst_dashboard
from src.research_reports import get_research_dashboard, search_stock_research_reports
from src.report_exporter import (
    DEFAULT_SECTIONS as EXPORT_DEFAULT_SECTIONS,
    build_stock_excel_bytes,
    build_stock_pdf_bytes,
    collect_stock_export_bundle,
)
from src.pitch_deck import build_pitch_deck_pdf_bytes
from src.portfolio_xray import analyze_portfolio_xray, parse_portfolio_csv
from src.cams_parser import parse_cams_pdf_bytes, parse_cams_text
from src.red_flag_scanner import scan_governance_red_flags
from src.watchlist_alerts import evaluate_watchlist_alerts
from src.fii_dii import get_fii_dii_dashboard
from src.screener_engine import filter_screener_rows, get_screener_dataset
from src.ai_assistant import ask_ai_assistant
from src.outlook import compute_index_xray, compute_market_outlook
from src.indian_stocks import get_master_stats, resolve_symbol_alias, search_stocks, sync_nse_master
from src.fundamentals import get_stock_fundamentals
from src.stock_intel import detect_peer_group, get_stock_intel
from concurrent.futures import ThreadPoolExecutor, as_completed
import time as _time

app = FastAPI(
    title="Fibonacci 0.382 / 0.618 Algo API",
    version="1.0.0",
    description="Live Fib level calculator, signal engine, backtester, and paper-trading webhook API.",
)
STATIC_DIR = Path(__file__).resolve().parent / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
app.add_middleware(GZipMiddleware, minimum_size=500)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.middleware("http")
async def _cache_headers(request, call_next):
    resp = await call_next(request)
    path = request.url.path or ""
    ctype = (resp.headers.get("content-type") or "").lower()
    if path.startswith("/static/"):
        resp.headers["Cache-Control"] = "public, max-age=120"
    elif "text/html" in ctype:
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return resp


@app.get("/favicon.ico", include_in_schema=False)
def favicon() -> Response:
    return Response(status_code=204)


@app.get("/manifest.json", include_in_schema=False)
def manifest_json() -> Response:
    return Response(
        content=MANIFEST_PATH.read_text(encoding="utf-8"),
        media_type="application/manifest+json",
    )
broker = PaperBroker(initial_equity=100_000.0)
DASHBOARD_PATH = Path(__file__).resolve().parent / "dashboard.html"
SIMPLE_PATH = Path(__file__).resolve().parent / "simple.html"
OUTLOOK_PATH = Path(__file__).resolve().parent / "outlook.html"
VALUATION_PATH = Path(__file__).resolve().parent / "valuation.html"
SHELL_PATH = Path(__file__).resolve().parent / "shell.html"
MF_PATH = Path(__file__).resolve().parent / "mutual_funds.html"
ETF_PATH = Path(__file__).resolve().parent / "etf.html"
COMPARE_PATH = Path(__file__).resolve().parent / "compare.html"
BONDS_PATH = Path(__file__).resolve().parent / "bonds.html"
ALT_PATH = Path(__file__).resolve().parent / "alt_markets.html"
ADVISOR_PATH = Path(__file__).resolve().parent / "advisor.html"
IPO_PATH = Path(__file__).resolve().parent / "ipo.html"
US_PATH = Path(__file__).resolve().parent / "us_stocks.html"
REC_PATH = Path(__file__).resolve().parent / "recommendations.html"
SECTOR_LEADERS_PATH = Path(__file__).resolve().parent / "sector_leaders.html"
ANALYST_PATH = Path(__file__).resolve().parent / "analyst_calls.html"
RESEARCH_PATH = Path(__file__).resolve().parent / "research_reports.html"
EXPORT_PATH = Path(__file__).resolve().parent / "export.html"
SIP_CALC_PATH = Path(__file__).resolve().parent / "sip_calculator.html"
PITCH_PATH = Path(__file__).resolve().parent / "pitch.html"
XRAY_PATH = Path(__file__).resolve().parent / "portfolio_xray.html"
WATCHLIST_PATH = Path(__file__).resolve().parent / "watchlist.html"
REDFLAG_PATH = Path(__file__).resolve().parent / "red_flag.html"
FII_DII_PATH = Path(__file__).resolve().parent / "fii_dii.html"
SCREENER_PATH = Path(__file__).resolve().parent / "screener.html"
MANIFEST_PATH = STATIC_DIR / "manifest.json"
ALERTS_PATH = Path(__file__).resolve().parent.parent / "data" / "alerts.json"
WATCHLIST = [
    ("^NSEI", "NIFTY 50"),
    ("^NSEBANK", "BANK NIFTY"),
    ("RELIANCE.NS", "Reliance"),
    ("TCS.NS", "TCS"),
    ("SPY", "S&P 500"),
    ("QQQ", "Nasdaq 100"),
    ("BTC-USD", "Bitcoin"),
    ("ETH-USD", "Ethereum"),
    ("GC=F", "Gold"),
    ("EURUSD=X", "EUR/USD"),
]
PERIOD_MAP = {"5m": "60d", "15m": "60d", "1h": "730d", "4h": "730d", "1d": "10y", "1wk": "20y"}
ANNUAL_MAP = {"5m": 18900, "15m": 6300, "1h": 1638, "4h": 504, "1d": 252, "1wk": 52}


class Candle(BaseModel):
    timestamp: str
    open: float
    high: float
    low: float
    close: float
    volume: float = 0.0


class SignalRequest(BaseModel):
    symbol: str = "RELIANCE.NS"
    candles: List[Candle] = Field(..., min_length=30)
    anchor_method: str = "swing_pivot"
    pivot_left: int = 5
    pivot_right: int = 5
    entry_mode: str = "retest_limit"     # close_cross | wick_break | retest_limit
    retest_wait_bars: int = 6
    allow_short: bool = True
    sl_mode: str = "fib_outer"
    tp_mode: str = "scale_be"            # next_level | rr_1 | rr_2 | rr_3 | partial_trail | scale_be
    use_trend_filter: bool = True
    use_adx_filter: bool = False
    use_rsi_filter: bool = True
    adx_min: float = 20.0
    equity: float = 100_000.0
    risk_per_trade_pct: float = 1.0


class BacktestRequest(BaseModel):
    symbol: str = "^NSEI"
    interval: str = "1d"
    period: str = "10y"
    anchor_method: str = "swing_pivot"
    pivot_left: int = 5
    pivot_right: int = 5
    period_freq: str = "W"
    entry_mode: str = "retest_limit"
    retest_wait_bars: int = 6
    allow_short: bool = True
    sl_mode: str = "fib_outer"
    tp_mode: str = "scale_be"
    use_trend_filter: bool = True
    use_adx_filter: bool = False
    use_rsi_filter: bool = True
    adx_min: float = 20.0
    use_volume_filter: bool = False
    min_body_ratio: float = 0.0
    min_box_atr_mult: float = 0.0
    max_trades_per_box: int = 0
    commission_bps: float = 3.0
    slippage_bps: float = 2.0
    initial_capital: float = 100_000.0
    risk_per_trade_pct: float = 1.0


class WebhookAlert(BaseModel):
    symbol: str
    action: str  # BUY | SELL | LONG | SHORT
    price: float
    stop_loss: float
    take_profit: Optional[float] = None
    tag: str = "tradingview_webhook"


def _candles_to_df(candles: List[Candle]) -> pd.DataFrame:
    df = pd.DataFrame(
        [
            {
                "Datetime": c.timestamp,
                "Open": c.open,
                "High": c.high,
                "Low": c.low,
                "Close": c.close,
                "Volume": c.volume,
            }
            for c in candles
        ]
    )
    df["Datetime"] = pd.to_datetime(df["Datetime"])
    df = df.set_index("Datetime").sort_index()
    return df


@app.get("/", response_class=HTMLResponse)
def unified_shell() -> str:
    """Unified Groww / Zerodha style top-tab portal (Stock Hub, Simple Desk, Market Outlook, Pro Studio)."""
    return SHELL_PATH.read_text(encoding="utf-8")


@app.get("/mutual-funds", response_class=HTMLResponse)
def mutual_funds_page() -> str:
    """In-depth Indian Mutual Funds Analyzer (AMFI + Groww + Kuvera)."""
    return MF_PATH.read_text(encoding="utf-8")


@app.get("/api/mf/popular")
def api_mf_popular() -> list:
    return POPULAR_FUNDS


@app.get("/api/mf/search")
def api_mf_search(q: str = Query(""), limit: int = Query(18, ge=1, le=40)) -> list:
    return search_mutual_funds(query=q, limit=limit)


@app.get("/api/mf/analyze")
def api_mf_analyze(
    code: str = Query("122639"),
    search_id: str = Query(""),
    refresh: bool = Query(False),
) -> dict:
    try:
        return analyze_mutual_fund(scheme_code=code, search_id=search_id, force_refresh=refresh)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/mf/intel")
def api_mf_intel(
    code: str = Query("122639"),
    name: str = Query(""),
    amc: str = Query(""),
) -> dict:
    return fetch_mf_intel(code=code, name=name, amc=amc) from exc


@app.get("/api/mf/compare-popular")
def api_mf_compare_popular() -> dict:
    def _one(item: dict) -> Optional[dict]:
        try:
            d = analyze_mutual_fund(item["code"], force_refresh=False)
            return {
                "code": d["scheme_code"],
                "name": d["name"],
                "sub_category": d.get("sub_category") or item["cat"],
                "aum_cr": d.get("aum_cr"),
                "expense_ratio": d.get("expense_ratio"),
                "rating": d.get("rating"),
                "r1y": d["trailing"].get("1y"),
                "r3y": d["trailing"].get("3y"),
                "r5y": d["trailing"].get("5y"),
                "alpha": d["risk"].get("alpha"),
                "sharpe": d["risk"].get("sharpe"),
                "score": d["evaluation"]["score"],
                "verdict": d["evaluation"]["verdict"],
            }
        except Exception:
            return None

    rows: list = []
    with ThreadPoolExecutor(max_workers=5) as pool:
        futs = [pool.submit(_one, x) for x in POPULAR_FUNDS]
        for fut in as_completed(futs):
            res = fut.result()
            if res is not None:
                rows.append(res)
    rows.sort(key=lambda x: x["score"], reverse=True)
    return {"count": len(rows), "rows": rows}


@app.get("/etf", response_class=HTMLResponse)
def etf_page() -> str:
    """In-depth Indian ETF Analyzer (NSE Live + Groww + AMFI + Yahoo Finance)."""
    return ETF_PATH.read_text(encoding="utf-8")


@app.get("/api/etf/popular")
def api_etf_popular() -> list:
    return POPULAR_ETFS


@app.get("/api/etf/screener")
def api_etf_screener(
    q: str = Query(""),
    category: str = Query("All"),
    sort_by: str = Query("traded_val_cr"),
    limit: int = Query(60, ge=1, le=200),
) -> dict:
    uni = fetch_nse_etf_universe()
    rows = search_etfs(query=q, category=category, sort_by=sort_by, limit=limit)
    cats = sorted(set(r.get("category", "Equity Index") for r in (uni.get("rows") or [])))
    return {
        "total_universe": len(uni.get("rows") or []),
        "timestamp": uni.get("timestamp") or "",
        "categories": ["All"] + cats,
        "count": len(rows),
        "rows": rows,
    }


@app.get("/api/etf/search")
def api_etf_search(q: str = Query(""), limit: int = Query(18, ge=1, le=40)) -> list:
    return search_etfs(query=q, limit=limit)


@app.get("/api/etf/analyze")
def api_etf_analyze(symbol: str = Query("NIFTYBEES"), refresh: bool = Query(False)) -> dict:
    try:
        return analyze_etf(symbol=symbol, force_refresh=refresh)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/etf/compare-popular")
def api_etf_compare_popular() -> dict:
    def _one(item: dict) -> Optional[dict]:
        try:
            d = analyze_etf(item["symbol"], force_refresh=False)
            return {
                "symbol": d["symbol"],
                "name": d["name"],
                "category": d["category"],
                "ltp": d.get("ltp"),
                "inav": d.get("inav"),
                "premium_pct": d.get("premium_pct"),
                "aum_cr": d.get("aum_cr"),
                "expense_ratio": d.get("expense_ratio"),
                "avg_tv20_cr": d.get("avg_traded_val_20d_cr"),
                "liquidity_grade": d.get("liquidity_grade"),
                "r1y": d["trailing"].get("1y"),
                "r3y": d["trailing"].get("3y"),
                "r5y": d["trailing"].get("5y"),
                "sharpe": d["risk"].get("sharpe"),
                "max_dd": d["risk"].get("max_drawdown_pct"),
                "score": d["evaluation"]["score"],
                "verdict": d["evaluation"]["verdict"],
                "tag": d["evaluation"]["tag"],
            }
        except Exception:
            return None

    rows: list = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_one, x) for x in POPULAR_ETFS[:12]]
        for fut in as_completed(futs):
            res = fut.result()
            if res is not None:
                rows.append(res)
    rows.sort(key=lambda x: x["score"], reverse=True)
    return {"count": len(rows), "rows": rows}


@app.get("/compare", response_class=HTMLResponse)
def compare_page() -> str:
    """Universal Side-by-Side Comparison (Stocks + Mutual Funds + ETFs)."""
    return COMPARE_PATH.read_text(encoding="utf-8")


@app.get("/api/compare/presets")
def api_compare_presets() -> list:
    return POPULAR_BATTLES


class CompareRequest(BaseModel):
    items: List[dict] = Field(..., min_length=2, max_length=4)
    years: int = 3


@app.post("/api/compare/run")
def api_compare_run(req: CompareRequest) -> dict:
    try:
        return compare_assets(items=req.items, chart_years=req.years)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/bonds", response_class=HTMLResponse)
def bonds_page() -> str:
    """Bonds, Sovereign Gold Bonds (SGB), Post-Tax FD Comparator & Earnings Calendar."""
    return BONDS_PATH.read_text(encoding="utf-8")


@app.get("/api/bonds/dashboard")
def api_bonds_dashboard(refresh: bool = Query(False)) -> dict:
    return get_fixed_income_dashboard(force_refresh=refresh)


@app.get("/api/bonds/post-tax")
def api_bonds_post_tax(
    principal: float = Query(100000.0, ge=1000),
    years: int = Query(5, ge=1, le=30),
    tax_slab_pct: float = Query(30.0, ge=0, le=45),
    fd_rate_pct: float = Query(7.0, ge=0, le=20),
    debt_etf_pct: float = Query(7.2, ge=0, le=20),
    gold_cagr_pct: float = Query(10.0, ge=-10, le=30),
    sgb_coupon_pct: float = Query(1.2, ge=0, le=5),
) -> dict:
    return compare_fixed_income_post_tax(
        principal=principal,
        years=years,
        tax_slab_pct=tax_slab_pct,
        fd_rate_pct=fd_rate_pct,
        debt_etf_pct=debt_etf_pct,
        gold_cagr_pct=gold_cagr_pct,
        sgb_coupon_pct=sgb_coupon_pct,
    )


@app.get("/api/earnings/calendar")
def api_earnings_calendar(symbols: str = Query(""), refresh: bool = Query(False)) -> dict:
    extras = [s.strip() for s in symbols.split(",") if s.strip()] if symbols else None
    return fetch_earnings_and_actions(extra_symbols=extras, force_refresh=refresh)


@app.get("/alt", response_class=HTMLResponse)
def alt_markets_page() -> str:
    """Institutional AIF, SIF & Market Products Hub."""
    return ALT_PATH.read_text(encoding="utf-8")


@app.get("/api/alt/dashboard")
def api_alt_dashboard(refresh: bool = Query(False)) -> dict:
    return get_alt_markets_dashboard(force_refresh=refresh)


@app.get("/api/alt/sifs")
def api_alt_sifs(refresh: bool = Query(False)) -> dict:
    return fetch_live_sif_catalog(force_refresh=refresh)


@app.get("/api/alt/aifs")
def api_alt_aifs(refresh: bool = Query(False)) -> dict:
    return fetch_live_aif_catalog(force_refresh=refresh)


@app.get("/api/alt/aif-waterfall")
def api_alt_aif_waterfall(
    capital_cr: float = Query(1.0, ge=0.1),
    gross_irr_pct: float = Query(18.0, ge=-20, le=60),
    years: int = Query(5, ge=1, le=15),
    mgmt_fee_pct: float = Query(2.0, ge=0, le=5),
    hurdle_pct: float = Query(10.0, ge=0, le=25),
    carry_pct: float = Query(20.0, ge=0, le=40),
) -> dict:
    return simulate_aif_waterfall(
        capital_cr=capital_cr,
        gross_irr_pct=gross_irr_pct,
        years=years,
        mgmt_fee_pct=mgmt_fee_pct,
        hurdle_pct=hurdle_pct,
        carry_pct=carry_pct,
    )


class PortfolioPlanRequest(BaseModel):
    capital: float = 1_000_000.0
    monthly_sip: float = 0.0
    years: int = 5
    risk_profile: str = "moderate"
    goal: str = "wealth"
    tax_slab_pct: float = 30.0
    include_alts: bool = True


class AskBotRequest(BaseModel):
    question: str


@app.get("/advisor", response_class=HTMLResponse)
def advisor_page() -> str:
    """Ask AbhayQuant Bot & Personalized Multi-Asset Portfolio Architect."""
    return ADVISOR_PATH.read_text(encoding="utf-8")


@app.post("/api/advisor/portfolio")
def api_advisor_portfolio(req: PortfolioPlanRequest) -> dict:
    try:
        return build_portfolio_plan(
            capital=req.capital,
            monthly_sip=req.monthly_sip,
            years=req.years,
            risk_profile=req.risk_profile,
            goal=req.goal,
            tax_slab_pct=req.tax_slab_pct,
            include_alts=req.include_alts,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/advisor/ask")
def api_advisor_ask(req: AskBotRequest) -> dict:
    try:
        return ask_ai_assistant(req.question, user=None)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/ipo", response_class=HTMLResponse)
def ipo_page() -> str:
    """Indian IPO & Live GMP Intelligence Hub."""
    return IPO_PATH.read_text(encoding="utf-8")


@app.get("/api/ipo/dashboard")
def api_ipo_dashboard(refresh: bool = Query(False)) -> dict:
    return get_ipo_dashboard(force_refresh=refresh)


@app.get("/api/ipo/detail")
def api_ipo_detail(search_id: str = Query(...)) -> dict:
    try:
        return get_ipo_detail(search_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/ipo/gmp-history")
def api_ipo_gmp_history(
    url: str = Query(""),
    search_id: str = Query(""),
    name: str = Query(""),
) -> dict:
    return get_ipo_gmp_history(gmp_url=url, search_id=search_id, name=name)


@app.get("/us-stocks", response_class=HTMLResponse)
def us_stocks_page() -> str:
    """US Stocks Research, Live INR Conversion, Fundamentals & CPR Chart."""
    return US_PATH.read_text(encoding="utf-8")


@app.get("/api/us/search")
def api_us_search(q: str = Query(""), limit: int = Query(20, ge=1, le=50)) -> list:
    return search_us_stocks(query=q, limit=limit)


@app.get("/api/us/board")
def api_us_board(refresh: bool = Query(False)) -> dict:
    return get_us_board(force_refresh=refresh)


@app.get("/api/us/analyze")
def api_us_analyze(symbol: str = Query("NVDA"), refresh: bool = Query(False)) -> dict:
    try:
        return analyze_us_stock(symbol=symbol, force_refresh=refresh)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/recommendations", response_class=HTMLResponse)
def recommendations_page() -> str:
    """Live Cross-Asset Recommendations Hub across Stocks, US, MFs, ETFs, Bonds, IPO & SIF."""
    return REC_PATH.read_text(encoding="utf-8")


@app.get("/api/recommendations")
def api_recommendations(refresh: bool = Query(False)) -> dict:
    return get_market_recommendations(force_refresh=refresh)


@app.get("/sector-leaders", response_class=HTMLResponse)
def sector_leaders_page() -> str:
    """Best performing products in each sector across India, US, MFs, ETFs & REITs/InvITs."""
    return SECTOR_LEADERS_PATH.read_text(encoding="utf-8")


@app.get("/api/sector-leaders")
def api_sector_leaders(refresh: bool = Query(False)) -> dict:
    return get_sector_leaders(force_refresh=refresh)


@app.get("/analyst-calls", response_class=HTMLResponse)
def analyst_calls_page() -> str:
    """Unified multi-source analyst recommendations, targets & brokerage calls hub."""
    return ANALYST_PATH.read_text(encoding="utf-8")


@app.get("/api/analysts/dashboard")
def api_analysts_dashboard(refresh: bool = Query(False)) -> dict:
    return get_analyst_dashboard(force_refresh=refresh)


@app.get("/api/analysts/stock")
def api_analysts_stock(symbol: str = Query("RELIANCE.NS"), refresh: bool = Query(False)) -> dict:
    try:
        return analyze_stock_analysts(symbol=symbol, force_refresh=refresh)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/research-reports", response_class=HTMLResponse)
def research_reports_page() -> str:
    """Dedicated All-Time Equity Research Reports Archive across Indian & Global firms."""
    return RESEARCH_PATH.read_text(encoding="utf-8")


@app.get("/api/research-reports")
def api_research_reports(
    refresh: bool = Query(False),
    market: str = Query("ALL"),
    firm: str = Query("ALL"),
    rating: str = Query("ALL"),
    category: str = Query("ALL"),
    range_days: int = Query(0, ge=0),
    q: str = Query(""),
    limit: int = Query(300, ge=1, le=500),
) -> dict:
    return get_research_dashboard(
        force_refresh=refresh,
        market=market,
        firm=firm,
        rating=rating,
        category=category,
        range_days=range_days,
        q=q,
        limit=limit,
    )


@app.get("/api/research-reports/stock")
def api_research_reports_stock(
    symbol: str = Query("RELIANCE.NS"),
    name: str = Query(""),
    refresh: bool = Query(False),
) -> dict:
    try:
        return search_stock_research_reports(symbol=symbol, name=name, force_refresh=refresh)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/export", response_class=HTMLResponse)
def export_page() -> str:
    """Dedicated Full-Stock PDF & Excel Export Center (line charts only)."""
    return EXPORT_PATH.read_text(encoding="utf-8")


@app.get("/sip-calculator", response_class=HTMLResponse)
def sip_calculator_page() -> str:
    """Advanced SIP, Step-Up, Lumpsum, Goal Planner & SWP Calculator."""
    return SIP_CALC_PATH.read_text(encoding="utf-8")


@app.get("/pitch", response_class=HTMLResponse)
def pitch_page() -> str:
    """Product Showcase, Pricing Tiers & Roadmap (Investor Pitch Mode)."""
    return PITCH_PATH.read_text(encoding="utf-8")


@app.get("/api/pitch/pdf")
def api_pitch_pdf() -> Response:
    """Download the 6-page A4 Landscape AbhayQuant Investor Pitch Deck PDF."""
    data = build_pitch_deck_pdf_bytes()
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="AbhayQuant_Investor_Pitch_Deck.pdf"'},
    )


class PortfolioXrayRequest(BaseModel):
    holdings: List[dict] = Field(default_factory=list)


class PortfolioCsvRequest(BaseModel):
    csv_text: str = ""


class CasImportRequest(BaseModel):
    filename: str = ""
    content_b64: str = ""
    password: str = ""
    raw_text: str = ""


class WatchlistCheckRequest(BaseModel):
    items: List[dict] = Field(default_factory=list)


@app.get("/portfolio-xray", response_class=HTMLResponse)
def portfolio_xray_page() -> str:
    """Portfolio X-Ray, Overlap Analyzer & FY Tax-Loss Harvesting."""
    return XRAY_PATH.read_text(encoding="utf-8")


@app.post("/api/portfolio-xray/parse-csv")
def api_portfolio_parse_csv(req: PortfolioCsvRequest) -> dict:
    return {"holdings": parse_portfolio_csv(req.csv_text)}


@app.post("/api/portfolio-xray/parse-cas")
def api_portfolio_parse_cas(req: CasImportRequest) -> dict:
    """Parse CAMS / KFintech CAS PDF (encrypted or plain), CSV, or pasted CAS text in memory."""
    import base64

    if (req.raw_text or "").strip():
        txt = req.raw_text.strip()
        mf_rows = parse_cams_text(txt)
        if mf_rows:
            return {"ok": True, "source": "CAS Text", "count": len(mf_rows), "holdings": mf_rows}
        csv_rows = parse_portfolio_csv(txt)
        if csv_rows:
            return {"ok": True, "source": "CSV Text", "count": len(csv_rows), "holdings": csv_rows}
        return {"ok": False, "error": "Could not detect any CAMS/KFintech CAS schemes or CSV rows in pasted text.", "holdings": []}

    if not req.content_b64:
        return {"ok": False, "error": "No file content received.", "holdings": []}

    try:
        raw_bytes = base64.b64decode(req.content_b64)
    except Exception:
        return {"ok": False, "error": "Invalid base64 upload payload.", "holdings": []}

    fname = (req.filename or "").lower()
    if fname.endswith(".pdf") or raw_bytes[:5] == b"%PDF-":
        res = parse_cams_pdf_bytes(raw_bytes, password=req.password or "")
        res["source"] = "CAMS/KFintech CAS PDF"
        return res

    # Treat .csv / .txt
    decoded = raw_bytes.decode("utf-8", errors="replace")
    mf_rows = parse_cams_text(decoded)
    if mf_rows:
        return {"ok": True, "source": "CAS Statement Text", "count": len(mf_rows), "holdings": mf_rows}
    csv_rows = parse_portfolio_csv(decoded)
    if csv_rows:
        return {"ok": True, "source": "CSV File", "count": len(csv_rows), "holdings": csv_rows}
    return {"ok": False, "error": "No valid CAMS/KFintech Mutual Fund holdings or CSV rows found.", "holdings": []}


@app.post("/api/portfolio-xray/analyze")
def api_portfolio_xray_analyze(req: PortfolioXrayRequest) -> dict:
    return analyze_portfolio_xray(req.holdings)


@app.get("/watchlist", response_class=HTMLResponse)
def watchlist_page() -> str:
    """Watchlist & Smart Alerts Hub."""
    return WATCHLIST_PATH.read_text(encoding="utf-8")


@app.post("/api/watchlist/check")
def api_watchlist_check(req: WatchlistCheckRequest) -> dict:
    return evaluate_watchlist_alerts(req.items)


@app.get("/red-flag-scanner", response_class=HTMLResponse)
def red_flag_page() -> str:
    """Governance & Red-Flag Forensic Scanner."""
    return REDFLAG_PATH.read_text(encoding="utf-8")


@app.get("/api/red-flag/scan")
def api_red_flag_scan(symbol: str = Query("RELIANCE.NS")) -> dict:
    return scan_governance_red_flags(symbol=symbol)


@app.get("/api/export/preview")
def api_export_preview(symbol: str = Query("SBIN.NS")) -> dict:
    bundle = collect_stock_export_bundle(symbol=symbol)
    fd = bundle.get("fundamentals_data") or {}
    f = fd.get("fundamentals") or {}
    v = fd.get("valuation") or {}
    s = fd.get("summary") or {}
    return {
        "symbol": bundle["symbol"],
        "name": bundle["name"],
        "sector": fd.get("sector"),
        "currency": bundle["currency"],
        "price": f.get("price"),
        "fair_value": v.get("median_fair_value") or v.get("composite_fair_value"),
        "upside_pct": v.get("upside_downside_pct"),
        "quality_score": v.get("quality_score"),
        "rating": s.get("rating") or v.get("verdict"),
        "models_count": len(v.get("models") or []),
        "reports_count": len(bundle.get("reports") or []),
    }


def _parse_export_sections(raw: str) -> dict:
    if not raw:
        return dict(EXPORT_DEFAULT_SECTIONS)
    chosen = {x.strip().lower() for x in raw.split(",") if x.strip()}
    return {k: (k in chosen) for k in EXPORT_DEFAULT_SECTIONS}


@app.get("/api/export/pdf")
def api_export_pdf(
    symbol: str = Query("SBIN.NS"),
    sections: str = Query(""),
) -> Response:
    bundle = collect_stock_export_bundle(symbol=symbol)
    pdf_bytes = build_stock_pdf_bytes(bundle, sections=_parse_export_sections(sections))
    safe = "".join(c if (c.isalnum() or c in "_-") else "_" for c in bundle["symbol"])
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="AbhayQuant_{safe}_Equity_Research.pdf"'},
    )


@app.get("/api/export/excel")
def api_export_excel(
    symbol: str = Query("SBIN.NS"),
    sections: str = Query(""),
) -> Response:
    bundle = collect_stock_export_bundle(symbol=symbol)
    xlsx_bytes = build_stock_excel_bytes(bundle, sections=_parse_export_sections(sections))
    safe = "".join(c if (c.isalnum() or c in "_-") else "_" for c in bundle["symbol"])
    return Response(
        content=xlsx_bytes,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="AbhayQuant_{safe}_Equity_Research.xlsx"'},
    )


@app.get("/fii-dii", response_class=HTMLResponse)
def fii_dii_page() -> str:
    """Daily FII / DII institutional cash market activity tracker."""
    return FII_DII_PATH.read_text(encoding="utf-8")


@app.get("/api/fii-dii")
def api_fii_dii(refresh: bool = Query(False)) -> dict:
    return get_fii_dii_dashboard(force_refresh=refresh)


@app.get("/screener", response_class=HTMLResponse)
def screener_page() -> str:
    """Custom multi-filter stock screener (Fundamentals + Analyst Targets + CPR/Fib)."""
    return SCREENER_PATH.read_text(encoding="utf-8")


@app.get("/api/screener")
def api_screener(
    refresh: bool = Query(False),
    market: str = Query("ALL"),
    max_pe: Optional[float] = Query(None),
    min_roe: Optional[float] = Query(None),
    max_de: Optional[float] = Query(None),
    min_upside: Optional[float] = Query(None),
    min_buy_pct: Optional[float] = Query(None),
    cpr_position: str = Query("ALL"),
    cpr_width: str = Query("ALL"),
    trend: str = Query("ALL"),
) -> dict:
    data = get_screener_dataset(force_refresh=refresh)
    rows = filter_screener_rows(
        data.get("rows") or [],
        {
            "market": market,
            "max_pe": max_pe,
            "min_roe": min_roe,
            "max_de": max_de,
            "min_upside": min_upside,
            "min_buy_pct": min_buy_pct,
            "cpr_position": cpr_position,
            "cpr_width": cpr_width,
            "trend": trend,
        },
    )
    return {**data, "filtered_count": len(rows), "rows": rows}


@app.get("/api/cpr/strategies")
def api_cpr_strategies() -> dict:
    return {"strategies": CPR_STRATEGIES}


@app.get("/api/cpr/backtest")
def api_cpr_backtest(
    symbol: str = Query("^NSEI"),
    interval: str = Query("1d"),
    strategy: str = Query("all_pivot_boss"),
    capital: float = Query(100_000.0, gt=0),
    risk_pct: float = Query(1.0, gt=0, le=10),
    rr_target: float = Query(2.0, ge=1.0, le=5.0),
    allow_short: bool = Query(True),
) -> dict:
    period = PERIOD_MAP.get(interval, "10y")
    try:
        raw = fetch_ohlcv(symbol=symbol.strip(), interval=interval, period=period, use_cache=True)
        cfg = PivotBossConfig(
            strategy=strategy if strategy in CPR_STRATEGIES else "all_pivot_boss",
            allow_short=allow_short,
            rr_target=rr_target,
            initial_capital=capital,
            risk_per_trade_pct=risk_pct,
        )
        return {"symbol": symbol.strip(), **run_pivot_boss_backtest(raw, interval=interval, cfg=cfg)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/strategy/compare")
def api_strategy_compare(
    symbol: str = Query("^NSEI"),
    interval: str = Query("1d"),
    cpr_strategy: str = Query("all_pivot_boss"),
    capital: float = Query(100_000.0, gt=0),
    risk_pct: float = Query(1.0, gt=0, le=10),
    rr_target: float = Query(2.0, ge=1.0, le=5.0),
    allow_short: bool = Query(True),
) -> dict:
    """Run BOTH Strategy 1 (Fibonacci 0.382/0.618) AND Strategy 2 (CPR Pivot Boss) side-by-side."""
    sym = symbol.strip()
    period = PERIOD_MAP.get(interval, "10y")
    try:
        raw = fetch_ohlcv(symbol=sym, interval=interval, period=period, use_cache=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    # Strategy 1: Fibonacci 0.382 / 0.618
    fib_cfg = StrategyConfig(
        anchor=AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5),
        entry_mode="close_cross",
        allow_short=allow_short,
        sl_mode="fib_outer",
        tp_mode="scale_be",
        use_trend_filter=True,
        use_rsi_filter=True,
        eod_squareoff=(interval in ("5m", "15m")),
        risk=RiskConfig(initial_capital=capital, risk_per_trade_pct=risk_pct),
    )
    fib_trades, fib_eq, _ = run_backtest(raw, fib_cfg)
    fib_stats = compute_metrics(fib_trades, fib_eq, raw, capital, ANNUAL_MAP.get(interval, 252))
    fib_final = float(fib_eq["equity"].iloc[-1]) if len(fib_eq) else capital
    fib_ret = round(((fib_final - capital) / capital) * 100.0, 2)

    # Strategy 2: CPR — Secrets of a Pivot Boss
    pb_cfg = PivotBossConfig(
        strategy=cpr_strategy if cpr_strategy in CPR_STRATEGIES else "all_pivot_boss",
        allow_short=allow_short,
        rr_target=rr_target,
        initial_capital=capital,
        risk_per_trade_pct=risk_pct,
    )
    cpr_res = run_pivot_boss_backtest(raw, interval=interval, cfg=pb_cfg)
    cm = cpr_res["metrics"]

    winner = "CPR (Pivot Boss)" if cm["total_return_pct"] > fib_ret else ("Fibonacci 0.382/0.618" if fib_ret > cm["total_return_pct"] else "TIE")
    return {
        "symbol": sym,
        "interval": interval,
        "bars": len(raw),
        "cpr_period": cpr_res["cpr_period"],
        "winner": winner,
        "fibonacci": {
            "label": "Strategy 1: Fibonacci (0.382 / 0.618)",
            "initial_capital": round(capital, 2),
            "final_equity": round(fib_final, 2),
            "net_pnl": round(fib_final - capital, 2),
            "total_return_pct": fib_ret,
            "trades": int(fib_stats.get("trades") or 0),
            "win_rate_pct": round(float(fib_stats.get("win_rate_pct") or fib_stats.get("win_rate") or 0.0), 2),
            "profit_factor": round(float(fib_stats.get("profit_factor") or 0.0), 2),
            "max_drawdown_pct": round(abs(float(fib_stats.get("max_dd_pct") or fib_stats.get("max_drawdown_pct") or 0.0)), 2),
        },
        "cpr": cpr_res,
    }


_UNI_SEARCH_CACHE: dict = {}
_UNI_SEARCH_TTL = 120.0
_AUTO_BEST_CACHE: dict = {}
_AUTO_BEST_TTL = 180.0


@app.get("/api/universal-search")
def api_universal_search(
    q: str = Query(""),
    limit: int = Query(25, ge=1, le=60),
) -> list:
    """Unified search across ALL instruments the site fetches:
    2,678 NSE+BSE stocks + 10,333 US stocks/ETFs + major Indices, Crypto, Gold & Forex.
    Cached (120s) + parallel NSE/US lookup for near-instant autocomplete."""
    ql = (q or "").strip().lower()
    ckey = (ql, limit)
    hit = _UNI_SEARCH_CACHE.get(ckey)
    if hit and (_time.time() - hit[0]) < _UNI_SEARCH_TTL:
        return hit[1]

    seen = set()
    out: list = []

    def _add(sym: str, name: str, market: str, exchange: str) -> None:
        key = sym.upper()
        if key in seen:
            return
        seen.add(key)
        out.append({"symbol": sym, "name": name, "market": market, "exchange": exchange})

    # 1. Core Indices, Crypto, Gold, Silver & Forex
    core_presets = [
        ("^NSEI", "NIFTY 50", "INDEX", "NSE"),
        ("^NSEBANK", "BANK NIFTY", "INDEX", "NSE"),
        ("^CNXIT", "NIFTY IT", "INDEX", "NSE"),
        ("^BSESN", "SENSEX", "INDEX", "BSE"),
        ("^GSPC", "S&P 500", "INDEX", "US"),
        ("^IXIC", "NASDAQ Composite", "INDEX", "US"),
        ("^DJI", "Dow Jones", "INDEX", "US"),
        ("BTC-USD", "Bitcoin (BTC/USD)", "CRYPTO", "CRYPTO"),
        ("ETH-USD", "Ethereum (ETH/USD)", "CRYPTO", "CRYPTO"),
        ("GC=F", "Gold Futures", "COMMODITY", "COMEX"),
        ("SI=F", "Silver Futures", "COMMODITY", "COMEX"),
        ("USDINR=X", "USD / INR", "FOREX", "FX"),
    ]
    for sym, nm, mkt, ex in core_presets:
        if not ql or ql in sym.lower() or ql in nm.lower() or ql in mkt.lower():
            _add(sym, nm, mkt, ex)

    # 2 & 3. Search NSE/BSE (2,678) + US (10,333) IN PARALLEL for instant response
    q_raw = q.strip()

    def _get_in():
        try:
            return search_stocks(query=q_raw, limit=min(limit, 18), exchange="ALL") if ql else search_stocks(query="", limit=10, exchange="ALL")
        except Exception:
            return []

    def _get_us():
        try:
            return search_us_stocks(query=q_raw, limit=min(limit, 12)) if ql else search_us_stocks(query="NVDA", limit=3)
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=2) as pool:
        fi = pool.submit(_get_in)
        fu = pool.submit(_get_us)
        in_rows, us_rows = fi.result(), fu.result()

    for r in in_rows:
        _add(str(r.get("symbol") or ""), str(r.get("name") or r.get("symbol") or ""), "INDIA", str(r.get("exchange") or "NSE"))
    for r in us_rows:
        sym = str(r.get("symbol") or "")
        if sym:
            _add(sym, str(r.get("name") or sym), "US", str(r.get("exchange") or "US"))

    # Exact prefix matches float to the top (prioritize core crypto/indices on exact symbol)
    if ql:
        out.sort(
            key=lambda x: (
                0 if (x["symbol"].lower() == ql or x["symbol"].lower().split("-")[0] == ql) else (
                    1 if x["symbol"].lower().startswith(ql) else (
                        2 if x["name"].lower().startswith(ql) else 3
                    )
                ),
                0 if x["market"] in ("INDEX", "CRYPTO", "COMMODITY") else (1 if x["market"] == "INDIA" else 2),
                len(x["symbol"]),
            )
        )
    res = out[:limit]
    if len(_UNI_SEARCH_CACHE) > 250:
        _UNI_SEARCH_CACHE.clear()
    _UNI_SEARCH_CACHE[ckey] = (_time.time(), res)
    return res


@app.get("/api/trend-radar")
def api_trend_radar(symbol: str = Query("^NSEI"), style: str = Query("longterm")) -> dict:
    """Instant Market View & Trend-Change Trigger Radar for any stock or index."""
    sym = symbol.strip()
    st = (style or "longterm").strip().lower()
    iv = "15m" if st == "intraday" else ("4h" if st == "swing" else "1d")
    period = PERIOD_MAP.get(iv, "10y")
    try:
        raw = fetch_ohlcv(symbol=sym, interval=iv, period=period, use_cache=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"symbol": sym, "style": st, **compute_trend_change_radar(raw, interval=iv)}


@app.get("/api/auto-best-strategy")
def api_auto_best_strategy(
    symbol: str = Query("^NSEI"),
    style: str = Query("longterm"),  # intraday | swing | longterm
    capital: float = Query(100_000.0, gt=0),
    engine: str = Query("auto"),  # S1 | S2 | auto
) -> dict:
    """Silently backtest all internal variants for the selected engine (S1, S2, or auto=both)
    and automatically apply the single highest-return / lowest-risk setup for this symbol & style.
    Returns clean, jargon-free output with ZERO strategy names exposed."""
    sym = symbol.strip()
    st = (style or "longterm").strip().lower()
    eng = (engine or "auto").strip().upper()
    if eng not in ("S1", "S2"):
        eng = "AUTO"
    ckey = (sym.upper(), st, eng, round(float(capital), 0))
    hit = _AUTO_BEST_CACHE.get(ckey)
    if hit and (_time.time() - hit[0]) < _AUTO_BEST_TTL:
        return hit[1]
    if st == "intraday":
        iv, hold_lbl, risk_pct = "15m", "Same Day", 0.75
    elif st == "swing":
        iv, hold_lbl, risk_pct = "4h", "Days to Weeks", 0.75
    else:
        st, iv, hold_lbl, risk_pct = "longterm", "1d", "Positional / Long-Term", 1.0

    period = PERIOD_MAP.get(iv, "10y")
    try:
        raw = fetch_ohlcv(symbol=sym, interval=iv, period=period, use_cache=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if raw is None or raw.empty or len(raw) < 35:
        raise HTTPException(status_code=400, detail=f"Not enough historical data for {sym} ({st}).")

    def _risk_adj_score(ret_pct: float, dd_pct: float, pf: float, trades: int) -> float:
        if trades < 5:
            return -999.0 + trades
        eff_dd = max(abs(dd_pct), 2.5)
        return (ret_pct / eff_dd) * 10.0 + (min(pf, 4.0) - 1.0) * 12.0 - max(0.0, dd_pct - 12.0) * 1.5

    candidates = []
    regime_info = None

    # Engine S2: Regime-Adaptive Historical CPR Selector (all 18 variants + 4-Scenario Playbook!)
    if eng in ("S2", "AUTO"):
        try:
            regime_info = select_regime_adaptive_cpr(raw, interval=iv, capital=capital, risk_pct=risk_pct)
            ch = regime_info["chosen"]
            m = ch["metrics"]
            score = _risk_adj_score(m["total_return_pct"], m["max_dd_pct"] if "max_dd_pct" in m else m["max_drawdown_pct"], m["profit_factor"], m["trades"])
            # Slight bonus when matched directly to today's historical scenario edge
            if regime_info["matched_live_scenario"]:
                score += 5.0
            candidates.append(("S2", score, ch, m))
        except Exception:
            pass

    # Engine S1: Retracement Trend Engine (Long-Only & Long+Short)
    if eng in ("S1", "AUTO"):
        for allow_s in (False, True):
            try:
                fcfg = StrategyConfig(
                    anchor=AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5),
                    entry_mode="close_cross",
                    allow_short=allow_s,
                    sl_mode="fib_outer",
                    tp_mode="scale_be",
                    use_trend_filter=True,
                    use_rsi_filter=True,
                    eod_squareoff=(iv in ("5m", "15m")),
                    risk=RiskConfig(initial_capital=capital, risk_per_trade_pct=risk_pct),
                )
                f_trades, f_eq, f_prep = run_backtest(raw, fcfg)
                fs = compute_metrics(f_trades, f_eq, raw, capital, ANNUAL_MAP.get(iv, 252))
                f_final = float(f_eq["equity"].iloc[-1]) if len(f_eq) else capital
                f_ret = round(((f_final - capital) / capital) * 100.0, 2)
                f_dd = round(abs(float(fs.get("max_dd_pct") or 0.0)), 2)
                f_pf = round(float(fs.get("profit_factor") or 0.0), 2)
                f_n = int(fs.get("trades") or 0)
                score = _risk_adj_score(f_ret, f_dd, f_pf, f_n)

                # Build normalized equity curve, chart candles, live plan & trade log
                eq_vals = f_eq["equity"].astype(float).tolist() if len(f_eq) else [capital]
                eq_idx = [str(pd.to_datetime(ts).date()) for ts in f_eq.index] if len(f_eq) else [""]
                step = max(1, len(eq_vals) // 160)
                eq_slim = [{"time": eq_idx[i], "equity": round(eq_vals[i], 2)} for i in range(0, len(eq_vals), step)]

                last_r = f_prep.iloc[-1]
                sig_obj = evaluate_signal_at_bar(f_prep, len(f_prep) - 1, fcfg)
                lc = float(last_r["Close"])
                e200 = float(last_r["ema_slow"]) if pd.notna(last_r.get("ema_slow")) else lc
                sup_z = float(last_r["fib_1"]) if pd.notna(last_r.get("fib_1")) else round(lc * 0.96, 2)
                res_z = float(last_r["fib_0"]) if pd.notna(last_r.get("fib_0")) else round(lc * 1.04, 2)
                mid_z = float(last_r["fib_500"]) if pd.notna(last_r.get("fib_500")) else lc

                candles = []
                for ts, row in f_prep.tail(120).iterrows():
                    candles.append(
                        {
                            "time": str(pd.to_datetime(ts).date()),
                            "open": round(float(row["Open"]), 2),
                            "high": round(float(row["High"]), 2),
                            "low": round(float(row["Low"]), 2),
                            "close": round(float(row["Close"]), 2),
                            "pdh": round(float(row["fib_0"]), 2) if pd.notna(row.get("fib_0")) else None,
                            "pdl": round(float(row["fib_1"]), 2) if pd.notna(row.get("fib_1")) else None,
                            "p": round(float(row["ema_slow"]), 2) if pd.notna(row.get("ema_slow")) else None,
                        }
                    )
                t_log = [
                    {
                        "entry_date": str(getattr(t, "entry_time", ""))[:10],
                        "exit_date": str(getattr(t, "exit_time", ""))[:10],
                        "side": str(getattr(t, "direction", "LONG")),
                        "entry": round(float(getattr(t, "entry_price", 0)), 2),
                        "exit": round(float(getattr(t, "exit_price", 0)), 2),
                        "sl": round(float(getattr(t, "initial_sl", 0)), 2),
                        "tp": round(float(getattr(t, "initial_tp", 0)), 2),
                        "net_pnl": round(float(getattr(t, "net_pnl", 0)), 2),
                        "result": "TP" if float(getattr(t, "net_pnl", 0)) > 0 else "SL",
                    }
                    for t in reversed(f_trades[-60:])
                ]
                norm_res = {
                    "live": {
                        "close": round(lc, 2),
                        "bias": "BULLISH" if lc > e200 else "BEARISH",
                        "signal": sig_obj.direction or "HOLD",
                        "entry": round(sig_obj.ref_entry, 2) if sig_obj.ref_entry else None,
                        "sl": round(sig_obj.sl, 2) if sig_obj.sl else None,
                        "tp": round(sig_obj.tp, 2) if sig_obj.tp else None,
                        "pdh": round(res_z, 2),
                        "pdl": round(sup_z, 2),
                        "p": round(mid_z, 2),
                    },
                    "metrics": {
                        "initial_capital": round(capital, 2),
                        "final_equity": round(f_final, 2),
                        "net_pnl": round(f_final - capital, 2),
                        "total_return_pct": f_ret,
                        "trades": f_n,
                        "win_rate_pct": round(float(fs.get("win_rate_pct") or 0.0), 2),
                        "profit_factor": f_pf,
                        "max_drawdown_pct": f_dd,
                    },
                    "equity_curve": eq_slim,
                    "candles": candles,
                    "trades": t_log,
                }
                candidates.append(("S1", score, norm_res, norm_res["metrics"]))
            except Exception:
                continue

    if not candidates:
        raise HTTPException(status_code=400, detail=f"Could not optimize strategy for {sym}.")

    candidates.sort(key=lambda x: x[1], reverse=True)
    best_eng, best_score, best_res, bm = candidates[0]
    L = best_res["live"]
    raw_sig = L.get("signal") or "HOLD"
    action = "BUY NOW" if raw_sig == "LONG" else ("SELL NOW" if raw_sig == "SHORT" else "WAIT (Safe Hold)")
    bias_raw = str(L.get("bias") or "NEUTRAL")
    bias = "BULLISH" if bias_raw.startswith("BULLISH") else ("BEARISH" if bias_raw.startswith("BEARISH") else "NEUTRAL")

    entry_p = L.get("entry")
    sl_p = L.get("sl")
    tp_p = L.get("tp")
    qty = 0.0
    max_risk_rs = round(capital * (risk_pct / 100.0), 0)
    exp_profit_rs = 0.0
    if entry_p and sl_p and abs(entry_p - sl_p) > 0:
        qty = min(max_risk_rs / abs(entry_p - sl_p), capital / max(entry_p, 0.01))
        if tp_p:
            exp_profit_rs = round(abs(tp_p - entry_p) * qty, 0)

    total_tested = (regime_info["models_tested"] if regime_info else 0) + (2 if eng in ("S1", "AUTO") else 0)
    sc_label = regime_info["live_scenario_label"] if regime_info else None
    sc_matched = bool(regime_info and regime_info["matched_live_scenario"])
    if best_eng == "S2" and sc_label:
        if sc_matched:
            reason_txt = f"Scenario detected: {sc_label}. Auto-applied #1 historically proven setup for this regime ({bm['total_return_pct']:+.2f}% return, -{bm['max_drawdown_pct']:.2f}% max DD across {total_tested} models)."
        else:
            reason_txt = f"Scenario detected: {sc_label}. Auto-applied best overall risk-adjusted setup ({bm['total_return_pct']:+.2f}% return, -{bm['max_drawdown_pct']:.2f}% max DD across {total_tested} models)."
    else:
        reason_txt = f"Best risk-adjusted setup auto-applied from {max(total_tested, len(candidates))} tested models: {bm['total_return_pct']:+.2f}% return with -{bm['max_drawdown_pct']:.2f}% max drawdown."

    payload = {
        "symbol": sym,
        "style": st,
        "engine": best_eng,
        "holding_label": hold_lbl,
        "capital": round(capital, 0),
        "risk_pct": risk_pct,
        "models_tested": max(total_tested, len(candidates)),
        "live_scenario": regime_info["live_scenario"] if regime_info else None,
        "live_scenario_label": sc_label,
        "matched_live_scenario": sc_matched,
        "walk_forward": regime_info.get("walk_forward") if (regime_info and best_eng == "S2") else None,
        "trend_radar": compute_trend_change_radar(raw, interval=iv),
        "scenario_playbook": regime_info["playbook"] if (regime_info and best_eng == "S2") else [],
        "action": action,
        "raw_signal": raw_sig,
        "bias": bias,
        "reason": reason_txt,
        "close": L.get("close"),
        "plan": {
            "entry": entry_p,
            "stop_loss": sl_p,
            "target": tp_p,
            "qty": round(qty, 2),
            "max_risk_rs": max_risk_rs,
            "exp_profit_rs": exp_profit_rs,
            "resistance": L.get("pdh"),
            "support": L.get("pdl"),
            "center": L.get("p"),
        },
        "metrics": bm,
        "equity_curve": best_res["equity_curve"],
        "candles": best_res["candles"],
        "trades": best_res["trades"],
    }
    if len(_AUTO_BEST_CACHE) > 200:
        _AUTO_BEST_CACHE.clear()
    _AUTO_BEST_CACHE[ckey] = (_time.time(), payload)
    return payload


@app.get("/simple-view", response_class=HTMLResponse)
def simple_home() -> str:
    """Ultra-simple beginner-friendly desk."""
    return SIMPLE_PATH.read_text(encoding="utf-8")


@app.get("/pro", response_class=HTMLResponse)
def dashboard() -> str:
    """Full 7-tab Pro Studio (Charts, Scanner, Backtest Lab, Paper Journal, Alerts, Broker)."""
    return DASHBOARD_PATH.read_text(encoding="utf-8")


@app.get("/outlook", response_class=HTMLResponse)
def outlook_page() -> str:
    """Daily / Weekly / Monthly Market Outlook & Deep Index Constituent X-Ray."""
    return OUTLOOK_PATH.read_text(encoding="utf-8")


_HUB_TECH_CACHE: dict = {}
_HUB_TECH_TTL = 60.0  # 60s in-memory cache for technical chart & MTF signal


@app.get("/valuation", response_class=HTMLResponse)
def valuation_page() -> str:
    """Unified All-in-One Stock Command Center (Fundamentals + Valuation + Live Technical Fib)."""
    return VALUATION_PATH.read_text(encoding="utf-8")


@app.get("/stock/{symbol}", response_class=HTMLResponse)
def stock_command_page(symbol: str) -> str:
    """Direct single-stock Command Center URL (e.g. /stock/RELIANCE.NS or /stock/RIL)."""
    return VALUATION_PATH.read_text(encoding="utf-8")


def _compute_hub_technical(sig_sym: str, pair: str, capital: float, risk_pct: float, refresh: bool) -> dict:
    ckey = (sig_sym, pair, round(capital, 2), round(risk_pct, 3))
    if not refresh:
        hit = _HUB_TECH_CACHE.get(ckey)
        if hit and (_time.time() - hit[0]) < _HUB_TECH_TTL:
            return hit[1]

    if pair == "D_to_4h":
        ltf_iv, period, htf_rule = "4h", "730d", "D"
    elif pair == "1h_to_15m":
        ltf_iv, period, htf_rule = "15m", "60d", "1h"
    elif pair in ("3m_W", "6m_W"):
        ltf_iv, period, htf_rule = "1wk", "20y", "ME"
    elif pair == "12m_W":
        ltf_iv, period, htf_rule = "1wk", "20y", "QE"
    else:
        pair = "W_to_D"
        ltf_iv, period, htf_rule = "1d", "10y", "W"

    mtf = api_mtf_conviction(symbol=sig_sym, pair=pair, capital=capital, risk_pct=risk_pct, allow_short=True)
    raw = fetch_ohlcv(symbol=sig_sym, interval=ltf_iv, period=period, use_cache=not refresh)
    prep = build_mtf_dataframe(raw, htf_rule=htf_rule)
    prep_cpr = attach_cpr(prep, interval=ltf_iv, pair=pair)
    cpr_info = summarize_latest_cpr(prep_cpr, interval=ltf_iv, pair=pair)
    cpr_5gates = evaluate_cpr_5_gates(raw, interval=ltf_iv)
    tail = prep.tail(220)
    last = tail.iloc[-1]

    candles = []
    seen_t = set()
    for ts, row in tail.iterrows():
        ema_val = row["ema_slow"] if pd.notna(row["ema_slow"]) else row["ema_fast"]
        t_key = str(ts.date()) if ltf_iv in ("1d", "1wk") else int(pd.Timestamp(ts).timestamp())
        if t_key in seen_t:
            continue
        seen_t.add(t_key)
        candles.append(
            {
                "t": str(ts.date()) if ltf_iv in ("1d", "1wk") else str(ts)[:16],
                "tv_t": t_key,
                "o": round(float(row["Open"]), 2),
                "h": round(float(row["High"]), 2),
                "l": round(float(row["Low"]), 2),
                "c": round(float(row["Close"]), 2),
                "v": float(row["Volume"]) if "Volume" in row and pd.notna(row["Volume"]) else 0.0,
                "ema": round(float(ema_val), 2) if pd.notna(ema_val) else None,
            }
        )

    f0 = float(last["fib_0"]) if pd.notna(last["fib_0"]) else float(last["Close"])
    f1 = float(last["fib_1"]) if pd.notna(last["fib_1"]) else float(last["Close"])
    rng = f0 - f1
    fib_levels = [
        {"ratio": "-0.618", "label": "Ext Target", "price": round(f0 + 0.618 * rng, 2), "kind": "ext"},
        {"ratio": "-0.272", "label": "Target 2", "price": round(f0 + 0.272 * rng, 2), "kind": "ext"},
        {"ratio": "0.000", "label": "Swing High / TP1", "price": round(f0, 2), "kind": "bound"},
        {"ratio": "0.382", "label": "BUY Trigger", "price": round(f0 - 0.382 * rng, 2), "kind": "buy"},
        {"ratio": "0.500", "label": "Midline", "price": round(f0 - 0.500 * rng, 2), "kind": "mid"},
        {"ratio": "0.618", "label": "SELL Trigger", "price": round(f0 - 0.618 * rng, 2), "kind": "sell"},
        {"ratio": "1.000", "label": "Swing Low / SL", "price": round(f1, 2), "kind": "bound"},
        {"ratio": "1.272", "label": "Down Ext 1", "price": round(f0 - 1.272 * rng, 2), "kind": "ext"},
        {"ratio": "1.618", "label": "Down Ext 2", "price": round(f0 - 1.618 * rng, 2), "kind": "ext"},
    ]
    out = {"mtf": mtf, "candles": candles, "fib_levels": fib_levels, "cpr": cpr_info, "cpr_5gates": cpr_5gates, "pair": pair, "ltf_interval": ltf_iv}
    _HUB_TECH_CACHE[ckey] = (_time.time(), out)
    return out


@app.get("/api/stock-hub")
def api_stock_hub(
    symbol: str = Query("RELIANCE.NS"),
    pair: str = Query("W_to_D"),
    capital: float = Query(100_000.0, gt=0),
    risk_pct: float = Query(0.75, gt=0, le=5),
    refresh: bool = Query(False),
) -> dict:
    """Single ultra-fast endpoint returning Fundamentals + Valuation + Decision Summary + Technical Fib Chart."""
    t0 = _time.perf_counter()
    sym = resolve_symbol_alias(symbol)
    if not (sym.endswith(".NS") or sym.endswith(".BO") or sym.startswith("^") or "-" in sym or "=" in sym):
        sym = f"{sym}.NS"

    # Run fundamentals (4 sources in parallel) + technical chart (if non-numeric NSE/global) IN PARALLEL!
    fund_res = None
    fund_err = None
    tech_res = None
    tech_err = None

    def _get_f() -> dict:
        return get_stock_fundamentals(symbol=sym, use_screener=True, force_refresh=refresh)

    def _get_t(target_sym: str) -> dict:
        return _compute_hub_technical(target_sym, pair, capital, risk_pct, refresh)

    is_numeric_bse = sym.endswith(".BO") and sym.replace(".BO", "").isdigit()
    with ThreadPoolExecutor(max_workers=2) as pool:
        ff = pool.submit(_get_f)
        tf = None if is_numeric_bse else pool.submit(_get_t, sym)
        try:
            fund_res = ff.result()
        except Exception as exc:
            fund_err = str(exc)
        if tf is not None:
            try:
                tech_res = tf.result()
            except Exception as exc:
                tech_err = str(exc)

    # If user searched numeric BSE code (e.g. 500325.BO), fetch technicals for bridged NSE symbol
    if is_numeric_bse and fund_res and fund_res.get("signal_symbol"):
        try:
            tech_res = _get_t(fund_res["signal_symbol"])
        except Exception as exc:
            tech_err = str(exc)

    if not fund_res and not tech_res:
        raise HTTPException(status_code=400, detail=fund_err or tech_err or f"No data for {sym}")

    ms = round((_time.perf_counter() - t0) * 1000)
    return {
        "symbol": sym,
        "load_ms": ms,
        "fundamentals": fund_res,
        "fundamentals_error": fund_err,
        "technical": tech_res,
        "technical_error": tech_err,
    }


@app.get("/api/stocks/stats")
def api_stocks_stats() -> dict:
    return get_master_stats()


@app.get("/api/stocks/search")
def api_stocks_search(
    q: str = Query(""),
    limit: int = Query(25, ge=1, le=100),
    exchange: str = Query("ALL"),
) -> list:
    return search_stocks(query=q, limit=limit, exchange=exchange)


@app.post("/api/stocks/sync")
def api_stocks_sync() -> dict:
    try:
        return sync_nse_master()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to sync NSE master list: {exc}") from exc


@app.get("/api/fundamentals")
def api_fundamentals(
    symbol: str = Query("RELIANCE.NS"),
    use_screener: bool = Query(True),
    refresh: bool = Query(False),
) -> dict:
    try:
        return get_stock_fundamentals(
            symbol=symbol.strip(),
            use_screener=use_screener,
            force_refresh=refresh,
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/valuation/group")
def api_valuation_group(group: str = Query("banknifty")) -> dict:
    """Batch valuation comparison using cached + Yahoo Finance data (avoids Screener rate limits)."""
    items = get_universe_items(group.strip())
    if not items:
        raise HTTPException(status_code=404, detail=f"Unknown group: {group}")

    def _fetch_one(sym: str, fallback_name: str) -> Optional[dict]:
        try:
            d = get_stock_fundamentals(sym, use_screener=False, force_refresh=False)
            f = d.get("fundamentals", {})
            v = d.get("valuation", {})
            return {
                "symbol": d["symbol"],
                "name": d.get("name") or fallback_name,
                "currency": d.get("currency", "INR"),
                "price": f.get("price"),
                "pe": f.get("pe"),
                "pb": f.get("pb"),
                "roe_pct": f.get("roe_pct"),
                "composite_fair_value": v.get("composite_fair_value"),
                "upside_downside_pct": v.get("upside_downside_pct"),
                "quality_score": v.get("quality_score"),
                "verdict": v.get("verdict", "INSUFFICIENT DATA"),
            }
        except Exception:
            return None

    rows: list = []
    skipped: list = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = {pool.submit(_fetch_one, sym, name): sym for sym, name in items}
        for fut in as_completed(futs):
            sym = futs[fut]
            res = fut.result()
            if res is not None:
                rows.append(res)
            else:
                skipped.append(sym)

    rows.sort(
        key=lambda x: x["upside_downside_pct"] if x["upside_downside_pct"] is not None else -9999.0,
        reverse=True,
    )
    return {"group": group, "count": len(rows), "skipped": skipped, "rows": rows}


@app.get("/api/stock-intel")
def api_stock_intel(
    symbol: str = Query("RELIANCE.NS"),
    name: str = Query(""),
    sector: str = Query(""),
    industry: str = Query(""),
    refresh: bool = Query(False),
) -> dict:
    """Corporate Actions, Analyst Consensus, Upcoming Events, Stock News & Sector Govt Policy News."""
    sym = resolve_symbol_alias(symbol)
    if not (sym.endswith(".NS") or sym.endswith(".BO") or sym.startswith("^") or "-" in sym or "=" in sym):
        sym = f"{sym}.NS"
    return get_stock_intel(symbol=sym, name=name, sector=sector, industry=industry, force_refresh=refresh)


@app.get("/api/stock-peers")
def api_stock_peers(
    symbol: str = Query("RELIANCE.NS"),
    sector: str = Query(""),
    industry: str = Query(""),
) -> dict:
    """Automatically detect & compare direct peers of the currently watched stock."""
    sym = resolve_symbol_alias(symbol)
    if not (sym.endswith(".NS") or sym.endswith(".BO") or sym.startswith("^") or "-" in sym or "=" in sym):
        sym = f"{sym}.NS"
    pg = detect_peer_group(sym, sector=sector, industry=industry)

    def _one(s: str, fallback_name: str) -> Optional[dict]:
        try:
            is_cur = s.upper() == sym.upper()
            d = get_stock_fundamentals(s, use_screener=is_cur, force_refresh=False)
            f = d.get("fundamentals", {})
            v = d.get("valuation", {})
            if f.get("price") is None and not is_cur:
                return None
            return {
                "symbol": d["symbol"],
                "name": d.get("name") or fallback_name,
                "is_current": is_cur,
                "currency": d.get("currency", "INR"),
                "price": f.get("price"),
                "market_cap_cr": f.get("market_cap_cr"),
                "pe": f.get("pe"),
                "pb": f.get("pb"),
                "roe_pct": f.get("roe_pct"),
                "ev_ebitda": f.get("ev_ebitda"),
                "debt_to_equity": f.get("debt_to_equity"),
                "composite_fair_value": v.get("median_fair_value") or v.get("composite_fair_value"),
                "upside_downside_pct": v.get("upside_downside_pct"),
                "quality_score": v.get("quality_score"),
                "verdict": v.get("verdict", "INSUFFICIENT DATA"),
            }
        except Exception:
            return None

    rows: list = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futs = [pool.submit(_one, s, n) for s, n in pg["items"]]
        for fut in as_completed(futs):
            res = fut.result()
            if res is not None:
                rows.append(res)

    rows.sort(
        key=lambda x: (0 if x["is_current"] else 1, -(x["upside_downside_pct"] if x["upside_downside_pct"] is not None else -9999.0))
    )
    return {
        "symbol": sym,
        "group_id": pg["group_id"],
        "group_label": pg["label"],
        "count": len(rows),
        "rows": rows,
    }


@app.get("/api/market-outlook")
def api_market_outlook(symbol: str = Query("^NSEI")) -> dict:
    try:
        return compute_market_outlook(symbol.upper().strip())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/index-xray")
def api_index_xray(group: str = Query("nifty50"), refresh: bool = Query(False)) -> dict:
    try:
        return compute_index_xray(group.strip(), force_refresh=refresh)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/thesis")
def api_thesis(
    symbol: str = Query("^NSEI"),
    interval: str = Query("1d"),
    tp_mode: str = Query("scale_be"),
    capital: float = Query(100_000.0, gt=0),
    risk_pct: float = Query(1.0, gt=0, le=10),
    allow_short: bool = Query(True),
) -> dict:
    smeta = get_style_meta(interval)
    period = PERIOD_MAP.get(interval, "10y")
    try:
        raw = fetch_ohlcv(symbol=symbol, interval=interval, period=period, use_cache=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    cfg = StrategyConfig(
        anchor=AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5),
        entry_mode="close_cross",
        allow_short=allow_short,
        sl_mode="fib_outer",
        tp_mode=tp_mode,
        use_trend_filter=True,
        use_rsi_filter=True,
        eod_squareoff=(interval in ("5m", "15m")),
        risk=RiskConfig(initial_capital=capital, risk_per_trade_pct=risk_pct),
    )
    prep = prepare_dataframe(raw, cfg)
    last = prep.iloc[-1]
    prev = prep.iloc[-2]
    sig = evaluate_signal_at_bar(prep, len(prep) - 1, cfg)

    c = float(last["Close"])
    o = float(last["Open"])
    pc = float(prev["Close"])
    f0 = float(last["fib_0"])
    f382 = float(last["fib_382"])
    f500 = float(last["fib_500"])
    f618 = float(last["fib_618"])
    f1 = float(last["fib_1"])
    ema200 = float(last["ema_slow"]) if pd.notna(last["ema_slow"]) else float(last["ema_fast"])
    rsi14 = float(last["rsi"]) if pd.notna(last["rsi"]) else 50.0

    uptrend = c > ema200
    rsi_ok = rsi14 <= 68.0
    crossed_up = pc <= f382 and c > f382
    bull_candle = c > o

    action = sig.direction or "HOLD"
    checklist = [
        {
            "label": "1. Trend Check (Above EMA 200)",
            "detail": f"Close {c:,.2f} vs EMA 200 {ema200:,.2f}",
            "status": "PASS" if uptrend else "FAIL",
        },
        {
            "label": "2. Not Overheated (RSI <= 68)",
            "detail": f"Current RSI (14) = {rsi14:.1f}",
            "status": "PASS" if rsi_ok else "FAIL",
        },
        {
            "label": "3. Crossed Above 0.382 BUY Line",
            "detail": f"Prev close {pc:,.2f} -> Close {c:,.2f} (Line: {f382:,.2f})",
            "status": "PASS" if crossed_up else "WAIT",
        },
        {
            "label": "4. Green (Bullish) Candle Confirmation",
            "detail": f"Open {o:,.2f} -> Close {c:,.2f}",
            "status": "PASS" if bull_candle else "WAIT",
        },
    ]

    # Build BOTH clean BUY (above 0.382) and SELL (below 0.618) plans so user sees both signs at a glance
    lot_size = default_lot_size(symbol)
    mult1 = 1.0 if tp_mode == "rr_1" else (3.0 if tp_mode == "rr_3" else 0.75)
    mult2 = 1.0 if tp_mode == "rr_1" else (3.0 if tp_mode == "rr_3" else 1.50)

    b_entry = c if action == "LONG" else f382
    b_sl = f1
    b_risk = max(b_entry - b_sl, 0.0)
    b_tp1, b_tp2 = b_entry + mult1 * b_risk, b_entry + mult2 * b_risk
    b_qty = calculate_position_size(capital, b_entry, b_sl, cfg.risk) if b_risk > 0 else 0.0
    b_econ = build_trade_economics("LONG", b_entry, b_sl, b_tp1, b_tp2, b_qty, tp_mode, capital)
    buy_plan = {
        "entry": round(b_entry, 2), "stop_loss": round(b_sl, 2),
        "tp1": round(b_tp1, 2), "tp2": round(b_tp2, 2),
        "qty": round(b_qty, 4), "lot_size": lot_size, "lots": round(b_qty / lot_size, 2),
        **b_econ,
    }

    s_entry = c if action == "SHORT" else f618
    s_sl = f0
    s_risk = max(s_sl - s_entry, 0.0)
    s_tp1, s_tp2 = s_entry - mult1 * s_risk, s_entry - mult2 * s_risk
    s_qty = calculate_position_size(capital, s_entry, s_sl, cfg.risk) if s_risk > 0 else 0.0
    s_econ = build_trade_economics("SHORT", s_entry, s_sl, s_tp1, s_tp2, s_qty, tp_mode, capital)
    sell_plan = {
        "entry": round(s_entry, 2), "stop_loss": round(s_sl, 2),
        "tp1": round(s_tp1, 2), "tp2": round(s_tp2, 2),
        "qty": round(s_qty, 4), "lot_size": lot_size, "lots": round(s_qty / lot_size, 2),
        **s_econ,
    }

    active_p = sell_plan if action == "SHORT" else buy_plan
    plan_entry, plan_sl, tp1, tp2, qty, econ = (
        active_p["entry"], active_p["stop_loss"], active_p["tp1"],
        active_p["tp2"], active_p["qty"], active_p,
    )
    lots = active_p["lots"]
    reason_text = build_reason_text(
        action, c, pc, o, f382, f618, ema200, rsi14, str(last["regime"]), interval, allow_short
    )

    # Historical backtest summary on user's exact capital
    trades, eq, _ = run_backtest(prep, cfg, prepared=True)
    stats = compute_metrics(trades, eq, raw, capital, ANNUAL_MAP.get(interval, 252))
    years = round((raw.index[-1] - raw.index[0]).days / 365.25, 1)
    hist_avg_hold = format_avg_bars_hold(interval, stats.get("avg_bars_held", 0.0))
    hold_combined = (
        f"{smeta['holding_time']} (Hist avg: {hist_avg_hold})"
        if stats["trades"] > 0
        else smeta["holding_time"]
    )
    total_pnl_rs = float(eq["equity"].iloc[-1]) - capital if len(eq) else 0.0
    exp_per_trade_rs = (total_pnl_rs / stats["trades"]) if stats["trades"] > 0 else 0.0
    exp_per_trade_pct = (exp_per_trade_rs / capital * 100.0) if capital > 0 else 0.0

    if action == "LONG":
        headline = f"BUY {symbol} — {smeta['trade_type']} Signal Ready"
        summary = (
            f"Hold: {smeta['holding_time']}. Enter near {plan_entry:,.2f}, SL {plan_sl:,.2f} "
            f"(Exp. Loss ₹{econ['expected_loss']:,.0f}), Exp. Profit +₹{econ['expected_profit_total']:,.0f} "
            f"(1:{econ['rr_ratio']})."
        )
    elif action == "SHORT":
        headline = f"SELL {symbol} — {smeta['trade_type']} Signal Ready"
        summary = (
            f"Hold: {smeta['holding_time']}. Short near {plan_entry:,.2f}, SL {plan_sl:,.2f} "
            f"(Exp. Loss ₹{econ['expected_loss']:,.0f}), Exp. Profit +₹{econ['expected_profit_total']:,.0f} "
            f"(1:{econ['rr_ratio']})."
        )
    else:
        headline = f"WAIT on {symbol} ({smeta['trade_type']}) — {reason_text.replace('WAIT: ', '')}"
        summary = (
            f"Planned {smeta['trade_type']} setup if {f382:,.2f} breaks: "
            f"Hold {smeta['holding_time']}, SL {plan_sl:,.2f} (Exp. Loss ₹{econ['expected_loss']:,.0f}), "
            f"Exp. Profit +₹{econ['expected_profit_total']:,.0f} (1:{econ['rr_ratio']})."
        )

    tail = prep.iloc[-50:]
    candles = [
        {"o": float(r["Open"]), "h": float(r["High"]), "l": float(r["Low"]), "c": float(r["Close"])}
        for _, r in tail.iterrows()
    ]

    return {
        "symbol": symbol,
        "interval": interval,
        "trade_type": smeta["trade_type"],
        "holding_time": hold_combined,
        "short_hold": smeta["short_hold"],
        "reason": reason_text,
        "as_of": str(prep.index[-1].date()) if interval in ("1d", "1wk") else str(prep.index[-1]),
        "close": round(c, 2),
        "ema200": round(ema200, 2),
        "rsi": round(rsi14, 1),
        "regime": str(last["regime"]),
        "action": action,
        "headline": headline,
        "summary": summary,
        "checklist": checklist,
        "levels": {
            "fib_0": round(f0, 2),
            "fib_382": round(f382, 2),
            "fib_500": round(f500, 2),
            "fib_618": round(f618, 2),
            "fib_1": round(f1, 2),
        },
        "plan": {
            "entry": round(plan_entry, 2),
            "stop_loss": round(plan_sl, 2),
            "tp1": round(tp1, 2),
            "tp2": round(tp2, 2),
            "qty": round(qty, 4),
            "lot_size": lot_size,
            "lots": lots,
            "max_risk_amt": round(abs(econ["expected_loss"]), 2),
            "capital_needed": econ["capital_used"],
            "expected_loss": econ["expected_loss"],
            "expected_loss_pct": econ["expected_loss_pct"],
            "expected_profit_tp1": econ["expected_profit_tp1"],
            "expected_profit_tp2": econ["expected_profit_tp2"],
            "expected_profit_total": econ["expected_profit_total"],
            "expected_return_pct": econ["expected_return_pct"],
            "account_return_pct": econ["account_return_pct"],
            "rr_ratio": econ["rr_ratio"],
        },
        "buy_plan": buy_plan,
        "sell_plan": sell_plan,
        "backtest": {
            "years": years,
            "trades": stats["trades"],
            "win_rate_pct": stats["win_rate_pct"],
            "profit_factor": stats["profit_factor"],
            "net_return_pct": stats["net_return_pct"],
            "total_net_pnl_rs": round(total_pnl_rs, 2),
            "expected_return_per_trade_rs": round(exp_per_trade_rs, 2),
            "expected_return_per_trade_pct": round(exp_per_trade_pct, 2),
            "max_dd_pct": stats["max_dd_pct"],
            "avg_bars_held": stats.get("avg_bars_held", 0.0),
            "hist_avg_hold": hist_avg_hold,
        },
        "candles": candles,
    }


HORIZON_MAP = {
    "1h_to_15m": ("15m", "60d", "1h", "Hourly", "INTRADAY", "Same day (2–6 hrs)", 0.75, 1.50),
    "D_to_4h": ("4h", "730d", "D", "Daily", "SWING", "4–12 trading days", 0.75, 1.50),
    "W_to_D": ("1d", "10y", "W", "Weekly", "POSITIONAL", "2–8 weeks", 0.75, 1.50),
    "3m_W": ("1wk", "20y", "ME", "Monthly", "3-MONTH", "~3 months (10–14 wks)", 1.00, 2.00),
    "6m_W": ("1wk", "20y", "ME", "Monthly", "6-MONTH", "~6 months (20–26 wks)", 1.25, 2.50),
    "12m_W": ("1wk", "20y", "QE", "Quarterly", "12-MONTH", "~12 months (40–52 wks)", 1.50, 3.00),
}


@app.get("/api/mtf-conviction")
def api_mtf_conviction(
    symbol: str = Query("^NSEI"),
    pair: str = Query("W_to_D"),         # 1h_to_15m | D_to_4h | W_to_D | 3m_W | 6m_W | 12m_W
    capital: float = Query(100_000.0, gt=0),
    risk_pct: float = Query(0.75, gt=0, le=5),
    allow_short: bool = Query(True),
) -> dict:
    """Strictly causal Multi-Timeframe (MTF) low-loss conviction signal & backtest proof."""
    if pair not in HORIZON_MAP:
        pair = "W_to_D"
    ltf_iv, period, htf_rule, htf_lbl, t_type, hold_lbl, tp1_r, tp2_r = HORIZON_MAP[pair]

    smeta = {"trade_type": t_type, "holding_time": hold_lbl}
    try:
        raw = fetch_ohlcv(symbol=symbol, interval=ltf_iv, period=period, use_cache=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    prep = build_mtf_dataframe(raw, htf_rule=htf_rule)
    last = prep.iloc[-1]
    prev = prep.iloc[-2]

    c = float(last["Close"])
    o = float(last["Open"])
    pc = float(prev["Close"])
    hc = float(last["htf_close"]) if pd.notna(last["htf_close"]) else None
    he50 = float(last["htf_ema50"]) if pd.notna(last["htf_ema50"]) else (float(last["htf_ema20"]) if pd.notna(last["htf_ema20"]) else None)
    ltf_e200 = float(last["ema_slow"]) if pd.notna(last["ema_slow"]) else float(last["ema_fast"])
    rsi14 = float(last["rsi"]) if pd.notna(last["rsi"]) else 50.0
    gap_pct = float(last["gap_pct"]) if pd.notna(last["gap_pct"]) else 0.0
    is_hv = bool(last["is_high_vol"]) if pd.notna(last["is_high_vol"]) else False
    f0 = float(last["fib_0"]) if pd.notna(last["fib_0"]) else c
    f382 = float(last["fib_382"]) if pd.notna(last["fib_382"]) else c
    f618 = float(last["fib_618"]) if pd.notna(last["fib_618"]) else c
    f1 = float(last["fib_1"]) if pd.notna(last["fib_1"]) else c

    htf_bull = hc is not None and he50 is not None and hc > he50
    htf_bear = hc is not None and he50 is not None and hc < he50
    ltf_bull = c > ltf_e200
    ltf_bear = c < ltf_e200
    rsi_buy_ok = rsi14 <= 68.0
    rsi_sell_ok = rsi14 >= 32.0
    buy_cross = pc <= f382 and c > f382 and c > o
    sell_cross = pc >= f618 and c < f618 and c < o
    gap_ok = gap_pct <= 2.5

    # Score both directions out of 5 gates
    buy_score = sum([htf_bull, ltf_bull, rsi_buy_ok, buy_cross, gap_ok])
    sell_score = sum([htf_bear, ltf_bear, rsi_sell_ok, sell_cross, gap_ok])

    if buy_score == 5:
        verdict = "LONG"
    elif allow_short and sell_score == 5:
        verdict = "SHORT"
    else:
        verdict = "HOLD"

    bias = "BUY" if (htf_bull or buy_score > sell_score) else "SELL"
    best_score = buy_score if bias == "BUY" else sell_score

    gates = [
        {
            "label": f"1. {htf_lbl} Trend (Completed Close vs {htf_lbl} EMA 50)",
            "detail": f"{htf_lbl} Close {hc:,.2f} vs EMA50 {he50:,.2f}" if (hc and he50) else "Warming up",
            "status": "PASS" if (htf_bull if bias == "BUY" else htf_bear) else "FAIL",
        },
        {
            "label": f"2. {ltf_iv.upper()} Trend (Close vs EMA 200)",
            "detail": f"Close {c:,.2f} vs EMA200 {ltf_e200:,.2f}",
            "status": "PASS" if (ltf_bull if bias == "BUY" else ltf_bear) else "FAIL",
        },
        {
            "label": "3. RSI Anti-Exhaustion Check",
            "detail": f"RSI(14) = {rsi14:.1f} ({'need <= 68' if bias == 'BUY' else 'need >= 32'})",
            "status": "PASS" if (rsi_buy_ok if bias == "BUY" else rsi_sell_ok) else "FAIL",
        },
        {
            "label": f"4. Fib Crossover ({'0.382 GREEN' if bias == 'BUY' else '0.618 RED'})",
            "detail": f"Prev {pc:,.2f} → Close {c:,.2f} (Line: {f382 if bias == 'BUY' else f618:,.2f})",
            "status": "PASS" if (buy_cross if bias == "BUY" else sell_cross) else "WAIT",
        },
        {
            "label": "5. Low-Risk Gap & Volatility Guard",
            "detail": f"Gap {gap_pct:.2f}% (<=2.5%) · Vol: {'HIGH (use 0.5× risk!)' if is_hv else 'Normal'}",
            "status": "PASS" if gap_ok else "FAIL",
        },
    ]

    # Effective low-loss risk: half risk in high-volatility regime
    eff_risk_pct = round(risk_pct * (0.5 if is_hv else 1.0), 3)
    lot_size = default_lot_size(symbol)
    entry_p = c if verdict == "LONG" else (c if verdict == "SHORT" else (f382 if bias == "BUY" else f618))
    sl_p = f1 if (verdict == "LONG" or (verdict == "HOLD" and bias == "BUY")) else f0
    risk_u = abs(entry_p - sl_p)
    if bias == "BUY" or verdict == "LONG":
        tp1_p, tp2_p = entry_p + tp1_r * risk_u, entry_p + tp2_r * risk_u
        econ_dir = "LONG"
    else:
        tp1_p, tp2_p = entry_p - tp1_r * risk_u, entry_p - tp2_r * risk_u
        econ_dir = "SHORT"
    qty = min((capital * eff_risk_pct / 100.0) / risk_u, capital / entry_p) if (risk_u > 0 and entry_p > 0) else 0.0
    econ = build_trade_economics(econ_dir, entry_p, sl_p, tp1_p, tp2_p, qty, "scale_be", capital)

    # Run leak-free MTF backtest proof on this exact symbol
    mcfg = MTFConfig(
        htf_rule=htf_rule, htf_mode="ema50", tp_mode="scale_be",
        tp1_r=tp1_r, tp2_r=tp2_r,
        allow_short=allow_short, initial_capital=capital,
        risk_per_trade_pct=risk_pct, high_vol_risk_mult=0.5, max_gap_pct=2.5,
    )
    _, _, bt_st = run_mtf_backtest(prep, mcfg)
    split = int(len(raw) * 0.7)
    _, _, oos_st = run_mtf_backtest(build_mtf_dataframe(raw.iloc[split:], htf_rule=htf_rule), mcfg)

    return {
        "symbol": symbol,
        "pair": pair,
        "htf_label": htf_lbl,
        "ltf_interval": ltf_iv,
        "trade_type": smeta["trade_type"],
        "holding_time": smeta["holding_time"],
        "as_of": str(prep.index[-1].date()) if ltf_iv in ("1d", "1wk") else str(prep.index[-1]),
        "verdict": verdict,
        "bias": bias,
        "score": best_score,
        "buy_score": buy_score,
        "sell_score": sell_score,
        "effective_risk_pct": eff_risk_pct,
        "is_high_vol": is_hv,
        "gates": gates,
        "plan": {
            "side": econ_dir,
            "entry": round(entry_p, 2),
            "stop_loss": round(sl_p, 2),
            "tp1": round(tp1_p, 2),
            "tp2": round(tp2_p, 2),
            "qty": round(qty, 4),
            "lot_size": lot_size,
            "lots": round(qty / lot_size, 2),
            **econ,
        },
        "full_proof": bt_st,
        "oos_proof": oos_st,
    }


@app.get("/api/mtf-scan")
def api_mtf_scan(
    group: str = Query("core10"),
    pair: str = Query("W_to_D"),
    allow_short: bool = Query(True),
) -> list:
    """Rank every stock in an index/group by its 5-gate Multi-Timeframe Conviction Score."""
    if pair == "D_to_4h":
        ltf_iv, period, htf_rule = "4h", "730d", "D"
    else:
        ltf_iv, period, htf_rule = "1d", "10y", "W"

    rows = []
    for sym, name in get_universe_items(group):
        try:
            raw = fetch_ohlcv(symbol=sym, interval=ltf_iv, period=period, use_cache=True)
            if len(raw) < 60:
                continue
            prep = build_mtf_dataframe(raw, htf_rule=htf_rule)
            last = prep.iloc[-1]
            prev = prep.iloc[-2]
            c, o, pc = float(last["Close"]), float(last["Open"]), float(prev["Close"])
            hc = float(last["htf_close"]) if pd.notna(last["htf_close"]) else None
            he50 = float(last["htf_ema50"]) if pd.notna(last["htf_ema50"]) else (float(last["htf_ema20"]) if pd.notna(last["htf_ema20"]) else None)
            e200 = float(last["ema_slow"]) if pd.notna(last["ema_slow"]) else float(last["ema_fast"])
            rsi14 = float(last["rsi"]) if pd.notna(last["rsi"]) else 50.0
            gap_pct = float(last["gap_pct"]) if pd.notna(last["gap_pct"]) else 0.0
            f382, f618 = float(last["fib_382"]), float(last["fib_618"])
            hb = hc is not None and he50 is not None and hc > he50
            hs = hc is not None and he50 is not None and hc < he50
            lb, ls = c > e200, c < e200
            rb, rs = rsi14 <= 68.0, rsi14 >= 32.0
            bc = pc <= f382 and c > f382 and c > o
            sc = pc >= f618 and c < f618 and c < o
            gk = gap_pct <= 2.5
            b_sc = sum([hb, lb, rb, bc, gk])
            s_sc = sum([hs, ls, rs, sc, gk]) if allow_short else 0
            action = "LONG" if b_sc == 5 else ("SHORT" if allow_short and s_sc == 5 else "HOLD")
            best = max(b_sc, s_sc)
            side_bias = "BUY" if b_sc >= s_sc else "SELL"
            rows.append(
                {
                    "symbol": sym,
                    "name": name,
                    "close": round(c, 2),
                    "htf_trend": "UP" if hb else ("DOWN" if hs else "—"),
                    "ltf_trend": "UP" if lb else "DOWN",
                    "rsi": round(rsi14, 1),
                    "score": best,
                    "bias": side_bias,
                    "fib_trigger": round(f382 if side_bias == "BUY" else f618, 2),
                    "action": action,
                }
            )
        except Exception:
            continue
    rows.sort(key=lambda r: (r["action"] != "HOLD", r["score"]), reverse=True)
    return rows


@app.get("/api/universes")
def api_universes() -> dict:
    """Return all index/sector stock groups and their tickers."""
    return {
        "groups": list_universe_meta(),
        "items": {k: [{"symbol": s, "name": n} for s, n in v["items"]] for k, v in UNIVERSES.items()},
    }


@app.get("/api/ticker-strip")
def api_ticker_strip() -> dict:
    quotes = fetch_bulk_quotes([s for s, _ in TICKER_STRIP])
    for q, (_, name) in zip(quotes, TICKER_STRIP):
        q["name"] = name
    cfg = load_broker_config()
    return {"active_provider": cfg.get("active_provider", "yahoo"), "quotes": quotes}


@app.get("/api/quote")
def api_quote(symbol: str = Query(...)) -> dict:
    try:
        return fetch_live_quote(symbol.upper().strip())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/broker/config")
def api_get_broker_config() -> dict:
    return masked_broker_config()


class BrokerConfigRequest(BaseModel):
    active_provider: str = "yahoo"
    credentials: Optional[dict] = None


@app.post("/api/broker/config")
def api_save_broker_config(req: BrokerConfigRequest) -> dict:
    cur = load_broker_config()
    cur["active_provider"] = req.active_provider
    if req.credentials:
        creds = cur.setdefault("credentials", {})
        for prov, vals in req.credentials.items():
            if not isinstance(vals, dict):
                continue
            p_dst = creds.setdefault(prov, {})
            for k, v in vals.items():
                if isinstance(v, str) and v.strip() and not v.startswith("••••"):
                    p_dst[k] = v.strip()
    save_broker_config(cur)
    return masked_broker_config()


@app.post("/api/broker/test")
def api_test_broker(symbol: str = Query("^NSEI")) -> dict:
    try:
        q = fetch_live_quote(symbol)
        return {"ok": True, "quote": q}
    except Exception as exc:
        return {"ok": False, "error": str(exc)}


@app.get("/api/scan")
def api_scan(
    interval: str = Query("1d"),
    group: str = Query("core10"),
    capital: float = Query(100_000.0, gt=0),
    risk_pct: float = Query(1.0, gt=0, le=10),
    tp_mode: str = Query("scale_be"),
) -> list:
    smeta = get_style_meta(interval)
    period = PERIOD_MAP.get(interval, "10y")
    items = get_universe_items(group)
    rows = []
    cfg = StrategyConfig(
        anchor=AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5),
        entry_mode="close_cross",
        allow_short=True,
        sl_mode="fib_outer",
        tp_mode=tp_mode,
        use_trend_filter=True,
        use_rsi_filter=True,
        eod_squareoff=(interval in ("5m", "15m")),
        risk=RiskConfig(initial_capital=capital, risk_per_trade_pct=risk_pct),
    )
    for sym, name in items:
        try:
            raw = fetch_ohlcv(symbol=sym, interval=interval, period=period, use_cache=True)
            if len(raw) < 40:
                continue
            prep = prepare_dataframe(raw, cfg)
            last = prep.iloc[-1]
            prev = prep.iloc[-2]
            sig = evaluate_signal_at_bar(prep, len(prep) - 1, cfg)
            ema200 = float(last["ema_slow"]) if pd.notna(last["ema_slow"]) else float(last["ema_fast"])
            c = float(last["Close"])
            o = float(last["Open"])
            pc = float(prev["Close"])
            rsi14 = float(last["rsi"]) if pd.notna(last["rsi"]) else 50.0
            f0 = float(last["fib_0"]) if pd.notna(last["fib_0"]) else c
            f382 = float(last["fib_382"]) if pd.notna(last["fib_382"]) else c
            f618 = float(last["fib_618"]) if pd.notna(last["fib_618"]) else c
            f1 = float(last["fib_1"]) if pd.notna(last["fib_1"]) else c
            chg_pct = ((c - pc) / pc * 100.0) if pc > 0 else 0.0

            action = sig.direction or "HOLD"
            m1 = 1.0 if tp_mode == "rr_1" else (3.0 if tp_mode == "rr_3" else 0.75)
            m2 = 1.0 if tp_mode == "rr_1" else (3.0 if tp_mode == "rr_3" else 1.50)
            if action == "SHORT":
                plan_entry, plan_sl = c, f0
                risk_u = max(plan_sl - plan_entry, 0.0)
                tp1, tp2 = plan_entry - m1 * risk_u, plan_entry - m2 * risk_u
                econ_dir = "SHORT"
            elif c < ema200 and action == "HOLD":
                plan_entry, plan_sl = f618, f0
                risk_u = max(plan_sl - plan_entry, 0.0)
                tp1, tp2 = plan_entry - m1 * risk_u, plan_entry - m2 * risk_u
                econ_dir = "SHORT"
            else:
                plan_entry = c if action == "LONG" else f382
                plan_sl = f1
                risk_u = max(plan_entry - plan_sl, 0.0)
                tp1, tp2 = plan_entry + m1 * risk_u, plan_entry + m2 * risk_u
                econ_dir = "LONG"
            qty = calculate_position_size(capital, plan_entry, plan_sl, cfg.risk) if risk_u > 0 else 0.0
            econ = build_trade_economics(econ_dir, plan_entry, plan_sl, tp1, tp2, qty, tp_mode, capital)
            reason = build_reason_text(
                action, c, pc, o, f382, f618, ema200, rsi14, str(last["regime"]), interval, True
            )

            rows.append(
                {
                    "symbol": sym,
                    "name": name,
                    "trade_type": smeta["trade_type"],
                    "short_hold": smeta["short_hold"],
                    "holding_time": smeta["holding_time"],
                    "as_of": str(prep.index[-1].date()) if interval in ("1d", "1wk") else str(prep.index[-1]),
                    "close": round(c, 2),
                    "chg_pct": round(chg_pct, 2),
                    "fib_382": round(f382, 2),
                    "fib_618": round(f618, 2),
                    "fib_1": round(f1, 2),
                    "expected_loss": econ["expected_loss"],
                    "expected_profit_total": econ["expected_profit_total"],
                    "expected_return_pct": econ["expected_return_pct"],
                    "account_return_pct": econ["account_return_pct"],
                    "rr_ratio": econ["rr_ratio"],
                    "trend": "UP" if c > ema200 else "DOWN",
                    "rsi": round(rsi14, 1),
                    "action": action,
                    "reason": reason,
                }
            )
        except Exception:
            continue
    return rows


class BatchBacktestRequest(BaseModel):
    group: str = "nifty50"
    interval: str = "1d"
    anchor_method: str = "swing_pivot"
    entry_mode: str = "close_cross"
    sl_mode: str = "fib_outer"
    tp_mode: str = "scale_be"
    use_trend_filter: bool = True
    use_rsi_filter: bool = True
    use_adx_filter: bool = False
    allow_short: bool = False
    initial_capital: float = 100_000.0
    risk_per_trade_pct: float = 1.0


@app.post("/api/batch-backtest")
def api_batch_backtest(req: BatchBacktestRequest) -> dict:
    """Backtest every stock inside an index/group and return a ranked leaderboard."""
    period = PERIOD_MAP.get(req.interval, "10y")
    items = get_universe_items(req.group)
    results = []
    skipped = []
    cfg = StrategyConfig(
        anchor=AnchorConfig(method=req.anchor_method, pivot_left=5, pivot_right=5),
        entry_mode=req.entry_mode,
        allow_short=req.allow_short,
        sl_mode=req.sl_mode,
        tp_mode=req.tp_mode,
        use_trend_filter=req.use_trend_filter,
        use_adx_filter=req.use_adx_filter,
        use_rsi_filter=req.use_rsi_filter,
        risk=RiskConfig(initial_capital=req.initial_capital, risk_per_trade_pct=req.risk_per_trade_pct),
    )
    for sym, name in items:
        try:
            raw = fetch_ohlcv(symbol=sym, interval=req.interval, period=period, use_cache=True)
            if len(raw) < 80:
                skipped.append(sym)
                continue
            trades, eq, _ = run_backtest(raw, cfg)
            st = compute_metrics(trades, eq, raw, req.initial_capital, ANNUAL_MAP.get(req.interval, 252))
            results.append(
                {
                    "symbol": sym,
                    "name": name,
                    "trades": st["trades"],
                    "win_rate_pct": st["win_rate_pct"],
                    "profit_factor": st["profit_factor"],
                    "net_return_pct": st["net_return_pct"],
                    "max_dd_pct": st["max_dd_pct"],
                    "bh_return_pct": st["bh_return_pct"],
                }
            )
        except Exception:
            skipped.append(sym)

    results.sort(key=lambda r: (r["profit_factor"], r["win_rate_pct"]), reverse=True)
    profitable = sum(1 for r in results if r["net_return_pct"] > 0)
    avg_wr = round(sum(r["win_rate_pct"] for r in results) / len(results), 1) if results else 0.0
    avg_pf = round(sum(r["profit_factor"] for r in results) / len(results), 2) if results else 0.0
    return {
        "group": req.group,
        "tested": len(results),
        "skipped": len(skipped),
        "profitable": profitable,
        "avg_win_rate_pct": avg_wr,
        "avg_profit_factor": avg_pf,
        "results": results,
    }


class RefreshRequest(BaseModel):
    symbol: Optional[str] = None
    group: Optional[str] = None
    interval: str = "1d"


DEFAULT_LOT_SIZES = {
    "^NSEI": 75.0,
    "^NSEBANK": 30.0,
    "^CNXFIN": 65.0,
    "^BSESN": 20.0,
    "GC=F": 100.0,
    "SI=F": 5000.0,
    "CL=F": 1000.0,
}


def default_lot_size(symbol: str) -> float:
    return float(DEFAULT_LOT_SIZES.get(symbol.upper().strip(), 1.0))


class PaperOrderRequest(BaseModel):
    symbol: str
    side: str = "BUY"
    quantity: float
    price: float
    stop_loss: float
    take_profit: float
    lot_size: Optional[float] = None
    trade_type: str = "POSITIONAL"
    holding_time: str = "2 – 8 weeks"
    reason: str = ""
    tag: str = "web_dashboard"


class PaperCloseRequest(BaseModel):
    order_id: str
    exit_price: float
    reason: str = "MANUAL"


class PaperResetRequest(BaseModel):
    initial_equity: float = 100_000.0


@app.post("/api/refresh")
def api_refresh(req: RefreshRequest) -> dict:
    """Download fresh OHLCV data from Yahoo Finance into the local cache."""
    period = PERIOD_MAP.get(req.interval, "10y")
    if req.symbol:
        targets = [req.symbol]
    elif req.group:
        targets = [s for s, _ in get_universe_items(req.group)]
    else:
        targets = [s for s, _ in WATCHLIST]
    updated = []
    failed = []
    for sym in targets:
        try:
            df = fetch_ohlcv(symbol=sym, interval=req.interval, period=period, use_cache=True, force_refresh=True)
            updated.append({"symbol": sym, "last_date": str(df.index[-1].date()), "bars": len(df)})
        except Exception as exc:
            failed.append({"symbol": sym, "error": str(exc)})
    return {"updated": updated, "failed": failed}


@app.post("/api/full-backtest")
def api_full_backtest(req: BacktestRequest) -> dict:
    """Run a backtest and return metrics, equity curve points, regime stats, and trade log."""
    try:
        raw = fetch_ohlcv(symbol=req.symbol, interval=req.interval, period=req.period, use_cache=True)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    cfg = StrategyConfig(
        anchor=AnchorConfig(
            method=req.anchor_method,
            pivot_left=req.pivot_left,
            pivot_right=req.pivot_right,
            period_freq=req.period_freq,
        ),
        entry_mode=req.entry_mode,
        retest_wait_bars=req.retest_wait_bars,
        allow_short=req.allow_short,
        sl_mode=req.sl_mode,
        tp_mode=req.tp_mode,
        use_trend_filter=req.use_trend_filter,
        use_adx_filter=req.use_adx_filter,
        use_rsi_filter=req.use_rsi_filter,
        adx_min=req.adx_min,
        use_volume_filter=req.use_volume_filter,
        min_body_ratio=req.min_body_ratio,
        min_box_atr_mult=req.min_box_atr_mult,
        max_trades_per_box=req.max_trades_per_box,
        commission_bps=req.commission_bps,
        slippage_bps=req.slippage_bps,
        risk=RiskConfig(
            initial_capital=req.initial_capital,
            risk_per_trade_pct=req.risk_per_trade_pct,
        ),
    )
    trades, eq, _ = run_backtest(raw, cfg)
    stats = compute_metrics(trades, eq, raw, req.initial_capital, ANNUAL_MAP.get(req.interval, 252))
    reg_df = regime_breakdown(trades)
    years = round((raw.index[-1] - raw.index[0]).days / 365.25, 1)

    total_pnl_rs = float(eq["equity"].iloc[-1]) - req.initial_capital if len(eq) else 0.0
    exp_per_trade_rs = (total_pnl_rs / len(trades)) if trades else 0.0
    exp_per_trade_pct = (exp_per_trade_rs / req.initial_capital * 100.0) if req.initial_capital > 0 else 0.0
    win_pnls = [t.net_pnl for t in trades if t.net_pnl > 0]
    loss_pnls = [t.net_pnl for t in trades if t.net_pnl <= 0]
    stats["total_net_pnl_rs"] = round(total_pnl_rs, 2)
    stats["expected_return_per_trade_rs"] = round(exp_per_trade_rs, 2)
    stats["expected_return_per_trade_pct"] = round(exp_per_trade_pct, 2)
    stats["avg_win_rs"] = round(sum(win_pnls) / len(win_pnls), 2) if win_pnls else 0.0
    stats["avg_loss_rs"] = round(sum(loss_pnls) / len(loss_pnls), 2) if loss_pnls else 0.0

    # Downsample equity curve to <= 160 points for smooth fast SVG chart
    step = max(1, len(eq) // 160)
    curve = [
        {"d": str(ts.date()) if req.interval in ("1d", "1wk") else str(ts)[:16], "e": round(float(val), 2)}
        for ts, val in zip(eq.index[::step], eq["equity"].to_numpy()[::step])
    ]
    if len(eq) and curve[-1]["e"] != round(float(eq["equity"].iloc[-1]), 2):
        curve.append({"d": str(eq.index[-1].date()), "e": round(float(eq["equity"].iloc[-1]), 2)})

    trade_rows = []
    for t in reversed(trades[-80:]):
        r_u = abs(t.entry_price - t.initial_sl)
        if req.tp_mode == "scale_be":
            t1_est = t.entry_price + 0.75 * r_u if t.direction == "LONG" else t.entry_price - 0.75 * r_u
            t2_est = t.initial_tp
        elif req.tp_mode == "partial_trail":
            t1_est = t.entry_price + 1.0 * r_u if t.direction == "LONG" else t.entry_price - 1.0 * r_u
            t2_est = t.initial_tp
        else:
            t1_est, t2_est = t.initial_tp, t.initial_tp
        te = build_trade_economics(
            t.direction, t.entry_price, t.initial_sl, t1_est, t2_est, t.qty, req.tp_mode, req.initial_capital
        )
        trade_rows.append(
            {
                "id": t.trade_id,
                "dir": t.direction,
                "entry_date": str(t.entry_time.date()) if req.interval in ("1d", "1wk") else str(t.entry_time)[:16],
                "exit_date": str(t.exit_time.date()) if req.interval in ("1d", "1wk") else str(t.exit_time)[:16],
                "entry": round(t.entry_price, 2),
                "exit": round(t.exit_price, 2),
                "sl": round(t.initial_sl, 2),
                "qty": round(t.qty, 3),
                "pnl": round(t.net_pnl, 2),
                "ret_pct": round(t.return_pct, 2),
                "expected_return_rs": te["expected_profit_total"],
                "expected_return_pct": te["expected_return_pct"],
                "r": round(t.r_multiple, 2),
                "reason": t.exit_reason,
                "regime": t.regime,
            }
        )

    return {
        "symbol": req.symbol,
        "interval": req.interval,
        "years": years,
        "bars": len(raw),
        "metrics": stats,
        "equity_curve": curve,
        "regimes": reg_df.to_dict(orient="records") if not reg_df.empty else [],
        "trades": trade_rows,
    }


@app.get("/api/paper/summary")
def api_paper_summary(include_live: bool = Query(True)) -> dict:
    closed = broker.get_closed_trades()
    wins = sum(1 for t in closed if float(t.get("pnl", 0)) > 0)
    realized = round(sum(float(t.get("pnl", 0)) for t in closed), 2)
    wr = round((wins / len(closed)) * 100.0, 1) if closed else 0.0
    base_equity = broker.get_account_equity()

    enriched_open = []
    total_unrealized = 0.0
    total_exp_loss = 0.0
    total_exp_profit = 0.0
    total_capital_used = 0.0

    for p in broker.get_positions():
        sym = str(p.get("symbol", ""))
        side = str(p.get("side", "BUY")).upper()
        qty = float(p.get("quantity") or 0.0)
        entry = float(p.get("fill_price") or 0.0)
        sl = float(p["stop_loss"]) if p.get("stop_loss") is not None else None
        tp = float(p["take_profit"]) if p.get("take_profit") is not None else None
        lot_size = float(p.get("lot_size") or default_lot_size(sym))
        if lot_size <= 0:
            lot_size = 1.0
        lots = round(qty / lot_size, 2)
        capital_used = round(entry * qty, 2)
        total_capital_used += capital_used

        live_price = entry
        live_source = "entry"
        if include_live and sym:
            try:
                q = fetch_live_quote(sym)
                if q.get("price"):
                    live_price = float(q["price"])
                    live_source = str(q.get("source", "live"))
            except Exception:
                live_price = entry
                live_source = "entry"

        if side == "BUY":
            live_pnl = (live_price - entry) * qty
            exp_loss = -abs(entry - sl) * qty if sl is not None else 0.0
            exp_profit = (tp - entry) * qty if tp is not None else 0.0
        else:
            live_pnl = (entry - live_price) * qty
            exp_loss = -abs(sl - entry) * qty if sl is not None else 0.0
            exp_profit = (entry - tp) * qty if tp is not None else 0.0

        live_pnl_pct = (live_pnl / capital_used * 100.0) if capital_used > 0 else 0.0
        rr = round(abs(exp_profit / exp_loss), 2) if exp_loss != 0 else 0.0

        total_unrealized += live_pnl
        total_exp_loss += exp_loss
        total_exp_profit += exp_profit

        enriched_open.append(
            {
                **p,
                "lot_size": lot_size,
                "lots": lots,
                "capital_used": capital_used,
                "live_price": round(live_price, 4 if live_price < 10 else 2),
                "live_source": live_source,
                "live_pnl": round(live_pnl, 2),
                "live_pnl_pct": round(live_pnl_pct, 2),
                "expected_loss": round(exp_loss, 2),
                "expected_profit": round(exp_profit, 2),
                "rr_ratio": rr,
            }
        )

    return {
        "equity": round(base_equity, 2),
        "live_equity": round(base_equity + total_unrealized, 2),
        "unrealized_pnl": round(total_unrealized, 2),
        "total_expected_loss": round(total_exp_loss, 2),
        "total_expected_profit": round(total_exp_profit, 2),
        "total_capital_used": round(total_capital_used, 2),
        "realized_pnl": realized,
        "closed_count": len(closed),
        "win_rate_pct": wr,
        "open_positions": enriched_open,
        "closed_trades": list(reversed(closed[-100:])),
    }


@app.post("/api/paper/order")
def api_paper_order(req: PaperOrderRequest) -> dict:
    sym = req.symbol.upper().strip()
    lot_size = float(req.lot_size) if (req.lot_size and req.lot_size > 0) else default_lot_size(sym)
    res = broker.place_order(
        OrderRequest(
            symbol=sym,
            side=req.side.upper(),
            quantity=req.quantity,
            price=req.price,
            stop_loss=req.stop_loss,
            take_profit=req.take_profit,
            lot_size=lot_size,
            trade_type=req.trade_type,
            holding_time=req.holding_time,
            reason=req.reason,
            tag=req.tag,
        )
    )
    if res.status != "FILLED":
        raise HTTPException(status_code=400, detail=res.message)
    return {"order": res.__dict__, "equity": broker.get_account_equity()}


@app.post("/api/paper/close")
def api_paper_close(req: PaperCloseRequest) -> dict:
    try:
        closed = broker.close_position(req.order_id, req.exit_price, req.reason)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"closed": closed, "equity": broker.get_account_equity()}


@app.post("/api/paper/reset")
def api_paper_reset(req: PaperResetRequest) -> dict:
    broker.reset(req.initial_equity)
    return {"status": "reset", "equity": broker.get_account_equity()}


@app.get("/api/paper/csv")
def api_paper_csv() -> StreamingResponse:
    closed = broker.get_closed_trades()
    buf = io.StringIO()
    cols = ["order_id", "timestamp", "symbol", "trade_type", "holding_time", "side", "lot_size", "quantity", "fill_price", "stop_loss", "take_profit", "exit_timestamp", "exit_price", "pnl", "exit_reason", "reason", "tag"]
    writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    writer.writeheader()
    for row in closed:
        writer.writerow(row)
    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=paper_trades.csv"},
    )


def _load_alerts() -> dict:
    ALERTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    if ALERTS_PATH.exists():
        try:
            return json.loads(ALERTS_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"alerts": [], "seen_keys": []}


def _save_alerts(state: dict) -> None:
    ALERTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    ALERTS_PATH.write_text(json.dumps(state, indent=2), encoding="utf-8")


class AlertCheckRequest(BaseModel):
    group: str = "core10"
    interval: str = "1d"
    tp_mode: str = "scale_be"
    capital: float = 100_000.0
    risk_pct: float = 1.0
    include_short: bool = True
    refresh_live: bool = False


class TestAlertRequest(BaseModel):
    symbol: str = "^NSEI"
    entry: float = 25880.0
    stop_loss: float = 25457.0
    tp1: float = 26197.0
    tp2: float = 26515.0
    qty: float = 2.36


@app.get("/api/alerts")
def api_get_alerts() -> dict:
    st = _load_alerts()
    alerts = st.get("alerts", [])
    unread = sum(1 for a in alerts if not a.get("read", False))
    return {"unread": unread, "total": len(alerts), "alerts": list(reversed(alerts[-100:]))}


@app.post("/api/alerts/check")
def api_check_alerts(req: AlertCheckRequest) -> dict:
    """Scan the watchlist for new BUY (and optional SELL) signals and log unread alerts."""
    period = PERIOD_MAP.get(req.interval, "10y")
    st = _load_alerts()
    seen = set(st.get("seen_keys", []))
    new_alerts = []

    cfg = StrategyConfig(
        anchor=AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5),
        entry_mode="close_cross",
        allow_short=req.include_short,
        sl_mode="fib_outer",
        tp_mode=req.tp_mode,
        use_trend_filter=True,
        use_rsi_filter=True,
        risk=RiskConfig(initial_capital=req.capital, risk_per_trade_pct=req.risk_pct),
    )

    for sym, name in get_universe_items(req.group):
        try:
            raw = fetch_ohlcv(
                symbol=sym,
                interval=req.interval,
                period=period,
                use_cache=True,
                force_refresh=req.refresh_live,
            )
            prep = prepare_dataframe(raw, cfg)
            sig = evaluate_signal_at_bar(prep, len(prep) - 1, cfg)
            if sig.direction is None or sig.ref_entry is None or sig.sl is None:
                continue

            bar_ts = str(prep.index[-1].date()) if req.interval in ("1d", "1wk") else str(prep.index[-1])
            dedup_key = f"{sym}|{req.interval}|{bar_ts}|{sig.direction}"
            if dedup_key in seen:
                continue

            qty = calculate_position_size(req.capital, sig.ref_entry, sig.sl, cfg.risk)
            lot_size = default_lot_size(sym)
            lots = round(qty / lot_size, 2) if lot_size > 0 else 0.0
            smeta = get_style_meta(req.interval)
            econ = build_trade_economics(
                sig.direction,
                float(sig.ref_entry),
                float(sig.sl),
                float(sig.tp1) if sig.tp1 is not None else None,
                float(sig.tp) if sig.tp is not None else None,
                qty,
                req.tp_mode,
                req.capital,
            )
            last_r = prep.iloc[-1]
            prev_r = prep.iloc[-2]
            ema200_v = float(last_r["ema_slow"]) if pd.notna(last_r["ema_slow"]) else float(last_r["ema_fast"])
            reason_txt = build_reason_text(
                sig.direction,
                float(last_r["Close"]),
                float(prev_r["Close"]),
                float(last_r["Open"]),
                float(last_r["fib_382"]),
                float(last_r["fib_618"]),
                ema200_v,
                float(last_r["rsi"]) if pd.notna(last_r["rsi"]) else 50.0,
                sig.regime,
                req.interval,
                req.include_short,
            )
            alert = {
                "id": f"ALT-{uuid.uuid4().hex[:8].upper()}",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "bar_date": bar_ts,
                "symbol": sym,
                "name": name,
                "interval": req.interval,
                "trade_type": smeta["trade_type"],
                "holding_time": smeta["holding_time"],
                "direction": sig.direction,
                "entry": round(float(sig.ref_entry), 2),
                "stop_loss": round(float(sig.sl), 2),
                "tp1": round(float(sig.tp1), 2) if sig.tp1 is not None else None,
                "tp2": round(float(sig.tp), 2) if sig.tp is not None else None,
                "qty": round(float(qty), 4),
                "lot_size": lot_size,
                "lots": lots,
                "capital_used": econ["capital_used"],
                "expected_loss": econ["expected_loss"],
                "expected_profit_tp1": econ["expected_profit_tp1"],
                "expected_profit_tp2": econ["expected_profit_tp2"],
                "expected_profit_total": econ["expected_profit_total"],
                "expected_return_pct": econ["expected_return_pct"],
                "account_return_pct": econ["account_return_pct"],
                "rr_ratio": econ["rr_ratio"],
                "regime": sig.regime,
                "reason": reason_txt,
                "message": (
                    f"{'BUY' if sig.direction == 'LONG' else 'SELL'} [{smeta['trade_type']}] "
                    f"{name} ({sym}) @ {sig.ref_entry:,.2f} | SL {sig.sl:,.2f} | "
                    f"Loss ₹{econ['expected_loss']:,.0f} / Profit +₹{econ['expected_profit_total']:,.0f} | "
                    f"Hold: {smeta['short_hold']}"
                ),
                "read": False,
                "is_test": False,
            }
            st.setdefault("alerts", []).append(alert)
            st.setdefault("seen_keys", []).append(dedup_key)
            seen.add(dedup_key)
            new_alerts.append(alert)
            wa_cfg = load_whatsapp_config()
            if wa_cfg.get("enabled"):
                wa_res = send_whatsapp_message(format_alert_message(alert), wa_cfg)
                alert["whatsapp_sent"] = bool(wa_res.get("ok"))
        except Exception:
            continue

    # Keep seen_keys bounded
    st["seen_keys"] = st.get("seen_keys", [])[-500:]
    _save_alerts(st)
    alerts = st.get("alerts", [])
    unread = sum(1 for a in alerts if not a.get("read", False))
    return {"new_count": len(new_alerts), "new_alerts": new_alerts, "unread": unread}


@app.post("/api/alerts/test")
def api_test_alert(req: TestAlertRequest) -> dict:
    """Create a sample BUY notification (and send to Telegram/phone if active)."""
    st = _load_alerts()
    lot_size = default_lot_size(req.symbol)
    econ = build_trade_economics("LONG", req.entry, req.stop_loss, req.tp1, req.tp2, req.qty, "scale_be")
    alert = {
        "id": f"TEST-{uuid.uuid4().hex[:6].upper()}",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "bar_date": datetime.now().strftime("%Y-%m-%d"),
        "symbol": req.symbol,
        "name": f"{req.symbol} (Sample)",
        "interval": "1d",
        "trade_type": "POSITIONAL",
        "holding_time": "2 – 8 weeks (Hist avg: ~19 days)",
        "direction": "LONG",
        "entry": req.entry,
        "stop_loss": req.stop_loss,
        "tp1": req.tp1,
        "tp2": req.tp2,
        "qty": req.qty,
        "lot_size": lot_size,
        "lots": round(req.qty / lot_size, 2),
        "capital_used": econ["capital_used"],
        "expected_loss": econ["expected_loss"],
        "expected_profit_tp1": econ["expected_profit_tp1"],
        "expected_profit_tp2": econ["expected_profit_tp2"],
        "expected_profit_total": econ["expected_profit_total"],
        "rr_ratio": econ["rr_ratio"],
        "regime": "TRENDING_UP",
        "reason": "Positional BUY: Green candle closed above 0.382 (25,880.00), above EMA 200, RSI 54.2 (<=68).",
        "message": f"TEST BUY [POSITIONAL] {req.symbol} @ {req.entry:,.2f} | SL {req.stop_loss:,.2f} | Loss ₹{econ['expected_loss']:,.0f} / Profit +₹{econ['expected_profit_total']:,.0f}",
        "read": False,
        "is_test": True,
    }
    st.setdefault("alerts", []).append(alert)
    _save_alerts(st)
    wa_cfg = load_whatsapp_config()
    if wa_cfg.get("enabled"):
        send_whatsapp_message(format_alert_message(alert), wa_cfg)
    unread = sum(1 for a in st["alerts"] if not a.get("read", False))
    return {"alert": alert, "unread": unread}


@app.post("/api/alerts/{alert_id}/read")
def api_mark_alert_read(alert_id: str) -> dict:
    st = _load_alerts()
    for a in st.get("alerts", []):
        if a.get("id") == alert_id:
            a["read"] = True
    _save_alerts(st)
    unread = sum(1 for a in st.get("alerts", []) if not a.get("read", False))
    return {"unread": unread}


@app.post("/api/alerts/read-all")
def api_mark_all_alerts_read() -> dict:
    st = _load_alerts()
    for a in st.get("alerts", []):
        a["read"] = True
    _save_alerts(st)
    return {"unread": 0}


@app.post("/api/alerts/clear")
def api_clear_alerts() -> dict:
    _save_alerts({"alerts": [], "seen_keys": []})
    return {"unread": 0, "total": 0}


class WhatsAppConfigRequest(BaseModel):
    enabled: bool = False
    provider: str = "ntfy"
    ntfy_topic: Optional[str] = None
    telegram_bot_token: Optional[str] = None
    telegram_chat_id: Optional[str] = None
    phone: str = ""
    callmebot_apikey: Optional[str] = None
    meta_phone_number_id: Optional[str] = None
    meta_access_token: Optional[str] = None
    twilio_sid: Optional[str] = None
    twilio_token: Optional[str] = None
    twilio_from: Optional[str] = None


@app.get("/api/whatsapp/config")
def api_get_whatsapp_config() -> dict:
    return masked_whatsapp_config()


@app.post("/api/whatsapp/config")
def api_save_whatsapp_config(req: WhatsAppConfigRequest) -> dict:
    cur = load_whatsapp_config()
    cur["enabled"] = req.enabled
    cur["provider"] = req.provider
    if req.phone.strip():
        cur["phone"] = req.phone.strip()
    for field in (
        "ntfy_topic",
        "telegram_bot_token",
        "telegram_chat_id",
        "callmebot_apikey",
        "meta_phone_number_id",
        "meta_access_token",
        "twilio_sid",
        "twilio_token",
        "twilio_from",
    ):
        val = getattr(req, field)
        if isinstance(val, str) and val.strip() and not val.startswith("••••"):
            cur[field] = val.strip()
    save_whatsapp_config(cur)
    return masked_whatsapp_config()


@app.post("/api/whatsapp/test")
def api_test_whatsapp() -> dict:
    econ = build_trade_economics("LONG", 25880.42, 25457.15, 26197.87, 26515.32, 2.36, "scale_be")
    sample = {
        "direction": "LONG",
        "is_test": True,
        "name": "NIFTY 50",
        "symbol": "^NSEI",
        "interval": "1d",
        "trade_type": "POSITIONAL",
        "holding_time": "2 – 8 weeks (Hist avg: ~19 days)",
        "bar_date": datetime.now().strftime("%Y-%m-%d"),
        "entry": 25880.42,
        "stop_loss": 25457.15,
        "tp1": 26197.87,
        "tp2": 26515.32,
        "qty": 2.36,
        "lot_size": 1,
        "lots": 2.36,
        "capital_used": econ["capital_used"],
        "expected_loss": econ["expected_loss"],
        "expected_profit_tp1": econ["expected_profit_tp1"],
        "expected_profit_tp2": econ["expected_profit_tp2"],
        "expected_profit_total": econ["expected_profit_total"],
        "rr_ratio": econ["rr_ratio"],
        "regime": "TRENDING_UP",
        "reason": "Positional BUY: Green candle closed above 0.382 (25,880.42), above EMA 200 (24,399.43), RSI 54.2 (<=68).",
    }
    return send_whatsapp_message(format_alert_message(sample))


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "mode": "paper", "equity": broker.get_account_equity()}


@app.get("/presets")
def list_presets() -> dict:
    """Research-backed high-win-rate presets validated on 10 global markets (Full + OOS)."""
    return {
        "high_winrate_weekly": {
            "interval": "1wk",
            "anchor_method": "swing_pivot",
            "entry_mode": "close_cross",
            "sl_mode": "fib_outer",
            "tp_mode": "scale_be",
            "use_trend_filter": True,
            "allow_short": False,
            "notes": "67.4% WR, PF 1.84 (OOS 64.6% WR, PF 1.49)",
        },
        "high_winrate_weekly_rr1": {
            "interval": "1wk",
            "anchor_method": "swing_pivot",
            "entry_mode": "close_cross",
            "sl_mode": "fib_outer",
            "tp_mode": "rr_1",
            "use_trend_filter": True,
            "use_rsi_filter": True,
            "allow_short": False,
            "notes": "66.4% WR, PF 1.94 (OOS 57.8% WR, PF 1.18)",
        },
        "high_winrate_daily_retest": {
            "interval": "1d",
            "anchor_method": "swing_pivot",
            "entry_mode": "retest_limit",
            "retest_wait_bars": 6,
            "sl_mode": "fib_outer",
            "tp_mode": "next_level",
            "use_trend_filter": True,
            "allow_short": False,
            "notes": "66.8% WR, PF 1.23 (OOS 65.2% WR, PF 1.22)",
        },
        "high_winrate_daily_rr1": {
            "interval": "1d",
            "anchor_method": "swing_pivot",
            "entry_mode": "close_cross",
            "sl_mode": "fib_outer",
            "tp_mode": "rr_1",
            "use_trend_filter": True,
            "use_rsi_filter": True,
            "allow_short": False,
            "notes": "65.5% WR, PF 1.67, 80% markets prof (OOS PF 1.03)",
        },
        "high_winrate_swing_4h": {
            "interval": "4h",
            "anchor_method": "swing_pivot",
            "entry_mode": "close_cross",
            "sl_mode": "fib_outer",
            "tp_mode": "scale_be",
            "use_trend_filter": True,
            "allow_short": True,
            "notes": "59.1% WR, PF 0.97 (OOS 58.1% WR, PF 1.16)",
        },
    }


@app.get("/fib-levels")
def get_fib_levels(
    symbol: str = Query(..., examples=["^NSEI", "RELIANCE.NS", "BTC-USD", "SPY"]),
    interval: str = Query("1d", examples=["5m", "15m", "1h", "4h", "1d", "1wk"]),
    period: str = Query("2y"),
    anchor: str = Query("swing_pivot", examples=["swing_pivot", "prev_period", "opening_range", "impulse_candle"]),
    pivot_left: int = Query(5, ge=1, le=50),
    pivot_right: int = Query(5, ge=1, le=50),
    period_freq: str = Query("W", examples=["D", "W", "M"]),
    sl_mode: str = Query("opposite_zone"),
    tp_mode: str = Query("partial_trail"),
    use_trend_filter: bool = Query(True),
    use_adx_filter: bool = Query(True),
) -> dict:
    try:
        raw = fetch_ohlcv(symbol=symbol, interval=interval, period=period)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    cfg = StrategyConfig(
        anchor=AnchorConfig(
            method=anchor,
            pivot_left=pivot_left,
            pivot_right=pivot_right,
            period_freq=period_freq,
        ),
        sl_mode=sl_mode,
        tp_mode=tp_mode,
        use_trend_filter=use_trend_filter,
        use_adx_filter=use_adx_filter,
    )
    prep = prepare_dataframe(raw, cfg)
    last = prep.iloc[-1]
    sig = evaluate_signal_at_bar(prep, len(prep) - 1, cfg)

    levels = {
        k: (round(float(last[k]), 4) if pd.notna(last[k]) else None)
        for k in DEFAULT_LEVELS
    }
    return {
        "symbol": symbol,
        "interval": interval,
        "as_of": str(prep.index[-1]),
        "last_close": round(float(last["Close"]), 4),
        "anchor_method": anchor,
        "anchor_high_0": round(float(last["anchor_high"]), 4) if pd.notna(last["anchor_high"]) else None,
        "anchor_low_1": round(float(last["anchor_low"]), 4) if pd.notna(last["anchor_low"]) else None,
        "levels": levels,
        "regime": str(last["regime"]),
        "adx": round(float(last["adx"]), 2) if pd.notna(last["adx"]) else None,
        "signal": {
            "direction": sig.direction or "HOLD",
            "reason": sig.reason,
            "ref_entry": round(sig.ref_entry, 4) if sig.ref_entry else None,
            "stop_loss": round(sig.sl, 4) if sig.sl else None,
            "tp1": round(sig.tp1, 4) if sig.tp1 else None,
            "tp2": round(sig.tp2, 4) if sig.tp2 else None,
            "target": round(sig.tp, 4) if sig.tp else None,
        },
    }


@app.post("/signal")
def compute_signal(req: SignalRequest) -> dict:
    raw = _candles_to_df(req.candles)
    cfg = StrategyConfig(
        anchor=AnchorConfig(
            method=req.anchor_method,
            pivot_left=req.pivot_left,
            pivot_right=req.pivot_right,
        ),
        entry_mode=req.entry_mode,
        retest_wait_bars=req.retest_wait_bars,
        allow_short=req.allow_short,
        sl_mode=req.sl_mode,
        tp_mode=req.tp_mode,
        use_trend_filter=req.use_trend_filter,
        use_adx_filter=req.use_adx_filter,
        use_rsi_filter=req.use_rsi_filter,
        adx_min=req.adx_min,
        risk=RiskConfig(initial_capital=req.equity, risk_per_trade_pct=req.risk_per_trade_pct),
    )
    prep = prepare_dataframe(raw, cfg)
    sig = evaluate_signal_at_bar(prep, len(prep) - 1, cfg)
    qty = 0.0
    if sig.direction and sig.ref_entry and sig.sl:
        qty = calculate_position_size(req.equity, sig.ref_entry, sig.sl, cfg.risk)

    return {
        "symbol": req.symbol,
        "as_of": str(prep.index[-1]),
        "direction": sig.direction or "HOLD",
        "reason": sig.reason,
        "regime": sig.regime,
        "ref_entry": sig.ref_entry,
        "stop_loss": sig.sl,
        "target": sig.tp,
        "tp1": sig.tp1,
        "tp2": sig.tp2,
        "suggested_qty": round(qty, 4),
    }


@app.post("/backtest")
def api_backtest(req: BacktestRequest) -> dict:
    try:
        raw = fetch_ohlcv(symbol=req.symbol, interval=req.interval, period=req.period)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    annual_map = {"5m": 18900, "15m": 6300, "1h": 1638, "4h": 504, "1d": 252, "1wk": 52}
    cfg = StrategyConfig(
        anchor=AnchorConfig(
            method=req.anchor_method,
            pivot_left=req.pivot_left,
            pivot_right=req.pivot_right,
            period_freq=req.period_freq,
        ),
        entry_mode=req.entry_mode,
        retest_wait_bars=req.retest_wait_bars,
        allow_short=req.allow_short,
        sl_mode=req.sl_mode,
        tp_mode=req.tp_mode,
        use_trend_filter=req.use_trend_filter,
        use_adx_filter=req.use_adx_filter,
        use_rsi_filter=req.use_rsi_filter,
        adx_min=req.adx_min,
        use_volume_filter=req.use_volume_filter,
        min_body_ratio=req.min_body_ratio,
        min_box_atr_mult=req.min_box_atr_mult,
        max_trades_per_box=req.max_trades_per_box,
        commission_bps=req.commission_bps,
        slippage_bps=req.slippage_bps,
        risk=RiskConfig(
            initial_capital=req.initial_capital,
            risk_per_trade_pct=req.risk_per_trade_pct,
        ),
    )
    trades, eq, _ = run_backtest(raw, cfg)
    stats = compute_metrics(
        trades, eq, raw, req.initial_capital, annual_map.get(req.interval, 252)
    )
    reg_df = regime_breakdown(trades)
    return {
        "symbol": req.symbol,
        "interval": req.interval,
        "bars": len(raw),
        "metrics": stats,
        "regimes": reg_df.to_dict(orient="records") if not reg_df.empty else [],
    }


@app.post("/webhook/tradingview")
def tradingview_webhook(alert: WebhookAlert) -> dict:
    """Receive TradingView alert JSON and execute safely via PaperBroker."""
    action = alert.action.upper()
    if action in ("LONG", "BUY"):
        side = "BUY"
    elif action in ("SHORT", "SELL"):
        side = "SELL"
    else:
        raise HTTPException(status_code=400, detail=f"Unsupported action: {alert.action}")

    risk_cfg = RiskConfig(initial_capital=broker.get_account_equity(), risk_per_trade_pct=1.0)
    qty = calculate_position_size(
        broker.get_account_equity(), alert.price, alert.stop_loss, risk_cfg
    )
    res = broker.place_order(
        OrderRequest(
            symbol=alert.symbol,
            side=side,
            quantity=qty,
            price=alert.price,
            stop_loss=alert.stop_loss,
            take_profit=alert.take_profit,
            tag=alert.tag,
        )
    )
    return {"order": res.__dict__, "equity": broker.get_account_equity()}


@app.get("/paper/state")
def paper_state() -> dict:
    return {
        "equity": broker.get_account_equity(),
        "open_positions": broker.get_positions(),
    }
