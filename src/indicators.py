"""Causal technical indicators and market regime classifier.

All calculations use strictly past/current bar data (zero lookahead).
"""

from __future__ import annotations

import numpy as np
import pandas as pd


def ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False, min_periods=period).mean()


def sma(series: pd.Series, period: int) -> pd.Series:
    return series.rolling(window=period, min_periods=period).mean()


def rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0.0)
    loss = (-delta).clip(lower=0.0)
    avg_gain = gain.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.replace(0.0, np.nan)
    out = 100.0 - (100.0 / (1.0 + rs))
    return out.fillna(50.0)


def atr(df: pd.DataFrame, period: int = 14) -> pd.Series:
    prev_close = df["Close"].shift(1)
    tr1 = df["High"] - df["Low"]
    tr2 = (df["High"] - prev_close).abs()
    tr3 = (df["Low"] - prev_close).abs()
    tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
    return tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()


def adx_dmi(df: pd.DataFrame, period: int = 14) -> pd.DataFrame:
    high = df["High"]
    low = df["Low"]
    up_move = high.diff()
    down_move = -low.diff()

    plus_dm = np.where((up_move > down_move) & (up_move > 0), up_move, 0.0)
    minus_dm = np.where((down_move > up_move) & (down_move > 0), down_move, 0.0)

    tr = pd.concat(
        [
            high - low,
            (high - df["Close"].shift(1)).abs(),
            (low - df["Close"].shift(1)).abs(),
        ],
        axis=1,
    ).max(axis=1)

    atr_s = tr.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()
    plus_dm_s = pd.Series(plus_dm, index=df.index).ewm(
        alpha=1.0 / period, adjust=False, min_periods=period
    ).mean()
    minus_dm_s = pd.Series(minus_dm, index=df.index).ewm(
        alpha=1.0 / period, adjust=False, min_periods=period
    ).mean()

    denom = atr_s.replace(0.0, np.nan)
    plus_di = 100.0 * (plus_dm_s / denom)
    minus_di = 100.0 * (minus_dm_s / denom)
    di_sum = (plus_di + minus_di).replace(0.0, np.nan)
    dx = 100.0 * ((plus_di - minus_di).abs() / di_sum)
    adx = dx.ewm(alpha=1.0 / period, adjust=False, min_periods=period).mean()

    return pd.DataFrame(
        {"plus_di": plus_di, "minus_di": minus_di, "adx": adx}, index=df.index
    )


def add_indicators(
    df: pd.DataFrame,
    ema_fast: int = 50,
    ema_slow: int = 200,
    atr_period: int = 14,
    adx_period: int = 14,
    rsi_period: int = 14,
    vol_period: int = 20,
) -> pd.DataFrame:
    """Append causal technical indicators and regime labels to an OHLCV DataFrame."""
    out = df.copy()
    out["ema_fast"] = ema(out["Close"], ema_fast)
    out["ema_slow"] = ema(out["Close"], ema_slow)
    out["atr"] = atr(out, atr_period)
    out["atr_pct"] = out["atr"] / out["Close"].replace(0.0, np.nan)
    out["rsi"] = rsi(out["Close"], rsi_period)

    dmi = adx_dmi(out, adx_period)
    out["plus_di"] = dmi["plus_di"]
    out["minus_di"] = dmi["minus_di"]
    out["adx"] = dmi["adx"]

    if "Volume" in out.columns:
        vol_sma = sma(out["Volume"].fillna(0.0), vol_period)
        out["vol_sma"] = vol_sma
        out["vol_ratio"] = np.where(
            vol_sma > 0, out["Volume"].fillna(0.0) / vol_sma, np.nan
        )
    else:
        out["vol_sma"] = np.nan
        out["vol_ratio"] = np.nan

    # Rolling volatility quantile (strictly causal)
    vol_p75 = out["atr_pct"].rolling(window=100, min_periods=30).quantile(0.75)
    out["is_high_vol"] = out["atr_pct"] > vol_p75

    # Candle geometry
    candle_range = (out["High"] - out["Low"]).replace(0.0, np.nan)
    out["candle_range"] = out["High"] - out["Low"]
    out["body_ratio"] = (out["Close"] - out["Open"]).abs() / candle_range
    out["is_bullish"] = out["Close"] > out["Open"]
    out["is_bearish"] = out["Close"] < out["Open"]

    # Causal regime label
    regime = np.full(len(out), "UNKNOWN", dtype=object)
    has_ema = out["ema_slow"].notna() & out["adx"].notna()

    # Fallback trend proxy before EMA(200) warms up: use EMA(50)
    trend_ref = np.where(out["ema_slow"].notna(), out["ema_slow"], out["ema_fast"])
    valid = ~pd.isna(trend_ref) & out["adx"].notna()

    bull_trend = (
        valid
        & (out["Close"] > trend_ref)
        & (out["adx"] >= 22.0)
        & (out["plus_di"] >= out["minus_di"])
    )
    bear_trend = (
        valid
        & (out["Close"] < trend_ref)
        & (out["adx"] >= 22.0)
        & (out["minus_di"] > out["plus_di"])
    )
    sideways = valid & (out["adx"] < 20.0)
    high_vol = valid & (~bull_trend) & (~bear_trend) & (~sideways)

    regime[sideways.to_numpy()] = "SIDEWAYS_RANGE"
    regime[high_vol.to_numpy()] = "HIGH_VOL_TRANSITION"
    regime[bull_trend.to_numpy()] = "TRENDING_UP"
    regime[bear_trend.to_numpy()] = "TRENDING_DOWN"
    out["regime"] = regime
    return out
