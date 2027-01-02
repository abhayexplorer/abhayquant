"""Unit tests for the full-stock PDF & Excel (line charts only) exporter."""

from __future__ import annotations

import io
import openpyxl
from openpyxl.chart import LineChart

from src.report_exporter import build_stock_excel_bytes, build_stock_pdf_bytes


def _sample_bundle() -> dict:
    return {
        "symbol": "SBIN.NS",
        "name": "State Bank of India",
        "currency": "INR",
        "cur_sym": "₹",
        "style": "longterm",
        "capital": 100000.0,
        "generated_at": "2027-01-02 10:00 UTC",
        "fundamentals_data": {
            "sector": "Financial Services",
            "about": "India's largest public sector bank.",
            "fundamentals": {"price": 1071.7, "day_change_pct": 0.8, "pe": 11.6, "pb": 1.8, "roe_pct": 15.4, "roce_pct": 6.1, "market_cap_label": "₹9.5L Cr", "low_52w": 750, "high_52w": 1120},
            "valuation": {
                "median_fair_value": 1400.0, "composite_fair_value": 1420.0, "upside_downside_pct": 30.6, "verdict": "UNDERVALUED", "quality_score": 78,
                "models": [{"name": "Graham Number", "formula": "sqrt(22.5*EPS*BV)", "fair_value": 1266.7, "upside_pct": 18.2, "verdict": "UNDERVALUED", "gist": "Value ceiling."}],
            },
            "summary": {"rating": "BUY CANDIDATE", "strengths": ["Strong deposit franchise."], "risks": ["Rate cycle sensitivity."]},
            "business_profile": {"story": "State Bank of India serves 500M+ customers across retail and corporate banking."},
            "financials": {"quarters": {"columns": ["Jun 2026", "Sep 2026"], "rows": [{"label": "Revenue", "values": ["136,240", "141,073"]}]}},
        },
        "price_series": [
            {"date": f"2026-12-{i:02d}", "close": 1000 + i * 3.0, "ema20": 995 + i * 2.5, "ema50": 985 + i * 2.0}
            for i in range(1, 20)
        ],
        "radar": {
            "available": True, "score": 68, "view": "BULLISH", "buy_verdict": "BUY ZONE", "buy_advice": "Aligned.",
            "room_check": {"status": "OPEN SKY"},
            "emas": {"e8": 1055, "e20": 1045, "e50": 1020, "e200": 960},
            "triggers": {
                "flip_bull": {"price": 1078, "pct": 0.6, "label": "Prev high"},
                "early_warn": {"price": 1055, "pct": -1.5, "label": "8 EMA"},
                "flip_bear": {"price": 1020, "pct": -4.8, "label": "50 EMA"},
                "major_floor": {"price": 960, "pct": -10.4, "label": "200 EMA"},
            },
        },
        "gates": {"available": True, "width_type": "NORMAL", "width_pct": 1.1, "value_rel": "HIGHER VALUE", "tc": 1060, "pivot": 1050, "bc": 1040, "position": "ABOVE ZONE", "gates": [{"label": "1. Pivot Position", "detail": "Above", "status": "PASS"}]},
        "backtest": {
            "models_tested": 20, "live_scenario_label": "Trending Value",
            "walk_forward": {"available": True, "honesty_badge": "VERIFIED ON UNSEEN DATA", "oos_return_pct": 6.4, "oos_pf": 1.8},
            "playbook": [{"label": "Trending Value", "is_current": True, "direction_mode": "Long Only", "trades": 12, "win_rate_pct": 60.0, "profit_factor": 2.4, "net_pnl": 18500.0, "action_hint": "ACTIVE EDGE"}],
            "chosen": {
                "metrics": {"total_return_pct": 36.2, "net_pnl": 36200, "max_drawdown_pct": 5.0, "win_rate_pct": 40.0, "profit_factor": 3.1, "trades": 30},
                "equity_curve": [{"time": f"2026-12-{i:02d}", "equity": 100000 + i * 1200} for i in range(1, 20)],
            },
        },
        "peers": [{"symbol": "HDFCBANK.NS", "name": "HDFC Bank", "price": 1700, "pe": 18.0, "pb": 2.5, "roe_pct": 16.0, "ev_ebitda": 11.0, "debt_to_equity": 0.9, "fair_value": 1950, "upside_pct": 14.7, "verdict": "UNDERVALUED"}],
        "reports": [{"date_display": "2026-12-28", "firm": "Motilal Oswal", "rating": "BUY", "category": "Brokerage Report", "target_price": "₹1,250", "title": "SBI Q3 Preview", "url": "https://example.com/r"}],
    }


def test_build_stock_excel_bytes_has_native_line_charts_only():
    b = _sample_bundle()
    data = build_stock_excel_bytes(b)
    assert data[:2] == b"PK" and len(data) > 5000
    wb = openpyxl.load_workbook(io.BytesIO(data))
    assert "Executive Summary" in wb.sheetnames
    assert "Price Line Chart" in wb.sheetnames
    assert "Equity Line Chart" in wb.sheetnames
    assert "Research Reports" in wb.sheetnames
    # Strictly LineChart instances only!
    p_charts = wb["Price Line Chart"]._charts
    e_charts = wb["Equity Line Chart"]._charts
    assert len(p_charts) == 1 and isinstance(p_charts[0], LineChart)
    assert len(e_charts) == 1 and isinstance(e_charts[0], LineChart)


def test_build_stock_pdf_bytes_valid_pdf_with_charts():
    b = _sample_bundle()
    data = build_stock_pdf_bytes(b)
    assert data[:5] == b"%PDF-" and len(data) > 25000
