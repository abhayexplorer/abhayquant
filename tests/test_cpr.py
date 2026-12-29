"""Unit tests for zero-lookahead Central Pivot Range (CPR) math and causality."""

import pandas as pd
from src.cpr import attach_cpr, summarize_latest_cpr


def test_cpr_math_and_zero_lookahead():
    # Week 1 (Mon-Fri): H=120, L=100, C=110 -> P=110, BC=110, TC=110; R1=120, S1=100
    # Week 2: must ONLY see Week 1's CPR, never its own H/L/C!
    dates = pd.date_range("2026-01-05", periods=10, freq="B")
    df = pd.DataFrame(
        {
            "Open": [105, 108, 110, 112, 109, 150, 155, 160, 165, 170],
            "High": [110, 115, 120, 118, 112, 200, 210, 220, 230, 240],
            "Low": [100, 102, 105, 104, 103, 140, 145, 150, 155, 160],
            "Close": [108, 110, 112, 109, 110, 155, 160, 165, 170, 175],
            "Volume": [1000] * 10,
        },
        index=dates,
    )
    out = attach_cpr(df, interval="1d")
    # Week 2 bars (index 5..9) must see Week 1's completed H=120, L=100, C=110
    last_row = out.iloc[-1]
    assert round(float(last_row["cpr_p"]), 2) == 110.0
    assert round(float(last_row["cpr_tc"]), 2) == 110.0
    assert round(float(last_row["cpr_bc"]), 2) == 110.0
    assert round(float(last_row["cpr_r1"]), 2) == 120.0
    assert round(float(last_row["cpr_s1"]), 2) == 100.0

    # Week 1 bars (before Week 1 completes) must NOT see Week 1's own CPR
    assert pd.isna(out.iloc[0]["cpr_p"])

    snap = summarize_latest_cpr(out, interval="1d")
    assert snap["available"] is True
    assert snap["position"] == "ABOVE CPR"
    assert snap["bias"] == "BULLISH"
    assert snap["period_label"] == "Weekly"
    assert snap["signal"] in ("BUY", "SELL", "WAIT", "WATCH", "SKIP")
    assert snap["trade_plan"]["buy"]["entry"] >= snap["trade_plan"]["buy"]["stop_loss"]
    assert snap["trade_plan"]["sell"]["stop_loss"] >= snap["trade_plan"]["sell"]["entry"]
    assert snap["trade_plan"]["buy"]["tp1"] > snap["trade_plan"]["buy"]["entry"]
    assert snap["trade_plan"]["sell"]["tp1"] < snap["trade_plan"]["sell"]["entry"]
