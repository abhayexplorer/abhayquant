"""Unit tests validating Fibonacci math, zero lookahead bias, and backtest realism."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from src.backtester import StrategyConfig, run_backtest
from src.fib_engine import AnchorConfig, attach_fib_levels, calculate_levels
from src.indicators import add_indicators


def _make_df(rows: list[tuple[float, float, float, float]], freq: str = "1D") -> pd.DataFrame:
    idx = pd.date_range("2025-01-01", periods=len(rows), freq=freq)
    return pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx).assign(
        Volume=1000.0
    )


def test_screenshot_fibonacci_math_exact() -> None:
    """Verify exact match to the user's uploaded chart (0=1110.4, 1=915.10)."""
    lvls = calculate_levels(1110.4, 915.10)
    assert lvls["fib_m618"] == pytest.approx(1231.1, abs=0.05)
    assert lvls["fib_m272"] == pytest.approx(1163.5, abs=0.05)
    assert lvls["fib_0"] == pytest.approx(1110.4, abs=0.05)
    assert lvls["fib_382"] == pytest.approx(1035.8, abs=0.05)
    assert lvls["fib_500"] == pytest.approx(1012.75, abs=0.05)
    assert lvls["fib_618"] == pytest.approx(989.70, abs=0.05)
    assert lvls["fib_1"] == pytest.approx(915.10, abs=0.05)
    assert lvls["fib_1272"] == pytest.approx(861.98, abs=0.05)
    assert lvls["fib_1618"] == pytest.approx(794.40, abs=0.05)


def test_swing_pivot_zero_lookahead() -> None:
    """Altering future bars after bar t must NOT alter fib levels at bar t."""
    rng = np.random.default_rng(42)
    n = 120
    close = 1000.0 + np.cumsum(rng.normal(0, 5, size=n))
    df1 = pd.DataFrame(
        {
            "Open": close - rng.uniform(-2, 2, size=n),
            "High": close + rng.uniform(1, 8, size=n),
            "Low": close - rng.uniform(1, 8, size=n),
            "Close": close,
            "Volume": 1000.0,
        },
        index=pd.date_range("2025-01-01", periods=n, freq="1D"),
    )
    df2 = df1.copy()
    cutoff = 70
    # Violently corrupt future bars
    df2.iloc[cutoff + 1 :, df2.columns.get_loc("High")] += 5000.0
    df2.iloc[cutoff + 1 :, df2.columns.get_loc("Low")] -= 500.0

    for method in ("swing_pivot", "prev_period", "opening_range", "impulse_candle"):
        cfg = AnchorConfig(method=method, pivot_left=3, pivot_right=3, period_freq="W", or_bars=2)
        f1 = attach_fib_levels(add_indicators(df1), cfg)
        f2 = attach_fib_levels(add_indicators(df2), cfg)
        pd.testing.assert_series_equal(
            f1["fib_382"].iloc[: cutoff + 1],
            f2["fib_382"].iloc[: cutoff + 1],
            check_names=False,
        )


def test_conservative_sl_before_tp_tiebreak() -> None:
    """When a single bar touches BOTH SL and TP, engine must record SL (conservative)."""
    rows = [
        # Day 1 (anchor period): High=100, Low=0 -> 0.382=61.8, 0.5=50, 0.618=38.2, 0=100
        (50, 100, 0, 50),
        # Day 2 bar 0: prev close=50 <= 61.8, bullish close=70 > 61.8 -> LONG signal
        (55, 72, 54, 70),
        # Day 2 bar 1: enters at open=71, bar touches BOTH SL (38.2) and TP (100)
        (71, 120, 20, 95),
        # Day 2 bar 2: flat
        (95, 96, 94, 95),
    ]
    # Use prev_period with freq='D' so Day 2 gets Day 1's 0..100 box
    idx = pd.to_datetime(
        ["2025-01-01 09:15", "2025-01-02 09:15", "2025-01-02 09:30", "2025-01-02 09:45"]
    )
    df = pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx).assign(Volume=1000.0)
    cfg = StrategyConfig(
        anchor=AnchorConfig(method="prev_period", period_freq="D"),
        sl_mode="opposite_zone",
        tp_mode="next_level",
        commission_bps=0.0,
        slippage_bps=0.0,
    )
    trades, _, _ = run_backtest(df, cfg)
    assert len(trades) == 1
    assert trades[0].exit_reason == "SL"
    assert trades[0].net_pnl < 0


