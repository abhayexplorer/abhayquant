"""Leak-free Fibonacci retracement/extension anchor engine.

Matches the exact coordinate convention from the user's chart:
    price(level) = anchor_high - level * (anchor_high - anchor_low)

So for anchor_high = 1110.4 and anchor_low = 915.10 (span = 195.3):
    -0.618 -> 1231.10
    -0.272 -> 1163.52
     0.000 -> 1110.40
     0.382 -> 1035.80   (Bullish breakout trigger)
     0.500 -> 1012.75   (Mid / equilibrium)
     0.618 ->  989.70   (Bearish breakdown trigger)
     1.000 ->  915.10
     1.272 ->  861.98
     1.618 ->  794.40

All four anchor methods are strictly causal (zero lookahead bias):
  - swing_pivot: Confirmed fractal swing high/low known ONLY after `pivot_right` bars.
  - prev_period: Completed previous Day / Week / Month / Year High-Low.
  - opening_range: High-Low of first `or_bars` bars of each session, active afterwards.
  - impulse_candle: Strong completed candle (range >= atr_mult * ATR and body_ratio >= min_body).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

import numpy as np
import pandas as pd


DEFAULT_LEVELS: Dict[str, float] = {
    "fib_m618": -0.618,
    "fib_m272": -0.272,
    "fib_0": 0.0,
    "fib_382": 0.382,
    "fib_500": 0.5,
    "fib_618": 0.618,
    "fib_1": 1.0,
    "fib_1272": 1.272,
    "fib_1618": 1.618,
}


@dataclass(frozen=True)
class AnchorConfig:
    method: str = "swing_pivot"  # swing_pivot | prev_period | opening_range | impulse_candle
    pivot_left: int = 5
    pivot_right: int = 5
    period_freq: str = "D"       # D | W | M | Y (for prev_period)
    or_bars: int = 3             # first N bars of session (for opening_range)
    atr_mult: float = 1.8        # min candle range / ATR (for impulse_candle)
    min_body_ratio: float = 0.6  # min |C-O|/(H-L) (for impulse_candle)
    max_box_age: int = 0         # 0 = unlimited; >0 resets after N bars


def calculate_levels(anchor_high: float, anchor_low: float) -> Dict[str, float]:
    """Compute exact Fibonacci price levels from anchor high (0) and low (1)."""
    span = anchor_high - anchor_low
    return {name: anchor_high - lvl * span for name, lvl in DEFAULT_LEVELS.items()}


def _compute_swing_pivot_anchors(
    df: pd.DataFrame, left: int, right: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Strictly causal fractal swing pivots.

    A pivot at index j is confirmed ONLY when bar (j + right) has closed,
    so it becomes visible starting at bar (j + right + 1).
    """
    n = len(df)
    highs = df["High"].to_numpy(dtype=float)
    lows = df["Low"].to_numpy(dtype=float)

    a_high = np.full(n, np.nan)
    a_low = np.full(n, np.nan)
    box_id = np.full(n, -1, dtype=int)

    last_sh: Optional[float] = None
    last_sl: Optional[float] = None
    cur_box_high: Optional[float] = None
    cur_box_low: Optional[float] = None
    cur_box_id = 0

    for t in range(n):
        # At the start of bar t, the latest newly closed bar is (t - 1).
        # The candidate pivot bar confirmed on (t - 1) is j = t - 1 - right.
        j = t - 1 - right
        if j >= left:
            window_h = highs[j - left : j + right + 1]
            window_l = lows[j - left : j + right + 1]
            is_sh = highs[j] >= np.max(window_h)
            is_sl = lows[j] <= np.min(window_l)

            changed = False
            if is_sh:
                last_sh = float(highs[j])
                changed = True
            if is_sl:
                last_sl = float(lows[j])
                changed = True

            if (
                changed
                and last_sh is not None
                and last_sl is not None
                and last_sh > last_sl
            ):
                if last_sh != cur_box_high or last_sl != cur_box_low:
                    cur_box_high = last_sh
                    cur_box_low = last_sl
                    cur_box_id += 1

        if cur_box_high is not None and cur_box_low is not None:
            a_high[t] = cur_box_high
            a_low[t] = cur_box_low
            box_id[t] = cur_box_id

    return a_high, a_low, box_id


def _period_keys(index: pd.DatetimeIndex, freq: str) -> pd.Series:
    idx = pd.to_datetime(index)
    if getattr(idx, "tz", None) is not None:
        idx = idx.tz_convert(None) if False else idx.tz_localize(None)
    if freq == "D":
        return pd.Series(idx.normalize(), index=index)
    if freq == "W":
        iso = idx.isocalendar()
        return pd.Series(
            iso["year"].astype(str) + "-W" + iso["week"].astype(str).str.zfill(2),
            index=index,
        )
    if freq == "M":
        return pd.Series(idx.to_period("M").astype(str), index=index)
    if freq == "Y":
        return pd.Series(idx.year.astype(str), index=index)
    raise ValueError(f"Unsupported period_freq: {freq!r}")


