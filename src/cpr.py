"""Zero-lookahead Central Pivot Range (CPR) & Classic Pivots engine.

Computes strictly causal CPR from the PREVIOUS COMPLETED higher-timeframe bar
(prev day for 15m/4h, prev week for 1d, prev month for 1wk) — zero lookahead bias!

Formulas:
  P  = (H + L + C) / 3
  BC = (H + L) / 2
  TC = (P - BC) + P
  R1 = 2*P - L,   S1 = 2*P - H
  R2 = P + (H-L), S2 = P - (H-L)
  cpr_top = max(TC, BC), cpr_bot = min(TC, BC)
  cpr_width_pct = abs(TC - BC) / P * 100
"""

from __future__ import annotations

from typing import Dict

import numpy as np
import pandas as pd


def cpr_period_for_interval(interval: str) -> str:
    iv = interval.lower()
    if iv in ("5m", "15m", "30m", "1h", "4h"):
        return "D"
    if iv == "1d":
        return "W-FRI"
    return "ME"


def attach_cpr(df: pd.DataFrame, interval: str = "1d") -> pd.DataFrame:
    """Attach strictly causal CPR + Classic S1/R1/S2/R2 columns to OHLCV DataFrame."""
    if df is None or df.empty:
        return df

    out = df.copy()
    rule = cpr_period_for_interval(interval)

    # Resample into completed calendar/session bars
    htf = (
        out.resample(rule, label="right", closed="right")
        .agg({"High": "max", "Low": "min", "Close": "last"})
        .dropna(subset=["High", "Low", "Close"])
    )
    if htf.empty:
        for col in ("cpr_p", "cpr_tc", "cpr_bc", "cpr_top", "cpr_bot", "cpr_r1", "cpr_s1", "cpr_r2", "cpr_s2", "cpr_width_pct"):
            out[col] = np.nan
        return out

    # Shift by 1 full completed bar so today's intraday/daily bar ONLY sees YESTERDAY'S H/L/C
    h = htf["High"].shift(1)
    l = htf["Low"].shift(1)
    c = htf["Close"].shift(1)

    p = (h + l + c) / 3.0
    bc = (h + l) / 2.0
    tc = (p - bc) + p
    cpr_top = pd.concat([tc, bc], axis=1).max(axis=1)
    cpr_bot = pd.concat([tc, bc], axis=1).min(axis=1)
    width_pct = (cpr_top - cpr_bot).abs() / p.replace(0, np.nan) * 100.0
    # Rolling median of last 20 completed CPR periods to classify Narrow / Normal / Wide objectively
    width_med = width_pct.rolling(20, min_periods=5).median()
    width_ratio = width_pct / width_med.replace(0, np.nan)

    cpr_df = pd.DataFrame(
        {
            "cpr_p": p,
            "cpr_tc": tc,
            "cpr_bc": bc,
            "cpr_top": cpr_top,
            "cpr_bot": cpr_bot,
            "cpr_r1": 2.0 * p - l,
            "cpr_s1": 2.0 * p - h,
            "cpr_r2": p + (h - l),
            "cpr_s2": p - (h - l),
            "cpr_width_pct": width_pct,
            "cpr_width_ratio": width_ratio,
        },
        index=htf.index,
    )

    left = out.reset_index()
    ts_col = left.columns[0]
    right = cpr_df.reset_index()
    r_col = right.columns[0]
    left[ts_col] = pd.to_datetime(left[ts_col])
    right[r_col] = pd.to_datetime(right[r_col])

    merged = pd.merge_asof(
        left.sort_values(ts_col),
        right.sort_values(r_col),
        left_on=ts_col,
        right_on=r_col,
        direction="backward",
    ).set_index(ts_col)
    if r_col in merged.columns and r_col != ts_col:
        merged = merged.drop(columns=[r_col])
    return merged


def summarize_latest_cpr(df_with_cpr: pd.DataFrame, interval: str = "1d") -> Dict[str, object]:
    """Build a crisp live CPR snapshot for the UI & signal engine."""
    last = df_with_cpr.iloc[-1]
    close = float(last["Close"])
    p = float(last["cpr_p"]) if pd.notna(last.get("cpr_p")) else None
    top = float(last["cpr_top"]) if pd.notna(last.get("cpr_top")) else None
    bot = float(last["cpr_bot"]) if pd.notna(last.get("cpr_bot")) else None
    wp = float(last["cpr_width_pct"]) if pd.notna(last.get("cpr_width_pct")) else None
    wr = float(last["cpr_width_ratio"]) if pd.notna(last.get("cpr_width_ratio")) else None

    if p is None or top is None or bot is None:
        return {"available": False}

    if close > top:
        position = "ABOVE CPR"
        bias = "BULLISH"
        note = "Price is trading above the Central Pivot Range (buyers in control)."
    elif close < bot:
        position = "BELOW CPR"
        bias = "BEARISH"
        note = "Price is trading below the Central Pivot Range (sellers in control)."
    else:
        position = "INSIDE CPR"
        bias = "CHOP / WAIT"
        note = "Price is trapped inside CPR — high whipsaw zone; wait for breakout above TC or below BC."

    if wr is None:
        width_type = "NORMAL"
    elif wr <= 0.75:
        width_type = "NARROW"
    elif wr >= 1.35:
        width_type = "WIDE"
    else:
        width_type = "NORMAL"

    period_lbl = {"D": "Daily", "W-FRI": "Weekly", "ME": "Monthly"}[cpr_period_for_interval(interval)]
    return {
        "available": True,
        "period_label": period_lbl,
        "pivot": round(p, 2),
        "tc": round(top, 2),
        "bc": round(bot, 2),
        "r1": round(float(last["cpr_r1"]), 2) if pd.notna(last.get("cpr_r1")) else None,
        "s1": round(float(last["cpr_s1"]), 2) if pd.notna(last.get("cpr_s1")) else None,
        "r2": round(float(last["cpr_r2"]), 2) if pd.notna(last.get("cpr_r2")) else None,
        "s2": round(float(last["cpr_s2"]), 2) if pd.notna(last.get("cpr_s2")) else None,
        "width_pct": round(wp, 2) if wp is not None else None,
        "width_ratio": round(wr, 2) if wr is not None else None,
        "width_type": width_type,
        "position": position,
        "bias": bias,
        "note": note,
        "is_trending_setup": width_type == "NARROW",
    }
