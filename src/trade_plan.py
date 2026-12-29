"""Shared trade metadata & risk/reward calculator for Intraday, Swing, Positional, and Long-Term trades.

Reused identically by Live Signal, Market Scanner, Backtest, Paper Journal, Alerts, and Telegram!
"""

from __future__ import annotations

from typing import Any, Dict, Optional

STYLE_META: Dict[str, Dict[str, str]] = {
    "5m": {
        "trade_type": "INTRADAY",
        "holding_time": "15 mins – 3 hours (exit same day before 3:15 PM IST)",
        "short_hold": "Same day",
        "period": "60d",
    },
    "15m": {
        "trade_type": "INTRADAY",
        "holding_time": "1 – 5 hours (exit same day before 3:15 PM IST)",
        "short_hold": "Same day",
        "period": "60d",
    },
    "1h": {
        "trade_type": "SWING",
        "holding_time": "2 – 5 trading days",
        "short_hold": "2–5 days",
        "period": "730d",
    },
    "4h": {
        "trade_type": "SWING",
        "holding_time": "4 – 12 trading days",
        "short_hold": "4–12 days",
        "period": "730d",
    },
    "1d": {
        "trade_type": "POSITIONAL",
        "holding_time": "2 – 8 weeks",
        "short_hold": "2–8 wks",
        "period": "10y",
    },
    "1wk": {
        "trade_type": "LONG-TERM",
        "holding_time": "3 – 12 months",
        "short_hold": "3–12 mos",
        "period": "20y",
    },
}


def get_style_meta(interval: str) -> Dict[str, str]:
    return STYLE_META.get(
        interval,
        {
            "trade_type": "POSITIONAL",
            "holding_time": "2 – 8 weeks",
            "short_hold": "2–8 wks",
            "period": "10y",
        },
    )


def format_avg_bars_hold(interval: str, avg_bars: float) -> str:
    if not avg_bars or avg_bars <= 0:
        return get_style_meta(interval)["holding_time"]
    if interval == "5m":
        return f"~{avg_bars * 5 / 60:.1f} hrs (avg {avg_bars:.1f} bars)"
    if interval == "15m":
        return f"~{avg_bars * 15 / 60:.1f} hrs (avg {avg_bars:.1f} bars)"
    if interval == "1h":
        return f"~{avg_bars / 6.25:.1f} days (avg {avg_bars:.1f} hrs)"
    if interval == "4h":
        return f"~{avg_bars / 1.8:.1f} days (avg {avg_bars:.1f} bars)"
    if interval == "1d":
        return f"~{avg_bars:.0f} trading days ({avg_bars / 5:.1f} wks)"
    if interval == "1wk":
        return f"~{avg_bars:.1f} weeks ({avg_bars / 4.3:.1f} mos)"
    return f"avg {avg_bars:.1f} bars"


def build_trade_economics(
    direction: str,
    entry: float,
    sl: float,
    tp1: Optional[float],
    tp2: Optional[float],
    qty: float,
    tp_mode: str = "scale_be",
    account_capital: float = 100_000.0,
) -> Dict[str, float]:
    """Compute expected loss (SL), expected profit (TP1, TP2, blended total), % returns, and R:R."""
    d = direction.upper()
    is_long = d in ("LONG", "BUY")
    risk_per_unit = abs(entry - sl)
    expected_loss = round(-risk_per_unit * qty, 2)

    t1 = tp1 if tp1 is not None else entry
    t2 = tp2 if tp2 is not None else t1

    g1 = ((t1 - entry) if is_long else (entry - t1)) * qty
    g2 = ((t2 - entry) if is_long else (entry - t2)) * qty

    if tp_mode == "scale_be":
        p1 = g1 * 0.65
        p2 = g2 * 0.35
        total_profit = p1 + p2
    elif tp_mode == "partial_trail":
        p1 = g1 * 0.50
        p2 = g2 * 0.50
        total_profit = p1 + p2
    else:
        p1 = g2
        p2 = 0.0
        total_profit = g2

    capital_used = entry * qty
    exp_ret_pct = (total_profit / capital_used * 100.0) if capital_used > 0 else 0.0
    exp_loss_pct = (expected_loss / capital_used * 100.0) if capital_used > 0 else 0.0
    acct_ret_pct = (total_profit / account_capital * 100.0) if account_capital > 0 else 0.0
    rr = round(abs(total_profit / expected_loss), 2) if expected_loss != 0 else 0.0
    return {
        "capital_used": round(capital_used, 2),
        "expected_loss": expected_loss,
        "expected_loss_pct": round(exp_loss_pct, 2),
        "expected_profit_tp1": round(p1, 2),
        "expected_profit_tp2": round(p2, 2),
        "expected_profit_total": round(total_profit, 2),
        "expected_return_pct": round(exp_ret_pct, 2),
        "account_return_pct": round(acct_ret_pct, 2),
        "rr_ratio": rr,
    }


def build_reason_text(
    action: str,
    close: float,
    prev_close: float,
    open_p: float,
    f382: float,
    f618: float,
    ema200: float,
    rsi14: float,
    regime: str,
    interval: str,
    allow_short: bool = False,
) -> str:
    """Plain-English reason explaining WHY to trade or WHY to wait."""
    style = get_style_meta(interval)["trade_type"].title()
    if action == "LONG":
        return (
            f"{style} BUY: Green candle ({open_p:,.2f}→{close:,.2f}) closed above 0.382 ({f382:,.2f}) "
            f"from prev close {prev_close:,.2f}; price > EMA 200 ({ema200:,.2f}), "
            f"RSI {rsi14:.1f} (<=68), regime {regime}."
        )
    if action == "SHORT":
        return (
            f"{style} SELL: Red candle ({open_p:,.2f}→{close:,.2f}) closed below 0.618 ({f618:,.2f}) "
            f"from prev close {prev_close:,.2f}; price < EMA 200 ({ema200:,.2f}), "
            f"RSI {rsi14:.1f} (>=32), regime {regime}."
        )
    if close < ema200:
        if allow_short:
            return f"WAIT (SELL Bias): Price below EMA 200 ({ema200:,.2f}) — watch for RED candle close below 0.618 ({f618:,.2f}) to SELL."
        return f"WAIT: Price ({close:,.2f}) is below EMA 200 ({ema200:,.2f}) — avoid Longs in downtrend."
    if rsi14 > 68:
        return f"WAIT: RSI {rsi14:.1f} is overbought (>68) — wait for cool-off before buying."
    if close > f382:
        return f"WAIT: Already above 0.382 ({f382:,.2f}) — don't chase late; wait for pullback/new box."
    return f"WAIT (BUY Bias): Above EMA 200 — watch for GREEN close above 0.382 ({f382:,.2f}) to BUY (or RED below 0.618 to SELL)."
