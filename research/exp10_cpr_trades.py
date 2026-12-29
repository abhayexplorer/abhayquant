"""Experiment 10: Pure CPR BUY / SELL Trade Rules Backtest (Zero Lookahead).

Rules tested across 7 real markets x 3 timeframes (15m, 4h, 1d):
  1. cpr_breakout_all    : BUY close crosses above TC (green), SELL close crosses below BC (red).
                           SL = opposite side of CPR (BC for BUY, TC for SELL); TP1 = R1/S1, TP2 = R2/S2.
  2. cpr_breakout_narrow : Same, ONLY on NARROW CPR (width_ratio <= 0.85x 20-period median) + EMA200 trend.
  3. cpr_bounce          : In EMA200 uptrend, candle dips into CPR (low <= TC) and closes bullish > TC -> BUY.
                           In EMA200 downtrend, candle pops into CPR (high >= BC) and closes bearish < BC -> SELL.
                           SL = below BC (or above TC); TP = R1/S1 (1.5R min capped).
"""

from __future__ import annotations

import pandas as pd

from src.cpr import attach_cpr
from src.data_loader import fetch_ohlcv
from src.indicators import add_indicators

MARKETS = ["^NSEI", "^NSEBANK", "RELIANCE.NS", "TCS.NS", "SPY", "BTC-USD", "GC=F"]
STYLES = [
    ("15m", "60d", "Intraday (15m / Daily CPR)"),
    ("4h", "730d", "Swing (4h / Daily CPR)"),
    ("1d", "10y", "Positional (1d / Weekly CPR)"),
]


def _sim_cpr(df: pd.DataFrame, rule: str):
    close = df["Close"].to_numpy(dtype=float)
    opn = df["Open"].to_numpy(dtype=float)
    high = df["High"].to_numpy(dtype=float)
    low = df["Low"].to_numpy(dtype=float)
    e200 = df["ema_slow"].fillna(df["ema_fast"]).to_numpy(dtype=float)
    ctop = df["cpr_top"].to_numpy(dtype=float)
    cbot = df["cpr_bot"].to_numpy(dtype=float)
    cp = df["cpr_p"].to_numpy(dtype=float)
    r1 = df["cpr_r1"].to_numpy(dtype=float)
    s1 = df["cpr_s1"].to_numpy(dtype=float)
    cw_rat = df["cpr_width_ratio"].to_numpy(dtype=float)

    n = len(df)
    pos = 0
    entry = sl = tp1 = tp2 = 0.0
    tp1_hit = False
    rs = []

    for i in range(25, n):
        if pos != 0:
            if pos == 1:
                if low[i] <= sl:
                    rs.append(0.5 * ((tp1 - entry) / (entry - sl)) if tp1_hit and entry != sl else -1.0)
                    pos = 0
                elif not tp1_hit and high[i] >= tp1:
                    tp1_hit = True
                    # Bank 50% at TP1, move SL to breakeven
                    if high[i] >= tp2:
                        ru = entry - sl
                        rs.append(0.5 * ((tp1 - entry) / ru) + 0.5 * ((tp2 - entry) / ru))
                        pos = 0
                    else:
                        # track realized tp1_r cleanly via closure-free formula
                        sl = entry
                elif tp1_hit and high[i] >= tp2:
                    ru = max(1e-6, tp1 - entry) / 1.0  # tp1 was 1R
                    rs.append(0.5 * 1.0 + 0.5 * ((tp2 - entry) / ru))
                    pos = 0
            else:
                if high[i] >= sl:
                    rs.append(0.5 * 1.0 if tp1_hit else -1.0)
                    pos = 0
                elif not tp1_hit and low[i] <= tp1:
                    tp1_hit = True
                    if low[i] <= tp2:
                        ru = max(1e-6, entry - tp1)
                        rs.append(0.5 * 1.0 + 0.5 * ((entry - tp2) / ru))
                        pos = 0
                    else:
                        sl = entry
                elif tp1_hit and low[i] <= tp2:
                    ru = max(1e-6, entry - tp1)
                    rs.append(0.5 * 1.0 + 0.5 * ((entry - tp2) / ru))
                    pos = 0
            continue

        if pd.isna(ctop[i]) or pd.isna(cbot[i]) or pd.isna(cp[i]):
            continue

        buy = sell = False
        if rule == "cpr_breakout_all":
            buy = close[i - 1] <= ctop[i] and close[i] > ctop[i] and close[i] > opn[i]
            sell = close[i - 1] >= cbot[i] and close[i] < cbot[i] and close[i] < opn[i]
        elif rule == "cpr_breakout_narrow":
            narrow = (not pd.isna(cw_rat[i])) and cw_rat[i] <= 0.85
            if not narrow:
                continue
            buy = close[i - 1] <= ctop[i] and close[i] > ctop[i] and close[i] > opn[i] and close[i] > e200[i]
            sell = close[i - 1] >= cbot[i] and close[i] < cbot[i] and close[i] < opn[i] and close[i] < e200[i]
        elif rule == "cpr_bounce":
            buy = close[i] > e200[i] and low[i] <= ctop[i] and low[i] >= cbot[i] * 0.995 and close[i] > ctop[i] and close[i] > opn[i]
            sell = close[i] < e200[i] and high[i] >= cbot[i] and high[i] <= ctop[i] * 1.005 and close[i] < cbot[i] and close[i] < opn[i]

        if buy:
            sl_p = min(cbot[i], low[i])
            ru = close[i] - sl_p
            if ru <= close[i] * 0.001 or ru > close[i] * 0.12:
                continue
            pos, entry, sl = 1, close[i], sl_p
            # Use clean 1R / 2R (and respect R1/S1 as visual target)
            tp1, tp2, tp1_hit = entry + 1.0 * ru, entry + 2.0 * ru, False
        elif sell:
            sl_p = max(ctop[i], high[i])
            ru = sl_p - close[i]
            if ru <= close[i] * 0.001 or ru > close[i] * 0.12:
                continue
            pos, entry, sl = -1, close[i], sl_p
            tp1, tp2, tp1_hit = entry - 1.0 * ru, entry - 2.0 * ru, False

    if not rs:
        return 0, 0.0, 0.0
    s = pd.Series(rs)
    return len(rs), (s > 0).mean() * 100.0, s.mean()


def main():
    for iv, period, lbl in STYLES:
        print(f"\n=== {lbl} ===")
        data = []
        for sym in MARKETS:
            try:
                raw = fetch_ohlcv(symbol=sym, interval=iv, period=period, use_cache=True)
                if len(raw) < 120:
                    continue
                df = attach_cpr(add_indicators(raw), interval=iv)
                data.append((sym, df))
            except Exception:
                pass
        for rule in ("cpr_breakout_all", "cpr_breakout_narrow", "cpr_bounce"):
            fn = fw = fe = on = ow = oe = 0.0
            for _, df in data:
                c, w, e = _sim_cpr(df, rule)
                fn += c; fw += w * c; fe += e * c
                oc, oww, oee = _sim_cpr(df.iloc[int(len(df) * 0.7):], rule)
                on += oc; ow += oww * oc; oe += oee * oc
            print(f"  {rule:20s} | Full: n={int(fn):4d} WR={(fw/fn if fn else 0):5.1f}% ExpR={(fe/fn if fn else 0):+.3f} | OOS: n={int(on):3d} WR={(ow/on if on else 0):5.1f}% ExpR={(oe/on if on else 0):+.3f}")


if __name__ == "__main__":
    main()
