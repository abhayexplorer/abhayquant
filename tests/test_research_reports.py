"""Unit tests for the multi-source Equity Research Reports archive."""

from __future__ import annotations

from src.research_reports import _filter_reports, _summarize, classify_report_text


def test_classify_report_text_normalizes_firms_and_extracts_target():
    r1 = classify_report_text("MOFSL initiates Buy on Reliance Industries with target Rs 1,650, 22% upside - Economic Times")
    assert r1["firm"] == "Motilal Oswal"
    assert r1["category"] == "Initiating Coverage"
    assert r1["rating"] == "BUY"
    assert r1["target_price"] == "₹1,650"
    assert r1["upside_hint"] == "+22%"
    assert r1["publisher"] == "Economic Times"

    r2 = classify_report_text("JP Morgan downgrades XYZ to Underweight, cuts target $120 - Reuters")
    assert r2["firm"] == "JPMorgan"
    assert r2["category"] == "Downgrade"
    assert r2["rating"] == "SELL"
    assert r2["target_price"] == "$120"

    r3 = classify_report_text("Edelweiss Q3 Investor Presentation PDF Download - BSE", url="https://example.com/deck.pdf")
    assert r3["firm"] == "Nuvama Institutional"
    assert r3["category"] == "Investor Deck"
    assert r3["is_pdf"] is True


def test_filter_and_summarize_reports():
    items = [
        {"id": "1", "title": "Buy Reliance target Rs 1600", "firm": "Motilal Oswal", "symbol": "RELIANCE.NS", "market": "INDIA", "category": "Initiating Coverage", "rating": "BUY", "is_pdf": False, "source_type": "Brokerage Report", "date_iso": "2026-12-20T00:00:00+00:00"},
        {"id": "2", "title": "Downgrade Tesla", "firm": "Goldman Sachs", "symbol": "TSLA", "market": "US", "category": "Downgrade", "rating": "SELL", "is_pdf": False, "source_type": "Analyst History", "date_iso": "2025-06-10T00:00:00+00:00"},
        {"id": "3", "title": "Reliance Annual Report PDF", "firm": "Institutional Desk", "symbol": "RELIANCE.NS", "market": "INDIA", "category": "Investor Deck", "rating": "OUTLOOK", "is_pdf": True, "source_type": "Investor Deck", "date_iso": "2026-08-01T00:00:00+00:00"},
    ]
    s = _summarize(items)
    assert s["total"] == 3 and s["india_count"] == 2 and s["us_count"] == 1
    assert s["buy_count"] == 1 and s["sell_count"] == 1 and s["pdf_count"] == 1 and s["history_count"] == 1

    ind_only = _filter_reports(items, market="INDIA")
    assert len(ind_only) == 2
    assert ind_only[0]["id"] == "1"  # newest first
    pdfs = _filter_reports(items, category="pdf")
    assert [x["id"] for x in pdfs] == ["3"]
    gs = _filter_reports(items, firm="Goldman Sachs")
    assert [x["id"] for x in gs] == ["2"]
