"""Verify Intraday/Swing/Positional/Long-Term trade plans, scanner, and Telegram format."""

from __future__ import annotations

from fastapi.testclient import TestClient

from api.server import app
from src.notifier import format_alert_message
from src.trade_plan import build_trade_economics


def main() -> None:
    c = TestClient(app)
    for iv, exp_type in [
        ("15m", "INTRADAY"),
        ("1h", "SWING"),
        ("4h", "SWING"),
        ("1d", "POSITIONAL"),
        ("1wk", "LONG-TERM"),
    ]:
        r = c.get(f"/api/thesis?symbol=%5ENSEI&interval={iv}&tp_mode=scale_be&capital=100000&risk_pct=1")
        assert r.status_code == 200, (iv, r.text)
        d = r.json()
        assert d["trade_type"] == exp_type, (iv, d["trade_type"])
        pl = d["plan"]
        print(
            f"{iv:3s} -> {d['trade_type']:10s} | hold={d['short_hold']:8s} | "
            f"loss={pl['expected_loss']:>7} | profit={pl['expected_profit_total']:>7} | "
            f"rr=1:{pl['rr_ratio']} | {d['reason'][:60]}..."
        )

    rs = c.get("/api/scan?group=core10&interval=1d").json()
    assert len(rs) == 10 and "reason" in rs[0] and "expected_loss" in rs[0]
    print(f"SCAN ENRICHED OK: {len(rs)} rows")

    econ = build_trade_economics("LONG", 25880.42, 25457.15, 26197.87, 26515.32, 2.36, "scale_be")
    print("\n--- SAMPLE TELEGRAM MESSAGE ---")
    print(
        format_alert_message(
            {
                "direction": "LONG",
                "is_test": True,
                "name": "NIFTY 50",
                "symbol": "^NSEI",
                "interval": "1d",
                "trade_type": "POSITIONAL",
                "holding_time": "2 – 8 weeks (Hist avg: ~19 trading days)",
                "bar_date": "2026-12-28",
                "entry": 25880.42,
                "stop_loss": 25457.15,
                "tp1": 26197.87,
                "tp2": 26515.32,
                "qty": 2.36,
                "lot_size": 1,
                "lots": 2.36,
                **econ,
                "regime": "TRENDING_UP",
                "reason": "Positional BUY: Green candle closed above 0.382 (25,880.42), above EMA 200, RSI 54.2 (<=68).",
            }
        )
    )


if __name__ == "__main__":
    main()
