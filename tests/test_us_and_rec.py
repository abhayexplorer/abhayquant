"""Unit tests for US Stocks Research & Cross-Asset Recommendations engines."""

from __future__ import annotations

from unittest.mock import patch

from src.us_stocks import US_UNIVERSE, _score_us_stock
from src.recommendations import _pick_etfs, get_market_recommendations


def test_us_universe_has_core_tickers():
    syms = {r["symbol"] for r in US_UNIVERSE}
    assert len(US_UNIVERSE) >= 15
    for req in ("NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA", "SPY", "QQQ"):
        assert req in syms


def test_score_us_stock_strong_buy():
    info = {
        "returnOnEquity": 0.45,
        "revenueGrowth": 0.28,
        "forwardPE": 21.0,
        "debtToEquity": 30.0,
    }
    res = _score_us_stock(info, price=100.0, target=125.0)
    assert res["score"] >= 76
    assert res["tag"] == "BUY"
    assert res["verdict"] == "STRONG BUY"
    assert res["upside_pct"] == 25.0
    assert len(res["strengths"]) >= 3


def test_score_us_stock_rich_avoid():
    info = {
        "returnOnEquity": 0.02,
        "revenueGrowth": -0.05,
        "forwardPE": 65.0,
        "debtToEquity": 250.0,
    }
    res = _score_us_stock(info, price=200.0, target=150.0)
    assert res["score"] < 46
    assert res["tag"] == "AVOID"
    assert res["upside_pct"] == -25.0
    assert len(res["risks"]) >= 3


def test_pick_etfs_excludes_overpay_trap_and_handles_none_premium():
    def fake_etf(sym):
        if sym == "MON100":
            return {
                "symbol": "MON100",
                "name": "Motilal Nasdaq 100",
                "category": "International",
                "ltp": 190.0,
                "premium_pct": 10.47,
                "expense_ratio": 0.58,
                "avg_traded_val_20d_cr": 15.0,
                "evaluation": {"score": 40},
            }
        return {
            "symbol": sym,
            "name": f"{sym} ETF",
            "category": "Gold" if "GOLD" in sym else "Index",
            "ltp": 250.0,
            "premium_pct": None if sym == "SILVERBEES" else 0.15,
            "expense_ratio": 0.04,
            "avg_traded_val_20d_cr": 50.0,
            "evaluation": {"score": 82},
        }

    with patch("src.recommendations.analyze_etf", side_effect=fake_etf):
        picks, traps = _pick_etfs()
    assert any("MON100" in t for t in traps)
    assert all(p["symbol"] != "MON100" for p in picks)
    assert len(picks) == 4


def test_get_market_recommendations_aggregates_all_sections():
    with (
        patch("src.recommendations._pick_indian_stocks", return_value=[{"asset_class": "Indian Stocks", "symbol": "HDFCBANK.NS", "tag": "BUY"}]),
        patch("src.recommendations._pick_us_stocks", return_value=[{"asset_class": "US Stocks", "symbol": "NVDA", "tag": "BUY"}]),
        patch("src.recommendations._pick_mutual_funds", return_value=[{"asset_class": "Mutual Funds", "symbol": "122639", "tag": "BUY"}]),
        patch("src.recommendations._pick_etfs", return_value=([{"asset_class": "ETFs", "symbol": "NIFTYBEES", "tag": "BUY"}], ["MON100 (+10.5% above iNAV)"])),
        patch(
            "src.recommendations._pick_bonds_ipo_sif",
            return_value={
                "bonds": [{"asset_class": "Bonds & SGB", "symbol": "LIQUIDBEES", "tag": "BUY"}],
                "ipo": [{"asset_class": "IPO", "symbol": "DEMO", "tag": "BUY"}],
                "sif": [{"asset_class": "SIF", "symbol": "SIF-1", "tag": "BUY"}],
            },
        ),
    ):
        rec = get_market_recommendations(force_refresh=True)
    assert rec["total_picks"] == 7
    assert len(rec["skipped_traps"]) == 1
    assert set(rec["sections"].keys()) == {
        "Indian Stocks",
        "US Stocks",
        "Mutual Funds",
        "ETFs",
        "Bonds & SGB",
        "IPO",
        "SIF",
    }
    assert "not SEBI-registered" in rec["disclaimer"]
