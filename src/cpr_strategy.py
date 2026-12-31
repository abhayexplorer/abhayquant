"""Secrets of a Pivot Boss (Frank Ochoa) — Strictly Zero-Lookahead CPR Strategy & Backtester.

Exact Higher-Timeframe Rules:
  - Intraday bars (5m, 15m, 30m, 1h, 4h) -> DAILY CPR (TC, P, BC) + Previous Day High/Low (PDH/PDL)
  - Daily bars (1d)                      -> MONTHLY CPR (TC, P, BC) + Previous Month High/Low (PMH/PML)
  - Weekly bars (1wk)                    -> YEARLY CPR (TC, P, BC) + Previous Year High/Low (PYH/PYL)

Core Pivot Boss Bias:
  - Above 3-line CPR (Close > TC)  -> BULLISH
  - Below 3-line CPR (Close < BC)  -> BEARISH
  - Inside 3-line CPR (BC..TC)     -> NEUTRAL / CHOP

5 Selectable Pivot Boss Setups:
  - all_pivot_boss       : Combines Narrow CPR Breakout + Higher/Lower Value Pullback + PDH/PDL Breakout
  - narrow_cpr_breakout  : Narrow CPR (width <= 0.75x median) decisive close above TC or below BC
  - pivot_trend_pullback : Higher-Value CPR (P > prev P) bounce off TC/P | Lower-Value rejection off BC/P
  - pdh_pdl_breakout     : Close breaks above PDH/PMH (while above P) | below PDL/PML (while below P)
  - virgin_cpr_reversal  : Untouched prior-period CPR magnet rejection bounce
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd


PERIOD_RULES = {
    "D": ("Daily", "PDH", "PDL"),
    "ME": ("Monthly", "PMH", "PML"),
    "YE": ("Yearly", "PYH", "PYL"),
}

STRATEGIES = {
    "all_pivot_boss": "All Pivot Boss Combined",
    "narrow_cpr_breakout": "Narrow CPR Breakout",
    "pivot_trend_pullback": "Two-Day Value Pullback",
    "pdh_pdl_breakout": "Prev High / Low Breakout",
    "virgin_cpr_reversal": "Virgin CPR Reversal",
}


def cpr_rule_for_interval(interval: str) -> str:
    iv = (interval or "1d").lower().strip()
    if iv in ("5m", "15m", "30m", "1h", "4h"):
        return "D"
    if iv == "1d":
        return "ME"
    return "YE"


def attach_pivot_boss_levels(df: pd.DataFrame, interval: str = "1d") -> pd.DataFrame:
    """Attach strictly causal CPR (TC, P, BC), Prev Period High/Low (PDH/PMH, PDL/PML),
    R1/S1/R2/S2, Two-Day Pivot Relationship, and Virgin CPR flag with ZERO lookahead."""
    if df is None or df.empty:
        return df

    rule = cpr_rule_for_interval(interval)
    out = df.copy()
    if not isinstance(out.index, pd.DatetimeIndex):
        out.index = pd.to_datetime(out.index)
    out = out.sort_index()

    htf = (
        out.resample(rule, label="right", closed="right")
        .agg({"High": "max", "Low": "min", "Close": "last"})
        .dropna(subset=["High", "Low", "Close"])
    )
    if len(htf) < 3:
        for col in ("pb_p", "pb_tc", "pb_bc", "pb_top", "pb_bot", "pb_pdh", "pb_pdl", "pb_r1", "pb_s1", "pb_r2", "pb_s2", "pb_width_ratio", "pb_prev_p", "pb_virgin_top", "pb_virgin_bot"):
            out[col] = np.nan
        out["pb_rule"] = rule
        out["pb_value_rel"] = "OVERLAPPING"
        return out

    # Resample completed periods labeled at period-end (e.g. Jan bar labeled 2025-01-31).
    # We pair with merge_asof(direction="backward", allow_exact_matches=False) below so:
    #   - Every day of Feb (including Feb 28!) strictly sees Jan's completed H/L/C.
    #   - Jan 31 itself cannot see Jan's bar (ZERO lookahead!).
    h = htf["High"]
    l = htf["Low"]
    c = htf["Close"]

    p = (h + l + c) / 3.0
    bc = (h + l) / 2.0
    tc = (p - bc) + p
    cpr_top = pd.concat([tc, bc], axis=1).max(axis=1)
    cpr_bot = pd.concat([tc, bc], axis=1).min(axis=1)
    width_pct = (cpr_top - cpr_bot).abs() / p.replace(0, np.nan) * 100.0
    width_med = width_pct.rolling(20, min_periods=4).median()
    width_ratio = width_pct / width_med.replace(0, np.nan)

    prev_top = cpr_top.shift(1)
    prev_bot = cpr_bot.shift(1)
    prev_p = p.shift(1)

    # Virgin CPR check: was prior completed period's CPR untouched during this completed period?
    virgin_mask = (l > prev_top) | (h < prev_bot)
    virgin_top = prev_top.where(virgin_mask, np.nan)
    virgin_bot = prev_bot.where(virgin_mask, np.nan)

    # Two-Day Value Relationship (Frank Ochoa)
    val_rel = np.where(
        cpr_bot > prev_top,
        "HIGHER VALUE",
        np.where(
            cpr_top < prev_bot,
            "LOWER VALUE",
            np.where((cpr_top > prev_top) & (cpr_bot < prev_bot), "OUTSIDE VALUE", "OVERLAPPING"),
        ),
    )

    lvls = pd.DataFrame(
        {
            "pb_p": p,
            "pb_tc": cpr_top,
            "pb_bc": cpr_bot,
            "pb_top": cpr_top,
            "pb_bot": cpr_bot,
            "pb_pdh": h,
            "pb_pdl": l,
            "pb_r1": 2.0 * p - l,
            "pb_s1": 2.0 * p - h,
            "pb_r2": p + (h - l),
            "pb_s2": p - (h - l),
            "pb_width_pct": width_pct,
            "pb_width_ratio": width_ratio,
            "pb_prev_p": prev_p,
            "pb_virgin_top": virgin_top,
            "pb_virgin_bot": virgin_bot,
            "pb_value_rel": val_rel,
            "pb_period_id": np.arange(len(htf)),
        },
        index=htf.index,
    )

    left = out.reset_index()
    ts_col = left.columns[0]
    right = lvls.reset_index()
    r_col = right.columns[0]
    left[ts_col] = pd.to_datetime(left[ts_col])
    right[r_col] = pd.to_datetime(right[r_col])

    # Timezone safety for intraday yfinance timestamps
    if left[ts_col].dt.tz is not None and right[r_col].dt.tz is None:
        right[r_col] = right[r_col].dt.tz_localize(left[ts_col].dt.tz)
    elif left[ts_col].dt.tz is None and right[r_col].dt.tz is not None:
        right[r_col] = right[r_col].dt.tz_localize(None)

    merged = pd.merge_asof(
        left.sort_values(ts_col),
        right.sort_values(r_col),
        left_on=ts_col,
        right_on=r_col,
        direction="backward",
        allow_exact_matches=False,
    ).set_index(ts_col)
    if r_col in merged.columns and r_col != ts_col:
        merged = merged.drop(columns=[r_col])
    merged["pb_rule"] = rule
    return merged


@dataclass
class PivotBossConfig:
    strategy: str = "all_pivot_boss"
    allow_short: bool = True
    rr_target: float = 2.0
    initial_capital: float = 100_000.0
    risk_per_trade_pct: float = 1.0
    commission_bps: float = 3.0
    slippage_bps: float = 2.0
    narrow_thresh: float = 0.78


def _eval_bar_signal(df: pd.DataFrame, i: int, cfg: PivotBossConfig) -> Optional[dict]:
    if i < 2:
        return None
    row = df.iloc[i]
    prev = df.iloc[i - 1]
    c, o, h, l = float(row["Close"]), float(row["Open"]), float(row["High"]), float(row["Low"])
    pc = float(prev["Close"])
    p = row.get("pb_p")
    tc = row.get("pb_tc")
    bc = row.get("pb_bc")
    pdh = row.get("pb_pdh")
    pdl = row.get("pb_pdl")
    if any(pd.isna(x) for x in (p, tc, bc, pdh, pdl)):
        return None
    p, tc, bc, pdh, pdl = float(p), float(tc), float(bc), float(pdh), float(pdl)
    wr = float(row["pb_width_ratio"]) if pd.notna(row.get("pb_width_ratio")) else 1.0
    prev_p = float(row["pb_prev_p"]) if pd.notna(row.get("pb_prev_p")) else p
    val_rel = str(row.get("pb_value_rel") or "")
    r1 = float(row["pb_r1"]) if pd.notna(row.get("pb_r1")) else tc + (tc - bc) * 2
    s1 = float(row["pb_s1"]) if pd.notna(row.get("pb_s1")) else bc - (tc - bc) * 2

    strat = cfg.strategy
    cpr_width = max(tc - bc, c * 0.002)
    min_risk = max(c * 0.004, cpr_width * 0.75)

    # 1. Narrow CPR Breakout
    if strat in ("all_pivot_boss", "narrow_cpr_breakout") and wr <= cfg.narrow_thresh:
        if pc <= tc and c > tc and c > o:
            sl = min(bc, c - min_risk)
            tp = max(r1, c + (c - sl) * cfg.rr_target) if cfg.rr_target >= 1.5 else max(r1, c + (c - sl))
            return {"side": "LONG", "rule": "Narrow CPR Breakout", "entry": c, "sl": sl, "tp": tp}
        if cfg.allow_short and pc >= bc and c < bc and c < o:
            sl = max(tc, c + min_risk)
            tp = min(s1, c - (sl - c) * cfg.rr_target) if cfg.rr_target >= 1.5 else min(s1, c - (sl - c))
            return {"side": "SHORT", "rule": "Narrow CPR Breakout", "entry": c, "sl": sl, "tp": tp}

    # 2. Two-Day Higher/Lower Value Pivot Pullback
    if strat in ("all_pivot_boss", "pivot_trend_pullback"):
        if (p > prev_p or val_rel == "HIGHER VALUE") and l <= tc * 1.003 and l >= bc * 0.996 and c > tc and c > o:
            sl = min(bc * 0.997, c - min_risk)
            tp = c + (c - sl) * cfg.rr_target
            return {"side": "LONG", "rule": "Value CPR Pullback", "entry": c, "sl": sl, "tp": tp}
        if cfg.allow_short and (p < prev_p or val_rel == "LOWER VALUE") and h >= bc * 0.997 and h <= tc * 1.004 and c < bc and c < o:
            sl = max(tc * 1.003, c + min_risk)
            tp = c - (sl - c) * cfg.rr_target
            return {"side": "SHORT", "rule": "Value CPR Pullback", "entry": c, "sl": sl, "tp": tp}

    # 3. Previous Day / Month High-Low Breakout (while aligned with 3-line Pivot!)
    if strat in ("all_pivot_boss", "pdh_pdl_breakout"):
        if c > p and pc <= pdh and c > pdh and c > o:
            sl = max(p, c - max(min_risk * 1.8, (c - p) * 0.9))
            if sl >= c:
                sl = c - min_risk
            tp = c + (c - sl) * cfg.rr_target
            return {"side": "LONG", "rule": "PDH/PMH Breakout", "entry": c, "sl": sl, "tp": tp}
        if cfg.allow_short and c < p and pc >= pdl and c < pdl and c < o:
            sl = min(p, c + max(min_risk * 1.8, (p - c) * 0.9))
            if sl <= c:
                sl = c + min_risk
            tp = c - (sl - c) * cfg.rr_target
            return {"side": "SHORT", "rule": "PDL/PML Breakout", "entry": c, "sl": sl, "tp": tp}

    # 4. Virgin CPR Magnet Reversal
    vt, vb = row.get("pb_virgin_top"), row.get("pb_virgin_bot")
    if strat in ("all_pivot_boss", "virgin_cpr_reversal") and pd.notna(vt) and pd.notna(vb):
        vt, vb = float(vt), float(vb)
        if l <= vt and l >= vb * 0.995 and c > vt and c > o:
            sl = min(vb * 0.996, c - min_risk)
            tp = c + (c - sl) * cfg.rr_target
            return {"side": "LONG", "rule": "Virgin CPR Bounce", "entry": c, "sl": sl, "tp": tp}
        if cfg.allow_short and h >= vb and h <= vt * 1.005 and c < vb and c < o:
            sl = max(vt * 1.004, c + min_risk)
            tp = c - (sl - c) * cfg.rr_target
            return {"side": "SHORT", "rule": "Virgin CPR Reject", "entry": c, "sl": sl, "tp": tp}

    return None


def run_pivot_boss_backtest(raw_df: pd.DataFrame, interval: str = "1d", cfg: Optional[PivotBossConfig] = None) -> dict:
    """Zero-lookahead Pivot Boss backtest (conservative SL-before-TP, costs + slippage)."""
    cfg = cfg or PivotBossConfig()
    df = attach_pivot_boss_levels(raw_df, interval=interval)
    rule_code = cpr_rule_for_interval(interval)
    period_name, hi_lbl, lo_lbl = PERIOD_RULES[rule_code]

    equity = float(cfg.initial_capital)
    peak = equity
    max_dd_pct = 0.0
    cost_rate = (cfg.commission_bps + cfg.slippage_bps) / 10_000.0
    trades: List[dict] = []
    eq_curve: List[dict] = []

    pos: Optional[dict] = None
    last_pid = None
    trades_in_period = 0

    for i in range(len(df)):
        ts = df.index[i]
        row = df.iloc[i]
        h, l, c = float(row["High"]), float(row["Low"]), float(row["Close"])
        pid = row.get("pb_period_id")
        if pid != last_pid:
            last_pid = pid
            trades_in_period = 0

        # Manage open position conservatively (SL checked BEFORE TP on same bar!)
        if pos is not None:
            ex_price = None
            result = ""
            if pos["side"] == "LONG":
                if l <= pos["sl"]:
                    ex_price, result = pos["sl"], "SL"
                elif h >= pos["tp"]:
                    ex_price, result = pos["tp"], "TP"
            else:
                if h >= pos["sl"]:
                    ex_price, result = pos["sl"], "SL"
                elif l <= pos["tp"]:
                    ex_price, result = pos["tp"], "TP"

            if ex_price is not None:
                gross = (ex_price - pos["entry"]) * pos["qty"] if pos["side"] == "LONG" else (pos["entry"] - ex_price) * pos["qty"]
                fees = (pos["entry"] + ex_price) * pos["qty"] * cost_rate
                net = gross - fees
                equity += net
                trades.append(
                    {
                        "entry_date": pos["entry_date"],
                        "exit_date": str(pd.to_datetime(ts).date()),
                        "side": pos["side"],
                        "rule": pos["rule"],
                        "entry": round(pos["entry"], 2),
                        "exit": round(ex_price, 2),
                        "sl": round(pos["sl"], 2),
                        "tp": round(pos["tp"], 2),
                        "qty": round(pos["qty"], 2),
                        "net_pnl": round(net, 2),
                        "result": result,
                    }
                )
                pos = None

        # Open new position if flat (max 1 trade per CPR period to curb overtrading!)
        if pos is None and trades_in_period < 1:
            sig = _eval_bar_signal(df, i, cfg)
            if sig is not None:
                risk_unit = abs(sig["entry"] - sig["sl"])
                if risk_unit > 0:
                    risk_rs = equity * (cfg.risk_per_trade_pct / 100.0)
                    qty = min(risk_rs / risk_unit, equity / max(sig["entry"], 0.01))
                    if qty > 0:
                        pos = {
                            "side": sig["side"],
                            "rule": sig["rule"],
                            "entry": sig["entry"],
                            "sl": sig["sl"],
                            "tp": sig["tp"],
                            "qty": qty,
                            "entry_date": str(pd.to_datetime(ts).date()),
                        }
                        trades_in_period += 1

        if equity > peak:
            peak = equity
        dd = ((peak - equity) / peak) * 100.0 if peak > 0 else 0.0
        if dd > max_dd_pct:
            max_dd_pct = dd
        eq_curve.append({"time": str(pd.to_datetime(ts).date()), "equity": round(equity, 2)})

    # Metrics
    n_trades = len(trades)
    wins = [t for t in trades if t["net_pnl"] > 0]
    losses = [t for t in trades if t["net_pnl"] <= 0]
    win_rate = round((len(wins) / n_trades) * 100.0, 2) if n_trades else 0.0
    gp = sum(t["net_pnl"] for t in wins)
    gl = abs(sum(t["net_pnl"] for t in losses))
    pf = round(gp / gl, 2) if gl > 0 else (9.99 if gp > 0 else 0.0)
    total_ret = round(((equity - cfg.initial_capital) / cfg.initial_capital) * 100.0, 2)

    # Latest live Pivot Boss snapshot
    last = df.iloc[-1]
    lc = float(last["Close"])
    p_v = float(last["pb_p"]) if pd.notna(last.get("pb_p")) else None
    tc_v = float(last["pb_tc"]) if pd.notna(last.get("pb_tc")) else None
    bc_v = float(last["pb_bc"]) if pd.notna(last.get("pb_bc")) else None
    pdh_v = float(last["pb_pdh"]) if pd.notna(last.get("pb_pdh")) else None
    pdl_v = float(last["pb_pdl"]) if pd.notna(last.get("pb_pdl")) else None
    if tc_v is not None and bc_v is not None:
        if lc > tc_v:
            bias = "BULLISH (Above 3-Line CPR)"
        elif lc < bc_v:
            bias = "BEARISH (Below 3-Line CPR)"
        else:
            bias = "NEUTRAL / CHOP (Inside CPR)"
    else:
        bias = "—"

    live_sig = _eval_bar_signal(df, len(df) - 1, cfg)
    candles = []
    for ts, row in df.tail(180).iterrows():
        candles.append(
            {
                "time": str(pd.to_datetime(ts).date()),
                "open": round(float(row["Open"]), 2),
                "high": round(float(row["High"]), 2),
                "low": round(float(row["Low"]), 2),
                "close": round(float(row["Close"]), 2),
                "tc": round(float(row["pb_tc"]), 2) if pd.notna(row.get("pb_tc")) else None,
                "p": round(float(row["pb_p"]), 2) if pd.notna(row.get("pb_p")) else None,
                "bc": round(float(row["pb_bc"]), 2) if pd.notna(row.get("pb_bc")) else None,
                "pdh": round(float(row["pb_pdh"]), 2) if pd.notna(row.get("pb_pdh")) else None,
                "pdl": round(float(row["pb_pdl"]), 2) if pd.notna(row.get("pb_pdl")) else None,
            }
        )

    # Thin equity curve to <= 160 points for crisp SVG rendering
    step = max(1, len(eq_curve) // 160)
    eq_slim = eq_curve[::step]
    if eq_curve and eq_slim[-1] != eq_curve[-1]:
        eq_slim.append(eq_curve[-1])

    return {
        "strategy": cfg.strategy,
        "strategy_label": STRATEGIES.get(cfg.strategy, cfg.strategy),
        "interval": interval,
        "cpr_period": period_name,
        "high_label": hi_lbl,
        "low_label": lo_lbl,
        "bars": len(df),
        "live": {
            "close": round(lc, 2),
            "tc": round(tc_v, 2) if tc_v is not None else None,
            "p": round(p_v, 2) if p_v is not None else None,
            "bc": round(bc_v, 2) if bc_v is not None else None,
            "pdh": round(pdh_v, 2) if pdh_v is not None else None,
            "pdl": round(pdl_v, 2) if pdl_v is not None else None,
            "r1": round(float(last["pb_r1"]), 2) if pd.notna(last.get("pb_r1")) else None,
            "s1": round(float(last["pb_s1"]), 2) if pd.notna(last.get("pb_s1")) else None,
            "value_rel": str(last.get("pb_value_rel") or "—"),
            "width_ratio": round(float(last["pb_width_ratio"]), 2) if pd.notna(last.get("pb_width_ratio")) else None,
            "bias": bias,
            "signal": live_sig["side"] if live_sig else "HOLD",
            "signal_rule": live_sig["rule"] if live_sig else "Wait for Pivot Boss trigger",
            "entry": round(live_sig["entry"], 2) if live_sig else None,
            "sl": round(live_sig["sl"], 2) if live_sig else None,
            "tp": round(live_sig["tp"], 2) if live_sig else None,
        },
        "metrics": {
            "initial_capital": round(cfg.initial_capital, 2),
            "final_equity": round(equity, 2),
            "net_pnl": round(equity - cfg.initial_capital, 2),
            "total_return_pct": total_ret,
            "trades": n_trades,
            "win_rate_pct": win_rate,
            "profit_factor": pf,
            "max_drawdown_pct": round(max_dd_pct, 2),
        },
        "equity_curve": eq_slim,
        "trades": list(reversed(trades))[:60],
        "candles": candles,
    }
