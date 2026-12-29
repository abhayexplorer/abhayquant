"""Unit tests for Mutual Fund NAV quant engine and scoring."""

from datetime import datetime, timedelta
from src.mutual_funds import _score_and_verdict, compute_nav_quant


def test_compute_nav_quant_returns_and_rolling():
    start = datetime(2020, 1, 1)
    nav_rows = []
    nav = 10.0
    for i in range(1500):
        dt = start + timedelta(days=i)
        # Steady ~15% annualized compounding
        nav *= 1.00038
        nav_rows.append({"date": dt.strftime("%d-%m-%Y"), "nav": f"{nav:.4f}"})

    q = compute_nav_quant(nav_rows)
    assert q["latest_nav"] > 17.0
    assert 12.0 < q["trailing"]["3y"] < 18.0
    assert q["risk"]["max_drawdown_pct"] <= 0.0
    assert q["rolling_3y"]["samples"] >= 10
    assert q["rolling_3y"]["pct_positive"] == 100.0


def test_score_and_verdict_strong_core_pick():
    res = _score_and_verdict(
        trailing={"1y": 18.0, "3y": 17.0, "5y": 16.5},
        cat_returns={"1y": 14.0, "3y": 13.0, "5y": 12.5},
        risk={"alpha": 3.5, "beta": 0.78, "sharpe": 0.95},
        expense_ratio=0.65,
        rating=5,
        rolling_3y={"pct_above_12": 90.0},
    )
    assert res["score"] >= 80
    assert res["verdict"] == "STRONG CORE PICK"
    assert len(res["strengths"]) >= 4
