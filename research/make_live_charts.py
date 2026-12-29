"""Generate validated daily Fibonacci charts for NIFTY 50 and BANK NIFTY using latest cached data."""

from __future__ import annotations

from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import numpy as np

from src.backtester import StrategyConfig, evaluate_signal_at_bar, prepare_dataframe
from src.data_loader import fetch_ohlcv
from src.fib_engine import AnchorConfig

ART_DIR = Path(r"C:\Users\24239\.gemini\antigravity\brain\6b376574-4ac7-43d7-bdb8-92af8f07d8cd")
OUT_DIR = Path(__file__).resolve().parent / "outputs"


def main() -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    cfg = StrategyConfig(
        anchor=AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5),
        sl_mode="fib_outer",
        tp_mode="scale_be",
        use_trend_filter=True,
        use_rsi_filter=True,
    )

    plt.style.use("seaborn-v0_8-darkgrid")
    fig, axes = plt.subplots(2, 1, figsize=(12, 8.6))
    for ax, (sym, name) in zip(axes, [("^NSEI", "NIFTY 50"), ("^NSEBANK", "BANK NIFTY")]):
        raw = fetch_ohlcv(sym, "1d", "10y", use_cache=True)
        prep = prepare_dataframe(raw, cfg)
        sig = evaluate_signal_at_bar(prep, len(prep) - 1, cfg)
        tail = prep.iloc[-60:]
        xs = np.arange(len(tail))
        for i, (_, r) in enumerate(tail.iterrows()):
            col = "#16c784" if r["Close"] >= r["Open"] else "#ea3943"
            ax.plot([i, i], [r["Low"], r["High"]], color=col, linewidth=1.1)
            bot = min(r["Open"], r["Close"])
            h = max(abs(r["Close"] - r["Open"]), 1e-6)
            ax.add_patch(mpatches.Rectangle((i - 0.3, bot), 0.6, h, facecolor=col, edgecolor=col))

        last = tail.iloc[-1]
        for k, lbl, col, ls in [
            ("fib_0", "0 High", "#9ca3af", ":"),
            ("fib_382", "0.382 BUY", "#16c784", "-"),
            ("fib_500", "0.5 Mid", "#6b7280", "--"),
            ("fib_618", "0.618 SELL", "#ea3943", "-"),
            ("fib_1", "1.0 SL", "#991b1b", "--"),
            ("ema_slow", "EMA 200", "#38bdf8", "-."),
        ]:
            val = float(last[k])
            ax.axhline(val, color=col, linestyle=ls, linewidth=1.3, label=f"{lbl}: {val:,.2f}")

        step = max(1, len(tail) // 8)
        ax.set_xticks(xs[::step])
        ax.set_xticklabels([str(d.date()) for d in tail.index[::step]], rotation=15, fontsize=8)
        close_v = float(last["Close"])
        action_txt = sig.direction or "WAIT"
        ax.set_title(
            f"{name} ({sym}) Daily — Updated {tail.index[-1].date()} | "
            f"Close {close_v:,.2f} | Signal: {action_txt} ({sig.reason})",
            fontsize=11,
            fontweight="bold",
        )
        ax.legend(loc="upper left", fontsize=7.5, ncol=3, framealpha=0.9)
        print(
            f"{name:12s} | date={tail.index[-1].date()} | close={close_v:,.2f} | "
            f"0.382={float(last['fib_382']):,.2f} | 0.618={float(last['fib_618']):,.2f} | "
            f"1.0={float(last['fib_1']):,.2f} | EMA200={float(last['ema_slow']):,.2f} | "
            f"RSI={float(last['rsi']):.1f} | Signal={action_txt} ({sig.reason})"
        )

    plt.tight_layout()
    p_art = ART_DIR / "validated_live_charts_20261228.png"
    p_out = OUT_DIR / "validated_live_charts_20261228.png"
    plt.savefig(p_art, dpi=140)
    plt.savefig(p_out, dpi=140)
    plt.close(fig)
    print(f"Saved: {p_art}")


if __name__ == "__main__":
    main()
