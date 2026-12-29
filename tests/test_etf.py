"""Unit tests for the multi-source Indian ETF Analyzer."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.etf_analyzer import (
    _compute_price_technicals_and_tracking,
    _parse_groww_allocations,
    classify_etf_category,
    compute_etf_score,
)


def test_classify_etf_category():
    assert classify_etf_category("NIFTYBEES", "Nifty 50") == "Equity Index"
    assert classify_etf_category("GOLDBEES", "Gold") == "Gold"
    assert classify_etf_category("SILVERBEES", "Domestic Price of Silver") == "Silver"
    assert classify_etf_category("LIQUIDBEES", "Government Securities") == "Debt / Liquid"
    assert classify_etf_category("MON100", "NASDAQ 100") == "International"
    assert classify_etf_category("MID150BEES", "Nifty Midcap 150") == "Mid/Small Cap"
    assert classify_etf_category("BANKBEES", "Nifty Bank") == "Sectoral"
    assert classify_etf_category("MODEFENCE", "Nifty India Defence") == "PSU / Thematic"


def test_compute_etf_score_quality_and_warnings():
    good = compute_etf_score(
        expense_ratio=0.04,
        avg_tv20_cr=120.0,
        premium_pct=0.05,
        aum_cr=75000.0,
        risk={"sharpe": 0.9},
        technicals={"above_ema200": True, "ema200": 260.0},
        rolling_3y={"pct_positive": 99.0},
        category="Equity Index",
    )
    assert good["score"] >= 80
    assert good["tag"] == "BUY"
    assert "CORE" in good["verdict"]

    trap = compute_etf_score(
        expense_ratio=0.85,
        avg_tv20_cr=0.25,
        premium_pct=2.8,
        aum_cr=45.0,
        risk={"sharpe": -0.2},
        technicals={"above_ema200": False, "ema200": 110.0},
        rolling_3y={"pct_positive": 50.0},
        category="Sectoral",
    )
    assert trap["score"] < 45
    assert trap["tag"] == "AVOID"
    assert any("iNAV" in r for r in trap["risks"])
    assert any("liquidity" in r.lower() for r in trap["risks"])


def test_parse_groww_allocations():
    sample = {
        "holdings": [
            {"company_name": "HDFC Bank", "sector_name": "Financial", "nature_name": "EQUITY", "corpus_per": 11.2},
            {"company_name": "ICICI Bank", "sector_name": "Financial", "nature_name": "EQUITY", "corpus_per": 8.4},
            {"company_name": "TCS", "sector_name": "Technology", "nature_name": "EQUITY", "corpus_per": 4.1},
            {"company_name": "TREPS", "sector_name": "Others", "nature_name": "CASH", "corpus_per": 0.5},
        ]
    }
    res = _parse_groww_allocations(sample)
    assert res["total_holdings"] == 4
    assert res["holdings"][0]["name"] == "HDFC Bank"
    assert res["sectors"][0]["sector"] == "Financial"
    assert round(res["sectors"][0]["weight_pct"], 1) == 19.6
    assert res["assets"][0]["asset"] == "EQUITY"


def test_price_technicals_and_tracking():
    dates = pd.date_range("2025-01-01", periods=260, freq="B")
    prices = np.linspace(200.0, 260.0, len(dates))
    df = pd.DataFrame(
        {
            "Open": prices - 0.5,
            "High": prices + 1.5,
            "Low": prices - 1.5,
            "Close": prices,
            "Volume": np.full(len(dates), 2_000_000.0),
        },
        index=dates,
    )
    nav_rows = [{"date": d.strftime("%d-%m-%Y"), "nav": float(p * 0.999)} for d, p in zip(dates, prices)]
    out = _compute_price_technicals_and_tracking(df, nav_rows)
    assert len(out["candles"]) == 260
    assert out["avg_traded_val_20d_cr"] > 25.0
    assert out["liquidity_grade"] == "EXCELLENT"
    assert out["technicals"]["above_ema200"] is True
    assert out["fib"]["swing_high"] > out["fib"]["fib_0382"] > out["fib"]["fib_0618"] > out["fib"]["swing_low"]
    assert out["cpr"].get("pivot") is not None
    assert out["tracking"]["samples"] >= 200
    assert abs(out["tracking"]["avg_premium_pct"] - 0.10) < 0.05
