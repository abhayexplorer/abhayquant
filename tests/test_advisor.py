"""Unit tests for Ask AbhayQuant Bot & Personalized Portfolio Architect."""

from __future__ import annotations

from unittest.mock import patch

from src.advisor_engine import _parse_inr_amount, _parse_years, ask_abhayquant, build_portfolio_plan


def test_parse_amount_and_years():
    assert _parse_inr_amount("Build portfolio for ₹10 lakh") == 1_000_000.0
    assert _parse_inr_amount("I have 1.5 crore") == 15_000_000.0
    assert _parse_inr_amount("invest 50k") == 50_000.0
    assert _parse_years("for 8 years") == 8
    assert _parse_years("horizon 12 yr") == 12


@patch("src.advisor_engine._safe_etf_trap_check")
@patch("src.advisor_engine.fetch_nse_etf_universe")
@patch("src.advisor_engine.fetch_live_sif_catalog")
def test_portfolio_plan_unlocks_alts_and_skips_mon100_trap(mock_sif, mock_etf, mock_trap):
    mock_trap.return_value = {
        "etf_traps": [],
        "sgb_traps": [],
        "mon100_prem_pct": 10.47,
        "best_sgb": {"symbol": "SGBJU29III", "prem_vs_gold_pct": 5.5, "eff_coupon_pct": 0.98},
    }
    mock_etf.return_value = {"rows": [{"symbol": "NIFTYBEES", "ltp": 287.59, "premium_pct": -0.76, "traded_val_cr": 200}]}
    mock_sif.return_value = {
        "schemes": [
            {"name": "Edelweiss Altiva Hybrid Long Short", "scheme_code": "SIF-9", "strategy": "Hybrid Long-Short", "ret_since_launch": 9.85, "expense_ratio": 1.14}
        ]
    }

    plan = build_portfolio_plan(capital=15_000_000, monthly_sip=50_000, years=8, risk_profile="growth", goal="wealth")
    assert plan["summary"]["sif_unlocked"] is True
    assert plan["summary"]["aif_unlocked"] is True
    assert round(sum(a["weight_pct"] for a in plan["allocations"]), 1) == 100.0
    assert any("MON100" in t for t in plan["skipped_traps"])
    assert any(a["key"] == "aif_sleeve" for a in plan["allocations"])
    assert any(a["key"] == "sif_sleeve" for a in plan["allocations"])
    assert plan["summary"]["projected_optimistic"] > plan["summary"]["projected_base"] > plan["summary"]["projected_conservative"]


@patch("src.advisor_engine._safe_etf_trap_check")
@patch("src.advisor_engine.fetch_nse_etf_universe")
@patch("src.advisor_engine.fetch_live_sif_catalog")
def test_ask_bot_portfolio_intent(mock_sif, mock_etf, mock_trap):
    mock_trap.return_value = {"etf_traps": [], "sgb_traps": [], "mon100_prem_pct": 10.47, "best_sgb": None}
    mock_etf.return_value = {"rows": []}
    mock_sif.return_value = {"schemes": []}

    res = ask_abhayquant("Build a portfolio for ₹25 lakh, 10 years, growth risk")
    assert res["intent"] == "portfolio"
    assert res["portfolio_plan"]["inputs"]["capital"] == 2_500_000.0
    assert res["portfolio_plan"]["inputs"]["years"] == 10
    assert res["portfolio_plan"]["inputs"]["risk_profile"] == "growth"
