"""Unit tests for 8-model intrinsic valuation, plain-English gists, summary & alias search."""

import math
from src.fundamentals import build_decision_summary, calculate_valuation
from src.indian_stocks import resolve_symbol_alias, search_stocks


def test_calculate_valuation_all_8_models_with_gist():
    data = {
        "price": 1000.0,
        "eps": 80.0,
        "book_value": 500.0,
        "pe": 12.5,
        "industry_pe": 20.0,
        "industry_pb": 3.0,
        "ev_ebitda": 8.0,
        "roe_pct": 20.0,
        "roce_pct": 22.0,
        "debt_to_equity": 0.3,
        "profit_margin_pct": 18.0,
        "earnings_growth_pct": 15.0,
        "revenue_growth_pct": 14.0,
    }
    res = calculate_valuation(data)
    names = [m["name"] for m in res["models"]]
    assert len(res["models"]) == 8
    assert "Graham Number" in names
    assert "Peter Lynch Value" in names
    assert "Conservative 22× P/E" in names
    assert "Sector Peer P/E" in names
    assert "Sector Peer P/B" in names
    assert "EV / EBITDA Value (10×)" in names
    assert "Earnings Power Value (EPV)" in names
    assert "5-Year DCF Estimate" in names

    # Every model has a crisp non-empty gist & verdict
    for m in res["models"]:
        assert len(m["gist"]) >= 25
        assert m["verdict"] in ("UNDERVALUED", "FAIR", "OVERVALUED")

    graham = next(m for m in res["models"] if m["name"] == "Graham Number")
    assert graham["fair_value"] == round(math.sqrt(22.5 * 80.0 * 500.0), 2)
    assert res["median_fair_value"] == res["composite_fair_value"]
    assert res["verdict"] == "UNDERVALUED"
    assert "models say UNDERVALUED" in res["consensus_label"]
    assert 70 <= res["quality_score"] <= 100


def test_calculate_valuation_zero_growth_respected():
    data = {
        "price": 1000.0,
        "eps": 50.0,
        "book_value": 200.0,
        "profit_growth_3y_pct": 0.0,
        "earnings_growth_pct": 25.0,
    }
    res = calculate_valuation(data)
    lynch = next(m for m in res["models"] if "Lynch" in m["name"])
    assert lynch["fair_value"] == 50.0 * 8.0


def test_search_stocks_raw_bse_code_and_alias():
    hits = search_stocks("500325", limit=5)
    assert hits[0]["symbol"] == "500325.BO"
    assert hits[0]["exchange"] == "BSE"
    assert resolve_symbol_alias("ril") == "RELIANCE.NS"
    assert search_stocks("ril", limit=3)[0]["symbol"] == "RELIANCE.NS"


def test_decision_summary_rating():
    data = {
        "price": 1000.0,
        "eps": 80.0,
        "book_value": 500.0,
        "pe": 12.5,
        "industry_pe": 20.0,
        "roe_pct": 21.0,
        "roce_pct": 24.0,
        "debt_to_equity": 0.2,
        "profit_margin_pct": 18.0,
        "earnings_growth_pct": 16.0,
    }
    v = calculate_valuation(data)
    s = build_decision_summary(data, v, cur="INR")
    assert s["rating"] == "STRONG BUY CANDIDATE"
    assert s["coverage_total"] == 20


def test_detect_peer_group_and_sentiment():
    from src.stock_intel import _sentiment_and_category, detect_peer_group

    p_rel = detect_peer_group("RELIANCE.NS", sector="Energy", industry="Refineries")
    assert p_rel["group_id"] == "auto_energy"
    assert any(s == "RELIANCE.NS" for s, _ in p_rel["items"])

    p_tcs = detect_peer_group("TCS.NS", sector="Technology", industry="IT Services")
    assert p_tcs["group_id"] == "nifty_it"
    assert any(s == "TCS.NS" for s, _ in p_tcs["items"])

    sent, cat = _sentiment_and_category("Company approves ₹15 dividend and bonus after strong profit", "Stock News")
    assert sent == "Positive"
    assert cat == "Corporate Action"


def test_build_business_profile_plain_english():
    from src.fundamentals import build_business_profile

    bp = build_business_profile(
        name="Example Auto Ltd",
        sector="Automobile",
        industry="Auto Components",
        about="",
        long_summary="Example Auto Ltd manufactures electric vehicle batteries and industrial storage solutions across India.",
        f={"operating_margin_pct": 14.2, "profit_margin_pct": 8.5, "roe_pct": 19.0, "debt_to_equity": 0.2, "beta": 0.9},
        v={"verdict": "UNDERVALUED"},
        financials={
            "cash_flow": {"rows": [{"label": "Free Cash Flow", "values": ["120", "450"]}]},
            "shareholding": {"rows": [{"label": "Promoters", "values": ["51.2%"]}, {"label": "FIIs", "values": ["18.5%"]}, {"label": "DIIs", "values": ["15.3%"]}, {"label": "Public", "values": ["15.0%"]}]},
        },
        cur="INR",
    )
    assert "batteries" in bp["story"].lower()
    assert "₹100" in bp["profit_line"]
    assert "surplus cash" in bp["cash_line"].lower()
    assert bp["risk_level"] == "LOW"
    assert bp["archetype"] == "High-Quality Compounder"
    assert len(bp["drivers"]) == 4
    assert len(bp["before_buying"]) >= 2

    # Company name containing "Energy" must NOT hijack Auto Components drivers
    bp_are = build_business_profile(
        name="Amara Raja Energy & Mobility Ltd",
        sector="Auto Components",
        industry="Auto Components & Equipments",
        about="",
        long_summary="Makes automotive batteries.",
        f={},
        v={},
        financials={},
    )
    assert any("battery" in d.lower() or "vehicle" in d.lower() for d in bp_are["drivers"])