def _compute_prev_period_anchors(
    df: pd.DataFrame, freq: str
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Use completed previous Day/Week/Month/Year High and Low."""
    keys = _period_keys(df.index, freq)
    grp = pd.DataFrame({"High": df["High"], "Low": df["Low"], "key": keys})
    agg = grp.groupby("key", sort=False).agg(p_high=("High", "max"), p_low=("Low", "min"))
    prev_agg = agg.shift(1)

    mapped = keys.to_frame("key").join(prev_agg, on="key")
    valid = (mapped["p_high"].notna()) & (mapped["p_low"].notna()) & (mapped["p_high"] > mapped["p_low"])

    a_high = np.where(valid, mapped["p_high"].to_numpy(dtype=float), np.nan)
    a_low = np.where(valid, mapped["p_low"].to_numpy(dtype=float), np.nan)

    # Box id increments per period key where valid
    codes = pd.factorize(keys, sort=False)[0] + 1
    box_id = np.where(valid, codes, -1).astype(int)
    return a_high, a_low, box_id


def _compute_opening_range_anchors(
    df: pd.DataFrame, or_bars: int
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """High/Low of first `or_bars` bars of each calendar session, active afterwards."""
    n = len(df)
    keys = _period_keys(df.index, "D").to_numpy()
    highs = df["High"].to_numpy(dtype=float)
    lows = df["Low"].to_numpy(dtype=float)

    a_high = np.full(n, np.nan)
    a_low = np.full(n, np.nan)
    box_id = np.full(n, -1, dtype=int)

    cur_key = None
    bar_in_session = 0
    or_h = -np.inf
    or_l = np.inf
    session_id = 0

    for t in range(n):
        if keys[t] != cur_key:
            cur_key = keys[t]
            bar_in_session = 0
            or_h = -np.inf
            or_l = np.inf
            session_id += 1

        if bar_in_session < or_bars:
            or_h = max(or_h, highs[t])
            or_l = min(or_l, lows[t])
        else:
            if or_h > or_l:
                a_high[t] = or_h
                a_low[t] = or_l
                box_id[t] = session_id

        bar_in_session += 1

    return a_high, a_low, box_id


def _compute_impulse_candle_anchors(
    df: pd.DataFrame, atr_mult: float, min_body_ratio: float
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Anchor on the latest completed strong impulse candle (known starting bar t+1)."""
    n = len(df)
    opens = df["Open"].to_numpy(dtype=float)
    highs = df["High"].to_numpy(dtype=float)
    lows = df["Low"].to_numpy(dtype=float)
    closes = df["Close"].to_numpy(dtype=float)
    if "atr" in df.columns:
        atrs = df["atr"].to_numpy(dtype=float)
    else:
        tr = np.maximum(
            highs - lows,
            np.maximum(
                np.abs(highs - np.r_[closes[0], closes[:-1]]),
                np.abs(lows - np.r_[closes[0], closes[:-1]]),
            ),
        )
        atrs = pd.Series(tr).rolling(14, min_periods=5).mean().to_numpy(dtype=float)

    a_high = np.full(n, np.nan)
    a_low = np.full(n, np.nan)
    box_id = np.full(n, -1, dtype=int)

    cur_h: Optional[float] = None
    cur_l: Optional[float] = None
    cur_id = 0

    for t in range(n):
        if t > 0:
            prev_i = t - 1
            rng = highs[prev_i] - lows[prev_i]
            body = abs(closes[prev_i] - opens[prev_i])
            atr_val = atrs[prev_i]
            if (
                rng > 0
                and np.isfinite(atr_val)
                and atr_val > 0
                and rng >= atr_mult * atr_val
                and (body / rng) >= min_body_ratio
            ):
                cur_h = float(highs[prev_i])
                cur_l = float(lows[prev_i])
                cur_id += 1

        if cur_h is not None and cur_l is not None and cur_h > cur_l:
            a_high[t] = cur_h
            a_low[t] = cur_l
            box_id[t] = cur_id

    return a_high, a_low, box_id


def attach_fib_levels(df: pd.DataFrame, cfg: AnchorConfig) -> pd.DataFrame:
    """Compute leak-free Fibonacci anchors and all levels for every bar."""
    out = df.copy()
    if cfg.method == "swing_pivot":
        a_high, a_low, box_id = _compute_swing_pivot_anchors(
            out, cfg.pivot_left, cfg.pivot_right
        )
    elif cfg.method == "prev_period":
        a_high, a_low, box_id = _compute_prev_period_anchors(out, cfg.period_freq)
    elif cfg.method == "opening_range":
        a_high, a_low, box_id = _compute_opening_range_anchors(out, cfg.or_bars)
    elif cfg.method == "impulse_candle":
        a_high, a_low, box_id = _compute_impulse_candle_anchors(
            out, cfg.atr_mult, cfg.min_body_ratio
        )
    else:
        raise ValueError(f"Unknown anchor method: {cfg.method!r}")

    out["anchor_high"] = a_high
    out["anchor_low"] = a_low
    out["fib_span"] = out["anchor_high"] - out["anchor_low"]
    out["fib_box_id"] = box_id

    span = out["fib_span"]
    for name, lvl in DEFAULT_LEVELS.items():
        out[name] = out["anchor_high"] - lvl * span

    return out
