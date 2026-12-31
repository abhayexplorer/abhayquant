"""Unit tests for FII/DII daily institutional flows & Multi-Filter Screener."""

from __future__ import annotations

from src.fii_dii import compute_fii_dii_summary
from src.screener_engine import filter_screener_rows


def test_compute_fii_dii_summary_double_buying_and_streaks():
    rows = [
        {"date_key": "2026-12-31", "date": "31 Dec 2026", "fii_buy": 8800, "fii_sell": 7300, "fii_net": 1500.0, "dii_buy": 14800, "dii_sell": 13500, "dii_net": 1300.0},
        {"date_key": "2026-12-30", "date": "30 Dec 2026", "fii_buy": 10000, "fii_sell": 9000, "fii_net": 1000.0, "dii_buy": 12000, "dii_sell": 12500, "dii_net": -500.0},
        {"date_key": "2026-12-29", "date": "29 Dec 2026", "fii_buy": 9000, "fii_sell": 10500, "fii_net": -1500.0, "dii_buy": 11000, "dii_sell": 10000, "dii_net": 1000.0},
    ]
    s = compute_fii_dii_summary(rows)
    assert s["regime"] == "DOUBLE BUYING"
    assert s["regime_tag"] == "BUY"
    assert s["latest"]["combined_net"] == 2800.0
    assert s["fii_streak"] == {"days": 2, "direction": "BUY"}
    assert s["dii_streak"] == {"days": 1, "direction": "BUY"}
    assert s["last_5d"]["fii_net"] == 1000.0
    assert s["last_5d"]["dii_net"] == 1800.0
    assert s["chart_series"][-1]["cum_fii"] == 1000.0
    assert s["chart_series"][-1]["cum_dii"] == 1800.0


def test_filter_screener_rows_combined_rules():
    sample = [
        {"symbol": "A.NS", "market": "IN", "pe": 18.0, "roe_pct": 22.0, "debt_to_equity": 0.3, "analyst_upside_pct": 20.0, "analyst_buy_pct": 85.0, "cpr_position": "ABOVE CPR", "cpr_width_type": "NARROW", "above_ema200": True},
        {"symbol": "B", "market": "US", "pe": 42.0, "roe_pct": 35.0, "debt_to_equity": 0.2, "analyst_upside_pct": 25.0, "analyst_buy_pct": 90.0, "cpr_position": "BELOW CPR", "cpr_width_type": "WIDE", "above_ema200": False},
    ]
    r1 = filter_screener_rows(sample, {"market": "IN", "max_pe": 25, "min_roe": 15, "min_upside": 10, "cpr_width": "NARROW", "trend": "ABOVE"})
    assert [x["symbol"] for x in r1] == ["A.NS"]
    r2 = filter_screener_rows(sample, {"market": "US", "min_buy_pct": 80})
    assert [x["symbol"] for x in r2] == ["B"]
