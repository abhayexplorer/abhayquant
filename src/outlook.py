"""Daily (Next-Day), Weekly, and Monthly Market Outlook + Deep Index Breadth X-Ray.

All calculations use real OHLCV historical data — zero simulated or placeholder values.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from src.data_loader import fetch_ohlcv
from src.fib_engine import AnchorConfig, attach_fib_levels
from src.indicators import add_indicators, atr, ema, rsi
from src.universes import get_universe_items

INDEX_TO_GROUP: Dict[str, tuple[str, str]] = {
    "nifty50": ("^NSEI", "NIFTY 50"),
    "banknifty": ("^NSEBANK", "BANK NIFTY"),
    "nifty_it": ("^CNXIT", "NIFTY IT"),
    "nifty_auto": ("^CNXAUTO", "NIFTY AUTO"),
    "nifty_pharma": ("^CNXPHARMA", "NIFTY PHARMA"),
    "nifty_fmcg": ("^CNXFMCG", "NIFTY FMCG"),
    "nifty_metal": ("^CNXMETAL", "NIFTY METAL"),
    "nifty_fin": ("^CNXFIN", "NIFTY FIN SERVICE"),
    "global_us": ("^GSPC", "S&P 500"),
    "crypto_fx_cmd": ("BTC-USD", "Bitcoin"),
    "core10": ("^NSEI", "Core 10"),
}


def _pct(new_v: float, old_v: float) -> Optional[float]:
    if not (np.isfinite(new_v) and np.isfinite(old_v) and old_v > 0):
        return None
    return round((new_v - old_v) / old_v * 100.0, 2)


def _horizon_block(df: pd.DataFrame, label: str, ema_fast_p: int, ema_slow_p: int) -> dict:
    """Summarize trend, key levels, pivot S/R, Fib zone, and expected ATR move for one timeframe."""
    if df is None or len(df) < 15:
        return {"label": label, "available": False}

    c_s = df["Close"]
    e_fast = ema(c_s, min(ema_fast_p, max(5, len(df) // 3)))
    e_slow = ema(c_s, min(ema_slow_p, max(10, len(df) // 2)))
    r_s = rsi(c_s, min(14, max(5, len(df) // 4)))
    a_s = atr(df, min(14, max(5, len(df) // 4)))

    close = float(c_s.iloc[-1])
    prev = df.iloc[-2]
    p_h, p_l, p_c = float(prev["High"]), float(prev["Low"]), float(prev["Close"])
    pp = (p_h + p_l + p_c) / 3.0
    r1 = 2.0 * pp - p_l
    s1 = 2.0 * pp - p_h

    ef = float(e_fast.iloc[-1])
    es = float(e_slow.iloc[-1])
    rv = float(r_s.iloc[-1])
    av = float(a_s.iloc[-1]) if np.isfinite(a_s.iloc[-1]) else abs(p_h - p_l)

    span = max(p_h - p_l, 1e-6)
    f382 = p_h - 0.382 * span
    f500 = p_h - 0.500 * span
    f618 = p_h - 0.618 * span

    bull_pts = 0
    if close > ef:
        bull_pts += 1
    if close > es:
        bull_pts += 1
    if close > pp:
        bull_pts += 1
    if rv >= 52:
        bull_pts += 1

    if bull_pts >= 3:
        bias = "BULLISH"
        summary = (
            f"Trading above key trend averages and pivot ({pp:,.2f}). "
            f"Watch resistance near {r1:,.2f}; pullbacks to {f382:,.2f}–{f500:,.2f} may find support."
        )
    elif bull_pts <= 1:
        bias = "BEARISH"
        summary = (
            f"Below key trend averages and pivot ({pp:,.2f}). "
            f"Watch support near {s1:,.2f}; rallies into {f500:,.2f}–{f382:,.2f} face resistance."
        )
    else:
        bias = "SIDEWAYS"
        summary = (
            f"Mixed signals between support ({s1:,.2f}) and resistance ({r1:,.2f}). "
            f"Wait for a clean break above {f382:,.2f} or below {f618:,.2f}."
        )

    return {
        "label": label,
        "available": True,
        "as_of": str(df.index[-1].date()),
        "close": round(close, 2),
        "change_pct": _pct(close, p_c),
        "bias": bias,
        "bull_score": bull_pts,
        "ema_fast_label": f"EMA {ema_fast_p}",
        "ema_fast": round(ef, 2),
        "ema_slow_label": f"EMA {ema_slow_p}",
        "ema_slow": round(es, 2),
        "rsi": round(rv, 1),
        "atr": round(av, 2),
        "expected_low": round(close - av, 2),
        "expected_high": round(close + av, 2),
        "expected_move_pct": round(av / close * 100.0, 2) if close > 0 else 0.0,
        "pivot": round(pp, 2),
        "resistance_1": round(r1, 2),
        "support_1": round(s1, 2),
        "prev_high": round(p_h, 2),
        "prev_low": round(p_l, 2),
        "fib_382": round(f382, 2),
        "fib_500": round(f500, 2),
        "fib_618": round(f618, 2),
        "summary": summary,
    }


def compute_market_outlook(symbol: str = "^NSEI") -> dict:
    """Return Tomorrow (Daily), Weekly, and Monthly outlook + multi-period returns for a symbol."""
    raw_d = fetch_ohlcv(symbol, "1d", "10y", use_cache=True)
    if len(raw_d) < 30:
        raise ValueError(f"Not enough historical data for {symbol}")

    raw_w = raw_d.resample("W-FRI", label="right", closed="right").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    ).dropna()
    raw_m = raw_d.resample("ME").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    ).dropna()

    tomorrow = _horizon_block(raw_d, "Next Day / Tomorrow", 20, 50)
    weekly = _horizon_block(raw_w, "Weekly Outlook", 10, 20)
    monthly = _horizon_block(raw_m, "Monthly Outlook", 6, 12)

    close = float(raw_d["Close"].iloc[-1])
    y_slice = raw_d.iloc[-252:] if len(raw_d) >= 252 else raw_d
    hi_52w = float(y_slice["High"].max())
    lo_52w = float(y_slice["Low"].min())

    def _ret_back(bars: int) -> Optional[float]:
        if len(raw_d) <= bars:
            return None
        return _pct(close, float(raw_d["Close"].iloc[-1 - bars]))

    total_score = (
        (tomorrow.get("bull_score", 2) + weekly.get("bull_score", 2) + monthly.get("bull_score", 2))
        / 12.0
        * 100.0
    )
    if total_score >= 65:
        overall = "BULLISH"
    elif total_score <= 35:
        overall = "BEARISH"
    else:
        overall = "NEUTRAL / MIXED"

    return {
        "symbol": symbol,
        "as_of": str(raw_d.index[-1].date()),
        "close": round(close, 2),
        "overall_bias": overall,
        "overall_score": round(total_score),
        "high_52w": round(hi_52w, 2),
        "low_52w": round(lo_52w, 2),
        "from_52w_high_pct": _pct(close, hi_52w),
        "returns": {
            "1d": _ret_back(1),
            "1w": _ret_back(5),
            "1m": _ret_back(21),
            "3m": _ret_back(63),
            "6m": _ret_back(126),
            "1y": _ret_back(252),
        },
        "horizons": {
            "tomorrow": tomorrow,
            "weekly": weekly,
            "monthly": monthly,
        },
    }


def compute_index_xray(group: str = "nifty50", force_refresh: bool = False) -> dict:
    """Deep inside analysis of all constituent stocks inside an index/group."""
    items = get_universe_items(group)
    idx_sym, idx_label = INDEX_TO_GROUP.get(group, ("^NSEI", group.upper()))

    rows: List[dict] = []
    missing: List[str] = []
    acfg = AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5)

    for sym, name in items:
        try:
            raw = fetch_ohlcv(sym, "1d", "10y", use_cache=True, force_refresh=force_refresh)
            if len(raw) < 60:
                missing.append(sym)
                continue
            df = attach_fib_levels(add_indicators(raw), acfg)
            last = df.iloc[-1]
            prev = df.iloc[-2]
            c = float(last["Close"])
            o = float(last["Open"])
            pc = float(prev["Close"])
            e20 = float(ema(df["Close"], 20).iloc[-1])
            e50 = float(last["ema_fast"]) if pd.notna(last["ema_fast"]) else c
            e200 = float(last["ema_slow"]) if pd.notna(last["ema_slow"]) else e50
            rv = float(last["rsi"]) if pd.notna(last["rsi"]) else 50.0
            f382 = float(last["fib_382"]) if pd.notna(last["fib_382"]) else c
            f618 = float(last["fib_618"]) if pd.notna(last["fib_618"]) else c
            f1 = float(last["fib_1"]) if pd.notna(last["fib_1"]) else c

            r1d = _pct(c, pc) or 0.0
            r1w = _pct(c, float(df["Close"].iloc[-6])) if len(df) > 6 else None
            r1m = _pct(c, float(df["Close"].iloc[-22])) if len(df) > 22 else None
            r3m = _pct(c, float(df["Close"].iloc[-64])) if len(df) > 64 else None

            buy_sig = pc <= f382 and c > f382 and c > o and c > e200 and rv <= 68
            sell_sig = pc >= f618 and c < f618 and c < o and c < e200 and rv >= 32
            if buy_sig:
                sig = "BUY"
            elif sell_sig:
                sig = "SELL"
            elif c > e200 and abs(c - f382) / max(f382, 1e-6) <= 0.02:
                sig = "NEAR_BUY"
            elif c < e200 and abs(c - f618) / max(f618, 1e-6) <= 0.02:
                sig = "NEAR_SELL"
            else:
                sig = "WAIT"

            rows.append(
                {
                    "symbol": sym,
                    "name": name,
                    "as_of": str(df.index[-1].date()),
                    "close": round(c, 2),
                    "chg_1d": r1d,
                    "chg_1w": r1w,
                    "chg_1m": r1m,
                    "chg_3m": r3m,
                    "above_e20": c > e20,
                    "above_e50": c > e50,
                    "above_e200": c > e200,
                    "rsi": round(rv, 1),
                    "fib_382": round(f382, 2),
                    "fib_618": round(f618, 2),
                    "fib_1": round(f1, 2),
                    "signal": sig,
                }
            )
        except Exception:
            missing.append(sym)

    total_expected = len(items)
    n = len(rows)
    if n == 0:
        return {
            "group": group,
            "index_symbol": idx_sym,
            "index_name": idx_label,
            "total_in_index": total_expected,
            "loaded": 0,
            "missing": missing,
            "breadth": {},
            "stocks": [],
            "top_gainers": [],
            "top_losers": [],
            "momentum_leaders": [],
        }

    adv = sum(1 for r in rows if r["chg_1d"] > 0)
    dec = sum(1 for r in rows if r["chg_1d"] < 0)
    flat = n - adv - dec
    abv_20 = sum(1 for r in rows if r["above_e20"])
    abv_50 = sum(1 for r in rows if r["above_e50"])
    abv_200 = sum(1 for r in rows if r["above_e200"])
    buy_n = sum(1 for r in rows if r["signal"] == "BUY")
    sell_n = sum(1 for r in rows if r["signal"] == "SELL")
    near_n = sum(1 for r in rows if r["signal"] in ("NEAR_BUY", "NEAR_SELL"))
    ob_n = sum(1 for r in rows if r["rsi"] >= 70)
    os_n = sum(1 for r in rows if r["rsi"] <= 30)
    avg_rsi = round(sum(r["rsi"] for r in rows) / n, 1)
    m1_vals = [r["chg_1m"] for r in rows if r["chg_1m"] is not None]
    m3_vals = [r["chg_3m"] for r in rows if r["chg_3m"] is not None]
    avg_1m = round(sum(m1_vals) / len(m1_vals), 2) if m1_vals else None
    avg_3m = round(sum(m3_vals) / len(m3_vals), 2) if m3_vals else None

    pct_200 = round(abv_200 / n * 100.0, 1)
    pct_50 = round(abv_50 / n * 100.0, 1)
    pct_20 = round(abv_20 / n * 100.0, 1)

    if pct_200 >= 65 and pct_50 >= 55:
        health = "STRONG UPTREND BREADTH"
    elif pct_200 >= 50 and pct_20 < 45:
        health = "PULLBACK IN UPTREND"
    elif pct_200 < 35:
        health = "WEAK / BEARISH BREADTH"
    else:
        health = "MIXED / SELECTIVE MARKET"

    by_day = sorted(rows, key=lambda r: r["chg_1d"], reverse=True)
    by_3m = sorted([r for r in rows if r["chg_3m"] is not None], key=lambda r: r["chg_3m"], reverse=True)

    return {
        "group": group,
        "index_symbol": idx_sym,
        "index_name": idx_label,
        "total_in_index": total_expected,
        "loaded": n,
        "missing": missing,
        "as_of": max(r["as_of"] for r in rows),
        "health": health,
        "breadth": {
            "advancers": adv,
            "decliners": dec,
            "flat": flat,
            "above_ema20": abv_20,
            "above_ema50": abv_50,
            "above_ema200": abv_200,
            "pct_above_ema20": pct_20,
            "pct_above_ema50": pct_50,
            "pct_above_ema200": pct_200,
            "avg_rsi": avg_rsi,
            "avg_1m_pct": avg_1m,
            "avg_3m_pct": avg_3m,
            "buy_ready": buy_n,
            "sell_ready": sell_n,
            "near_trigger": near_n,
            "overbought": ob_n,
            "oversold": os_n,
        },
        "top_gainers": by_day[:5],
        "top_losers": list(reversed(by_day[-5:])),
        "momentum_leaders": by_3m[:5],
        "stocks": sorted(rows, key=lambda r: (r["signal"] not in ("BUY", "SELL"), r["signal"] not in ("NEAR_BUY", "NEAR_SELL"), -r["chg_1d"])),
    }
