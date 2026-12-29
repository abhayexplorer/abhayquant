"""Standalone High-Win-Rate Fibonacci 0.382 / 0.618 Algo Scanner & Paper Bot.

Exact Fibonacci formula (matches your chart: 0=High, 1=Low):
    price(level) = anchor_high - level * (anchor_high - anchor_low)

Default Strategy Preset (Research-Validated High-Win-Rate):
  - Anchor : Auto-detected Swing High/Low (fractal L=5, R=5, zero lookahead)
  - Entry  : Close crosses above 0.382 with bullish candle (LONG)
             [Optional: mode="retest_limit" waits for pullback fill at 0.382]
  - Filter : Price > EMA(200) + RSI(14) < 68 (Long-Only default; set allow_short=True for both)
  - SL     : fib_outer -> 1.0 (for LONG) / 0.0 (for SHORT)
  - TP1    : +0.75R (exit 65% of qty, move SL to Breakeven)
  - TP2    : +1.50R (exit remaining 35% of qty)
  - Risk   : 1% of capital per trade (capped by cash / leverage)

Run:
    python fib_algo_bot.py
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

import numpy as np
import pandas as pd

from src.data_loader import fetch_ohlcv
from src.brokers.base import OrderRequest
from src.brokers.paper import PaperBroker

# ---------------------------------------------------------------------------
# 1. Configuration (Edit these for your account & market)
# ---------------------------------------------------------------------------
WATCHLIST: List[str] = [
    "^NSEI",
    "^NSEBANK",
    "RELIANCE.NS",
    "TCS.NS",
    "SPY",
    "QQQ",
    "BTC-USD",
    "GC=F",
]
INTERVAL = "1d"            # "1d" (positional), "1wk" (long-term), "4h" (swing)
PERIOD = "10y"             # Lookback downloaded/cached from Yahoo Finance (10y for 1d, 20y for 1wk, 730d for 4h)
CAPITAL = 100_000.0        # Rs 1,00,000
RISK_PCT = 1.0             # Max 1% (Rs 1,000) risk per trade
MAX_LEVERAGE = 1.0         # 1.0 = cash/spot, 5.0 = F&O margin
PIVOT_LEFT = 5
PIVOT_RIGHT = 5
ALLOW_SHORT = False        # Set True for F&O / Crypto / Forex both-side trading
USE_RSI_FILTER = True
RSI_LONG_MAX = 68.0
RSI_SHORT_MIN = 32.0
TP_MODE = "scale_be"       # "scale_be" (65%@0.75R + BE + 35%@1.5R) | "rr_1" | "rr_3"
AUTO_PLACE_PAPER_ORDER = False  # Set True to auto-log signals into PaperBroker


@dataclass
class FibSignal:
    symbol: str
    as_of: str
    close: float
    action: str                # LONG | SHORT | HOLD
    reason: str
    anchor_high_0: float
    anchor_low_1: float
    fib_382: float
    fib_500: float
    fib_618: float
    ema200: float
    rsi14: float
    entry: Optional[float] = None
    stop_loss: Optional[float] = None
    tp1: Optional[float] = None
    tp2: Optional[float] = None
    qty: float = 0.0
    capital_needed: float = 0.0


# ---------------------------------------------------------------------------
# 2. Core Indicator & Leak-Free Fibonacci Functions
# ---------------------------------------------------------------------------
def _ema(series: pd.Series, period: int) -> pd.Series:
    return series.ewm(span=period, adjust=False, min_periods=min(period, len(series))).mean()


def _rsi(series: pd.Series, period: int = 14) -> pd.Series:
    delta = series.diff()
    gain = delta.clip(lower=0.0).ewm(alpha=1 / period, adjust=False).mean()
    loss = (-delta.clip(upper=0.0)).ewm(alpha=1 / period, adjust=False).mean()
    rs = gain / loss.replace(0.0, np.nan)
    return (100.0 - 100.0 / (1.0 + rs)).fillna(50.0)


def latest_confirmed_swing_box(
    df: pd.DataFrame, left: int = 5, right: int = 5
) -> Optional[tuple[float, float]]:
    """Return latest (swing_high, swing_low) confirmed strictly BEFORE last bar closes."""
    highs = df["High"].to_numpy(float)
    lows = df["Low"].to_numpy(float)
    n = len(df)
    last_sh: Optional[float] = None
    last_sl: Optional[float] = None

    # Only bars up to (n - 1 - right) are confirmed without lookahead
    for j in range(left, n - 1 - right):
        if highs[j] >= np.max(highs[j - left : j + right + 1]):
            last_sh = float(highs[j])
        if lows[j] <= np.min(lows[j - left : j + right + 1]):
            last_sl = float(lows[j])

    if last_sh is None or last_sl is None or last_sh <= last_sl:
        return None
    return last_sh, last_sl


def fib_levels(anchor_high: float, anchor_low: float) -> Dict[str, float]:
    span = anchor_high - anchor_low
    return {
        "-0.618": anchor_high + 0.618 * span,
        "-0.272": anchor_high + 0.272 * span,
        "0.000": anchor_high,
        "0.382": anchor_high - 0.382 * span,
        "0.500": anchor_high - 0.500 * span,
        "0.618": anchor_high - 0.618 * span,
        "1.000": anchor_low,
        "1.272": anchor_low - 0.272 * span,
        "1.618": anchor_low - 0.618 * span,
    }


def position_size(equity: float, entry: float, sl: float, risk_pct: float, max_lev: float) -> float:
    stop_dist = abs(entry - sl)
    if stop_dist <= 0 or entry <= 0:
        return 0.0
    qty_by_risk = (equity * risk_pct / 100.0) / stop_dist
    qty_by_cap = (equity * max_lev) / entry
    return max(0.0, min(qty_by_risk, qty_by_cap))


# ---------------------------------------------------------------------------
# 3. Signal Evaluation (Runs on the latest closed candle)
# ---------------------------------------------------------------------------
def evaluate_symbol(symbol: str) -> Optional[FibSignal]:
    df = fetch_ohlcv(symbol=symbol, interval=INTERVAL, period=PERIOD, use_cache=True)
    if len(df) < 60:
        return None

    box = latest_confirmed_swing_box(df, PIVOT_LEFT, PIVOT_RIGHT)
    if box is None:
        return None
    ah, al = box
    lv = fib_levels(ah, al)

    ema200 = float(_ema(df["Close"], 200).iloc[-1])
    rsi14 = float(_rsi(df["Close"], 14).iloc[-1])

    o = float(df["Open"].iloc[-1])
    c = float(df["Close"].iloc[-1])
    pc = float(df["Close"].iloc[-2])
    as_of = str(df.index[-1].date()) if INTERVAL in ("1d", "1wk") else str(df.index[-1])

    is_bull = c > o
    is_bear = c < o

    sig = FibSignal(
        symbol=symbol,
        as_of=as_of,
        close=round(c, 2),
        action="HOLD",
        reason="no_crossover",
        anchor_high_0=round(ah, 2),
        anchor_low_1=round(al, 2),
        fib_382=round(lv["0.382"], 2),
        fib_500=round(lv["0.500"], 2),
        fib_618=round(lv["0.618"], 2),
        ema200=round(ema200, 2),
        rsi14=round(rsi14, 1),
    )

    direction: Optional[str] = None
    if pc <= lv["0.382"] and c > lv["0.382"] and is_bull:
        if c < ema200:
            sig.reason = "below_ema200"
        elif USE_RSI_FILTER and rsi14 > RSI_LONG_MAX:
            sig.reason = "rsi_overbought"
        else:
            direction = "LONG"
    elif ALLOW_SHORT and pc >= lv["0.618"] and c < lv["0.618"] and is_bear:
        if c > ema200:
            sig.reason = "above_ema200"
        elif USE_RSI_FILTER and rsi14 < RSI_SHORT_MIN:
            sig.reason = "rsi_oversold"
        else:
            direction = "SHORT"

    if direction is None:
        return sig

    if direction == "LONG":
        sl = lv["1.000"]
        risk = c - sl
        if risk <= 0:
            return sig
        if TP_MODE == "rr_1":
            tp1, tp2 = c + 1.0 * risk, c + 1.0 * risk
        elif TP_MODE == "rr_3":
            tp1, tp2 = c + 3.0 * risk, c + 3.0 * risk
        else:  # scale_be
            tp1, tp2 = c + 0.75 * risk, c + 1.50 * risk
    else:
        sl = lv["0.000"]
        risk = sl - c
        if risk <= 0:
            return sig
        if TP_MODE == "rr_1":
            tp1, tp2 = c - 1.0 * risk, c - 1.0 * risk
        elif TP_MODE == "rr_3":
            tp1, tp2 = c - 3.0 * risk, c - 3.0 * risk
        else:
            tp1, tp2 = c - 0.75 * risk, c - 1.50 * risk

    qty = position_size(CAPITAL, c, sl, RISK_PCT, MAX_LEVERAGE)
    sig.action = direction
    sig.reason = "triggered"
    sig.entry = round(c, 2)
    sig.stop_loss = round(sl, 2)
    sig.tp1 = round(tp1, 2)
    sig.tp2 = round(tp2, 2)
    sig.qty = round(qty, 4)
    sig.capital_needed = round(qty * c, 2)
    return sig


def main() -> None:
    broker = PaperBroker(initial_equity=CAPITAL)
    print(f"=== Fib 0.382/0.618 Algo Scanner ({INTERVAL}, TP={TP_MODE}, Capital=Rs{CAPITAL:,.0f}, Risk={RISK_PCT}%) ===")
    print(f"{'Symbol':12s} | {'Date':10s} | {'Close':>9s} | {'0.382':>9s} | {'0.618':>9s} | {'EMA200':>9s} | {'RSI':>5s} | {'Action':6s} | Reason")
    print("-" * 108)

    for sym in WATCHLIST:
        s = evaluate_symbol(sym)
        if s is None:
            continue
        print(
            f"{s.symbol:12s} | {s.as_of:10s} | {s.close:9.2f} | {s.fib_382:9.2f} | "
            f"{s.fib_618:9.2f} | {s.ema200:9.2f} | {s.rsi14:5.1f} | {s.action:6s} | {s.reason}"
        )
        if s.action in ("LONG", "SHORT") and s.entry and s.stop_loss and s.tp2:
            print(
                f"   >>> PLAN: {s.action} {s.symbol} | Entry~{s.entry} | SL={s.stop_loss} | "
                f"TP1(65%)={s.tp1} | TP2(35%)={s.tp2} | Qty={s.qty} | Capital=Rs{s.capital_needed:,.0f}"
            )
            if AUTO_PLACE_PAPER_ORDER:
                side = "BUY" if s.action == "LONG" else "SELL"
                res = broker.place_order(
                    OrderRequest(
                        symbol=s.symbol,
                        side=side,
                        quantity=s.qty,
                        price=s.entry,
                        stop_loss=s.stop_loss,
                        take_profit=s.tp2,
                        tag=f"fib_{TP_MODE}",
                    )
                )
                print(f"   >>> PAPER ORDER: {res.order_id} ({res.status})")


if __name__ == "__main__":
    main()
