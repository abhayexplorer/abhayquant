from src.portfolio_xray import analyze_portfolio_xray, parse_portfolio_csv
from src.red_flag_scanner import compute_red_flag_report
from src.watchlist_alerts import evaluate_watchlist_alerts


def test_parse_portfolio_csv_zerodha_format():
    csv_txt = (
        "Instrument,Qty.,Avg. cost,LTP\n"
        "HDFCBANK,100,800,850\n"
        "SBIN,50,700,1050\n"
        "NVDA,10,120,145\n"
    )
    rows = parse_portfolio_csv(csv_txt)
    assert len(rows) == 3
    assert rows[0]["symbol"] == "HDFCBANK.NS"
    assert rows[0]["qty"] == 100.0
    assert rows[2]["symbol"] == "NVDA"


def test_portfolio_xray_overlap_fee_drag_and_tax_harvest():
    mock_data = {
        "HDFCBANK.NS": {
            "symbol": "HDFCBANK.NS", "name": "HDFC Bank", "sector": "Banking & Financials", "currency": "INR",
            "fundamentals": {"price": 1000, "pe": 18, "roe_pct": 16, "debt_to_equity": None},
            "valuation": {"median_fair_value": 1100, "upside_downside_pct": 10, "quality_score": 82},
        },
        "BANKBEES.NS": {
            "symbol": "BANKBEES.NS", "name": "Nippon Bank BeES", "sector": "Banking & Financials", "currency": "INR",
            "fundamentals": {"price": 500, "pe": None, "roe_pct": None, "debt_to_equity": None},
            "valuation": {"quality_score": 72},
        },
        "BADCO.NS": {
            "symbol": "BADCO.NS", "name": "Bad Co", "sector": "Metals", "currency": "INR",
            "fundamentals": {"price": 60, "pe": 40, "roe_pct": 4, "debt_to_equity": 2.4},
            "valuation": {"upside_downside_pct": -30, "quality_score": 30},
        },
    }
    res = analyze_portfolio_xray(
        [
            {"symbol": "HDFCBANK.NS", "qty": 200, "avg_price": 500, "plan": "direct"},   # +100k gain
            {"symbol": "HDFCBANK.NS", "qty": 100, "avg_price": 500, "plan": "direct"},   # duplicate -> merged!
            {"symbol": "BANKBEES.NS", "qty": 200, "avg_price": 450, "plan": "regular"},  # regular drag + overlap!
            {"symbol": "BADCO.NS", "qty": 500, "avg_price": 100, "plan": "direct"},      # -20k loss + high debt
        ],
        fetcher=lambda s: mock_data[s],
    )
    assert res["summary"]["holdings_count"] == 3
    assert res["summary"]["fee_drag_10y"] > 0
    assert any("Duplicate" in a for a in res["overlap_alerts"])
    assert any("Sector overlap" in a for a in res["overlap_alerts"])
    assert res["tax_optimizer"]["est_tax_saved_ltcg"] > 0
    bad_row = next(r for r in res["holdings"] if r["symbol"] == "BADCO.NS")
    assert any("High Debt" in fl for fl in bad_row["flags"])


def test_watchlist_smart_alerts():
    mock = {
        "VALUE.NS": {
            "symbol": "VALUE.NS", "name": "Value Corp", "sector": "IT", "currency": "INR",
            "fundamentals": {"price": 90, "day_change_pct": -4.2, "low_52w": 88, "high_52w": 150, "pe": 12},
            "valuation": {"median_fair_value": 130, "upside_downside_pct": 44.4, "quality_score": 80, "verdict": "UNDERVALUED"},
        }
    }
    out = evaluate_watchlist_alerts([{"symbol": "VALUE.NS", "buy_below": 95, "sell_above": 140}], fetcher=lambda s: mock[s])
    rules = " | ".join(a["rule"] for a in out["alerts"])
    assert "Price <= 95.00" in rules
    assert "Deep Value Zone" in rules
    assert "Near 52W Low" in rules
    assert "Sharp Move" in rules


def test_red_flag_scanner_clean_vs_risky():
    clean_fd = {
        "symbol": "CLEAN.NS", "name": "Clean Tech", "sector": "IT", "currency": "INR",
        "fundamentals": {"price": 1000, "debt_to_equity": 0.1, "roe_pct": 28, "roce_pct": 34, "profit_margin_pct": 20},
        "financials": {
            "profit_loss": {"rows": [
                {"label": "Operating Profit", "values": ["100", "120", "140", "160"]},
                {"label": "Interest", "values": ["2", "2", "2", "2"]},
                {"label": "Net Profit", "values": ["80", "95", "110", "130"]},
            ]},
            "balance_sheet": {"rows": [
                {"label": "Equity Capital", "values": ["10", "10", "10", "10"]},
                {"label": "Borrowings", "values": ["5", "5", "4", "4"]},
            ]},
            "cash_flow": {"rows": [
                {"label": "Cash from Operating Activity", "values": ["82", "98", "112", "135"]},
            ]},
            "shareholding": {"rows": [
                {"label": "Promoters", "values": ["72", "72", "72", "72"]},
                {"label": "FIIs", "values": ["12", "12.5", "13", "13.5"]},
                {"label": "DIIs", "values": ["10", "10.2", "10.5", "10.8"]},
            ]},
        },
    }
    risky_fd = {
        "symbol": "RISKY.NS", "name": "Risky Infra", "sector": "Infrastructure", "currency": "INR",
        "fundamentals": {"price": 100, "debt_to_equity": 2.8, "roe_pct": 5, "roce_pct": 6, "profit_margin_pct": 2},
        "financials": {
            "profit_loss": {"rows": [
                {"label": "Operating Profit", "values": ["100", "100", "100", "100"]},
                {"label": "Interest", "values": ["60", "70", "80", "90"]},
                {"label": "Net Profit", "values": ["50", "60", "70", "80"]},
            ]},
            "balance_sheet": {"rows": [
                {"label": "Equity Capital", "values": ["10", "15", "20", "25"]},
                {"label": "Borrowings", "values": ["100", "150", "220", "300"]},
            ]},
            "cash_flow": {"rows": [
                {"label": "Cash from Operating Activity", "values": ["10", "5", "-5", "12"]},
            ]},
            "shareholding": {"rows": [
                {"label": "Promoters", "values": ["60", "58", "55", "51"]},
                {"label": "FIIs", "values": ["10", "8", "6", "4"]},
                {"label": "DIIs", "values": ["8", "7", "6", "5"]},
            ]},
        },
    }
    c_rep = compute_red_flag_report(clean_fd)
    r_rep = compute_red_flag_report(risky_fd)
    assert c_rep["rating"] == "CLEAN" and c_rep["score"] >= 90
    assert r_rep["rating"] == "HIGH RISK" and r_rep["counts"]["flag"] >= 5
