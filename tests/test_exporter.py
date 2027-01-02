"""Unit tests verifying pure Equity Research PDF & Excel exports (NO algo/CPR leakage, LineChart only)."""

from __future__ import annotations

import io
import openpyxl
from openpyxl.chart import LineChart
import pymupdf

from src.report_exporter import build_stock_excel_bytes, build_stock_pdf_bytes


def _sample_bundle() -> dict:
    return {
        "symbol": "SBIN.NS",
        "name": "State Bank of India",
        "currency": "INR",
        "cur_sym": "₹",
        "generated_at": "02 Jan 2027, 10:30 UTC",
        "fundamentals_data": {
            "sector": "Banks",
            "exchange": "NSE",
            "about": "India's largest public sector bank.",
            "fundamentals": {"price": 1070.0, "day_change_pct": 0.8, "pe": 11.6, "pb": 1.8, "roe_pct": 15.4, "roce_pct": 6.1, "market_cap_label": "₹9.5L Cr", "low_52w": 750, "high_52w": 1120, "eps": 92.2, "book_value": 594.0, "dividend_yield_pct": 1.4, "return_1y_pct": 21.5, "debt_to_equity": 0.9},
            "valuation": {
                "median_fair_value": 1400.0, "composite_fair_value": 1420.0, "upside_downside_pct": 30.8, "verdict": "UNDERVALUED", "quality_score": 78,
                "consensus_label": "UNDERVALUED", "under_count": 5, "fair_count": 2, "over_count": 0,
                "models": [{"name": "Graham Number", "formula": "sqrt(22.5*EPS*BV)", "fair_value": 1266.7, "upside_pct": 18.4, "verdict": "UNDERVALUED", "gist": "Value ceiling."}],
            },
            "summary": {"rating": "STRONG BUY CANDIDATE", "strengths": ["Strong deposit franchise."], "risks": ["Rate cycle sensitivity."]},
            "business_profile": {"story": "State Bank of India serves 500M+ customers across retail and corporate banking."},
            "financials": {"quarters": {"columns": ["Jun 2026", "Sep 2026"], "rows": [{"label": "Revenue", "values": ["136,240", "141,073"]}]}},
        },
        "price_series": [
            {"date": f"2026-12-{i:02d}", "close": 1000 + i * 3.0}
            for i in range(1, 20)
        ],
        "peers": [{"symbol": "HDFCBANK.NS", "name": "HDFC Bank", "price": 1700, "pe": 18.0, "pb": 2.5, "roe_pct": 16.0, "ev_ebitda": 11.0, "debt_to_equity": 0.9, "fair_value": 1950, "upside_pct": 14.7, "verdict": "UNDERVALUED"}],
        "reports": [{"date_display": "2026-12-28", "firm": "Motilal Oswal", "rating": "BUY", "category": "Brokerage Report", "target_price": "₹1,250", "title": "SBI Q3 Preview", "url": "https://example.com/r"}],
    }


FORBIDDEN = ["cpr", "pivot boss", "backtest", "playbook", "5-gate", "flip bullish", "flip bearish", "algo", "walk-forward", "equity line chart"]


def test_excel_is_pure_research_with_line_chart_only():
    b = _sample_bundle()
    data = build_stock_excel_bytes(b)
    assert data[:2] == b"PK"
    wb = openpyxl.load_workbook(io.BytesIO(data))
    assert wb.sheetnames == ["Executive Summary", "Valuation Summary", "Financial Statements", "Price History", "Peer Comparison", "Research Coverage"]
    p_charts = wb["Price History"]._charts
    assert len(p_charts) == 1 and isinstance(p_charts[0], LineChart)
    # Verify zero algo/CPR text anywhere in workbook
    blob = " ".join(
        str(cell.value or "")
        for s in wb.sheetnames
        for row in wb[s].iter_rows()
        for cell in row
    ).lower()
    for bad in FORBIDDEN:
        assert bad not in blob, f"LEAKED '{bad}' in Excel export!"


def test_pdf_is_pure_research_without_algo_or_cpr():
    b = _sample_bundle()
    data = build_stock_pdf_bytes(b)
    assert data[:5] == b"%PDF-" and len(data) > 20000
    doc = pymupdf.open(stream=data, filetype="pdf")
    txt = "\n".join(page.get_text("text") for page in doc).lower()
    for bad in FORBIDDEN:
        assert bad not in txt, f"LEAKED '{bad}' in PDF export!"
