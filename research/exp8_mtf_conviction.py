"""Experiment 8: Multi-Timeframe Low-Loss Conviction Strategy Study.

Tests strictly causal HTF->LTF strategies across ALL 10 global markets:
  - Weekly -> Daily (Positional MTF)
  - Daily  -> 4-Hour (Swing MTF)
  - Daily  -> 1-Hour (Fast Swing MTF)

Evaluates FULL history AND unseen 30% Out-of-Sample, plus Max Drawdown,
Max Losing Streak, % Profitable Years, and % Markets Profitable.
"""

from __future__ import annotations

from pathlib import Path
import pandas as pd
import yaml

from src.data_loader import fetch_ohlcv
from src.mtf_engine import MTFConfig, build_mtf_dataframe, run_mtf_backtest

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "research" / "outputs"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    yc = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    markets = yc["markets"]

    tf_pairs = [
        ("W_to_D", "1d", "10y", "W"),
        ("D_to_4h", "4h", "730d", "D"),
        ("D_to_1h", "1h", "730d", "D"),
    ]

    variants = [
        ("01_single_tf_base",         dict(htf_mode="none",         tp_mode="scale_be",    allow_short=False)),
        ("02_mtf_ema50_both",         dict(htf_mode="ema50",        tp_mode="scale_be",    allow_short=True)),
        ("03_mtf_ema50_long",         dict(htf_mode="ema50",        tp_mode="scale_be",    allow_short=False)),
        ("04_mtf_ema50_trail_both",   dict(htf_mode="ema50",        tp_mode="scale_trail", allow_short=True)),
        ("05_mtf_ema50_trail_long",   dict(htf_mode="ema50",        tp_mode="scale_trail", allow_short=False)),
        ("06_mtf_stack_trail_long",   dict(htf_mode="ema20_50",     tp_mode="scale_trail", allow_short=False)),
        ("07_mtf_stack_rr1_long",     dict(htf_mode="ema20_50",     tp_mode="rr_1",        allow_short=False)),
        ("08_mtf_stack_rr2_long",     dict(htf_mode="ema20_50",     tp_mode="rr_2",        allow_short=False)),
        ("09_mtf_stack_rr3_long",     dict(htf_mode="ema20_50",     tp_mode="rr_3",        allow_short=False)),
        ("10_mtf_stack_adx_trail_L",  dict(htf_mode="ema20_50_adx", tp_mode="scale_trail", allow_short=False, use_ltf_adx=True, ltf_adx_min=18.0)),
        ("11_mtf_conviction_safe_L",  dict(htf_mode="ema20_50",     tp_mode="scale_trail", allow_short=False, max_trades_per_box=1, high_vol_risk_mult=0.5, max_gap_pct=2.5, risk_per_trade_pct=0.75)),
        ("12_mtf_conviction_both",    dict(htf_mode="ema20_50",     tp_mode="scale_trail", allow_short=True,  max_trades_per_box=1, high_vol_risk_mult=0.5, max_gap_pct=2.5, risk_per_trade_pct=0.75)),
        ("13_mtf_retest_trail_L",     dict(htf_mode="ema20_50",     tp_mode="scale_trail", allow_short=False, entry_mode="retest_limit", retest_wait_bars=6)),
        ("14_mtf_retest_rr1_L",       dict(htf_mode="ema50",        tp_mode="rr_1",        allow_short=False, entry_mode="retest_limit", retest_wait_bars=6)),
    ]

    rows = []
    oos_rows = []

    for pair_name, iv, period, htf_rule in tf_pairs:
        for m in markets:
            sym = m["symbol"]
            cprof = yc["costs"][m["cost_profile"]]
            comm, slip = float(cprof["commission_bps"]), float(cprof["slippage_bps"])
            try:
                raw = fetch_ohlcv(sym, iv, period, use_cache=True)
            except Exception:
                continue
            if len(raw) < 120:
                continue

            prep = build_mtf_dataframe(raw, htf_rule=htf_rule)
            split = int(len(raw) * 0.7)
            prep_is = build_mtf_dataframe(raw.iloc[:split], htf_rule=htf_rule)
            prep_oos = build_mtf_dataframe(raw.iloc[split:], htf_rule=htf_rule)

            for vname, ov in variants:
                cfg = MTFConfig(
                    name=vname,
                    htf_rule=htf_rule,
                    commission_bps=comm,
                    slippage_bps=slip,
                    **ov,
                )
                _, _, st = run_mtf_backtest(prep, cfg)
                _, _, sti = run_mtf_backtest(prep_is, cfg)
                _, _, sto = run_mtf_backtest(prep_oos, cfg)
                rows.append({"pair": pair_name, "symbol": sym, "variant": vname, **st})
                oos_rows.append(
                    {
                        "pair": pair_name, "symbol": sym, "variant": vname,
                        "is_pf": sti["pf"], "is_wr": sti["wr"], "is_ret": sti["net_ret"],
                        "oos_trades": sto["trades"], "oos_pf": sto["pf"], "oos_wr": sto["wr"],
                        "oos_ret": sto["net_ret"], "oos_dd": sto["max_dd"],
                    }
                )

    df = pd.DataFrame(rows)
    odf = pd.DataFrame(oos_rows)
    df.to_csv(OUT_DIR / "exp8_mtf_full.csv", index=False)
    odf.to_csv(OUT_DIR / "exp8_mtf_oos.csv", index=False)

    pd.set_option("display.max_columns", 20)
    pd.set_option("display.width", 165)

    for pair_name in ("W_to_D", "D_to_4h", "D_to_1h"):
        sub = df[df["pair"] == pair_name]
        osub = odf[odf["pair"] == pair_name]
        g = sub.groupby("variant").agg(
            tr=("trades", "median"),
            wr=("wr", "median"),
            pf=("pf", "median"),
            exp_r=("exp_r", "median"),
            ret=("net_ret", "median"),
            dd=("max_dd", "median"),
            streak=("max_loss_streak", "median"),
            yr_prof=("prof_years_pct", "median"),
            mkt_prof=("net_ret", lambda x: (x > 0).mean() * 100.0),
        ).join(
            osub.groupby("variant").agg(
                oos_wr=("oos_wr", "median"),
                oos_pf=("oos_pf", "median"),
                oos_ret=("oos_ret", "median"),
                oos_dd=("oos_dd", "median"),
                oos_prof=("oos_ret", lambda x: (x > 0).mean() * 100.0),
            )
        ).round(2).sort_values(["oos_pf", "pf"], ascending=False)
        print(f"\n==================== {pair_name} (SORTED BY UNSEEN OOS PROFIT FACTOR) ====================")
        print(g.to_string())


if __name__ == "__main__":
    main()
