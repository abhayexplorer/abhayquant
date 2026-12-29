"""Download and cache all configured market/style OHLCV CSVs from Yahoo Finance."""

from __future__ import annotations

from pathlib import Path

import yaml

from src.data_loader import fetch_ohlcv

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config.yaml"


def main() -> None:
    yc = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8"))
    ok = 0
    failed = 0
    for m in yc["markets"]:
        sym = m["symbol"]
        for style_name, sc in yc["styles"].items():
            try:
                df = fetch_ohlcv(
                    symbol=sym,
                    interval=sc["interval"],
                    period=sc["period"],
                    use_cache=True,
                )
                print(
                    f"[OK] {sym:12s} | {style_name:14s} | {len(df):6d} bars | "
                    f"{df.index[0].date()} -> {df.index[-1].date()}"
                )
                ok += 1
            except Exception as exc:
                print(f"[WARN] {sym:12s} | {style_name:14s} | {exc}")
                failed += 1
    print(f"\nSummary: {ok} downloaded/cached, {failed} skipped/failed.")


if __name__ == "__main__":
    main()
