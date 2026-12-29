"""Comprehensive Fibonacci 0.382 / 0.618 Multi-Market Research Suite.

Runs 5 structured experiments across:
  - Markets: India (NIFTY, BankNIFTY, Reliance, TCS), US (SPY, QQQ),
             Crypto (BTC-USD, ETH-USD), Gold (GC=F), Forex (EURUSD=X)
  - Styles:  Intraday (5m, 15m), Swing (1h, 4h), Positional (1d), Long-Term (1wk)
  - Anchors: swing_pivot, prev_period, opening_range, impulse_candle
  - Exits:   5 SL modes x 6 TP modes (incl. partial TP1 + breakeven trail)
  - Filters: Trend (EMA200), ADX, Volume, Candle Body, Min Box Size, Box Limit
  - Validation: Regime breakdown + 70/30 In-Sample / Out-of-Sample split

Run:
    python -m research.run_research
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yaml

from src.backtester import StrategyConfig, prepare_dataframe, run_backtest
from src.data_loader import fetch_ohlcv
from src.fib_engine import AnchorConfig
from src.metrics import compute_metrics, regime_breakdown
from src.risk import RiskConfig

ROOT = Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "research" / "outputs"
CONFIG_PATH = ROOT / "config.yaml"


def load_config() -> dict:
    return yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))


def cost_for(cfg_yaml: dict, profile: str) -> tuple[float, float]:
    c = cfg_yaml["costs"][profile]
    return float(c["commission_bps"]), float(c["slippage_bps"])


def _safe_fetch(symbol: str, interval: str, period: str) -> pd.DataFrame | None:
    try:
        df = fetch_ohlcv(symbol=symbol, interval=interval, period=period, use_cache=True)
        if len(df) < 80:
            print(f"  [SKIP] {symbol} {interval}: only {len(df)} bars")
            return None
        return df
    except Exception as exc:
        print(f"  [WARN] {symbol} {interval} failed: {exc}")
        return None


def _eval_config(
    raw: pd.DataFrame,
    cfg: StrategyConfig,
    annual_bars: int,
    prepared: pd.DataFrame | None = None,
) -> tuple[Dict[str, Any], pd.DataFrame, list]:
    trades, eq, _ = run_backtest(
        prepared if prepared is not None else raw,
        cfg,
        prepared=(prepared is not None),
    )
    stats = compute_metrics(trades, eq, raw, cfg.risk.initial_capital, annual_bars)
    return stats, eq, trades


def run_all() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    yc = load_config()
    init_cap = float(yc["account"]["initial_capital"])
    risk_cfg = RiskConfig(
        initial_capital=init_cap,
        risk_per_trade_pct=float(yc["account"]["risk_per_trade_pct"]),
        max_daily_loss_pct=float(yc["account"]["max_daily_loss_pct"]),
        max_position_leverage=float(yc["account"]["max_position_leverage"]),
    )

    markets = yc["markets"]
    styles = yc["styles"]

    # Cache fetched data in memory to keep matrix fast
    print("Step 1/5: Downloading & caching historical market data...")
    data_map: dict[tuple[str, str], pd.DataFrame] = {}
    for m in markets:
        sym = m["symbol"]
        for style_name, sc in styles.items():
            df = _safe_fetch(sym, sc["interval"], sc["period"])
            if df is not None:
                data_map[(sym, style_name)] = df
                print(f"  [OK] {sym:12s} | {style_name:14s} | {len(df):6d} bars | {df.index[0].date()} -> {df.index[-1].date()}")

    if not data_map:
        raise RuntimeError("No historical data downloaded. Check internet connection.")

    # ------------------------------------------------------------------
    # Experiment 1: Baseline (User's exact rule) across Markets x Styles
    # ------------------------------------------------------------------
    print("\nStep 2/5: Experiment 1 — Raw Baseline across Markets & Styles...")
    exp1_rows: List[Dict[str, Any]] = []
    for m in markets:
        sym, name, grp = m["symbol"], m["name"], m["group"]
        comm, slip = cost_for(yc, m["cost_profile"])
        for style_name, sc in styles.items():
            df = data_map.get((sym, style_name))
            if df is None:
                continue
            is_intraday = style_name.startswith("intraday")
            cfg = StrategyConfig(
                anchor=AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5),
                sl_mode="opposite_zone",
                tp_mode="next_level",
                eod_squareoff=is_intraday,
                commission_bps=comm,
                slippage_bps=slip,
                risk=risk_cfg,
            )
            stats, _, _ = _eval_config(df, cfg, int(sc["annual_bars"]))
            exp1_rows.append(
                {"symbol": sym, "name": name, "group": grp, "style": style_name, "bars": len(df), **stats}
            )
    exp1 = pd.DataFrame(exp1_rows)
    exp1.to_csv(OUT_DIR / "exp1_baseline_markets_styles.csv", index=False)

    # ------------------------------------------------------------------
    # Experiment 2: Anchor Method Comparison
    # ------------------------------------------------------------------
    print("Step 3/5: Experiment 2 — Anchor Comparison (swing_pivot vs prev_period vs OR vs impulse)...")
    rep_symbols = [m for m in markets if m["symbol"] in ("^NSEI", "SPY", "BTC-USD", "GC=F", "EURUSD=X")]
    anchor_variants = [
        ("swing_L3", AnchorConfig(method="swing_pivot", pivot_left=3, pivot_right=3)),
        ("swing_L5", AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5)),
        ("swing_L8", AnchorConfig(method="swing_pivot", pivot_left=8, pivot_right=8)),
        ("impulse_1.5ATR", AnchorConfig(method="impulse_candle", atr_mult=1.5, min_body_ratio=0.55)),
        ("impulse_2.0ATR", AnchorConfig(method="impulse_candle", atr_mult=2.0, min_body_ratio=0.60)),
    ]
    exp2_rows: List[Dict[str, Any]] = []
    for m in rep_symbols:
        sym, grp = m["symbol"], m["group"]
        comm, slip = cost_for(yc, m["cost_profile"])
        for style_name in ("intraday_15m", "swing_1h", "positional_1d", "longterm_1wk"):
            df = data_map.get((sym, style_name))
            if df is None:
                continue
            ann = int(styles[style_name]["annual_bars"])
            is_intraday = style_name.startswith("intraday")
            local_anchors = list(anchor_variants)
            if style_name == "intraday_15m":
                local_anchors.append(("prev_day", AnchorConfig(method="prev_period", period_freq="D")))
                local_anchors.append(("open_range_2b", AnchorConfig(method="opening_range", or_bars=2)))
            elif style_name == "swing_1h":
                local_anchors.append(("prev_week", AnchorConfig(method="prev_period", period_freq="W")))
            elif style_name == "positional_1d":
                local_anchors.append(("prev_month", AnchorConfig(method="prev_period", period_freq="M")))
            elif style_name == "longterm_1wk":
                local_anchors.append(("prev_year", AnchorConfig(method="prev_period", period_freq="Y")))

            for aname, acfg in local_anchors:
                cfg = StrategyConfig(
                    anchor=acfg,
                    sl_mode="opposite_zone",
                    tp_mode="next_level",
                    eod_squareoff=is_intraday,
                    commission_bps=comm,
                    slippage_bps=slip,
                    risk=risk_cfg,
                )
                stats, _, _ = _eval_config(df, cfg, ann)
                exp2_rows.append(
                    {"symbol": sym, "group": grp, "style": style_name, "anchor": aname, **stats}
                )
    exp2 = pd.DataFrame(exp2_rows)
    exp2.to_csv(OUT_DIR / "exp2_anchor_comparison.csv", index=False)

    # ------------------------------------------------------------------
    # Experiment 3: SL x TP Grid (averaged across representative basket)
    # ------------------------------------------------------------------
    print("Step 4/5: Experiment 3 — SL x TP Grid & Experiment 4 — Filter Ablation...")
    sl_modes = ["mid_05", "opposite_zone", "signal_candle", "atr_1_5", "fib_outer"]
    tp_modes = ["next_level", "ext_272", "ext_618", "rr_2", "rr_3", "partial_trail"]

    exp3_rows: List[Dict[str, Any]] = []
    # Run grid on positional_1d & swing_1h across rep_symbols (with precomputed fib df!)
    for style_name in ("swing_1h", "positional_1d"):
        ann = int(styles[style_name]["annual_bars"])
        for m in rep_symbols:
            sym = m["symbol"]
            df = data_map.get((sym, style_name))
            if df is None:
                continue
            comm, slip = cost_for(yc, m["cost_profile"])
            base_cfg = StrategyConfig(
                anchor=AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5),
                commission_bps=comm,
                slippage_bps=slip,
                risk=risk_cfg,
            )
            prep = prepare_dataframe(df, base_cfg)
            for slm in sl_modes:
                for tpm in tp_modes:
                    cfg = StrategyConfig(
                        anchor=base_cfg.anchor,
                        sl_mode=slm,
                        tp_mode=tpm,
                        commission_bps=comm,
                        slippage_bps=slip,
                        risk=risk_cfg,
                    )
                    stats, _, _ = _eval_config(df, cfg, ann, prepared=prep)
                    exp3_rows.append(
                        {"symbol": sym, "style": style_name, "sl_mode": slm, "tp_mode": tpm, **stats}
                    )
    exp3 = pd.DataFrame(exp3_rows)
    exp3.to_csv(OUT_DIR / "exp3_sl_tp_grid.csv", index=False)

    # ------------------------------------------------------------------
    # Experiment 4: Filter Ablation (All-Weather Improvement Path)
    # ------------------------------------------------------------------
    filter_presets: list[tuple[str, dict]] = [
        ("01_baseline_raw", dict(tp_mode="next_level")),
        ("02_plus_partial_trail", dict(tp_mode="partial_trail")),
        ("03_plus_trend_ema200", dict(tp_mode="partial_trail", use_trend_filter=True)),
        ("04_plus_adx20", dict(tp_mode="partial_trail", use_adx_filter=True, adx_min=20.0)),
        ("05_plus_body_045", dict(tp_mode="partial_trail", min_body_ratio=0.45)),
        ("06_plus_min_box_1.5ATR", dict(tp_mode="partial_trail", min_box_atr_mult=1.5)),
        ("07_plus_max1_per_box", dict(tp_mode="partial_trail", max_trades_per_box=1)),
        ("08_long_only_trend", dict(tp_mode="partial_trail", use_trend_filter=True, allow_short=False)),
        (
            "09_all_weather_combo",
            dict(
                tp_mode="partial_trail",
                sl_mode="opposite_zone",
                use_trend_filter=True,
                use_adx_filter=True,
                adx_min=20.0,
                min_body_ratio=0.40,
                min_box_atr_mult=1.2,
                max_trades_per_box=2,
            ),
        ),
        (
            "10_all_weather_strict_rr2",
            dict(
                tp_mode="rr_2",
                sl_mode="opposite_zone",
                use_trend_filter=True,
                use_adx_filter=True,
                adx_min=22.0,
                min_body_ratio=0.45,
                min_box_atr_mult=1.5,
                max_trades_per_box=1,
            ),
        ),
    ]

    exp4_rows: List[Dict[str, Any]] = []
    exp5_regime_rows: List[Dict[str, Any]] = []
    exp5_oos_rows: List[Dict[str, Any]] = []

    for m in markets:
        sym, grp = m["symbol"], m["group"]
        comm, slip = cost_for(yc, m["cost_profile"])
        for style_name in ("intraday_15m", "swing_1h", "swing_4h", "positional_1d", "longterm_1wk"):
            df = data_map.get((sym, style_name))
            if df is None:
                continue
            ann = int(styles[style_name]["annual_bars"])
            is_intraday = style_name.startswith("intraday")
            acfg = AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5)
            base_prep = prepare_dataframe(
                df,
                StrategyConfig(anchor=acfg, commission_bps=comm, slippage_bps=slip, risk=risk_cfg),
            )
            for pname, overrides in filter_presets:
                cfg = StrategyConfig(
                    anchor=acfg,
                    eod_squareoff=is_intraday,
                    commission_bps=comm,
                    slippage_bps=slip,
                    risk=risk_cfg,
                    **overrides,
                )
                stats, eq, trades = _eval_config(df, cfg, ann, prepared=base_prep)
                exp4_rows.append(
                    {"symbol": sym, "group": grp, "style": style_name, "preset": pname, **stats}
                )

                # Experiment 5: Regime & OOS for Baseline vs All-Weather Combo
                if pname in ("01_baseline_raw", "09_all_weather_combo"):
                    rb = regime_breakdown(trades)
                    if not rb.empty:
                        rb["symbol"] = sym
                        rb["style"] = style_name
                        rb["preset"] = pname
                        exp5_regime_rows.append(rb)

                    # 70 / 30 In-Sample vs Out-of-Sample split
                    split = int(len(df) * 0.7)
                    if split > 60 and len(df) - split > 40:
                        is_df = df.iloc[:split]
                        oos_df = df.iloc[split:]
                        is_stats, _, _ = _eval_config(is_df, cfg, ann)
                        oos_stats, _, _ = _eval_config(oos_df, cfg, ann)
                        exp5_oos_rows.append(
                            {
                                "symbol": sym,
                                "style": style_name,
                                "preset": pname,
                                "is_trades": is_stats["trades"],
                                "is_pf": is_stats["profit_factor"],
                                "is_ret_pct": is_stats["net_return_pct"],
                                "is_dd_pct": is_stats["max_dd_pct"],
                                "oos_trades": oos_stats["trades"],
                                "oos_pf": oos_stats["profit_factor"],
                                "oos_ret_pct": oos_stats["net_return_pct"],
                                "oos_dd_pct": oos_stats["max_dd_pct"],
                            }
                        )

    exp4 = pd.DataFrame(exp4_rows)
    exp4.to_csv(OUT_DIR / "exp4_filter_ablation.csv", index=False)

    exp5_reg = pd.concat(exp5_regime_rows, ignore_index=True) if exp5_regime_rows else pd.DataFrame()
    exp5_reg.to_csv(OUT_DIR / "exp5_regime_breakdown.csv", index=False)

    exp5_oos = pd.DataFrame(exp5_oos_rows)
    exp5_oos.to_csv(OUT_DIR / "exp5_oos_validation.csv", index=False)

    print("Step 5/5: Generating charts & research report...")
    _make_charts(exp1, exp2, exp3, exp4, exp5_reg)
    _write_report(exp1, exp2, exp3, exp4, exp5_reg, exp5_oos)
    print(f"\nDone! Outputs written to: {OUT_DIR}")


def _make_charts(
    exp1: pd.DataFrame,
    exp2: pd.DataFrame,
    exp3: pd.DataFrame,
    exp4: pd.DataFrame,
    exp5_reg: pd.DataFrame,
) -> None:
    plt.style.use("seaborn-v0_8-darkgrid")

    # Chart 1: Baseline Profit Factor & Return by Style
    if not exp1.empty:
        grp = exp1.groupby("style")[["profit_factor", "win_rate_pct", "net_return_pct"]].median()
        fig, axes = plt.subplots(1, 2, figsize=(12, 4.5))
        grp["profit_factor"].plot(kind="bar", ax=axes[0], color="#2a9d8f")
        axes[0].axhline(1.0, color="#e63946", linestyle="--", label="Breakeven (PF=1.0)")
        axes[0].set_title("Baseline Median Profit Factor by Style")
        axes[0].set_ylabel("Profit Factor")
        axes[0].legend()
        grp["net_return_pct"].plot(kind="bar", ax=axes[1], color="#457b9d")
        axes[1].axhline(0.0, color="#e63946", linestyle="--")
        axes[1].set_title("Baseline Median Net Return (%) by Style")
        axes[1].set_ylabel("Net Return %")
        plt.tight_layout()
        plt.savefig(OUT_DIR / "chart1_baseline_by_style.png", dpi=140)
        plt.close(fig)

    # Chart 2: SL x TP Heatmap (median Profit Factor across representative markets)
    if not exp3.empty:
        piv = exp3.pivot_table(index="sl_mode", columns="tp_mode", values="profit_factor", aggfunc="median")
        fig, ax = plt.subplots(figsize=(9, 5))
        im = ax.imshow(piv.to_numpy(dtype=float), cmap="RdYlGn", vmin=0.6, vmax=1.8, aspect="auto")
        ax.set_xticks(range(len(piv.columns)))
        ax.set_xticklabels(piv.columns, rotation=30, ha="right")
        ax.set_yticks(range(len(piv.index)))
        ax.set_yticklabels(piv.index)
        for i in range(len(piv.index)):
            for j in range(len(piv.columns)):
                val = piv.iloc[i, j]
                ax.text(j, i, f"{val:.2f}", ha="center", va="center", color="black", fontsize=9)
        ax.set_title("Median Profit Factor Heatmap: SL Mode vs TP Mode")
        fig.colorbar(im, ax=ax, label="Profit Factor")
        plt.tight_layout()
        plt.savefig(OUT_DIR / "chart2_sl_tp_heatmap.png", dpi=140)
        plt.close(fig)

    # Chart 3: Filter Ablation Comparison
    if not exp4.empty:
        grp4 = exp4.groupby("preset")[["profit_factor", "expectancy_r", "max_dd_pct"]].median()
        fig, axes = plt.subplots(1, 2, figsize=(13, 5))
        grp4["profit_factor"].plot(kind="barh", ax=axes[0], color="#2a9d8f")
        axes[0].axvline(1.0, color="#e63946", linestyle="--")
        axes[0].set_title("Filter Ablation: Median Profit Factor")
        grp4["expectancy_r"].plot(kind="barh", ax=axes[1], color="#e9c46a")
        axes[1].axvline(0.0, color="#e63946", linestyle="--")
        axes[1].set_title("Filter Ablation: Median Expectancy (R)")
        plt.tight_layout()
        plt.savefig(OUT_DIR / "chart3_filter_ablation.png", dpi=140)
        plt.close(fig)

    # Chart 4: Regime Breakdown (Baseline vs All-Weather)
    if not exp5_reg.empty:
        piv_r = exp5_reg.pivot_table(
            index="regime", columns="preset", values="expectancy_r", aggfunc="median"
        )
        fig, ax = plt.subplots(figsize=(9, 4.5))
        piv_r.plot(kind="bar", ax=ax, color=["#e76f51", "#2a9d8f"])
        ax.axhline(0.0, color="black", linestyle="--", linewidth=0.9)
        ax.set_title("Median Expectancy (R) by Market Regime: Raw vs All-Weather")
        ax.set_ylabel("Expectancy (R-multiple)")
        plt.xticks(rotation=20, ha="right")
        plt.tight_layout()
        plt.savefig(OUT_DIR / "chart4_regime_breakdown.png", dpi=140)
        plt.close(fig)


def _df_md(df: pd.DataFrame, max_rows: int = 20) -> str:
    if df.empty:
        return "_No data_"
    sub = df.head(max_rows).copy()
    cols = list(sub.columns)
    lines = ["| " + " | ".join(cols) + " |", "| " + " | ".join(["---"] * len(cols)) + " |"]
    for _, row in sub.iterrows():
        lines.append("| " + " | ".join(str(row[c]) for c in cols) + " |")
    return "\n".join(lines)


def _write_report(
    exp1: pd.DataFrame,
    exp2: pd.DataFrame,
    exp3: pd.DataFrame,
    exp4: pd.DataFrame,
    exp5_reg: pd.DataFrame,
    exp5_oos: pd.DataFrame,
) -> None:
    lines: List[str] = [
        "# Fibonacci 0.382 / 0.618 Algo Research Report",
        "",
        "Automated leak-free backtest across **10 global markets** (India, US, Crypto, Gold, Forex) and **6 timeframes** covering Intraday, Swing, Positional, and Long-Term trading.",
        "",
        "## 1. Raw Baseline Summary (By Trading Style)",
        "Exact manual rule: `Close` crosses above `0.382` (bullish candle) → Long, or below `0.618` (bearish candle) → Short; SL = opposite zone (`0.618` / `0.382`); TP = next level (`0` / `1`).",
        "",
    ]

    if not exp1.empty:
        s1 = (
            exp1.groupby("style")
            .agg(
                markets=("symbol", "count"),
                med_trades=("trades", "median"),
                med_win_rate=("win_rate_pct", "median"),
                med_pf=("profit_factor", "median"),
                med_exp_r=("expectancy_r", "median"),
                med_ret_pct=("net_return_pct", "median"),
                med_dd_pct=("max_dd_pct", "median"),
            )
            .round(2)
            .reset_index()
        )
        lines.append(_df_md(s1))
        lines.append("")

    lines += ["## 2. Anchor Comparison (Median Metrics Across Representative Markets)", ""]
    if not exp2.empty:
        s2 = (
            exp2.groupby(["style", "anchor"])
            .agg(
                med_trades=("trades", "median"),
                med_wr=("win_rate_pct", "median"),
                med_pf=("profit_factor", "median"),
                med_exp_r=("expectancy_r", "median"),
                med_ret_pct=("net_return_pct", "median"),
            )
            .round(2)
            .reset_index()
            .sort_values(["style", "med_pf"], ascending=[True, False])
        )
        lines.append(_df_md(s2, max_rows=40))
        lines.append("")

    lines += ["## 3. Best SL × TP Combinations (Top 15 by Median Profit Factor)", ""]
    if not exp3.empty:
        s3 = (
            exp3.groupby(["sl_mode", "tp_mode"])
            .agg(
                med_trades=("trades", "median"),
                med_wr=("win_rate_pct", "median"),
                med_pf=("profit_factor", "median"),
                med_exp_r=("expectancy_r", "median"),
                med_ret_pct=("net_return_pct", "median"),
                med_dd_pct=("max_dd_pct", "median"),
            )
            .round(2)
            .reset_index()
            .sort_values("med_pf", ascending=False)
        )
        lines.append(_df_md(s3, max_rows=15))
        lines.append("")

    lines += ["## 4. Filter Ablation (What Improves Profitability?)", ""]
    if not exp4.empty:
        s4 = (
            exp4.groupby("preset")
            .agg(
                med_trades=("trades", "median"),
                med_wr=("win_rate_pct", "median"),
                med_pf=("profit_factor", "median"),
                med_exp_r=("expectancy_r", "median"),
                med_ret_pct=("net_return_pct", "median"),
                med_dd_pct=("max_dd_pct", "median"),
                pct_profitable=("net_return_pct", lambda x: round((x > 0).mean() * 100, 1)),
            )
            .round(2)
            .reset_index()
        )
        lines.append(_df_md(s4, max_rows=20))
        lines.append("")

    lines += ["## 5. Market Regime Breakdown (Raw vs All-Weather)", ""]
    if not exp5_reg.empty:
        s5 = (
            exp5_reg.groupby(["preset", "regime"])
            .agg(
                total_trades=("trades", "sum"),
                med_wr=("win_rate_pct", "median"),
                med_pf=("profit_factor", "median"),
                med_exp_r=("expectancy_r", "median"),
            )
            .round(2)
            .reset_index()
        )
        lines.append(_df_md(s5, max_rows=20))
        lines.append("")

    lines += ["## 6. Out-of-Sample Check (70% Train / 30% Unseen Test)", ""]
    if not exp5_oos.empty:
        s6 = (
            exp5_oos.groupby("preset")
            .agg(
                med_is_pf=("is_pf", "median"),
                med_oos_pf=("oos_pf", "median"),
                med_is_ret=("is_ret_pct", "median"),
                med_oos_ret=("oos_ret_pct", "median"),
                oos_pct_profitable=("oos_ret_pct", lambda x: round((x > 0).mean() * 100, 1)),
            )
            .round(2)
            .reset_index()
        )
        lines.append(_df_md(s6, max_rows=10))
        lines.append("")

    lines += [
        "## Generated Charts",
        "- `chart1_baseline_by_style.png`",
        "- `chart2_sl_tp_heatmap.png`",
        "- `chart3_filter_ablation.png`",
        "- `chart4_regime_breakdown.png`",
        "",
        "## Raw Data Tables",
        "- `exp1_baseline_markets_styles.csv`",
        "- `exp2_anchor_comparison.csv`",
        "- `exp3_sl_tp_grid.csv`",
        "- `exp4_filter_ablation.csv`",
        "- `exp5_regime_breakdown.csv`",
        "- `exp5_oos_validation.csv`",
    ]
    (OUT_DIR / "RESEARCH_REPORT.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    run_all()
