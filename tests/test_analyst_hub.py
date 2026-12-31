"""Unit tests for multi-source Analyst Calls & Brokerage Targets aggregator."""

from __future__ import annotations

from src.analyst_hub import classify_call_headline, compute_consensus_summary


def test_classify_call_headline_bullish_and_broker():
    res = classify_call_headline("Top 10 stocks to buy in 2027: Motilal Oswal sees up to 37% upside - Livemint")
    assert res["firm"] == "Motilal Oswal"
    assert res["publisher"] == "Livemint"
    assert res["tag"] == "BUY"
    assert res["upside_hint"] == "+37%"


def test_classify_call_headline_downgrade():
    res = classify_call_headline("Jefferies downgrades ABC Motors on weak margins - Business Standard")
    assert res["firm"] == "Jefferies"
    assert res["publisher"] == "Business Standard"
    assert res["tag"] == "AVOID"


def test_compute_consensus_strong_buy_and_sell():
    sb = compute_consensus_summary({"strongBuy": 10, "buy": 20, "hold": 4, "sell": 0, "strongSell": 0}, 100.0, 125.0)
    assert sb["total_analysts"] == 34
    assert sb["buy_pct"] == 88.2
    assert sb["upside_pct"] == 25.0
    assert sb["rating"] == "STRONG BUY"

    sl = compute_consensus_summary({"strongBuy": 0, "buy": 1, "hold": 2, "sell": 5, "strongSell": 2}, 100.0, 80.0)
    assert sl["rating"] == "SELL"
    assert sl["tag"] == "AVOID"
