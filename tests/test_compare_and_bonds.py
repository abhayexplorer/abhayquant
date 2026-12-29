"""Unit tests for Universal Compare Engine & Fixed Income / SGB / Earnings Engine."""

from __future__ import annotations

from src.compare_engine import build_normalized_curves, compute_holdings_overlap
from src.fixed_income import compare_fixed_income_post_tax, parse_sgb_maturity


def test_parse_sgb_maturity():
    res = parse_sgb_maturity("SGBFEB32IV")
    assert res["label"] == "Feb 2032"
    assert res["years_left"] is not None and res["years_left"] > 4.0
    assert parse_sgb_maturity("UNKNOWN")["label"] == "—"


def test_post_tax_comparison_math():
    out = compare_fixed_income_post_tax(
        principal=100_000,
        years=5,
        tax_slab_pct=30.0,
        fd_rate_pct=7.0,
        debt_etf_pct=7.2,
        gold_cagr_pct=10.0,
        sgb_coupon_pct=1.2,
    )
    by_name = {r["name"]: r for r in out["rows"]}
    # SGB (0% LTCG) must beat Gold ETF (12.5% LTCG) and FD (30% annual drag)
    assert by_name["Sovereign Gold Bond"]["net_fv"] > by_name["Gold ETF (GOLDBEES)"]["net_fv"]
    assert by_name["Debt / Gilt ETF"]["net_fv"] > by_name["Bank Fixed Deposit"]["net_fv"]
    assert out["rows"][0]["name"] == "Sovereign Gold Bond"


def test_holdings_overlap_and_normalized_curves():
    assets = [
        {
            "key": "etf:A",
            "id": "A",
            "name": "Nifty ETF",
            "holdings": [
                {"name": "HDFC Bank Limited", "weight_pct": 12.0},
                {"name": "Reliance Industries Ltd", "weight_pct": 9.0},
                {"name": "TCS", "weight_pct": 4.0},
            ],
            "series": [
                {"t": "2024-01-05", "v": 100},
                {"t": "2024-01-12", "v": 105},
                {"t": "2024-01-19", "v": 110},
                {"t": "2024-01-26", "v": 115},
                {"t": "2024-02-02", "v": 120},
                {"t": "2024-02-09", "v": 125},
                {"t": "2024-02-16", "v": 130},
                {"t": "2024-02-23", "v": 135},
                {"t": "2024-03-01", "v": 140},
                {"t": "2024-03-08", "v": 150},
            ],
        },
        {
            "key": "mf:B",
            "id": "B",
            "name": "Index MF",
            "holdings": [
                {"name": "HDFC Bank", "weight_pct": 10.0},
                {"name": "Reliance Industries", "weight_pct": 9.0},
                {"name": "Infosys", "weight_pct": 6.0},
            ],
            "series": [
                {"t": "2024-01-05", "v": 200},
                {"t": "2024-01-12", "v": 204},
                {"t": "2024-01-19", "v": 210},
                {"t": "2024-01-26", "v": 216},
                {"t": "2024-02-02", "v": 220},
                {"t": "2024-02-09", "v": 224},
                {"t": "2024-02-16", "v": 230},
                {"t": "2024-02-23", "v": 236},
                {"t": "2024-03-01", "v": 240},
                {"t": "2024-03-08", "v": 250},
            ],
        },
    ]
    ov = compute_holdings_overlap(assets)
    assert len(ov) == 1
    assert ov[0]["overlap_pct"] == 19.0  # min(12,10) + min(9,9)
    assert ov[0]["common_count"] == 2

    cv = build_normalized_curves(assets, years=1)
    assert cv["curves"]["etf:A"][0]["value"] == 10000.0
    assert cv["curves"]["mf:B"][0]["value"] == 10000.0
    assert cv["curves"]["etf:A"][-1]["value"] == 15000.0
    assert cv["curves"]["mf:B"][-1]["value"] == 12500.0
