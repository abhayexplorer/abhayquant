"""Unit tests for AIF, SIF & Market Products engine."""

from __future__ import annotations

from src.alt_markets import AIF_CATEGORIES, LADDER_MATRIX, SIF_STRATEGIES, simulate_aif_waterfall


def test_aif_waterfall_hurdle_and_fees():
    res = simulate_aif_waterfall(
        capital_cr=1.0,
        gross_irr_pct=18.0,
        years=5,
        mgmt_fee_pct=2.0,
        hurdle_pct=10.0,
        carry_pct=20.0,
    )
    assert res["hurdle_cleared"] is True
    assert res["gross_fv_cr"] > res["net_fv_cr"] > 1.0
    assert res["mgmt_fee_drag_cr"] > 0
    assert res["carry_fee_cr"] > 0
    assert 10.0 < res["net_irr_pct"] < 18.0

    low = simulate_aif_waterfall(capital_cr=1.0, gross_irr_pct=8.0, years=5, mgmt_fee_pct=2.0, hurdle_pct=10.0, carry_pct=20.0)
    assert low["hurdle_cleared"] is False
    assert low["carry_fee_cr"] == 0.0


def test_sebi_catalogs_complete():
    assert len(AIF_CATEGORIES) == 3
    assert len(SIF_STRATEGIES) == 7
    assert any("SIF" in x["product"] for x in LADDER_MATRIX)
