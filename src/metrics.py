"""Institutional performance metrics, regime breakdown, and OOS split."""

from __future__ import annotations

from typing import Any, Dict, List

import numpy as np
import pandas as pd

from src.backtester import Trade


def compute_metrics(
    trades: List[Trade],
    equity_curve: pd.DataFrame,
    raw_df: pd.DataFrame,
    initial_capital: float,
    annual_bars: int = 252,
) -> Dict[str, Any]:
    """Compute comprehensive backtest performance metrics."""
    eq = equity_curve["equity"].astype(float)
    final_equity = float(eq.iloc[-1]) if len(eq) else initial_capital
    net_return_pct = ((final_equity - initial_capital) / initial_capital) * 100.0

    # Buy & Hold baseline on identical window
    bh_ret_pct = 0.0
    if len(raw_df) >= 2:
        bh_ret_pct = (
            (float(raw_df["Close"].iloc[-1]) - float(raw_df["Close"].iloc[0]))
            / float(raw_df["Close"].iloc[0])
        ) * 100.0

    # Drawdown
    running_max = eq.cummax().replace(0.0, np.nan)
    dd_series = (eq - running_max) / running_max * 100.0
    max_dd_pct = float(abs(dd_series.min())) if len(dd_series) else 0.0

    # Sharpe / Sortino from bar returns
    rets = eq.pct_change().dropna()
    sharpe = 0.0
    sortino = 0.0
    if len(rets) > 2:
        std = float(rets.std(ddof=1))
        if std > 0:
            sharpe = (float(rets.mean()) / std) * np.sqrt(annual_bars)
        downside = rets[rets < 0]
        if len(downside) > 1:
            d_std = float(downside.std(ddof=1))
            if d_std > 0:
                sortino = (float(rets.mean()) / d_std) * np.sqrt(annual_bars)

    n_years = max(len(eq) / max(annual_bars, 1), 1e-6)
    cagr_pct = (
        ((final_equity / initial_capital) ** (1.0 / n_years) - 1.0) * 100.0
        if final_equity > 0 and initial_capital > 0
        else -100.0
    )
    calmar = (cagr_pct / max_dd_pct) if max_dd_pct > 0 else 0.0

    n_trades = len(trades)
    if n_trades == 0:
        return {
            "trades": 0,
            "win_rate_pct": 0.0,
            "profit_factor": 0.0,
            "expectancy_r": 0.0,
            "net_return_pct": round(net_return_pct, 2),
            "cagr_pct": round(cagr_pct, 2),
            "bh_return_pct": round(bh_ret_pct, 2),
            "max_dd_pct": round(max_dd_pct, 2),
            "sharpe": round(sharpe, 2),
            "sortino": round(sortino, 2),
            "calmar": round(calmar, 2),
            "avg_win_r": 0.0,
            "avg_loss_r": 0.0,
            "max_losing_streak": 0,
            "avg_bars_held": 0.0,
            "total_fees": 0.0,
            "long_trades": 0,
            "short_trades": 0,
            "long_pnl": 0.0,
            "short_pnl": 0.0,
        }

    pnls = np.array([t.net_pnl for t in trades], dtype=float)
    r_mults = np.array([t.r_multiple for t in trades], dtype=float)
    wins = pnls > 0
    losses = pnls <= 0

    win_rate_pct = float(wins.mean() * 100.0)
    gross_win = float(pnls[wins].sum()) if wins.any() else 0.0
    gross_loss = float(abs(pnls[losses].sum())) if losses.any() else 0.0
    profit_factor = (gross_win / gross_loss) if gross_loss > 0 else (99.0 if gross_win > 0 else 0.0)

    avg_win_r = float(r_mults[wins].mean()) if wins.any() else 0.0
    avg_loss_r = float(r_mults[losses].mean()) if losses.any() else 0.0
    expectancy_r = float(r_mults.mean())

    # Longest losing streak
    max_streak = 0
    cur_streak = 0
    for is_loss in losses:
        if is_loss:
            cur_streak += 1
            max_streak = max(max_streak, cur_streak)
        else:
            cur_streak = 0

    long_t = [t for t in trades if t.direction == "LONG"]
    short_t = [t for t in trades if t.direction == "SHORT"]

    return {
        "trades": n_trades,
        "win_rate_pct": round(win_rate_pct, 2),
        "profit_factor": round(min(profit_factor, 99.0), 2),
        "expectancy_r": round(expectancy_r, 3),
        "net_return_pct": round(net_return_pct, 2),
        "cagr_pct": round(cagr_pct, 2),
        "bh_return_pct": round(bh_ret_pct, 2),
        "max_dd_pct": round(max_dd_pct, 2),
        "sharpe": round(sharpe, 2),
        "sortino": round(sortino, 2),
        "calmar": round(calmar, 2),
        "avg_win_r": round(avg_win_r, 2),
        "avg_loss_r": round(avg_loss_r, 2),
        "max_losing_streak": int(max_streak),
        "avg_bars_held": round(float(np.mean([t.bars_held for t in trades])), 1),
        "total_fees": round(float(sum(t.fees for t in trades)), 2),
        "long_trades": len(long_t),
        "short_trades": len(short_t),
        "long_pnl": round(float(sum(t.net_pnl for t in long_t)), 2),
        "short_pnl": round(float(sum(t.net_pnl for t in short_t)), 2),
    }


def regime_breakdown(trades: List[Trade]) -> pd.DataFrame:
    """Summarize trade performance broken down by market regime."""
    if not trades:
        return pd.DataFrame()
    rows = []
    regimes = sorted({t.regime for t in trades})
    for reg in regimes:
        sub = [t for t in trades if t.regime == reg]
        pnls = np.array([t.net_pnl for t in sub], dtype=float)
        rs = np.array([t.r_multiple for t in sub], dtype=float)
        gw = float(pnls[pnls > 0].sum())
        gl = float(abs(pnls[pnls <= 0].sum()))
        pf = (gw / gl) if gl > 0 else (99.0 if gw > 0 else 0.0)
        rows.append(
            {
                "regime": reg,
                "trades": len(sub),
                "win_rate_pct": round(float((pnls > 0).mean() * 100.0), 1),
                "profit_factor": round(min(pf, 99.0), 2),
                "expectancy_r": round(float(rs.mean()), 3),
                "net_pnl": round(float(pnls.sum()), 2),
            }
        )
    return pd.DataFrame(rows)


def trades_to_dataframe(trades: List[Trade]) -> pd.DataFrame:
    if not trades:
        return pd.DataFrame()
    return pd.DataFrame([t.__dict__ for t in trades])
