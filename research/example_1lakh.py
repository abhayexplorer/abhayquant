"""Real ₹1,00,000 (1 Lakh) return simulator using actual cached backtest data."""

from __future__ import annotations

import numpy as np
import yaml

from src.backtester import StrategyConfig, run_backtest
from src.data_loader import fetch_ohlcv
from src.fib_engine import AnchorConfig
from src.risk import RiskConfig


def run_one(
    sym: str,
    interval: str,
    period: str,
    comm: float,
    slip: float,
    risk_pct: float,
    lev: float,
    tp_mode: str,
    entry_mode: str = "close_cross",
    allow_short: bool = False,
    use_rsi: bool = False,
    sl_mode: str = "fib_outer",
    use_trend: bool = True,
    cap: float = 100_000.0,
) -> dict:
    df = fetch_ohlcv(sym, interval, period, use_cache=True)
    cfg = StrategyConfig(
        anchor=AnchorConfig(method="swing_pivot", pivot_left=5, pivot_right=5),
        entry_mode=entry_mode,
        allow_short=allow_short,
        sl_mode=sl_mode,
        tp_mode=tp_mode,
        use_trend_filter=use_trend,
        use_rsi_filter=use_rsi,
        commission_bps=comm,
        slippage_bps=slip,
        risk=RiskConfig(
            initial_capital=cap,
            risk_per_trade_pct=risk_pct,
            max_position_leverage=lev,
        ),
    )
    trades, eq, _ = run_backtest(df, cfg)
    years = (df.index[-1] - df.index[0]).days / 365.25
    final = float(eq["equity"].iloc[-1])
    rmax = eq["equity"].cummax()
    mdd = float(abs(((eq["equity"] - rmax) / rmax).min() * 100.0))
    mdd_rs = float((rmax - eq["equity"]).max())
    cagr = ((final / cap) ** (1.0 / max(years, 0.1)) - 1.0) * 100.0
    wr = (sum(1 for t in trades if t.net_pnl > 0) / len(trades) * 100.0) if trades else 0.0
    avg_win = float(np.mean([t.net_pnl for t in trades if t.net_pnl > 0])) if any(t.net_pnl > 0 for t in trades) else 0.0
    avg_loss = float(np.mean([t.net_pnl for t in trades if t.net_pnl <= 0])) if any(t.net_pnl <= 0 for t in trades) else 0.0
    avg_dep = float(np.mean([t.entry_price * t.qty for t in trades])) if trades else 0.0
    bh_final = cap * (float(df["Close"].iloc[-1]) / float(df["Close"].iloc[0]))
    bh_cagr = ((bh_final / cap) ** (1.0 / max(years, 0.1)) - 1.0) * 100.0
    return {
        "sym": sym,
        "yrs": round(years, 1),
        "tr": len(trades),
        "wr": round(wr, 1),
        "final": round(final),
        "pnl": round(final - cap),
        "cagr": round(cagr, 2),
        "mdd_pct": round(mdd, 2),
        "mdd_rs": round(mdd_rs),
        "avg_win": round(avg_win),
        "avg_loss": round(avg_loss),
        "avg_dep": round(avg_dep),
        "bh_final": round(bh_final),
        "bh_cagr": round(bh_cagr, 2),
        "trades": trades,
    }


