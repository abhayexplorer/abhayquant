import io
import reportlab.pdfgen.canvas as rlc
import pymupdf

from src.cams_parser import parse_cams_pdf_bytes, parse_cams_text
from src.portfolio_xray import analyze_portfolio_xray


SAMPLE_SCREENSHOT_TEXT = """
P8017-ICICI Prudential Aggressive Hybrid Fund - Direct Plan - Growth (formerly ICICI Prudential Balanced Fund) (Non-Demat) - ISIN: INF109K
01Y07(Advisor: INA000013785)    Registrar : CAMS
Nominee 1:    Nominee 2:    Nominee 3:
Opening Unit Balance: 0.000
09-Sep-2026  Purchase Appln : 255141821 - INA000013785    7,499,625.02    16,764.183    447.36    16,764.183
09-Sep-2026  *** Stamp Duty ***    374.98
10-Sep-2026  ***Address Updated from KRA Data***
Closing Unit Balance: 16,764.183    NAV on 11-Sep-2026: INR 446.36    Total Cost Value: 7,500,000.00    Market Value on 11-Sep-2026: INR 7,482,860.72
"""


def test_parse_cams_screenshot_exact():
    rows = parse_cams_text(SAMPLE_SCREENSHOT_TEXT)
    assert len(rows) == 1
    r = rows[0]
    assert r["isin"] == "INF109K01Y07"
    assert r["scheme_code"] == "P8017"
    assert "ICICI Prudential Aggressive Hybrid Fund" in r["name"]
    assert r["plan"] == "direct"
    assert r["registrar"] == "CAMS"
    assert r["advisor"] == "INA000013785"
    assert r["qty"] == 16764.183
    assert r["price"] == 446.36
    assert r["cost_value"] == 7500000.0
    assert r["market_value"] == 7482860.72
    assert r["sector"] == "Hybrid Mutual Funds"


def test_parse_cams_pdf_bytes_and_xray_integration():
    # Generate a real in-memory PDF containing the CAMS statement text
    buf = io.BytesIO()
    c = rlc.Canvas(buf)
    y = 760
    for line in SAMPLE_SCREENSHOT_TEXT.strip().splitlines():
        c.drawString(30, y, line)
        y -= 16
    c.save()

    res = parse_cams_pdf_bytes(buf.getvalue())
    assert res["ok"] is True
    assert res["count"] == 1

    # Feed straight into Portfolio X-Ray (should NOT call Yahoo Finance!)
    xr = analyze_portfolio_xray(res["holdings"], fetcher=lambda s: (_ for _ in ()).throw(AssertionError("Should not fetch Yahoo for CAS MF")))
    assert xr["summary"]["holdings_count"] == 1
    assert round(xr["summary"]["total_cost"], 2) == 7500000.00
    assert round(xr["summary"]["total_value"], 2) == 7482860.72
    assert xr["holdings"][0]["asset_type"] == "mf"


def test_parse_cams_encrypted_pdf_requires_password():
    buf = io.BytesIO()
    c = rlc.Canvas(buf)
    c.drawString(30, 750, "P8017-ICICI Prudential Aggressive Hybrid Fund - Direct Plan - Growth - ISIN: INF109K01Y07")
    c.drawString(30, 730, "Closing Unit Balance: 100.000  NAV on 11-Sep-2026: INR 446.36  Total Cost Value: 40,000.00  Market Value on 11-Sep-2026: INR 44,636.00")
    c.save()

    # Encrypt in memory with password
    doc = pymupdf.open(stream=buf.getvalue(), filetype="pdf")
    enc_bytes = doc.tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="ABCPN1234Z", owner_pw="OWNER123")
    doc.close()

    # Without password -> asks for password
    no_pw = parse_cams_pdf_bytes(enc_bytes, password="")
    assert no_pw["ok"] is False and no_pw.get("password_required") is True

    # With wrong password -> rejected gracefully
    bad_pw = parse_cams_pdf_bytes(enc_bytes, password="WRONG")
    assert bad_pw["ok"] is False and bad_pw.get("password_required") is True

    # With correct password -> unlocks & parses cleanly!
    ok_pw = parse_cams_pdf_bytes(enc_bytes, password="ABCPN1234Z")
    assert ok_pw["ok"] is True and ok_pw["count"] == 1
    assert ok_pw["holdings"][0]["isin"] == "INF109K01Y07"