def test_partial_tp_then_breakeven() -> None:
    """Verify 50% closed at TP1 (level 0) and remaining 50% stopped at breakeven."""
    rows = [
        (50, 100, 0, 50),      # Anchor Day 1: 0=100, 0.382=61.8, 0.618=38.2, -0.618=161.8
        (55, 72, 54, 70),      # Signal bar (crosses above 61.8 bullish)
        (71, 110, 65, 105),    # Hits TP1=100 (partial 50% closed, SL moved to 71)
        (100, 102, 68, 70),    # Pulls back through breakeven 71
        (70, 72, 69, 71),
    ]
    idx = pd.to_datetime(
        [
            "2025-01-01 09:15",
            "2025-01-02 09:15",
            "2025-01-02 09:30",
            "2025-01-02 09:45",
            "2025-01-02 10:00",
        ]
    )
    df = pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx).assign(Volume=1000.0)
    cfg = StrategyConfig(
        anchor=AnchorConfig(method="prev_period", period_freq="D"),
        sl_mode="opposite_zone",
        tp_mode="partial_trail",
        commission_bps=0.0,
        slippage_bps=0.0,
    )
    trades, _, _ = run_backtest(df, cfg)
    assert len(trades) == 1
    assert trades[0].partial_hit is True
    assert trades[0].exit_reason == "PARTIAL_TP_BE"
    assert trades[0].net_pnl > 0  # Profitable thanks to locked-in 50% at TP1!


def test_retest_limit_entry_and_scale_be() -> None:
    """Verify limit retest fills at exact 0.382 level and scale_be locks 65% profit."""
    rows = [
        (50, 100, 0, 50),      # Anchor Day 1: 0=100, 0.382=61.8, 0.618=38.2, 1=0
        (55, 72, 54, 70),      # Breakout bar closes above 61.8 -> places LIMIT BUY at 61.8
        (71, 75, 60, 72),      # Pulls back to 60 <= 61.8 (above SL=0) -> fills at 61.8!
        (72, 120, 68, 115),    # Risk=61.8, TP1 (+0.75R)=108.15 hits! Moves SL to 61.8
        (110, 112, 59, 60),    # Pulls back through BE=61.8
    ]
    idx = pd.to_datetime(
        [
            "2025-01-01 09:15",
            "2025-01-02 09:15",
            "2025-01-02 09:30",
            "2025-01-02 09:45",
            "2025-01-02 10:00",
        ]
    )
    df = pd.DataFrame(rows, columns=["Open", "High", "Low", "Close"], index=idx).assign(Volume=1000.0)
    cfg = StrategyConfig(
        anchor=AnchorConfig(method="prev_period", period_freq="D"),
        entry_mode="retest_limit",
        retest_wait_bars=5,
        sl_mode="fib_outer",
        tp_mode="scale_be",
        commission_bps=0.0,
        slippage_bps=0.0,
    )
    trades, _, _ = run_backtest(df, cfg)
    assert len(trades) == 1
    assert trades[0].entry_price == pytest.approx(61.8, abs=0.01)
    assert trades[0].partial_hit is True
    assert trades[0].net_pnl > 0


def test_mtf_htf_zero_lookahead() -> None:
    """Altering future daily bars must NEVER change HTF features seen on earlier bars."""
    from src.mtf_engine import build_mtf_dataframe

    rng = np.random.default_rng(7)
    n = 400
    close = 1000.0 + np.cumsum(rng.normal(0.5, 8.0, size=n))
    idx = pd.bdate_range("2024-01-01", periods=n)
    df1 = pd.DataFrame(
        {
            "Open": close - rng.uniform(-3, 3, size=n),
            "High": close + rng.uniform(2, 12, size=n),
            "Low": close - rng.uniform(2, 12, size=n),
            "Close": close,
            "Volume": 10000.0,
        },
        index=idx,
    )
    df2 = df1.copy()
    cutoff = 260
    df2.iloc[cutoff + 1 :, df2.columns.get_loc("Close")] += 5000.0
    df2.iloc[cutoff + 1 :, df2.columns.get_loc("High")] += 5000.0

    m1 = build_mtf_dataframe(df1, htf_rule="W")
    m2 = build_mtf_dataframe(df2, htf_rule="W")
    for col in ("htf_close", "htf_ema20", "htf_ema50", "htf_adx", "fib_382"):
        pd.testing.assert_series_equal(
            m1[col].iloc[: cutoff + 1],
            m2[col].iloc[: cutoff + 1],
            check_names=False,
        )
