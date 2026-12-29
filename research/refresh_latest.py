"""Refresh key market/index datasets to today's latest prices and validate OHLCV integrity."""

from __future__ import annotations

from src.data_loader import fetch_ohlcv

TARGETS = [
    ("^NSEI", "1d", "10y"),
    ("^NSEI", "1wk", "20y"),
    ("^NSEI", "4h", "730d"),
    ("^NSEBANK", "1d", "10y"),
    ("^NSEBANK", "1wk", "20y"),
    ("^NSEBANK", "4h", "730d"),
    ("RELIANCE.NS", "1d", "10y"),
    ("TCS.NS", "1d", "10y"),
    ("SPY", "1d", "10y"),
    ("QQQ", "1d", "10y"),
    ("BTC-USD", "1d", "10y"),
    ("ETH-USD", "1d", "10y"),
    ("GC=F", "1d", "10y"),
    ("EURUSD=X", "1d", "10y"),
    ("^BSESN", "1d", "10y"),
    ("^GSPC", "1d", "10y"),
    ("USDINR=X", "1d", "10y"),
]


def main() -> None:
    ok = 0
    for sym, iv, pd_str in TARGETS:
        try:
            df = fetch_ohlcv(sym, iv, pd_str, use_cache=True, force_refresh=True)
            assert (df["High"] >= df["Low"]).all(), f"Invalid H<L in {sym}"
            assert not df[["Open", "High", "Low", "Close"]].isna().any().any(), f"NaN in {sym}"
            assert df.index.is_monotonic_increasing, f"Unsorted index in {sym}"
            last_dt = df.index[-1].date()
            last_cl = float(df["Close"].iloc[-1])
            print(f"[OK] {sym:12s} | {iv:3s} | {len(df):5d} bars | last={last_dt} | close={last_cl:,.2f}")
            ok += 1
        except Exception as exc:
            print(f"[WARN] {sym:12s} | {iv:3s} | {exc}")
    print(f"\nRefreshed & validated {ok}/{len(TARGETS)} datasets.")


if __name__ == "__main__":
    main()
