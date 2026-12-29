"""Experiment 6: Validate the top discovery (`fib_outer` + `rr_2`/`rr_3`/`ext_618`)
across ALL 10 markets x ALL 6 styles with regime & Out-of-Sample checks.
Also tests `prev_period` anchors and checks the actual leverage/sizing reality.
"""

from __future__ import annotations

from pathlib import Path
import pandas as pd
import yaml

from src.backtester import StrategyConfig, prepare_dataframe, run_backtest
from src.data_loader import fetch_ohlcv
from src.fib_engine import AnchorConfig
from src.metrics import compute_metrics
from src.risk import RiskConfig

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "research" / "outputs"


def main() -> None:
    yc = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    init_cap = float(yc["account"]["initial_capital"])
    risk_cfg = RiskConfig(initial_capital=init_cap, risk_per_trade_pct=1.0, max_position_leverage=1.0)

    presets = [
        ("baseline_opp_next", dict(sl_mode="opposite_zone", tp_mode="next_level")),
        ("fib_outer_rr2", dict(sl_mode="fib_outer", tp_mode="rr_2")),
        ("fib_outer_rr3", dict(sl_mode="fib_outer", tp_mode="rr_3")),
        ("fib_outer_rr3_trend", dict(sl_mode="fib_outer", tp_mode="rr_3", use_trend_filter=True)),
        ("fib_outer_rr3_trend_adx", dict(sl_mode="fib_outer", tp_mode="rr_3", use_trend_filter=True, use_adx_filter=True, adx_min=20.0)),
        ("fib_outer_rr3_long_trend", dict(sl_mode="fib_outer", tp_mode="rr_3", use_trend_filter=True, allow_short=False)),
        ("fib_outer_rr3_max1box", dict(sl_mode="fib_outer", tp_mode="rr_3", max_trades_per_box=1)),
        ("fib_outer_rr3_trend_1box", dict(sl_mode="fib_outer", tp_mode="rr_3", use_trend_filter=True, max_trades_per_box=1)),
        ("opp_rr3_trend_1box", dict(sl_mode="opposite_zone", tp_mode="rr_3", use_trend_filter=True, max_trades_per_box=1)),
        ("opp_ext618_trend_1box", dict(sl_mode="opposite_zone", tp_mode="ext_618", use_trend_filter=True, max_trades_per_box=1)),
    ]

    rows = []
    oos_rows = []
    for m in yc["markets"]:
        sym, grp = m["symbol"], m["group"]
        c = yc["costs"][m["cost_profile"]]
        comm, slip = float(c["commission_bps"]), float(c["slippage_bps"])
        for style_name, sc in yc["styles"].items():
            # Use prev_period or swing_pivot L=5
            df = fetch_ohlcv(sym, sc["interval"], sc["period"], use_cache=True)
            ann = int(sc["annual_bars"])
            is_intraday = style_name.startswith("intraday")

            # Use prev_day/prev_week/swing_L5 for anchor comparison
            anchor_opts = [("swing_L5", AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5))]
            if style_name == "intraday_15m":
                anchor_opts.append(("prev_day", AnchorConfig(method="prev_period", period_freq="D")))
            elif style_name == "swing_4h":
                anchor_opts.append(("prev_week", AnchorConfig(method="prev_period", period_freq="W")))

            for aname, acfg in anchor_opts:
                prep = prepare_dataframe(
                    df, StrategyConfig(anchor=acfg, commission_bps=comm, slippage_bps=slip, risk=risk_cfg)
                )
                for pname, ov in presets:
                    cfg = StrategyConfig(
                        anchor=acfg,
                        eod_squareoff=is_intraday,
                        commission_bps=comm,
                        slippage_bps=slip,
                        risk=risk_cfg,
                        **ov,
                    )
                    trades, eq, _ = run_backtest(prep, cfg, prepared=True)
                    st = compute_metrics(trades, eq, df, init_cap, ann)
                    rows.append({"symbol": sym, "group": grp, "style": style_name, "anchor": aname, "preset": pname, **st})

                    if pname in ("baseline_opp_next", "fib_outer_rr3", "fib_outer_rr3_trend_1box", "fib_outer_rr3_long_trend"):
                        split = int(len(df) * 0.7)
                        if split > 60 and len(df) - split > 40:
                            is_t, is_e, _ = run_backtest(df.iloc[:split], cfg)
                            oos_t, oos_e, _ = run_backtest(df.iloc[split:], cfg)
                            ist = compute_metrics(is_t, is_e, df.iloc[:split], init_cap, ann)
                            ost = compute_metrics(oos_t, oos_e, df.iloc[split:], init_cap, ann)
                            oos_rows.append(
                                {
                                    "symbol": sym, "style": style_name, "anchor": aname, "preset": pname,
                                    "is_trades": ist["trades"], "is_pf": ist["profit_factor"], "is_ret": ist["net_return_pct"],
                                    "oos_trades": ost["trades"], "oos_pf": ost["profit_factor"], "oos_ret": ost["net_return_pct"],
                                }
                            )

    res = pd.DataFrame(rows)
    res.to_csv(OUT_DIR / "exp6_winning_variants.csv", index=False)
    oos = pd.DataFrame(oos_rows)
    oos.to_csv(OUT_DIR / "exp6_oos_check.csv", index=False)

    pd.set_option("display.max_columns", 20)
    pd.set_option("display.width", 140)
    print("=== EXP 6: OVERALL MEDIAN BY PRESET (swing_L5, ALL MARKETS & STYLES) ===")
    s = res[res["anchor"] == "swing_L5"].groupby("preset").agg(
        med_trades=("trades", "median"),
        med_wr=("win_rate_pct", "median"),
        med_pf=("profit_factor", "median"),
        med_exp_r=("expectancy_r", "median"),
        med_ret=("net_return_pct", "median"),
        med_dd=("max_dd_pct", "median"),
        pct_prof=("net_return_pct", lambda x: round((x > 0).mean() * 100, 1)),
    ).round(2).sort_values("med_pf", ascending=False)
    print(s)

    print("\n=== EXP 6: BY STYLE FOR TOP PRESETS (swing_L5) ===")
    top_p = ["baseline_opp_next", "fib_outer_rr3", "fib_outer_rr3_trend_1box", "fib_outer_rr3_long_trend"]
    s2 = res[(res["anchor"] == "swing_L5") & (res["preset"].isin(top_p))].groupby(["style", "preset"]).agg(
        med_trades=("trades", "median"),
        med_wr=("win_rate_pct", "median"),
        med_pf=("profit_factor", "median"),
        med_ret=("net_return_pct", "median"),
        pct_prof=("net_return_pct", lambda x: round((x > 0).mean() * 100, 1)),
    ).round(2)
    print(s2)

    print("\n=== EXP 6: PREV_DAY (15m) & PREV_WEEK (4h) CHECK ===")
    s3 = res[(res["anchor"].isin(["prev_day", "prev_week"])) & (res["preset"].isin(top_p))].groupby(["style", "anchor", "preset"]).agg(
        med_trades=("trades", "median"),
        med_wr=("win_rate_pct", "median"),
        med_pf=("profit_factor", "median"),
        med_ret=("net_return_pct", "median"),
        pct_prof=("net_return_pct", lambda x: round((x > 0).mean() * 100, 1)),
    ).round(2)
    print(s3)

    print("\n=== EXP 6: OUT-OF-SAMPLE (70/30) CHECK (swing_L5) ===")
    o = oos[oos["anchor"] == "swing_L5"].groupby(["style", "preset"]).agg(
        med_is_pf=("is_pf", "median"),
        med_oos_pf=("oos_pf", "median"),
        med_oos_ret=("oos_ret", "median"),
        oos_pct_prof=("oos_ret", lambda x: round((x > 0).mean() * 100, 1)),
    ).round(2)
    print(o)


if __name__ == "__main__":
    main()
