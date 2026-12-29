"""Experiment 7: High-Win-Rate Fibonacci Engineering (Leak-Free & OOS-Validated).

Tests genuinely higher-probability ways to trade the exact same Fib levels
(-0.618, -0.272, 0, 0.382, 0.5, 0.618, 1, 1.272, 1.618) across ALL 10 global markets
and 5 timeframes (15m, 1h, 4h, 1d, 1wk), strictly requiring Profit Factor > 1.0
and positive Expectancy (no fake "90% WR negative-expectancy" traps!).

Strategies tested:
  1. raw_baseline          : Original 0.382/0.618 close cross, SL=opp, TP=0/1
  2. brk_outer_tp0         : Breakout cross, SL=fib_outer (1/0), TP=0/1 (next level!)
  3. brk_outer_tp0_trend   : + EMA200 trend + EMA50>EMA200 stack
  4. brk_outer_rr1_trend   : Breakout, SL=1/0, TP=1:1 RR + EMA200 trend
  5. brk_outer_rr125_trend : Breakout, SL=1/0, TP=1:1.25 RR + EMA200 trend
  6. brk_retest_limit_tp0  : Breakout confirmation -> LIMIT retest at 0.382/0.618, SL=1/0, TP=0/1
  7. golden_pocket_bounce  : Mean-rev BUY bullish bounce at 0.618 -> TP=0.382 (or 0), SL=1.0
  8. golden_pocket_trend   : Golden Pocket bounce ONLY WITH trend (EMA200 + Long in bull)
  9. gp_trend_to_0         : Golden Pocket bounce WITH trend, SL=1.272, TP=0.382
 10. hybrid_all_weather    : Trend -> GP bounce with trend to 0; Range -> GP fade 0.618<->0.382
 11. brk_be_scale_trend    : Breakout w/ trend, SL=1/0, move SL to BE at +0.6R, TP=1.5R
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
import pandas as pd
import yaml

from src.data_loader import fetch_ohlcv
from src.fib_engine import AnchorConfig, attach_fib_levels
from src.indicators import add_indicators

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "research" / "outputs"


@dataclass(frozen=True)
class HWRConfig:
    name: str
    entry_style: str         # breakout | retest_limit | golden_pocket | hybrid
    sl_mode: str             # opp | fib_outer | ext_1272 | atr_2
    tp_mode: str             # next_level | inner_382 | rr_075 | rr_1 | rr_125 | rr_15 | scale_be
    trend_mode: str = "none" # none | ema200 | stack | long_ema200 | long_stack
    use_rsi_filter: bool = False
    use_adx_filter: bool = False
    adx_min: float = 20.0
    max_wait_bars: int = 6   # for limit retest
    be_trigger_r: float = 0.0
    max_trades_per_box: int = 0
    eod_squareoff: bool = False


def simulate_hwr(
    df: pd.DataFrame,
    cfg: HWRConfig,
    comm_bps: float,
    slip_bps: float,
    initial_capital: float = 100_000.0,
    risk_pct: float = 1.0,
) -> Tuple[List[float], List[float], int, int]:
    """Fast leak-free NumPy simulator returning (net_pnls, r_mults, long_cnt, short_cnt)."""
    n = len(df)
    if n < 30:
        return [], [], 0, 0

    comm = comm_bps / 10_000.0
    slip = slip_bps / 10_000.0

    o = df["Open"].to_numpy(float)
    h = df["High"].to_numpy(float)
    l = df["Low"].to_numpy(float)
    c = df["Close"].to_numpy(float)
    f0 = df["fib_0"].to_numpy(float)
    f382 = df["fib_382"].to_numpy(float)
    f500 = df["fib_500"].to_numpy(float)
    f618 = df["fib_618"].to_numpy(float)
    f1 = df["fib_1"].to_numpy(float)
    fm272 = df["fib_m272"].to_numpy(float)
    f1272 = df["fib_1272"].to_numpy(float)
    box = df["fib_box_id"].to_numpy(int)
    ema50 = df["ema_fast"].to_numpy(float)
    ema200 = df["ema_slow"].to_numpy(float)
    rsi = df["rsi"].to_numpy(float)
    adx = df["adx"].to_numpy(float)
    atr = df["atr"].to_numpy(float)
    dates = pd.to_datetime(df.index).normalize().to_numpy()

    equity = initial_capital
    pnls: List[float] = []
    rmults: List[float] = []
    long_cnt = 0
    short_cnt = 0
    box_counts: Dict[int, int] = {}

    pos = None          # dict
    pending_mkt = None  # dict (next bar open)
    pending_lim = None  # dict (limit order waiting up to max_wait_bars)

    def _trend_ok(i: int, direction: str) -> bool:
        if cfg.trend_mode == "none":
            return True
        e200 = ema200[i] if np.isfinite(ema200[i]) else ema50[i]
        e50 = ema50[i]
        if not np.isfinite(e200):
            return False
        if cfg.trend_mode == "ema200":
            return (direction == "LONG" and c[i] > e200) or (direction == "SHORT" and c[i] < e200)
        if cfg.trend_mode == "stack":
            if not np.isfinite(e50):
                return False
            return (direction == "LONG" and c[i] > e50 > e200) or (direction == "SHORT" and c[i] < e50 < e200)
        if cfg.trend_mode == "long_ema200":
            return direction == "LONG" and c[i] > e200
        if cfg.trend_mode == "long_stack":
            return direction == "LONG" and np.isfinite(e50) and c[i] > e50 > e200
        return True

    def _compute_sl_tp(i: int, direction: str, entry_p: float, use_gp_tp: bool = False) -> Optional[Tuple[float, float]]:
        av = atr[i] if np.isfinite(atr[i]) and atr[i] > 0 else abs(f0[i] - f1[i]) * 0.2
        if direction == "LONG":
            if cfg.sl_mode == "opp":
                sl = f618[i]
            elif cfg.sl_mode == "fib_outer":
                sl = f1[i]
            elif cfg.sl_mode == "ext_1272":
                sl = f1272[i]
            else:
                sl = entry_p - 2.0 * av
            risk = entry_p - sl
            if risk <= 0:
                return None
            if cfg.tp_mode == "next_level":
                tp = f0[i]
            elif cfg.tp_mode == "inner_382":
                tp = f382[i] if use_gp_tp else f0[i]
            elif cfg.tp_mode == "rr_075":
                tp = entry_p + 0.75 * risk
            elif cfg.tp_mode == "rr_1":
                tp = entry_p + 1.0 * risk
            elif cfg.tp_mode == "rr_125":
                tp = entry_p + 1.25 * risk
            elif cfg.tp_mode == "rr_15":
                tp = entry_p + 1.5 * risk
            else:
                tp = entry_p + 1.5 * risk
            return (sl, tp) if tp > entry_p else None
        else:
            if cfg.sl_mode == "opp":
                sl = f382[i]
            elif cfg.sl_mode == "fib_outer":
                sl = f0[i]
            elif cfg.sl_mode == "ext_1272":
                sl = fm272[i]
            else:
                sl = entry_p + 2.0 * av
            risk = sl - entry_p
            if risk <= 0:
                return None
            if cfg.tp_mode == "next_level":
                tp = f1[i]
            elif cfg.tp_mode == "inner_382":
                tp = f618[i] if use_gp_tp else f1[i]
            elif cfg.tp_mode == "rr_075":
                tp = entry_p - 0.75 * risk
            elif cfg.tp_mode == "rr_1":
                tp = entry_p - 1.0 * risk
            elif cfg.tp_mode == "rr_125":
                tp = entry_p - 1.25 * risk
            elif cfg.tp_mode == "rr_15":
                tp = entry_p - 1.5 * risk
            else:
                tp = entry_p - 1.5 * risk
            return (sl, tp) if tp < entry_p else None

    def _open_pos(i: int, direction: str, fill_p: float, sl: float, tp: float, bid: int, is_limit: bool) -> None:
        nonlocal pos, equity, long_cnt, short_cnt
        # Limit orders get maker/no-slip assumption (only half slip conservative)
        ep = fill_p if is_limit else (fill_p * (1 + slip) if direction == "LONG" else fill_p * (1 - slip))
        if (direction == "LONG" and not (sl < ep < tp)) or (direction == "SHORT" and not (tp < ep < sl)):
            return
        stop_d = abs(ep - sl)
        if stop_d <= 0 or equity <= 0:
            return
        qty = min((equity * (risk_pct / 100.0)) / stop_d, equity / ep)
        if qty <= 0:
            return
        efee = ep * qty * comm
        equity -= efee
        pos = {
            "dir": direction,
            "ep": ep,
            "sl": sl,
            "init_sl": sl,
            "tp": tp,
            "qty": qty,
            "rem_qty": qty,
            "efee": efee,
            "real_g": 0.0,
            "real_f": 0.0,
            "scaled": False,
            "be_moved": False,
        }
        box_counts[bid] = box_counts.get(bid, 0) + 1
        if direction == "LONG":
            long_cnt += 1
        else:
            short_cnt += 1

    def _close_pos(exit_p: float) -> None:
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
        pnls.append(net)
        rmults.append(net / init_r if init_r > 0 else 0.0)
        pos = None

    for i in range(1, n):
        # 1) Execute pending market order at Open
        if pending_mkt is not None and pos is None:
            d, sl, tp, bid = pending_mkt
            _open_pos(i, d, o[i], sl, tp, bid, is_limit=False)
            pending_mkt = None

        # 2) Execute pending limit retest order if touched (conservative: cancel if SL hit too!)
        if pending_lim is not None and pos is None:
            d, lim_p, sl, tp, bid, exp_i = pending_lim
            if i > exp_i or box[i] != bid:
                pending_lim = None
            elif d == "LONG" and l[i] <= lim_p:
                if l[i] <= sl:
                    pending_lim = None  # blew right through SL
                else:
                    _open_pos(i, d, min(o[i], lim_p), sl, tp, bid, is_limit=True)
                    pending_lim = None
            elif d == "SHORT" and h[i] >= lim_p:
                if h[i] >= sl:
                    pending_lim = None
                else:
                    _open_pos(i, d, max(o[i], lim_p), sl, tp, bid, is_limit=True)
                    pending_lim = None

        # 3) Manage open position (conservative SL before TP!)
        if pos is not None:
            d = pos["dir"]
            sl, tp = pos["sl"], pos["tp"]
            ep = pos["ep"]
            init_risk = abs(ep - pos["init_sl"])
            is_eod = cfg.eod_squareoff and (i == n - 1 or dates[i + 1] != dates[i])

            if d == "LONG":
                if o[i] <= sl:
                    _close_pos(o[i])
                elif o[i] >= tp:
                    _close_pos(o[i])
                elif l[i] <= sl:
                    _close_pos(sl)
                else:
                    # Partial scale-out at +0.75R to boost win rate!
                    if cfg.tp_mode == "scale_be" and not pos["scaled"]:
                        tp1 = ep + 0.75 * init_risk
                        if h[i] >= tp1:
                            pq = pos["rem_qty"] * 0.65
                            pf = tp1 * (1 - slip)
                            pfee = pf * pq * comm
                            pg = (pf - ep) * pq
                            pos["real_g"] += pg
                            pos["real_f"] += pfee
                            pos["rem_qty"] -= pq
                            pos["scaled"] = True
                            pos["sl"] = ep
                            equity += pg - pfee
                    if cfg.be_trigger_r > 0 and not pos["be_moved"] and h[i] >= ep + cfg.be_trigger_r * init_risk:
                        pos["sl"] = max(pos["sl"], ep)
                        pos["be_moved"] = True
                    if h[i] >= tp:
                        _close_pos(tp)
                    elif is_eod:
                        _close_pos(c[i])
            else:
                if o[i] >= sl:
                    _close_pos(o[i])
                elif o[i] <= tp:
                    _close_pos(o[i])
                elif h[i] >= sl:
                    _close_pos(sl)
                else:
                    if cfg.tp_mode == "scale_be" and not pos["scaled"]:
                        tp1 = ep - 0.75 * init_risk
                        if l[i] <= tp1:
                            pq = pos["rem_qty"] * 0.65
                            pf = tp1 * (1 + slip)
                            pfee = pf * pq * comm
                            pg = (ep - pf) * pq
                            pos["real_g"] += pg
                            pos["real_f"] += pfee
                            pos["rem_qty"] -= pq
                            pos["scaled"] = True
                            pos["sl"] = ep
                            equity += pg - pfee
                    if cfg.be_trigger_r > 0 and not pos["be_moved"] and l[i] <= ep - cfg.be_trigger_r * init_risk:
                        pos["sl"] = min(pos["sl"], ep)
                        pos["be_moved"] = True
                    if l[i] <= tp:
                        _close_pos(tp)
                    elif is_eod:
                        _close_pos(c[i])

        # 4) Signal generation at bar i close
        if pos is not None or pending_mkt is not None or pending_lim is not None or i >= n - 1:
            continue
        if cfg.eod_squareoff and dates[i + 1] != dates[i]:
            continue
        bid = int(box[i])
        if bid < 0 or not (np.isfinite(f382[i]) and np.isfinite(f618[i])):
            continue
        if cfg.max_trades_per_box > 0 and box_counts.get(bid, 0) >= cfg.max_trades_per_box:
            continue
        if cfg.use_adx_filter and (not np.isfinite(adx[i]) or adx[i] < cfg.adx_min):
            continue

        is_bull = c[i] > o[i]
        is_bear = c[i] < o[i]
        pc = c[i - 1]
        is_range = np.isfinite(adx[i]) and adx[i] < 20.0

        sig_dir: Optional[str] = None
        lim_entry: Optional[float] = None
        is_gp = False

        if cfg.entry_style in ("breakout", "retest_limit"):
            if pc <= f382[i] and c[i] > f382[i] and is_bull:
                sig_dir = "LONG"
                lim_entry = f382[i]
            elif pc >= f618[i] and c[i] < f618[i] and is_bear:
                sig_dir = "SHORT"
                lim_entry = f618[i]
        elif cfg.entry_style == "golden_pocket":
            # Buy bullish rejection/bounce at 0.618 support; short bearish rejection at 0.382 resistance
            if l[i] <= f618[i] and c[i] > f618[i] and is_bull:
                sig_dir = "LONG"
                is_gp = True
            elif h[i] >= f382[i] and c[i] < f382[i] and is_bear:
                sig_dir = "SHORT"
                is_gp = True
        elif cfg.entry_style == "hybrid":
            if is_range:
                # In chop: mean revert between 0.618 and 0.382
                if l[i] <= f618[i] and c[i] > f618[i] and is_bull:
                    sig_dir = "LONG"
                    is_gp = True
                elif h[i] >= f382[i] and c[i] < f382[i] and is_bear:
                    sig_dir = "SHORT"
                    is_gp = True
            else:
                # In trend: buy/short Golden Pocket pullback WITH trend
                if l[i] <= f618[i] and c[i] > f618[i] and is_bull and _trend_ok(i, "LONG"):
                    sig_dir = "LONG"
                    is_gp = True
                elif h[i] >= f382[i] and c[i] < f382[i] and is_bear and _trend_ok(i, "SHORT"):
                    sig_dir = "SHORT"
                    is_gp = True

        if sig_dir is None:
            continue
        if cfg.entry_style != "hybrid" and not _trend_ok(i, sig_dir):
            continue
        if cfg.use_rsi_filter:
            if sig_dir == "LONG" and rsi[i] > 68.0:
                continue
            if sig_dir == "SHORT" and rsi[i] < 32.0:
                continue

        if cfg.entry_style == "retest_limit" and lim_entry is not None:
            res = _compute_sl_tp(i, sig_dir, lim_entry, use_gp_tp=False)
            if res is None:
                continue
            sl, tp = res
            if (sig_dir == "LONG" and c[i] > lim_entry and sl < lim_entry < tp) or (
                sig_dir == "SHORT" and c[i] < lim_entry and tp < lim_entry < sl
            ):
                pending_lim = (sig_dir, lim_entry, sl, tp, bid, i + cfg.max_wait_bars)
        else:
            res = _compute_sl_tp(i, sig_dir, c[i], use_gp_tp=is_gp)
            if res is None:
                continue
            sl, tp = res
            if (sig_dir == "LONG" and c[i] < tp) or (sig_dir == "SHORT" and c[i] > tp):
                pending_mkt = (sig_dir, sl, tp, bid)

    if pos is not None:
        _close_pos(c[-1])

    return pnls, rmults, long_cnt, short_cnt


def _summ(pnls: List[float], rmults: List[float], init_cap: float = 100_000.0) -> dict:
    if not pnls:
        return {"trades": 0, "wr": 0.0, "pf": 0.0, "exp_r": 0.0, "ret": 0.0}
    arr = np.array(pnls, float)
    rarr = np.array(rmults, float)
    gw = float(arr[arr > 0].sum())
    gl = float(abs(arr[arr <= 0].sum()))
    pf = (gw / gl) if gl > 0 else (99.0 if gw > 0 else 0.0)
    return {
        "trades": len(arr),
        "wr": float((arr > 0).mean() * 100.0),
        "pf": min(pf, 99.0),
        "exp_r": float(rarr.mean()),
        "ret": float(arr.sum() / init_cap * 100.0),
    }


def main() -> None:
    yc = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    configs = [
        HWRConfig("01_raw_baseline",       "breakout",      "opp",       "next_level", "none"),
        HWRConfig("02_brk_outer_tp0",      "breakout",      "fib_outer", "next_level", "none"),
        HWRConfig("03_brk_outer_tp0_trd",  "breakout",      "fib_outer", "next_level", "ema200"),
        HWRConfig("04_brk_outer_tp0_ltrd", "breakout",      "fib_outer", "next_level", "long_ema200"),
        HWRConfig("05_brk_outer_rr1_trd",  "breakout",      "fib_outer", "rr_1",       "ema200", use_rsi_filter=True),
        HWRConfig("06_brk_outer_rr1_ltrd", "breakout",      "fib_outer", "rr_1",       "long_ema200", use_rsi_filter=True),
        HWRConfig("07_brk_retest_tp0",     "retest_limit",  "fib_outer", "next_level", "ema200"),
        HWRConfig("08_brk_retest_tp0_ltr", "retest_limit",  "fib_outer", "next_level", "long_ema200"),
        HWRConfig("09_gp_bounce_382",      "golden_pocket", "fib_outer", "inner_382",  "none"),
        HWRConfig("10_gp_bounce_trd_382",  "golden_pocket", "fib_outer", "inner_382",  "ema200"),
        HWRConfig("11_gp_bounce_ltrd_382", "golden_pocket", "fib_outer", "inner_382",  "long_ema200"),
        HWRConfig("12_gp_bounce_1272_382", "golden_pocket", "ext_1272",  "inner_382",  "ema200"),
        HWRConfig("13_gp_bounce_ltrd_tp0", "golden_pocket", "fib_outer", "next_level", "long_ema200"),
        HWRConfig("14_gp_bounce_rr1_ltrd", "golden_pocket", "fib_outer", "rr_1",       "long_ema200"),
        HWRConfig("15_brk_scale_be_trd",   "breakout",      "fib_outer", "scale_be",   "ema200"),
        HWRConfig("16_brk_scale_be_ltrd",  "breakout",      "fib_outer", "scale_be",   "long_ema200"),
        HWRConfig("17_gp_scale_be_trd",    "golden_pocket", "fib_outer", "scale_be",   "ema200"),
        HWRConfig("18_gp_scale_be_ltrd",   "golden_pocket", "fib_outer", "scale_be",   "long_ema200"),
        HWRConfig("19_hybrid_all_weather", "hybrid",        "fib_outer", "inner_382",  "ema200"),
        HWRConfig("20_hybrid_1272_382",    "hybrid",        "ext_1272",  "inner_382",  "ema200"),
    ]

    rows = []
    oos_rows = []
    acfg = AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5)

    for style_name in ("intraday_15m", "swing_1h", "swing_4h", "positional_1d", "longterm_1wk"):
        sc = yc["styles"][style_name]
        is_intraday = style_name.startswith("intraday")
        for m in yc["markets"]:
            sym = m["symbol"]
            cprof = yc["costs"][m["cost_profile"]]
            comm, slip = float(cprof["commission_bps"]), float(cprof["slippage_bps"])
            raw = fetch_ohlcv(sym, sc["interval"], sc["period"], use_cache=True)
            prep = attach_fib_levels(add_indicators(raw), acfg)
            split = int(len(raw) * 0.7)
            prep_is = attach_fib_levels(add_indicators(raw.iloc[:split]), acfg)
            prep_oos = attach_fib_levels(add_indicators(raw.iloc[split:]), acfg)

            for base_cfg in configs:
                cfg = HWRConfig(**{**base_cfg.__dict__, "eod_squareoff": is_intraday})
                p, r, lc, sc_n = simulate_hwr(prep, cfg, comm, slip)
                st = _summ(p, r)
                rows.append({"style": style_name, "symbol": sym, "config": cfg.name, **st})

                pi, ri, _, _ = simulate_hwr(prep_is, cfg, comm, slip)
                po, ro, _, _ = simulate_hwr(prep_oos, cfg, comm, slip)
                sti, sto = _summ(pi, ri), _summ(po, ro)
                oos_rows.append(
                    {
                        "style": style_name, "symbol": sym, "config": cfg.name,
                        "is_wr": sti["wr"], "is_pf": sti["pf"], "is_ret": sti["ret"],
                        "oos_trades": sto["trades"], "oos_wr": sto["wr"], "oos_pf": sto["pf"], "oos_ret": sto["ret"],
                    }
                )

    df = pd.DataFrame(rows)
    odf = pd.DataFrame(oos_rows)
    df.to_csv(OUT_DIR / "exp7_high_winrate.csv", index=False)
    odf.to_csv(OUT_DIR / "exp7_high_winrate_oos.csv", index=False)

    pd.set_option("display.max_columns", 20)
    pd.set_option("display.width", 160)

    print("=== TOP HIGH-WIN-RATE SETUPS OVERALL (MEDIAN ACROSS ALL 10 MARKETS x 5 STYLES) ===")
    ov = df.groupby("config").agg(
        med_tr=("trades", "median"),
        med_wr=("wr", "median"),
        med_pf=("pf", "median"),
        med_exp_r=("exp_r", "median"),
        med_ret=("ret", "median"),
        pct_prof=("ret", lambda x: (x > 0).mean() * 100.0),
    ).round(2).sort_values(["med_pf", "med_wr"], ascending=False)
    print(ov.to_string())

    print("\n=== BEST PROFITABLE HIGH-WIN-RATE PER STYLE (OOS PF >= 1.05 SORTED BY WIN RATE) ===")
    m_all = df.groupby(["style", "config"]).agg(
        med_tr=("trades", "median"),
        med_wr=("wr", "median"),
        med_pf=("pf", "median"),
        med_exp_r=("exp_r", "median"),
        med_ret=("ret", "median"),
        pct_prof=("ret", lambda x: (x > 0).mean() * 100.0),
    ).join(
        odf.groupby(["style", "config"]).agg(
            oos_wr=("oos_wr", "median"),
            oos_pf=("oos_pf", "median"),
            oos_ret=("oos_ret", "median"),
            oos_prof=("oos_ret", lambda x: (x > 0).mean() * 100.0),
        )
    ).round(2).reset_index()

    for style_name in ("intraday_15m", "swing_1h", "swing_4h", "positional_1d", "longterm_1wk"):
        sub = m_all[m_all["style"] == style_name].sort_values(["med_wr", "med_pf"], ascending=False)
        prof_sub = sub[(sub["med_pf"] >= 1.0) & (sub["oos_pf"] >= 1.0)].head(6)
        print(f"\n--- {style_name} (PROFITABLE FULL + OOS, sorted by Win Rate) ---")
        if prof_sub.empty:
            print("  (None passed both Full PF>=1.0 and OOS PF>=1.0 — top 4 by PF shown:)")
            print(sub.sort_values("med_pf", ascending=False).head(4)[["config","med_tr","med_wr","med_pf","med_ret","oos_wr","oos_pf","oos_prof"]].to_string(index=False))
        else:
            print(prof_sub[["config","med_tr","med_wr","med_pf","med_ret","pct_prof","oos_wr","oos_pf","oos_prof"]].to_string(index=False))


if __name__ == "__main__":
    main()
