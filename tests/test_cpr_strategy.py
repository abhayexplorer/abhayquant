"""Unit tests for Secrets of a Pivot Boss CPR Strategy & Backtester."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.cpr_strategy import (
    PivotBossConfig,
    SCENARIO_LABELS,
    STRATEGIES,
    attach_pivot_boss_levels,
    classify_bar_scenario,
    compute_trend_change_radar,
    cpr_rule_for_interval,
    evaluate_cpr_5_gates,
    run_pivot_boss_backtest,
    select_regime_adaptive_cpr,
)


def _synth_ohlcv(freq: str = "D", n: int = 240) -> pd.DataFrame:
    idx = pd.date_range("2025-01-01", periods=n, freq=freq)
    rng = np.random.default_rng(7)
    base = 24000.0 + np.cumsum(rng.normal(12.0, 120.0, size=n))
    o = base - rng.uniform(-40, 40, size=n)
    c = base + rng.uniform(-40, 40, size=n)
    h = np.maximum(o, c) + rng.uniform(10, 90, size=n)
    l = np.minimum(o, c) - rng.uniform(10, 90, size=n)
    return pd.DataFrame({"Open": o, "High": h, "Low": l, "Close": c, "Volume": 1000.0}, index=idx)


def test_cpr_period_mapping_matches_pivot_boss_spec():
    assert cpr_rule_for_interval("5m") == "D"
    assert cpr_rule_for_interval("15m") == "D"
    assert cpr_rule_for_interval("1h") == "D"
    assert cpr_rule_for_interval("4h") == "D"
    assert cpr_rule_for_interval("1d") == "ME"
    assert cpr_rule_for_interval("1wk") == "YE"


def test_attach_pivot_boss_levels_zero_lookahead():
    df = _synth_ohlcv("D", 120)
    out = attach_pivot_boss_levels(df, interval="1d")
    # Daily bars use Monthly CPR + PMH/PML
    assert "pb_p" in out.columns and "pb_pdh" in out.columns and "pb_pdl" in out.columns
    # Verify exact math on a row inside month 2 (matches month 1 H/L/C strictly!)
    jan = df.loc["2025-01"]
    exp_h, exp_l, exp_c = jan["High"].max(), jan["Low"].min(), jan["Close"].iloc[-1]
    exp_p = (exp_h + exp_l + exp_c) / 3.0
    feb_row = out.loc["2025-02-03"]
    assert abs(feb_row["pb_pdh"] - exp_h) < 1e-6
    assert abs(feb_row["pb_pdl"] - exp_l) < 1e-6
    assert abs(feb_row["pb_p"] - exp_p) < 1e-6


def test_run_pivot_boss_backtest_metrics_and_labels():
    df = _synth_ohlcv("D", 320)
    res = run_pivot_boss_backtest(df, interval="1d", cfg=PivotBossConfig(strategy="all_pivot_boss", initial_capital=100_000))
    assert res["cpr_period"] == "Monthly"
    assert res["high_label"] == "PMH"
    assert res["low_label"] == "PML"
    assert res["metrics"]["initial_capital"] == 100_000.0
    assert len(res["equity_curve"]) >= 10
    assert res["live"]["bias"] != ""


def test_upgraded_cpr_confluences_and_5_gates():
    df = _synth_ohlcv("D", 360)
    out = attach_pivot_boss_levels(df, interval="1d")
    for col in ("pb_h3", "pb_h4", "pb_l3", "pb_l4", "pb_ema50", "pb_ema200", "pb_rsi", "pb_body_ratio", "pb_vol_ratio", "pb_virgin2_top"):
        assert col in out.columns
    valid_states = {"HIGHER VALUE", "OVERLAPPING HIGHER", "LOWER VALUE", "OVERLAPPING LOWER", "INSIDE VALUE", "OUTSIDE VALUE", "UNCHANGED VALUE", "OVERLAPPING"}
    assert set(out["pb_value_rel"].dropna().unique()).issubset(valid_states)

    # All 9 strategy setups run cleanly with zero exceptions
    for strat in STRATEGIES:
        r = run_pivot_boss_backtest(df, interval="1d", cfg=PivotBossConfig(strategy=strat, initial_capital=100_000))
        assert "metrics" in r and "max_drawdown_pct" in r["metrics"]

    # 5-Gate Live Confluence evaluator
    g = evaluate_cpr_5_gates(df, interval="1d")
    assert g["available"] is True
    assert len(g["gates"]) == 5
    assert 0 <= g["score"] <= 5
    assert g["verdict"] in ("BUY", "SELL", "WAIT", "SKIP")
    assert g["trade_plan"]["buy"]["tp1"] > g["trade_plan"]["buy"]["entry"]
    assert g["trade_plan"]["sell"]["tp1"] < g["trade_plan"]["sell"]["entry"]
    assert g["h4"] > g["h3"] > g["l3"] > g["l4"]


def test_regime_adaptive_cpr_playbook():
    df = _synth_ohlcv("D", 420)
    out = attach_pivot_boss_levels(df, interval="1d")
    sc = classify_bar_scenario(out.iloc[-1])
    assert sc in SCENARIO_LABELS

    sel = select_regime_adaptive_cpr(df, interval="1d", capital=100_000, risk_pct=1.0)
    assert sel["models_tested"] == (len(STRATEGIES) - 2) * 2 + 2
    assert sel["live_scenario"] in SCENARIO_LABELS
    assert len(sel["playbook"]) == 4
    assert sum(1 for r in sel["playbook"] if r["is_current"]) == 1
    assert sel["chosen"]["metrics"]["initial_capital"] == 100_000.0
    assert "walk_forward" in sel and sel["walk_forward"]["honesty_badge"] in (
        "VERIFIED ON UNSEEN DATA", "WATCH / MIXED OOS", "CAUTION / WEAK OOS", "INSUFFICIENT DATA"
    )


def test_trend_change_radar():
    df = _synth_ohlcv("D", 320)
    r = compute_trend_change_radar(df, interval="1d")
    assert r["available"] is True
    assert 0 <= r["score"] <= 100
    assert r["view"] in ("STRONG BULLISH", "BULLISH", "SIDEWAYS / MIXED", "BEARISH", "STRONG BEARISH")
    assert r["buy_verdict"] in ("BUY ZONE", "WAIT — AT RESISTANCE", "WAIT — SIDEWAYS", "AVOID — BEARISH")
    for k in ("flip_bull", "early_warn", "flip_bear", "major_floor"):
        assert k in r["triggers"] and r["triggers"][k]["price"] > 0
    for k in ("e8", "e20", "e50", "e200"):
        assert r["emas"][k] > 0
    assert r["room_check"]["status"] in ("OPEN SKY", "MODERATE ROOM", "BLOCKED NEAR RESISTANCE")