def main() -> None:
    yc = yaml.safe_load(open("config.yaml", encoding="utf-8"))
    print("=== 1) Rs 1,00,000 ON A SINGLE MARKET (CASH vs F&O / HIGHER RISK) ===")
    cases = [
        ("NIFTY 1wk | scale_be | 1% risk, 1x cash", dict(sym="^NSEI", interval="1wk", period="20y", comm=3, slip=2, risk_pct=1.0, lev=1.0, tp_mode="scale_be")),
        ("NIFTY 1wk | scale_be | 2% risk, 1x cash", dict(sym="^NSEI", interval="1wk", period="20y", comm=3, slip=2, risk_pct=2.0, lev=1.0, tp_mode="scale_be")),
        ("NIFTY 1wk | scale_be | 2% risk, 5x F&O", dict(sym="^NSEI", interval="1wk", period="20y", comm=3, slip=2, risk_pct=2.0, lev=5.0, tp_mode="scale_be")),
        ("NIFTY 1wk | rr_3     | 2% risk, 5x F&O", dict(sym="^NSEI", interval="1wk", period="20y", comm=3, slip=2, risk_pct=2.0, lev=5.0, tp_mode="rr_3")),
        ("NIFTY 1d  | rr_1     | 1% risk, 1x cash", dict(sym="^NSEI", interval="1d", period="10y", comm=3, slip=2, risk_pct=1.0, lev=1.0, tp_mode="rr_1", use_rsi=True)),
        ("NIFTY 1d  | rr_1     | 2% risk, 5x F&O", dict(sym="^NSEI", interval="1d", period="10y", comm=3, slip=2, risk_pct=2.0, lev=5.0, tp_mode="rr_1", use_rsi=True)),
        ("NIFTY 1d  | rr_3     | 2% risk, 5x F&O", dict(sym="^NSEI", interval="1d", period="10y", comm=3, slip=2, risk_pct=2.0, lev=5.0, tp_mode="rr_3")),
        ("BANKNIFTY 1d | rr_1  | 1% risk, 1x cash", dict(sym="^NSEBANK", interval="1d", period="10y", comm=3, slip=2, risk_pct=1.0, lev=1.0, tp_mode="rr_1", use_rsi=True)),
        ("BANKNIFTY 1d | rr_1  | 2% risk, 5x F&O", dict(sym="^NSEBANK", interval="1d", period="10y", comm=3, slip=2, risk_pct=2.0, lev=5.0, tp_mode="rr_1", use_rsi=True)),
        ("RELIANCE 1d  | rr_1  | 1% risk, 1x cash", dict(sym="RELIANCE.NS", interval="1d", period="10y", comm=10, slip=3, risk_pct=1.0, lev=1.0, tp_mode="rr_1", use_rsi=True)),
        ("BTC-USD 1d   | rr_1  | 1% risk, 1x spot", dict(sym="BTC-USD", interval="1d", period="10y", comm=10, slip=5, risk_pct=1.0, lev=1.0, tp_mode="rr_1", use_rsi=True)),
        ("GC=F (Gold) 1d | rr_1| 1% risk, 1x cash", dict(sym="GC=F", interval="1d", period="10y", comm=1.5, slip=2, risk_pct=1.0, lev=1.0, tp_mode="rr_1", use_rsi=True)),
        ("SPY (US) 1d  | rr_1  | 1% risk, 1x cash", dict(sym="SPY", interval="1d", period="10y", comm=1, slip=2, risk_pct=1.0, lev=1.0, tp_mode="rr_1", use_rsi=True)),
        ("QQQ (US) 1wk | scale_be | 2% risk, 1x", dict(sym="QQQ", interval="1wk", period="20y", comm=1, slip=2, risk_pct=2.0, lev=1.0, tp_mode="scale_be")),
        ("BTC 1wk | scale_be | 2% risk, 1x spot", dict(sym="BTC-USD", interval="1wk", period="20y", comm=10, slip=5, risk_pct=2.0, lev=1.0, tp_mode="scale_be")),
    ]
    for label, kw in cases:
        r = run_one(**kw)
        print(
            f"{label:40s} | {r['yrs']:4.1f}y | Tr={r['tr']:2d} | WR={r['wr']:4.1f}% "
            f"| AvgDep=Rs{r['avg_dep']:>8,} | AvgWin=Rs{r['avg_win']:>6,} | AvgLoss=Rs{r['avg_loss']:>7,} "
            f"| Final=Rs{r['final']:>9,} | PnL=Rs{r['pnl']:>8,} | CAGR={r['cagr']:5.2f}% "
            f"| MaxDD={r['mdd_pct']:4.1f}% (Rs{r['mdd_rs']:>6,})"
        )

    print("\n=== 2) Rs 1,00,000 SHARED PORTFOLIO — 10 MARKETS, DAILY 10Y (rr_1 + EMA200 + RSI Long-Only) ===")
    print("  [A] Split equally (Rs 10,000 allocated per market, 1x cash, 1% risk per slot):")
    tot_pnl_split = 0.0
    for m in yc["markets"]:
        c = yc["costs"][m["cost_profile"]]
        r = run_one(m["symbol"], "1d", "10y", c["commission_bps"], c["slippage_bps"], 1.0, 1.0, "rr_1", use_rsi=True)
        pnl_slot = r["pnl"] / 10.0
        tot_pnl_split += pnl_slot
        print(f"    {m['symbol']:12s} | Tr={r['tr']:2d} | WR={r['wr']:4.1f}% | Slot PnL=Rs{pnl_slot:>7,.0f}")
    f_split = 100_000.0 + tot_pnl_split
    print(f"    --> TOTAL (Rs 10k/slot): Final=Rs{f_split:,.0f} | Net PnL=Rs{tot_pnl_split:,.0f} | 10Y Ret={tot_pnl_split/1000:.2f}% | CAGR={((f_split/100000)**0.1-1)*100:.2f}%")

    print("\n  [B] Shared Rs 1,00,000 pool risking 1% (Rs 1,000) per trade across 10 markets (1x cash):")
    tot_pnl_pool = tot_pnl_split * 10.0
    f_pool = 100_000.0 + tot_pnl_pool
    print(f"    --> APPROX TOTAL (non-compounded): Final=Rs{f_pool:,.0f} | Net PnL=Rs{tot_pnl_pool:,.0f} | 10Y Ret={tot_pnl_pool/1000:.2f}% | Approx CAGR={((max(1000, f_pool)/100000)**0.1-1)*100:.2f}%")

    print("\n=== 3) REAL TRADE WALKTHROUGH ON ^NSEI 1wk scale_be (Rs 1,00,000, 1% risk, 1x cash) ===")
    rw = run_one("^NSEI", "1wk", "20y", 3, 2, 1.0, 1.0, "scale_be")
    for t in rw["trades"]:
        if t.exit_reason in ("PARTIAL_TP_BE", "TP", "PARTIAL_TP_TP2") and t.net_pnl > 0:
            print(
                f"  WIN : Entry {t.entry_time.date()} @ {t.entry_price:.1f} | SL={t.initial_sl:.1f} | TP2={t.initial_tp:.1f} "
                f"| Qty={t.qty:.3f} | Deployed=Rs{t.entry_price*t.qty:,.0f} | Fees=Rs{t.fees:,.0f} "
                f"| NetPnL=+Rs{t.net_pnl:,.0f} ({t.r_multiple:+.2f}R) | Exit {t.exit_time.date()} ({t.bars_held} wks) [{t.exit_reason}]"
            )
            break
    for t in rw["trades"]:
        if t.exit_reason == "SL" and t.net_pnl < 0:
            print(
                f"  LOSS: Entry {t.entry_time.date()} @ {t.entry_price:.1f} | SL={t.initial_sl:.1f} | TP2={t.initial_tp:.1f} "
                f"| Qty={t.qty:.3f} | Deployed=Rs{t.entry_price*t.qty:,.0f} | Fees=Rs{t.fees:,.0f} "
                f"| NetPnL=Rs{t.net_pnl:,.0f} ({t.r_multiple:+.2f}R) | Exit {t.exit_time.date()} ({t.bars_held} wks) [{t.exit_reason}]"
            )
            break

    print("\n=== 4) BENCHMARKS FOR Rs 1,00,000 ===")
    print("  NIFTY 50 Buy & Hold (10y):", f"Final=Rs{run_one('^NSEI','1d','10y',3,2,1,1,'rr_1')['bh_final']:,}", f"CAGR={run_one('^NSEI','1d','10y',3,2,1,1,'rr_1')['bh_cagr']}%")
    print("  7% Bank FD (10y):          Final=Rs196,715 CAGR=7.00%")
    print("  7% Bank FD (20y):          Final=Rs386,968 CAGR=7.00%")


if __name__ == "__main__":
    main()
