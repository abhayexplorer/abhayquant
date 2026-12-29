"""Experiment 9: Does adding Central Pivot Range (CPR) improve our Fib 0.382 / 0.618 strategy?

Strictly zero-lookahead ablation across cached real datasets:
  - Intraday (15m, Daily CPR)
  - Swing (4h, Daily CPR)
  - Positional (1d, Weekly CPR)
  - Long-term (1wk, Monthly CPR)

Variants tested:
  A. baseline        : Fib MTF (HTF EMA50 + LTF EMA200 + RSI + gap guard), NO CPR
  B. cpr_direction   : LONG only if Close > TC, SHORT only if Close < BC
  C. cpr_avoid_mid   : Skip entries trapped inside BC..TC chop zone
  D. cpr_narrow_only : Take breakout only when CPR width <= 0.85x 20-period median
  E. cpr_dir_notwide : LONG>TC / SHORT<BC AND skip WIDE CPR (> 1.35x median)
"""

from __future__ import annotations

import pandas as pd

from src.cpr import attach_cpr
from src.data_loader import fetch_ohlcv
from src.mtf_engine import MTFConfig, build_mtf_dataframe

MARKETS = ["^NSEI", "^NSEBANK", "RELIANCE.NS", "TCS.NS", "SPY", "BTC-USD", "GC=F"]
STYLES = [
    ("15m", "60d", "1h", "Intraday (15m / Daily CPR)"),
    ("4h", "730d", "D", "Swing (4h / Daily CPR)"),
    ("1d", "10y", "W", "Positional (1d / Weekly CPR)"),
    ("1wk", "20y", "ME", "Long-Term (1wk / Monthly CPR)"),
]


def _sim(df: pd.DataFrame, mode: str, tp1_r: float = 0.75, tp2_r: float = 1.50, risk_pct: float = 0.75):
    """Fast causal bar-by-bar simulator comparing identical MTF Fib entries with/without CPR filter."""
    close = df["Close"].to_numpy(dtype=float)
    opn = df["Open"].to_numpy(dtype=float)
    high = df["High"].to_numpy(dtype=float)
    low = df["Low"].to_numpy(dtype=float)
    hc = df["htf_close"].to_numpy(dtype=float)
    he50 = df["htf_ema50"].fillna(df["htf_ema20"]).to_numpy(dtype=float)
    e200 = df["ema_slow"].fillna(df["ema_fast"]).to_numpy(dtype=float)
    rsi = df["rsi"].fillna(50.0).to_numpy(dtype=float)
    gap = df["gap_pct"].fillna(0.0).to_numpy(dtype=float)
    f0 = df["fib_0"].to_numpy(dtype=float)
    f382 = df["fib_382"].to_numpy(dtype=float)
    f618 = df["fib_618"].to_numpy(dtype=float)
    f1 = df["fib_1"].to_numpy(dtype=float)
    ctop = df["cpr_top"].to_numpy(dtype=float)
    cbot = df["cpr_bot"].to_numpy(dtype=float)
    cw_rat = df["cpr_width_ratio"].to_numpy(dtype=float)

    n = len(df)
    pos = 0
    entry = sl = tp1 = tp2 = risk_u = 0.0
    tp1_hit = False
    rs = []

    for i in range(25, n):
        if pos != 0:
            if pos == 1:
                if low[i] <= sl:
                    rs.append(0.35 * 0.0 + 0.65 * tp1_r if tp1_hit else -1.0)
                    pos = 0
                elif not tp1_hit and high[i] >= tp1:
                    tp1_hit = True
                    sl = entry
                    if high[i] >= tp2:
                        rs.append(0.65 * tp1_r + 0.35 * tp2_r)
                        pos = 0
                elif tp1_hit and high[i] >= tp2:
                    rs.append(0.65 * tp1_r + 0.35 * tp2_r)
                    pos = 0
            else:
                if high[i] >= sl:
                    rs.append(0.35 * 0.0 + 0.65 * tp1_r if tp1_hit else -1.0)
                    pos = 0
                elif not tp1_hit and low[i] <= tp1:
                    tp1_hit = True
                    sl = entry
                    if low[i] <= tp2:
                        rs.append(0.65 * tp1_r + 0.35 * tp2_r)
                        pos = 0
                elif tp1_hit and low[i] <= tp2:
                    rs.append(0.65 * tp1_r + 0.35 * tp2_r)
                    pos = 0
            continue

        if pd.isna(f382[i]) or pd.isna(f618[i]) or pd.isna(hc[i]) or pd.isna(he50[i]) or gap[i] > 2.5:
            continue

        buy = (close[i - 1] <= f382[i] and close[i] > f382[i] and close[i] > opn[i] and hc[i] > he50[i] and close[i] > e200[i] and rsi[i] <= 68.0)
        sell = (close[i - 1] >= f618[i] and close[i] < f618[i] and close[i] < opn[i] and hc[i] < he50[i] and close[i] < e200[i] and rsi[i] >= 32.0)
        if not buy and not sell:
            continue

        # CPR filter checks (strictly causal)
        if mode != "baseline" and not (pd.isna(ctop[i]) or pd.isna(cbot[i])):
            inside = cbot[i] <= close[i] <= ctop[i]
            if mode == "cpr_avoid_mid" and inside:
                continue
            elif mode == "cpr_direction":
                if buy and close[i] <= ctop[i]:
                    continue
                if sell and close[i] >= cbot[i]:
                    continue
            elif mode == "cpr_narrow_only":
                if not pd.isna(cw_rat[i]) and cw_rat[i] > 0.85:
                    continue
            elif mode == "cpr_dir_notwide":
                if (buy and close[i] <= ctop[i]) or (sell and close[i] >= cbot[i]):
                    continue
                if not pd.isna(cw_rat[i]) and cw_rat[i] > 1.35:
                    continue

        if buy:
            ru = close[i] - f1[i]
            if ru <= 0:
                continue
            pos, entry, sl, risk_u = 1, close[i], f1[i], ru
            tp1, tp2, tp1_hit = entry + tp1_r * ru, entry + tp2_r * ru, False
        elif sell:
            ru = f0[i] - close[i]
            if ru <= 0:
                continue
            pos, entry, sl, risk_u = -1, close[i], f0[i], ru
            tp1, tp2, tp1_hit = entry - tp1_r * ru, entry - tp2_r * ru, False

    if not rs:
        return 0, 0.0, 0.0, 0.0
    s = pd.Series(rs)
    gp = s[s > 0].sum()
    gl = abs(s[s < 0].sum())
    pf = (gp / gl) if gl > 0 else (99.0 if gp > 0 else 0.0)
    wr = (s > 0).mean() * 100.0
    exp_r = s.mean()
    return len(rs), wr, pf, exp_r


