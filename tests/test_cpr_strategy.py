"""Unit tests for Secrets of a Pivot Boss CPR Strategy & Backtester."""

from __future__ import annotations

import numpy as np
import pandas as pd

from src.cpr_strategy import (
    PivotBossConfig,
    attach_pivot_boss_levels,
    cpr_rule_for_interval,
    run_pivot_boss_backtest,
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
