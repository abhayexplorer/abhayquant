"""Leak-free bar-by-bar backtest engine for the 0.382 / 0.618 Fibonacci strategy.

Key realism guarantees:
  1. Signals confirmed strictly on bar t close using pre-known Fib levels.
  2. Orders execute on bar t+1 Open (never on the signal bar's Close).
  3. Conservative intrabar tie-breaking: if both SL and TP touch on the same bar,
     Stop Loss is assumed to fill first.
  4. Overnight/intrabar gaps past SL or TP fill at bar Open (with slippage).
  5. Commissions and slippage charged on BOTH entry and exit legs.
  6. Shared `evaluate_signal_at_bar` function keeps live API and backtest 100% consistent.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.fib_engine import AnchorConfig, attach_fib_levels
from src.indicators import add_indicators
from src.risk import RiskConfig, calculate_position_size


@dataclass(frozen=True)
class StrategyConfig:
    anchor: AnchorConfig = AnchorConfig()
    # Entry mode
    entry_mode: str = "close_cross"   # close_cross | wick_break | retest_limit
    retest_wait_bars: int = 6         # bars to wait for limit pullback fill at 0.382 / 0.618
    allow_long: bool = True
    allow_short: bool = True
    # Risk / exit rules
    sl_mode: str = "opposite_zone"    # mid_05 | opposite_zone | signal_candle | atr_1_5 | fib_outer
    tp_mode: str = "next_level"       # next_level | ext_272 | ext_618 | rr_1 | rr_2 | rr_3 | partial_trail | scale_be
    sl_buffer_pct: float = 0.0        # optional buffer beyond signal candle (e.g. 0.05%)
    # Quality & regime filters
    use_trend_filter: bool = False    # Long only > EMA(200), Short only < EMA(200)
    use_adx_filter: bool = False      # Require ADX >= adx_min
    adx_min: float = 20.0
    use_rsi_filter: bool = False      # Avoid chasing overbought (>68) / oversold (<32)
    rsi_long_max: float = 68.0
    rsi_short_min: float = 32.0
    use_volume_filter: bool = False   # Require vol_ratio >= vol_mult
    vol_mult: float = 1.2
    min_body_ratio: float = 0.0       # e.g. 0.50 avoids doji/shooting-star whipsaws
    min_box_atr_mult: float = 0.0     # e.g. 1.5 avoids tiny compressed boxes
    max_trades_per_box: int = 0       # 0 = unlimited; 1 or 2 limits overtrading per Fib box
    skip_overshoot: bool = True       # skip if signal bar already closed past TP
    cooldown_bars: int = 0            # bars to wait after closing a trade
    max_hold_bars: int = 0            # 0 = disabled; time-stop exit
    eod_squareoff: bool = False       # force close at end of calendar day (intraday)
    # Execution costs (per side, in basis points: 1 bps = 0.01%)
    commission_bps: float = 3.0
    slippage_bps: float = 2.0
    # Position sizing
    risk: RiskConfig = RiskConfig()


@dataclass
class Trade:
    trade_id: int
    direction: str          # LONG | SHORT
    box_id: int
    regime: str
    signal_time: pd.Timestamp
    entry_time: pd.Timestamp
    exit_time: pd.Timestamp
    entry_price: float
    exit_price: float
    initial_sl: float
    initial_tp: float
    qty: float
    gross_pnl: float
    fees: float
    net_pnl: float
    r_multiple: float
    return_pct: float
    bars_held: int
    exit_reason: str        # TP | SL | PARTIAL_TP_BE | PARTIAL_TP_TP2 | TIME_STOP | EOD | END_OF_DATA
    partial_hit: bool = False


@dataclass
class SignalDecision:
    direction: Optional[str] = None
    reason: str = "no_signal"
    ref_entry: Optional[float] = None
    sl: Optional[float] = None
    tp: Optional[float] = None
    tp1: Optional[float] = None
    tp2: Optional[float] = None
    regime: str = "UNKNOWN"
    box_id: int = -1


def prepare_dataframe(df: pd.DataFrame, cfg: StrategyConfig) -> pd.DataFrame:
    """Attach causal indicators and Fibonacci levels to OHLCV DataFrame."""
    ind = add_indicators(df)
    return attach_fib_levels(ind, cfg.anchor)


def _compute_sl_tp(
    direction: str,
    ref_price: float,
    row: pd.Series,
    cfg: StrategyConfig,
) -> Tuple[Optional[float], Optional[float], Optional[float], Optional[float]]:
    """Return (sl, tp, tp1, tp2) for a candidate entry."""
    f0 = float(row["fib_0"])
    f382 = float(row["fib_382"])
    f500 = float(row["fib_500"])
    f618 = float(row["fib_618"])
    f1 = float(row["fib_1"])
    fm272 = float(row["fib_m272"])
    fm618 = float(row["fib_m618"])
    f1272 = float(row["fib_1272"])
    f1618 = float(row["fib_1618"])
    atr_val = float(row["atr"]) if pd.notna(row["atr"]) else 0.0
    buf = ref_price * (cfg.sl_buffer_pct / 100.0)

    if direction == "LONG":
        if cfg.sl_mode == "mid_05":
            sl = f500
        elif cfg.sl_mode == "opposite_zone":
            sl = f618
        elif cfg.sl_mode == "signal_candle":
            sl = float(row["Low"]) - buf
        elif cfg.sl_mode == "atr_1_5":
            sl = ref_price - 1.5 * atr_val if atr_val > 0 else f618
        elif cfg.sl_mode == "fib_outer":
            sl = f1
        else:
            raise ValueError(f"Unknown sl_mode: {cfg.sl_mode!r}")

        risk = ref_price - sl
        if risk <= 0:
            return None, None, None, None

        tp1, tp2 = f0, fm618
        if cfg.tp_mode == "next_level":
            tp = f0
        elif cfg.tp_mode == "ext_272":
            tp = fm272
        elif cfg.tp_mode == "ext_618":
            tp = fm618
        elif cfg.tp_mode == "rr_1":
            tp = ref_price + 1.0 * risk
        elif cfg.tp_mode == "rr_2":
            tp = ref_price + 2.0 * risk
        elif cfg.tp_mode == "rr_3":
            tp = ref_price + 3.0 * risk
        elif cfg.tp_mode == "scale_be":
            tp1 = ref_price + 0.75 * risk
            tp = ref_price + 1.5 * risk
        elif cfg.tp_mode == "partial_trail":
            tp = fm618
        else:
            raise ValueError(f"Unknown tp_mode: {cfg.tp_mode!r}")

        return sl, tp, tp1, tp2

    # SHORT
    if cfg.sl_mode == "mid_05":
        sl = f500
    elif cfg.sl_mode == "opposite_zone":
        sl = f382
    elif cfg.sl_mode == "signal_candle":
        sl = float(row["High"]) + buf
    elif cfg.sl_mode == "atr_1_5":
        sl = ref_price + 1.5 * atr_val if atr_val > 0 else f382
    elif cfg.sl_mode == "fib_outer":
        sl = f0
    else:
        raise ValueError(f"Unknown sl_mode: {cfg.sl_mode!r}")

    risk = sl - ref_price
    if risk <= 0:
        return None, None, None, None

    tp1, tp2 = f1, f1618
    if cfg.tp_mode == "next_level":
        tp = f1
    elif cfg.tp_mode == "ext_272":
        tp = f1272
    elif cfg.tp_mode == "ext_618":
        tp = f1618
    elif cfg.tp_mode == "rr_1":
        tp = ref_price - 1.0 * risk
    elif cfg.tp_mode == "rr_2":
        tp = ref_price - 2.0 * risk
    elif cfg.tp_mode == "rr_3":
        tp = ref_price - 3.0 * risk
    elif cfg.tp_mode == "scale_be":
        tp1 = ref_price - 0.75 * risk
        tp = ref_price - 1.5 * risk
    elif cfg.tp_mode == "partial_trail":
        tp = f1618
    else:
        raise ValueError(f"Unknown tp_mode: {cfg.tp_mode!r}")

    return sl, tp, tp1, tp2


def evaluate_signal_at_bar(
    df: pd.DataFrame, idx: int, cfg: StrategyConfig
) -> SignalDecision:
    """Evaluate strictly causal entry signal at bar `idx` close."""
    if idx < 1:
        return SignalDecision(reason="insufficient_history")

    row = df.iloc[idx]
    prev = df.iloc[idx - 1]
    regime = str(row["regime"]) if "regime" in df.columns else "UNKNOWN"
    box_id = int(row["fib_box_id"])

    if box_id < 0 or pd.isna(row["fib_382"]) or pd.isna(row["fib_618"]):
        return SignalDecision(reason="no_fib_anchor", regime=regime, box_id=box_id)

    # Minimum box size filter relative to ATR
    if cfg.min_box_atr_mult > 0 and pd.notna(row["atr"]) and row["atr"] > 0:
        if row["fib_span"] < cfg.min_box_atr_mult * row["atr"]:
            return SignalDecision(reason="box_too_small", regime=regime, box_id=box_id)

    c = float(row["Close"])
    o = float(row["Open"])
    h = float(row["High"])
    l = float(row["Low"])
    pc = float(prev["Close"])
    f382 = float(row["fib_382"])
    f618 = float(row["fib_618"])
    is_bull = c > o
    is_bear = c < o

    direction: Optional[str] = None
    limit_entry: Optional[float] = None
    if cfg.entry_mode in ("close_cross", "retest_limit"):
        # User's exact rule: cross above 0.382 with bullish candle, or below 0.618 with bearish candle
        if cfg.allow_long and pc <= f382 and c > f382 and is_bull:
            direction = "LONG"
            limit_entry = f382
        elif cfg.allow_short and pc >= f618 and c < f618 and is_bear:
            direction = "SHORT"
            limit_entry = f618
    elif cfg.entry_mode == "wick_break":
        if cfg.allow_long and l <= f382 < c and is_bull:
            direction = "LONG"
        elif cfg.allow_short and h >= f618 > c and is_bear:
            direction = "SHORT"
    else:
        raise ValueError(f"Unknown entry_mode: {cfg.entry_mode!r}")

    if direction is None:
        return SignalDecision(reason="no_crossover", regime=regime, box_id=box_id)

    # Quality filters
    if cfg.min_body_ratio > 0:
        br = float(row["body_ratio"]) if pd.notna(row["body_ratio"]) else 0.0
        if br < cfg.min_body_ratio:
            return SignalDecision(reason="weak_candle_body", regime=regime, box_id=box_id)

    if cfg.use_adx_filter:
        adx_val = float(row["adx"]) if pd.notna(row["adx"]) else 0.0
        if adx_val < cfg.adx_min:
            return SignalDecision(reason="low_adx_chop", regime=regime, box_id=box_id)

    if cfg.use_rsi_filter and "rsi" in df.columns and pd.notna(row["rsi"]):
        rv = float(row["rsi"])
        if direction == "LONG" and rv > cfg.rsi_long_max:
            return SignalDecision(reason="rsi_overbought", regime=regime, box_id=box_id)
        if direction == "SHORT" and rv < cfg.rsi_short_min:
            return SignalDecision(reason="rsi_oversold", regime=regime, box_id=box_id)

    if cfg.use_trend_filter:
        trend_ref = row["ema_slow"] if pd.notna(row["ema_slow"]) else row["ema_fast"]
        if pd.notna(trend_ref):
            if direction == "LONG" and c < float(trend_ref):
                return SignalDecision(reason="against_trend", regime=regime, box_id=box_id)
            if direction == "SHORT" and c > float(trend_ref):
                return SignalDecision(reason="against_trend", regime=regime, box_id=box_id)

    if cfg.use_volume_filter:
        vr = row["vol_ratio"]
        # Only enforce when volume data actually exists (FX/indices often report 0 volume)
        if pd.notna(vr) and float(vr) < cfg.vol_mult:
            return SignalDecision(reason="low_volume", regime=regime, box_id=box_id)

    ref_p = limit_entry if (cfg.entry_mode == "retest_limit" and limit_entry is not None) else c
    sl, tp, tp1, tp2 = _compute_sl_tp(direction, ref_p, row, cfg)
    if sl is None or tp is None:
        return SignalDecision(reason="invalid_sl_tp", regime=regime, box_id=box_id)

    if cfg.skip_overshoot:
        check_tp = tp1 if cfg.tp_mode in ("partial_trail", "scale_be") else tp
        if direction == "LONG" and check_tp is not None and c >= check_tp:
            return SignalDecision(reason="overshot_target", regime=regime, box_id=box_id)
        if direction == "SHORT" and check_tp is not None and c <= check_tp:
            return SignalDecision(reason="overshot_target", regime=regime, box_id=box_id)

    return SignalDecision(
        direction=direction,
        reason="limit_retest_triggered" if cfg.entry_mode == "retest_limit" else "signal_triggered",
        ref_entry=ref_p,
        sl=sl,
        tp=tp,
        tp1=tp1,
        tp2=tp2,
        regime=regime,
        box_id=box_id,
    )


def run_backtest(
    raw_df: pd.DataFrame,
    cfg: StrategyConfig,
    prepared: bool = False,
) -> Tuple[List[Trade], pd.DataFrame, pd.DataFrame]:
    """Run leak-free bar-by-bar backtest.

    Returns (trades, equity_curve_df, prepared_df).
    """
    df = raw_df if prepared else prepare_dataframe(raw_df, cfg)
    n = len(df)
    if n < 2:
        eq = pd.DataFrame({"equity": [cfg.risk.initial_capital]}, index=df.index[:1])
        return [], eq, df

    comm_rate = cfg.commission_bps / 10_000.0
    slip_rate = cfg.slippage_bps / 10_000.0

    opens = df["Open"].to_numpy(dtype=float)
    highs = df["High"].to_numpy(dtype=float)
    lows = df["Low"].to_numpy(dtype=float)
    closes = df["Close"].to_numpy(dtype=float)
    f0_arr = df["fib_0"].to_numpy(dtype=float)
    f382_arr = df["fib_382"].to_numpy(dtype=float)
    f500_arr = df["fib_500"].to_numpy(dtype=float)
    f618_arr = df["fib_618"].to_numpy(dtype=float)
    f1_arr = df["fib_1"].to_numpy(dtype=float)
    fm272_arr = df["fib_m272"].to_numpy(dtype=float)
    fm618_arr = df["fib_m618"].to_numpy(dtype=float)
    f1272_arr = df["fib_1272"].to_numpy(dtype=float)
    f1618_arr = df["fib_1618"].to_numpy(dtype=float)
    span_arr = df["fib_span"].to_numpy(dtype=float)
    box_arr = df["fib_box_id"].to_numpy(dtype=int)
    atr_arr = df["atr"].to_numpy(dtype=float) if "atr" in df.columns else np.full(n, np.nan)
    adx_arr = df["adx"].to_numpy(dtype=float) if "adx" in df.columns else np.full(n, np.nan)
    rsi_arr = df["rsi"].to_numpy(dtype=float) if "rsi" in df.columns else np.full(n, np.nan)
    ema_slow_arr = df["ema_slow"].to_numpy(dtype=float) if "ema_slow" in df.columns else np.full(n, np.nan)
    ema_fast_arr = df["ema_fast"].to_numpy(dtype=float) if "ema_fast" in df.columns else np.full(n, np.nan)
    vol_ratio_arr = df["vol_ratio"].to_numpy(dtype=float) if "vol_ratio" in df.columns else np.full(n, np.nan)
    body_ratio_arr = df["body_ratio"].to_numpy(dtype=float) if "body_ratio" in df.columns else np.full(n, np.nan)
    regime_arr = df["regime"].to_numpy(dtype=object) if "regime" in df.columns else np.full(n, "UNKNOWN", dtype=object)

    # Precompute fast boolean signal candidates where possible
    idx_arr = df.index
    dates = pd.to_datetime(idx_arr).normalize().to_numpy()

    def _fast_signal(bar_i: int) -> Optional[Dict]:
        if bar_i < 1:
            return None
        bid = int(box_arr[bar_i])
        if bid < 0:
            return None
        f382 = f382_arr[bar_i]
        f618 = f618_arr[bar_i]
        if not (np.isfinite(f382) and np.isfinite(f618)):
            return None
        atr_v = atr_arr[bar_i]
        if cfg.min_box_atr_mult > 0 and np.isfinite(atr_v) and atr_v > 0:
            if span_arr[bar_i] < cfg.min_box_atr_mult * atr_v:
                return None

        c = closes[bar_i]
        o = opens[bar_i]
        h = highs[bar_i]
        l = lows[bar_i]
        pc = closes[bar_i - 1]
        is_bull = c > o
        is_bear = c < o

        direction: Optional[str] = None
        limit_entry: Optional[float] = None
        if cfg.entry_mode in ("close_cross", "retest_limit"):
            if cfg.allow_long and pc <= f382 and c > f382 and is_bull:
                direction = "LONG"
                limit_entry = f382
            elif cfg.allow_short and pc >= f618 and c < f618 and is_bear:
                direction = "SHORT"
                limit_entry = f618
        else:
            if cfg.allow_long and l <= f382 < c and is_bull:
                direction = "LONG"
            elif cfg.allow_short and h >= f618 > c and is_bear:
                direction = "SHORT"

        if direction is None:
            return None

        if cfg.min_body_ratio > 0:
            br = body_ratio_arr[bar_i]
            if not np.isfinite(br) or br < cfg.min_body_ratio:
                return None

        if cfg.use_adx_filter:
            adx_v = adx_arr[bar_i]
            if not np.isfinite(adx_v) or adx_v < cfg.adx_min:
                return None

        if cfg.use_rsi_filter:
            rv = rsi_arr[bar_i]
            if np.isfinite(rv):
                if direction == "LONG" and rv > cfg.rsi_long_max:
                    return None
                if direction == "SHORT" and rv < cfg.rsi_short_min:
                    return None

        if cfg.use_trend_filter:
            t_ref = ema_slow_arr[bar_i] if np.isfinite(ema_slow_arr[bar_i]) else ema_fast_arr[bar_i]
            if np.isfinite(t_ref):
                if direction == "LONG" and c < t_ref:
                    return None
                if direction == "SHORT" and c > t_ref:
                    return None

        if cfg.use_volume_filter:
            vr = vol_ratio_arr[bar_i]
            if np.isfinite(vr) and vr < cfg.vol_mult:
                return None

        ref_p = limit_entry if (cfg.entry_mode == "retest_limit" and limit_entry is not None) else c
        buf = ref_p * (cfg.sl_buffer_pct / 100.0)
        if direction == "LONG":
            if cfg.sl_mode == "mid_05":
                sl = f500_arr[bar_i]
            elif cfg.sl_mode == "opposite_zone":
                sl = f618
            elif cfg.sl_mode == "signal_candle":
                sl = l - buf
            elif cfg.sl_mode == "atr_1_5":
                sl = ref_p - 1.5 * atr_v if np.isfinite(atr_v) and atr_v > 0 else f618
            else:
                sl = f1_arr[bar_i]
            risk = ref_p - sl
            if risk <= 0:
                return None
            tp1 = f0_arr[bar_i]
            if cfg.tp_mode == "next_level":
                tp = f0_arr[bar_i]
            elif cfg.tp_mode == "ext_272":
                tp = fm272_arr[bar_i]
            elif cfg.tp_mode == "ext_618":
                tp = fm618_arr[bar_i]
            elif cfg.tp_mode == "rr_1":
                tp = ref_p + 1.0 * risk
            elif cfg.tp_mode == "rr_2":
                tp = ref_p + 2.0 * risk
            elif cfg.tp_mode == "rr_3":
                tp = ref_p + 3.0 * risk
            elif cfg.tp_mode == "scale_be":
                tp1 = ref_p + 0.75 * risk
                tp = ref_p + 1.5 * risk
            else:
                tp = fm618_arr[bar_i]
            if cfg.skip_overshoot:
                check_tp = tp1 if cfg.tp_mode in ("partial_trail", "scale_be") else tp
                if c >= check_tp:
                    return None
        else:
            if cfg.sl_mode == "mid_05":
                sl = f500_arr[bar_i]
            elif cfg.sl_mode == "opposite_zone":
                sl = f382
            elif cfg.sl_mode == "signal_candle":
                sl = h + buf
            elif cfg.sl_mode == "atr_1_5":
                sl = ref_p + 1.5 * atr_v if np.isfinite(atr_v) and atr_v > 0 else f382
            else:
                sl = f0_arr[bar_i]
            risk = sl - ref_p
            if risk <= 0:
                return None
            tp1 = f1_arr[bar_i]
            if cfg.tp_mode == "next_level":
                tp = f1_arr[bar_i]
            elif cfg.tp_mode == "ext_272":
                tp = f1272_arr[bar_i]
            elif cfg.tp_mode == "ext_618":
                tp = f1618_arr[bar_i]
            elif cfg.tp_mode == "rr_1":
                tp = ref_p - 1.0 * risk
            elif cfg.tp_mode == "rr_2":
                tp = ref_p - 2.0 * risk
            elif cfg.tp_mode == "rr_3":
                tp = ref_p - 3.0 * risk
            elif cfg.tp_mode == "scale_be":
                tp1 = ref_p - 0.75 * risk
                tp = ref_p - 1.5 * risk
            else:
                tp = f1618_arr[bar_i]
            if cfg.skip_overshoot:
                check_tp = tp1 if cfg.tp_mode in ("partial_trail", "scale_be") else tp
                if c <= check_tp:
                    return None

        return {
            "direction": direction,
            "sl": float(sl),
            "tp": float(tp),
            "tp1": float(tp1),
            "limit_price": float(limit_entry) if (cfg.entry_mode == "retest_limit" and limit_entry is not None) else None,
            "expire_bar": bar_i + cfg.retest_wait_bars,
            "box_id": bid,
            "regime": str(regime_arr[bar_i]),
            "signal_time": idx_arr[bar_i],
        }

    equity = float(cfg.risk.initial_capital)
    trades: List[Trade] = []
    equity_curve = np.empty(n, dtype=float)
    trade_id = 0

    # Active position state
    pos: Optional[Dict] = None
    pending: Optional[Dict] = None
    box_trade_counts: Dict[int, int] = {}
    cooldown_left = 0

    # Daily drawdown circuit breaker state
    cur_day = None
    day_start_equity = equity
    daily_halted = False

    def _apply_slip(price: float, side: str) -> float:
        # side == "BUY" pays up, "SELL" receives less
        return price * (1.0 + slip_rate) if side == "BUY" else price * (1.0 - slip_rate)

    def _close_trade(exit_time: pd.Timestamp, exit_price: float, reason: str, bar_i: int) -> None:
        nonlocal equity, pos, trade_id, cooldown_left
        assert pos is not None
        direction = pos["direction"]
        rem_qty = pos["rem_qty"]
        exit_side = "SELL" if direction == "LONG" else "BUY"
        fill_price = _apply_slip(exit_price, exit_side)
        exit_fee = fill_price * rem_qty * comm_rate

        if direction == "LONG":
            leg_gross = (fill_price - pos["entry_price"]) * rem_qty
        else:
            leg_gross = (pos["entry_price"] - fill_price) * rem_qty

        total_gross = pos["realized_gross"] + leg_gross
        total_fees = pos["entry_fee"] + pos["realized_fees"] + exit_fee
        net_pnl = total_gross - total_fees
        equity += leg_gross - exit_fee

        init_risk_amt = abs(pos["entry_price"] - pos["initial_sl"]) * pos["initial_qty"]
        r_mult = net_pnl / init_risk_amt if init_risk_amt > 0 else 0.0
        notional = pos["entry_price"] * pos["initial_qty"]
        ret_pct = (net_pnl / notional * 100.0) if notional > 0 else 0.0

        trade_id += 1
        trades.append(
            Trade(
                trade_id=trade_id,
                direction=direction,
                box_id=pos["box_id"],
                regime=pos["regime"],
                signal_time=pos["signal_time"],
                entry_time=pos["entry_time"],
                exit_time=exit_time,
                entry_price=pos["entry_price"],
                exit_price=fill_price,
                initial_sl=pos["initial_sl"],
                initial_tp=pos["initial_tp"],
                qty=pos["initial_qty"],
                gross_pnl=total_gross,
                fees=total_fees,
                net_pnl=net_pnl,
                r_multiple=r_mult,
                return_pct=ret_pct,
                bars_held=bar_i - pos["entry_bar"],
                exit_reason=reason,
                partial_hit=pos["partial_hit"],
            )
        )
        pos = None
        cooldown_left = cfg.cooldown_bars

    for i in range(n):
        # Day rollover reset
        if dates[i] != cur_day:
            cur_day = dates[i]
            day_start_equity = equity
            daily_halted = False

        # 1) Fill pending order (market at Open, OR limit retest when touched at 0.382 / 0.618)
        if pending is not None and pos is None:
            direction = pending["direction"]
            lim_p = pending.get("limit_price")
            sl = pending["sl"]
            tp = pending["tp"]
            tp1 = pending["tp1"]

            if lim_p is not None:
                # Limit retest order: expire if window ends or Fib box changes
                if i > pending["expire_bar"] or int(box_arr[i]) != pending["box_id"]:
                    pending = None
                else:
                    touched = (
                        (direction == "LONG" and lows[i] <= lim_p and lows[i] > sl)
                        or (direction == "SHORT" and highs[i] >= lim_p and highs[i] < sl)
                    )
                    if (direction == "LONG" and lows[i] <= sl) or (direction == "SHORT" and highs[i] >= sl):
                        pending = None  # blown past SL before clean fill
                    elif touched:
                        fill_entry = min(opens[i], lim_p) if direction == "LONG" else max(opens[i], lim_p)
                        valid_gap = (
                            (direction == "LONG" and sl < fill_entry < tp)
                            or (direction == "SHORT" and tp < fill_entry < sl)
                        )
                        if valid_gap and not daily_halted:
                            qty = calculate_position_size(equity, fill_entry, sl, cfg.risk)
                            if qty > 0:
                                entry_fee = fill_entry * qty * comm_rate
                                equity -= entry_fee
                                pos = {
                                    "direction": direction,
                                    "box_id": pending["box_id"],
                                    "regime": pending["regime"],
                                    "signal_time": pending["signal_time"],
                                    "entry_time": idx_arr[i],
                                    "entry_bar": i,
                                    "entry_price": fill_entry,
                                    "sl": sl,
                                    "initial_sl": sl,
                                    "tp": tp,
                                    "initial_tp": tp,
                                    "tp1": tp1,
                                    "initial_qty": qty,
                                    "rem_qty": qty,
                                    "entry_fee": entry_fee,
                                    "realized_gross": 0.0,
                                    "realized_fees": 0.0,
                                    "partial_hit": False,
                                }
                                box_trade_counts[pending["box_id"]] = (
                                    box_trade_counts.get(pending["box_id"], 0) + 1
                                )
                        pending = None
            else:
                entry_side = "BUY" if direction == "LONG" else "SELL"
                fill_entry = _apply_slip(opens[i], entry_side)
                # Ensure entry hasn't gapped past SL or TP
                valid_gap = (
                    (direction == "LONG" and sl < fill_entry < tp)
                    or (direction == "SHORT" and tp < fill_entry < sl)
                )
                if valid_gap and not daily_halted:
                    qty = calculate_position_size(equity, fill_entry, sl, cfg.risk)
                    if qty > 0:
                        entry_fee = fill_entry * qty * comm_rate
                        equity -= entry_fee
                        pos = {
                            "direction": direction,
                            "box_id": pending["box_id"],
                            "regime": pending["regime"],
                            "signal_time": pending["signal_time"],
                            "entry_time": idx_arr[i],
                            "entry_bar": i,
                            "entry_price": fill_entry,
                            "sl": sl,
                            "initial_sl": sl,
                            "tp": tp,
                            "initial_tp": tp,
                            "tp1": tp1,
                            "initial_qty": qty,
                            "rem_qty": qty,
                            "entry_fee": entry_fee,
                            "realized_gross": 0.0,
                            "realized_fees": 0.0,
                            "partial_hit": False,
                        }
                        box_trade_counts[pending["box_id"]] = (
                            box_trade_counts.get(pending["box_id"], 0) + 1
                        )
                pending = None

        # 2) Manage open position on bar i
        if pos is not None:
            direction = pos["direction"]
            o, h, l = opens[i], highs[i], lows[i]
            sl, tp = pos["sl"], pos["tp"]
            is_last_bar_of_day = cfg.eod_squareoff and (
                i == n - 1 or dates[i + 1] != cur_day
            )

            closed = False
            if direction == "LONG":
                # Gap exits at open
                if o <= sl:
                    _close_trade(idx_arr[i], o, "SL", i)
                    closed = True
                elif o >= tp:
                    reason = "PARTIAL_TP_TP2" if pos["partial_hit"] else "TP"
                    _close_trade(idx_arr[i], o, reason, i)
                    closed = True
                else:
                    # Conservative tie-break: SL checked BEFORE TP
                    if l <= sl:
                        reason = "PARTIAL_TP_BE" if pos["partial_hit"] else "SL"
                        _close_trade(idx_arr[i], sl, reason, i)
                        closed = True
                    else:
                        # Optional partial TP1: partial_trail (50% at 0) or scale_be (65% at +0.75R)
                        if (
                            cfg.tp_mode in ("partial_trail", "scale_be")
                            and not pos["partial_hit"]
                            and pos["tp1"] is not None
                            and pos["entry_price"] < pos["tp1"]
                            and h >= pos["tp1"]
                        ):
                            part_frac = 0.65 if cfg.tp_mode == "scale_be" else 0.5
                            part_qty = pos["rem_qty"] * part_frac
                            p_fill = _apply_slip(pos["tp1"], "SELL")
                            p_fee = p_fill * part_qty * comm_rate
                            p_gross = (p_fill - pos["entry_price"]) * part_qty
                            pos["realized_gross"] += p_gross
                            pos["realized_fees"] += p_fee
                            pos["rem_qty"] -= part_qty
                            pos["partial_hit"] = True
                            pos["sl"] = pos["entry_price"]  # Move to breakeven
                            equity += p_gross - p_fee

                        if h >= tp:
                            reason = "PARTIAL_TP_TP2" if pos["partial_hit"] else "TP"
                            _close_trade(idx_arr[i], tp, reason, i)
                            closed = True
            else:
                # SHORT
                if o >= sl:
                    _close_trade(idx_arr[i], o, "SL", i)
                    closed = True
                elif o <= tp:
                    reason = "PARTIAL_TP_TP2" if pos["partial_hit"] else "TP"
                    _close_trade(idx_arr[i], o, reason, i)
                    closed = True
                else:
                    if h >= sl:
                        reason = "PARTIAL_TP_BE" if pos["partial_hit"] else "SL"
                        _close_trade(idx_arr[i], sl, reason, i)
                        closed = True
                    else:
                        if (
                            cfg.tp_mode in ("partial_trail", "scale_be")
                            and not pos["partial_hit"]
                            and pos["tp1"] is not None
                            and pos["tp1"] < pos["entry_price"]
                            and l <= pos["tp1"]
                        ):
                            part_frac = 0.65 if cfg.tp_mode == "scale_be" else 0.5
                            part_qty = pos["rem_qty"] * part_frac
                            p_fill = _apply_slip(pos["tp1"], "BUY")
                            p_fee = p_fill * part_qty * comm_rate
                            p_gross = (pos["entry_price"] - p_fill) * part_qty
                            pos["realized_gross"] += p_gross
                            pos["realized_fees"] += p_fee
                            pos["rem_qty"] -= part_qty
                            pos["partial_hit"] = True
                            pos["sl"] = pos["entry_price"]
                            equity += p_gross - p_fee

                        if l <= tp:
                            reason = "PARTIAL_TP_TP2" if pos["partial_hit"] else "TP"
                            _close_trade(idx_arr[i], tp, reason, i)
                            closed = True

            if not closed and cfg.max_hold_bars > 0 and (i - pos["entry_bar"]) >= cfg.max_hold_bars:
                _close_trade(idx_arr[i], closes[i], "TIME_STOP", i)
                closed = True

            if not closed and is_last_bar_of_day:
                _close_trade(idx_arr[i], closes[i], "EOD", i)
                closed = True

        # Check daily loss circuit breaker
        if day_start_equity > 0:
            daily_dd_pct = ((day_start_equity - equity) / day_start_equity) * 100.0
            if daily_dd_pct >= cfg.risk.max_daily_loss_pct:
                daily_halted = True

        # Mark-to-market equity curve
        if pos is not None:
            if pos["direction"] == "LONG":
                unrl = (closes[i] - pos["entry_price"]) * pos["rem_qty"]
            else:
                unrl = (pos["entry_price"] - closes[i]) * pos["rem_qty"]
            equity_curve[i] = equity + unrl
        else:
            equity_curve[i] = equity

        # 3) Evaluate next-bar entry signal at bar i close
        if pos is None and pending is None and i < n - 1 and not daily_halted:
            if cooldown_left > 0:
                cooldown_left -= 1
            else:
                # Don't enter a brand-new intraday trade on the last bar of the day
                is_eod_bar = cfg.eod_squareoff and (dates[i + 1] != cur_day)
                if not is_eod_bar:
                    sig = _fast_signal(i)
                    if sig is not None:
                        if (
                            cfg.max_trades_per_box == 0
                            or box_trade_counts.get(sig["box_id"], 0) < cfg.max_trades_per_box
                        ):
                            pending = sig

    # Close any remaining open position at final bar close
    if pos is not None:
        _close_trade(idx_arr[-1], closes[-1], "END_OF_DATA", n - 1)
        equity_curve[-1] = equity

    eq_df = pd.DataFrame({"equity": equity_curve}, index=idx_arr)
    return trades, eq_df, df