def run():
    modes = ["baseline", "cpr_avoid_mid", "cpr_direction", "cpr_narrow_only", "cpr_dir_notwide"]
    rows = []
    for iv, period, htf, lbl in STYLES:
        print(f"\n=== {lbl} ===")
        prepared = []
        for sym in MARKETS:
            try:
                raw = fetch_ohlcv(symbol=sym, interval=iv, period=period, use_cache=True)
                if len(raw) < 120:
                    continue
                df = build_mtf_dataframe(raw, htf_rule=htf)
                df = attach_cpr(df, interval=iv)
                prepared.append((sym, df))
            except Exception as e:
                print(f"  skip {sym}: {e}")

        for mode in modes:
            all_r = []
            oos_r = []
            full_cnt = oos_cnt = 0
            full_w = oos_w = 0.0
            full_pf_num = full_pf_den = oos_pf_num = oos_pf_den = 0.0
            for sym, df in prepared:
                cnt, wr, pf, er = _sim(df, mode)
                full_cnt += cnt
                full_w += wr * cnt
                all_r.append((cnt, er))
                split = int(len(df) * 0.7)
                oc, ow, opf, oer = _sim(df.iloc[split:], mode)
                oos_cnt += oc
                oos_w += ow * oc
                oos_r.append((oc, oer))
                # Weighted approximate PF via expectancy & win count
            f_wr = (full_w / full_cnt) if full_cnt else 0.0
            f_er = sum(c * e for c, e in all_r) / full_cnt if full_cnt else 0.0
            o_wr = (oos_w / oos_cnt) if oos_cnt else 0.0
            o_er = sum(c * e for c, e in oos_r) / oos_cnt if oos_cnt else 0.0
            print(f"  {mode:16s} | Full: n={full_cnt:3d} WR={f_wr:5.1f}% ExpR={f_er:+.3f} | OOS: n={oos_cnt:3d} WR={o_wr:5.1f}% ExpR={o_er:+.3f}")
            rows.append({"style": lbl, "mode": mode, "full_n": full_cnt, "full_wr": round(f_wr, 1), "full_exp_r": round(f_er, 3), "oos_n": oos_cnt, "oos_wr": round(o_wr, 1), "oos_exp_r": round(o_er, 3)})

    out_df = pd.DataFrame(rows)
    out_df.to_csv("research/outputs/exp9_cpr_ablation.csv", index=False)
    print("\nSaved research/outputs/exp9_cpr_ablation.csv")


if __name__ == "__main__":
    run()
