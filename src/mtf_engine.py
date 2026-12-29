"""Leak-free Multi-Timeframe (MTF) Fibonacci Strategy Engine.

Strictly causal HTF alignment guarantee:
  - Resample LTF OHLCV to HTF ('W' for Weekly, 'D' for Daily) using completed bars.
  - Shift ALL HTF indicators forward by 1 completed HTF bar (`shift(1)`) BEFORE
    mapping onto LTF bars (`merge_asof` backward / `reindex` ffill).
  - Therefore, a Daily candle on Wednesday only sees the *prior Friday's*
    completed Weekly EMA/RSI/ADX — ZERO future leakage, 100% reproducible live!
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

from src.fib_engine import AnchorConfig, attach_fib_levels
from src.indicators import add_indicators, adx_dmi, ema, rsi


@dataclass(frozen=True)
class MTFConfig:
    name: str = "mtf_conviction"
    htf_rule: str = "W"            # "W" (Weekly->Daily) or "D" (Daily->4h/1h)
    pivot_left: int = 5
    pivot_right: int = 5
    entry_mode: str = "close_cross"  # close_cross | retest_limit
    retest_wait_bars: int = 6
    allow_short: bool = False
    # HTF filter rules
    htf_mode: str = "ema50"        # none | ema50 | ema20_50 | ema200 | ema20_50_adx
    htf_adx_min: float = 18.0
    # LTF filters
    use_ltf_ema200: bool = True
    use_ltf_adx: bool = False
    ltf_adx_min: float = 18.0
    use_ltf_rsi: bool = True
    rsi_long_max: float = 68.0
    rsi_short_min: float = 32.0
    min_body_ratio: float = 0.0
    max_gap_pct: float = 0.0       # e.g. 2.5 skips huge overnight gap-up chases
    max_trades_per_box: int = 0
    # SL / TP / Trailing runner
    sl_mode: str = "fib_outer"     # fib_outer | opposite_zone
    tp_mode: str = "scale_trail"   # scale_be | scale_trail | rr_1 | rr_2 | rr_3
    tp1_r: float = 0.75
    tp1_frac: float = 0.65
    tp2_r: float = 1.5
    trail_ema_period: int = 20
    # Risk management & volatility scaling
    initial_capital: float = 100_000.0
    risk_per_trade_pct: float = 0.75
    high_vol_risk_mult: float = 1.0  # e.g. 0.5 halves risk in high-volatility regime
    max_position_leverage: float = 1.0
    commission_bps: float = 3.0
    slippage_bps: float = 2.0


def build_mtf_dataframe(
    ltf_df: pd.DataFrame,
    htf_rule: str = "W",
    pivot_left: int = 5,
    pivot_right: int = 5,
) -> pd.DataFrame:
    """Attach LTF indicators, leak-free Fib levels, and strictly shifted HTF context."""
    df = add_indicators(ltf_df)
    df["ltf_ema20"] = ema(df["Close"], 20)
    df["gap_pct"] = ((df["Open"] - df["Close"].shift(1)).abs() / df["Close"].shift(1).replace(0, np.nan)) * 100.0
    df = attach_fib_levels(df, AnchorConfig(method="swing_pivot", pivot_left=pivot_left, pivot_right=pivot_right))

    # Build completed HTF bars (supports 1h, D, W, ME Monthly, QE Quarterly)
    rule_map = {"1h": "1h", "D": "D", "W": "W-FRI", "ME": "ME", "M": "ME", "QE": "QE", "Q": "QE"}
    res_rule = rule_map.get(htf_rule, "D")
    htf = ltf_df.resample(res_rule, label="right", closed="right").agg(
        {"Open": "first", "High": "max", "Low": "min", "Close": "last", "Volume": "sum"}
    ).dropna(subset=["Open", "High", "Low", "Close"])

    # Compute HTF indicators on completed bars, then SHIFT BY 1 FULL BAR (zero lookahead!)
    htf_close = htf["Close"]
    htf_ema20 = ema(htf_close, 20)
    htf_ema50 = ema(htf_close, 50)
    htf_ema200 = ema(htf_close, 200)
    htf_rsi = rsi(htf_close, 14)
    htf_dmi = adx_dmi(htf, 14)

    htf_feat = pd.DataFrame(
        {
            "htf_close": htf_close.shift(1),
            "htf_ema20": htf_ema20.shift(1),
            "htf_ema50": htf_ema50.shift(1),
            "htf_ema200": htf_ema200.shift(1),
            "htf_rsi": htf_rsi.shift(1),
            "htf_adx": htf_dmi["adx"].shift(1),
            "htf_plus_di": htf_dmi["plus_di"].shift(1),
            "htf_minus_di": htf_dmi["minus_di"].shift(1),
        },
        index=htf.index,
    )

    # Strict backward merge_asof so each LTF bar ONLY sees the latest ALREADY-CLOSED HTF bar
    left = df.reset_index()
    ts_col = left.columns[0]
    right = htf_feat.reset_index()
    r_col = right.columns[0]
    left[ts_col] = pd.to_datetime(left[ts_col])
    right[r_col] = pd.to_datetime(right[r_col])

    merged = pd.merge_asof(
        left.sort_values(ts_col),
        right.sort_values(r_col),
        left_on=ts_col,
        right_on=r_col,
        direction="backward",
    )
    if r_col != ts_col and r_col in merged.columns:
        merged = merged.drop(columns=[r_col])
    merged = merged.set_index(ts_col)
    merged.index.name = "Datetime"
    return merged


def run_mtf_backtest(
    prepared_df: pd.DataFrame,
    cfg: MTFConfig,
) -> Tuple[List[dict], pd.DataFrame, dict]:
    """Fast, strictly causal bar-by-bar backtester with HTF confluence & EMA20 runner trail."""
    df = prepared_df
    n = len(df)
    if n < 30:
        return [], pd.DataFrame({"equity": [cfg.initial_capital]}), {"trades": 0}

    comm = cfg.commission_bps / 10_000.0
    slip = cfg.slippage_bps / 10_000.0

    o = df["Open"].to_numpy(float)
    h = df["High"].to_numpy(float)
    l = df["Low"].to_numpy(float)
    c = df["Close"].to_numpy(float)
    f0 = df["fib_0"].to_numpy(float)
    f382 = df["fib_382"].to_numpy(float)
    f618 = df["fib_618"].to_numpy(float)
    f1 = df["fib_1"].to_numpy(float)
    box = df["fib_box_id"].to_numpy(int)

    ltf_e20 = df["ltf_ema20"].to_numpy(float)
    ltf_e200 = df["ema_slow"].to_numpy(float)
    ltf_e50 = df["ema_fast"].to_numpy(float)
    ltf_rsi = df["rsi"].to_numpy(float)
    ltf_adx = df["adx"].to_numpy(float)
    ltf_br = df["body_ratio"].to_numpy(float)
    ltf_gap = df["gap_pct"].to_numpy(float)
    is_hv = df["is_high_vol"].to_numpy(bool)

    hc = df["htf_close"].to_numpy(float)
    he20 = df["htf_ema20"].to_numpy(float)
    he50 = df["htf_ema50"].to_numpy(float)
    he200 = df["htf_ema200"].to_numpy(float)
    hadx = df["htf_adx"].to_numpy(float)
    hpdi = df["htf_plus_di"].to_numpy(float)
    hmdi = df["htf_minus_di"].to_numpy(float)
    idx_arr = df.index

    equity = float(cfg.initial_capital)
    eq_curve = np.empty(n, dtype=float)
    eq_curve[0] = equity
    trades: List[dict] = []
    box_counts: Dict[int, int] = {}

    pos: Optional[dict] = None
    pending_mkt: Optional[dict] = None
    pending_lim: Optional[dict] = None

    def _htf_ok(i: int, direction: str) -> bool:
        if cfg.htf_mode == "none":
            return True
        if not np.isfinite(hc[i]):
            return False
        if cfg.htf_mode == "ema50":
            ref = he50[i] if np.isfinite(he50[i]) else he20[i]
            if not np.isfinite(ref):
                return False
            return (direction == "LONG" and hc[i] > ref) or (direction == "SHORT" and hc[i] < ref)
        if cfg.htf_mode == "ema20_50":
            if not (np.isfinite(he20[i]) and np.isfinite(he50[i])):
                return np.isfinite(he20[i]) and ((direction == "LONG" and hc[i] > he20[i]) or (direction == "SHORT" and hc[i] < he20[i]))
            return (direction == "LONG" and hc[i] > he20[i] > he50[i]) or (direction == "SHORT" and hc[i] < he20[i] < he50[i])
        if cfg.htf_mode == "ema200":
            ref = he200[i] if np.isfinite(he200[i]) else he50[i]
            if not np.isfinite(ref):
                return False
            return (direction == "LONG" and hc[i] > ref) or (direction == "SHORT" and hc[i] < ref)
        if cfg.htf_mode == "ema20_50_adx":
            if not (np.isfinite(he20[i]) and np.isfinite(he50[i]) and np.isfinite(hadx[i])):
                return False
            if hadx[i] < cfg.htf_adx_min:
                return False
            return (
                (direction == "LONG" and hc[i] > he20[i] > he50[i] and hpdi[i] >= hmdi[i])
                or (direction == "SHORT" and hc[i] < he20[i] < he50[i] and hmdi[i] > hpdi[i])
            )
        return True

    def _open_pos(i: int, direction: str, fill_p: float, sl: float, tp1: float, tp2: float, bid: int, is_lim: bool, risk_mult: float) -> None:
        nonlocal pos, equity
        ep = fill_p if is_lim else (fill_p * (1 + slip) if direction == "LONG" else fill_p * (1 - slip))
        if (direction == "LONG" and not (sl < ep < tp1)) or (direction == "SHORT" and not (tp1 < ep < sl)):
            return
        dist = abs(ep - sl)
        if dist <= 0 or equity <= 0:
            return
        eff_risk_pct = cfg.risk_per_trade_pct * risk_mult
        qty = min((equity * (eff_risk_pct / 100.0)) / dist, (equity * cfg.max_position_leverage) / ep)
        if qty <= 0:
            return
        efee = ep * qty * comm
        equity -= efee
        pos = {
            "dir": direction, "ep": ep, "sl": sl, "init_sl": sl, "tp1": tp1, "tp2": tp2,
            "qty": qty, "rem_qty": qty, "efee": efee, "real_g": 0.0, "real_f": 0.0,
            "scaled": False, "entry_i": i, "entry_time": idx_arr[i], "bid": bid,
        }
        box_counts[bid] = box_counts.get(bid, 0) + 1

    def _close_pos(i: int, exit_p: float, reason: str) -> None:
        nonlocal pos, equity
        d = pos["dir"]
        rq = pos["rem_qty"]
        fp = exit_p * (1 - slip) if d == "LONG" else exit_p * (1 + slip)
        xfee = fp * rq * comm
        lg = (fp - pos["ep"]) * rq if d == "LONG" else (pos["ep"] - fp) * rq
        tot_g = pos["real_g"] + lg
        tot_f = pos["efee"] + pos["real_f"] + xfee
        net = tot_g - tot_f
        equity += lg - xfee
        init_r = abs(pos["ep"] - pos["init_sl"]) * pos["qty"]
        trades.append(
            {
                "dir": d,
                "entry_time": pos["entry_time"],
                "exit_time": idx_arr[i],
                "entry": pos["ep"],
                "exit": fp,
                "sl": pos["init_sl"],
                "qty": pos["qty"],
                "net_pnl": net,
                "r_mult": net / init_r if init_r > 0 else 0.0,
                "bars": i - pos["entry_i"],
                "reason": reason,
                "year": int(pd.Timestamp(idx_arr[i]).year),
            }
        )
        pos = None

    for i in range(1, n):
        # 1) Market fill at Open
        if pending_mkt is not None and pos is None:
            _open_pos(i, pending_mkt["dir"], o[i], pending_mkt["sl"], pending_mkt["tp1"], pending_mkt["tp2"], pending_mkt["bid"], False, pending_mkt["rm"])
            pending_mkt = None

        # 2) Limit retest fill
        if pending_lim is not None and pos is None:
            p = pending_lim
            if i > p["exp"] or int(box[i]) != p["bid"]:
                pending_lim = None
            elif p["dir"] == "LONG" and l[i] <= p["lim"]:
                if l[i] <= p["sl"]:
                    pending_lim = None
                else:
                    _open_pos(i, "LONG", min(o[i], p["lim"]), p["sl"], p["tp1"], p["tp2"], p["bid"], True, p["rm"])
                    pending_lim = None
            elif p["dir"] == "SHORT" and h[i] >= p["lim"]:
                if h[i] >= p["sl"]:
                    pending_lim = None
                else:
                    _open_pos(i, "SHORT", max(o[i], p["lim"]), p["sl"], p["tp1"], p["tp2"], p["bid"], True, p["rm"])
                    pending_lim = None

        # 3) Manage open position (conservative SL before TP!)
        if pos is not None:
            d = pos["dir"]
            ep = pos["ep"]
            sl = pos["sl"]
            tp1 = pos["tp1"]
            tp2 = pos["tp2"]

            if d == "LONG":
                if o[i] <= sl:
                    _close_pos(i, o[i], "BE_TRAIL" if pos["scaled"] else "SL")
                elif cfg.tp_mode != "scale_trail" and o[i] >= tp2:
                    _close_pos(i, o[i], "TP2")
                elif l[i] <= sl:
                    _close_pos(i, sl, "BE_TRAIL" if pos["scaled"] else "SL")
                else:
                    if cfg.tp_mode in ("scale_be", "scale_trail") and not pos["scaled"] and h[i] >= tp1:
                        pq = pos["rem_qty"] * cfg.tp1_frac
                        pf = tp1 * (1 - slip)
                        pfee = pf * pq * comm
                        pg = (pf - ep) * pq
                        pos["real_g"] += pg
                        pos["real_f"] += pfee
                        pos["rem_qty"] -= pq
                        pos["scaled"] = True
                        pos["sl"] = ep  # lock breakeven!
                        equity += pg - pfee
                    if cfg.tp_mode == "scale_trail" and pos["scaled"]:
                        # Trail runner strictly on prior closed EMA(20) (zero lookahead!)
                        if np.isfinite(ltf_e20[i - 1]) and c[i] < ltf_e20[i - 1]:
                            _close_pos(i, c[i], "EMA20_TRAIL")
                        elif h[i] >= tp2 and cfg.tp2_r >= 5.0:
                            _close_pos(i, tp2, "TP2_CAP")
                    elif h[i] >= tp2:
                        _close_pos(i, tp2, "TP2")
            else:
                if o[i] >= sl:
                    _close_pos(i, o[i], "BE_TRAIL" if pos["scaled"] else "SL")
                elif cfg.tp_mode != "scale_trail" and o[i] <= tp2:
                    _close_pos(i, o[i], "TP2")
                elif h[i] >= sl:
                    _close_pos(i, sl, "BE_TRAIL" if pos["scaled"] else "SL")
                else:
                    if cfg.tp_mode in ("scale_be", "scale_trail") and not pos["scaled"] and l[i] <= tp1:
                        pq = pos["rem_qty"] * cfg.tp1_frac
                        pf = tp1 * (1 + slip)
                        pfee = pf * pq * comm
                        pg = (ep - pf) * pq
                        pos["real_g"] += pg
                        pos["real_f"] += pfee
                        pos["rem_qty"] -= pq
                        pos["scaled"] = True
                        pos["sl"] = ep
                        equity += pg - pfee
                    if cfg.tp_mode == "scale_trail" and pos["scaled"]:
                        if np.isfinite(ltf_e20[i - 1]) and c[i] > ltf_e20[i - 1]:
                            _close_pos(i, c[i], "EMA20_TRAIL")
                        elif l[i] <= tp2 and cfg.tp2_r >= 5.0:
                            _close_pos(i, tp2, "TP2_CAP")
                    elif l[i] <= tp2:
                        _close_pos(i, tp2, "TP2")

        # Mark-to-market equity
        if pos is not None:
            unrl = (c[i] - pos["ep"]) * pos["rem_qty"] if pos["dir"] == "LONG" else (pos["ep"] - c[i]) * pos["rem_qty"]
            eq_curve[i] = equity + unrl
        else:
            eq_curve[i] = equity

        # 4) Signal generation
        if pos is not None or pending_mkt is not None or pending_lim is not None or i >= n - 1:
            continue
        bid = int(box[i])
        if bid < 0 or not (np.isfinite(f382[i]) and np.isfinite(f618[i])):
            continue
        if cfg.max_trades_per_box > 0 and box_counts.get(bid, 0) >= cfg.max_trades_per_box:
            continue

        sig_dir: Optional[str] = None
        lim_p: Optional[float] = None
        if c[i - 1] <= f382[i] and c[i] > f382[i] and c[i] > o[i]:
            sig_dir = "LONG"
            lim_p = f382[i]
        elif cfg.allow_short and c[i - 1] >= f618[i] and c[i] < f618[i] and c[i] < o[i]:
            sig_dir = "SHORT"
            lim_p = f618[i]

        if sig_dir is None:
            continue
        if not _htf_ok(i, sig_dir):
            continue
        if cfg.use_ltf_ema200:
            eref = ltf_e200[i] if np.isfinite(ltf_e200[i]) else ltf_e50[i]
            if not np.isfinite(eref):
                continue
            if (sig_dir == "LONG" and c[i] < eref) or (sig_dir == "SHORT" and c[i] > eref):
                continue
        if cfg.use_ltf_adx and (not np.isfinite(ltf_adx[i]) or ltf_adx[i] < cfg.ltf_adx_min):
            continue
        if cfg.use_ltf_rsi and np.isfinite(ltf_rsi[i]):
            if sig_dir == "LONG" and ltf_rsi[i] > cfg.rsi_long_max:
                continue
            if sig_dir == "SHORT" and ltf_rsi[i] < cfg.rsi_short_min:
                continue
        if cfg.min_body_ratio > 0 and (not np.isfinite(ltf_br[i]) or ltf_br[i] < cfg.min_body_ratio):
            continue
        if cfg.max_gap_pct > 0 and np.isfinite(ltf_gap[i]) and ltf_gap[i] > cfg.max_gap_pct:
            continue

        ref = lim_p if (cfg.entry_mode == "retest_limit" and lim_p is not None) else c[i]
        if sig_dir == "LONG":
            sl = f1[i] if cfg.sl_mode == "fib_outer" else f618[i]
            risk = ref - sl
            if risk <= 0:
                continue
            if cfg.tp_mode == "rr_1":
                tp1, tp2 = ref + risk, ref + risk
            elif cfg.tp_mode == "rr_2":
                tp1, tp2 = ref + 2 * risk, ref + 2 * risk
            elif cfg.tp_mode == "rr_3":
                tp1, tp2 = ref + 3 * risk, ref + 3 * risk
            elif cfg.tp_mode == "scale_trail":
                tp1, tp2 = ref + cfg.tp1_r * risk, ref + 6.0 * risk
            else:
                tp1, tp2 = ref + cfg.tp1_r * risk, ref + cfg.tp2_r * risk
            if c[i] >= tp1 and cfg.entry_mode != "retest_limit":
                continue
        else:
            sl = f0[i] if cfg.sl_mode == "fib_outer" else f382[i]
            risk = sl - ref
            if risk <= 0:
                continue
            if cfg.tp_mode == "rr_1":
                tp1, tp2 = ref - risk, ref - risk
            elif cfg.tp_mode == "rr_2":
                tp1, tp2 = ref - 2 * risk, ref - 2 * risk
            elif cfg.tp_mode == "rr_3":
                tp1, tp2 = ref - 3 * risk, ref - 3 * risk
            elif cfg.tp_mode == "scale_trail":
                tp1, tp2 = ref - cfg.tp1_r * risk, ref - 6.0 * risk
            else:
                tp1, tp2 = ref - cfg.tp1_r * risk, ref - cfg.tp2_r * risk
            if c[i] <= tp1 and cfg.entry_mode != "retest_limit":
                continue

        rm = cfg.high_vol_risk_mult if is_hv[i] else 1.0
        if cfg.entry_mode == "retest_limit" and lim_p is not None:
            if (sig_dir == "LONG" and c[i] > lim_p and sl < lim_p < tp1) or (
                sig_dir == "SHORT" and c[i] < lim_p and tp1 < lim_p < sl
            ):
                pending_lim = {"dir": sig_dir, "lim": lim_p, "sl": sl, "tp1": tp1, "tp2": tp2, "bid": bid, "exp": i + cfg.retest_wait_bars, "rm": rm}
        else:
            pending_mkt = {"dir": sig_dir, "sl": sl, "tp1": tp1, "tp2": tp2, "bid": bid, "rm": rm}

    if pos is not None:
        _close_pos(n - 1, c[-1], "END")
        eq_curve[-1] = equity

    eq_df = pd.DataFrame({"equity": eq_curve}, index=idx_arr)
    summary = summarize_mtf(trades, eq_df, cfg.initial_capital)
    return trades, eq_df, summary


def summarize_mtf(trades: List[dict], eq_df: pd.DataFrame, initial_capital: float) -> dict:
    eq = eq_df["equity"].to_numpy(float)
    final = float(eq[-1]) if len(eq) else initial_capital
    rmax = np.maximum.accumulate(eq)
    dd = np.where(rmax > 0, (rmax - eq) / rmax * 100.0, 0.0)
    max_dd = float(np.max(dd)) if len(dd) else 0.0
    net_ret = (final - initial_capital) / initial_capital * 100.0

    if not trades:
        return {
            "trades": 0, "wr": 0.0, "pf": 0.0, "exp_r": 0.0,
            "net_ret": 0.0, "max_dd": round(max_dd, 2), "max_loss_streak": 0,
            "prof_years_pct": 0.0, "worst_year_pnl": 0.0, "avg_win_r": 0.0, "avg_loss_r": 0.0,
        }

    pnls = np.array([t["net_pnl"] for t in trades], float)
    rs = np.array([t["r_mult"] for t in trades], float)
    wins = pnls > 0
    losses = ~wins
    gw = float(pnls[wins].sum()) if wins.any() else 0.0
    gl = float(abs(pnls[losses].sum())) if losses.any() else 0.0
    pf = (gw / gl) if gl > 0 else (99.0 if gw > 0 else 0.0)

    streak, cur = 0, 0
    for isl in losses:
        if isl:
            cur += 1
            streak = max(streak, cur)
        else:
            cur = 0

    by_yr: Dict[int, float] = {}
    for t in trades:
        by_yr[t["year"]] = by_yr.get(t["year"], 0.0) + t["net_pnl"]
    prof_yrs = sum(1 for v in by_yr.values() if v > 0) / max(len(by_yr), 1) * 100.0
    worst_yr = min(by_yr.values()) if by_yr else 0.0

    return {
        "trades": len(trades),
        "wr": round(float(wins.mean() * 100.0), 1),
        "pf": round(min(pf, 99.0), 2),
        "exp_r": round(float(rs.mean()), 3),
        "net_ret": round(net_ret, 2),
        "max_dd": round(max_dd, 2),
        "max_loss_streak": int(streak),
        "prof_years_pct": round(prof_yrs, 1),
        "worst_year_pnl": round(worst_yr, 0),
        "avg_win_r": round(float(rs[wins].mean()), 2) if wins.any() else 0.0,
        "avg_loss_r": round(float(rs[losses].mean()), 2) if losses.any() else 0.0,
    }
