"""Unit tests for US Stocks (SEC Search + Financials), Recommendations & Sector Leaders."""

from __future__ import annotations

from unittest.mock import patch

import pandas as pd

from src.us_stocks import US_UNIVERSE, _extract_statement, _score_us_stock, search_us_stocks
from src.recommendations import _pick_etfs, get_market_recommendations
from src.sector_leaders import get_sector_leaders


def test_us_universe_expanded_multi_sector():
    syms = {r["symbol"] for r in US_UNIVERSE}
    sectors = {r["sector"] for r in US_UNIVERSE}
    assert len(US_UNIVERSE) >= 40
    assert len(sectors) >= 8
    for req in ("NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA", "JPM", "LLY", "XOM", "SPY", "QQQ"):
        assert req in syms


def test_search_us_stocks_finds_arbitrary_company():
    fake_dir = [
        {"symbol": "SNOW", "name": "Snowflake Inc.", "type": "Stock"},
        {"symbol": "AAPL", "name": "Apple Inc", "type": "Stock"},
        {"symbol": "SPY", "name": "SPDR S&P 500 ETF Trust", "type": "ETF"},
    ]
    with patch("src.us_stocks.load_us_directory", return_value=fake_dir):
        res = search_us_stocks("snow", limit=5)
        assert len(res) == 1
        assert res[0]["symbol"] == "SNOW"


def test_extract_statement_formats_billions_and_eps():
    df = pd.DataFrame(
        {
            pd.Timestamp("2025-01-31"): [130_000_000_000.0, 2.95],
            pd.Timestamp("2024-01-31"): [60_922_000_000.0, 1.29],
        },
        index=["Total Revenue", "Diluted EPS"],
    )
    specs = [
        ("Total Revenue", ["Total Revenue"], "money"),
        ("Diluted EPS ($)", ["Diluted EPS"], "per_share"),
    ]
    out = _extract_statement(df, specs, max_cols=5, quarterly=False)
    assert out["columns"] == ["FY 2025", "FY 2024"]
    assert out["rows"][0]["values"] == [130.0, 60.922]
    assert out["rows"][1]["values"] == [2.95, 1.29]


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


def test_get_sector_leaders_aggregates_all_groups():
    with (
        patch("src.sector_leaders._pick_india_sector_leaders", return_value=[{"group": "India Equity", "sector": "IT Services", "name": "TCS", "ret_1y": 14.2}]),
        patch("src.sector_leaders._pick_us_sector_leaders", return_value=[{"group": "US Sectors", "sector": "Semiconductors", "name": "SMH", "ret_1y": 38.5}]),
        patch("src.sector_leaders._pick_mf_category_leaders", return_value=[{"group": "Mutual Funds", "sector": "Flexi Cap", "name": "PPFAS", "ret_1y": 21.0}]),
        patch("src.sector_leaders._pick_etf_category_leaders", return_value=[{"group": "ETFs", "sector": "Gold", "name": "GOLDBEES", "ret_1y": 26.4}]),
        patch("src.sector_leaders._pick_reit_invit_leaders", return_value=[{"group": "REITs & InvITs", "sector": "Office REIT", "name": "Embassy", "ret_1y": 11.2}]),
    ):
        d = get_sector_leaders(force_refresh=True)
    assert d["count"] == 5
    assert d["top_overall"]["symbol"] if "symbol" in d["top_overall"] else d["top_overall"]["name"] == "SMH"
    assert d["top_india"]["name"] == "TCS"
    assert d["top_us"]["name"] == "SMH"
