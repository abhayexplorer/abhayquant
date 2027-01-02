"""In-Memory CAMS / KFintech CAS PDF & Text Parser.

Handles real-world password-protected Indian Mutual Fund CAS statements
(CAMS, KFintech / FTAMIL) including line-wrapped ISINs, Advisor/ARN codes,
Closing Unit Balance, NAV, Total Cost Value, and Market Value.

Security: Bytes & passwords are processed strictly in memory and never written to disk.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple


def _to_float(val: str) -> float:
    if not val:
        return 0.0
    s = str(val).replace("INR", "").replace("Rs.", "").replace("Rs", "").replace("₹", "").replace("$", "").replace(",", "").strip()
    s = re.sub(r"\s+", "", s)
    try:
        return float(s)
    except Exception:
        return 0.0


def _infer_mf_category(name: str) -> str:
    low = (name or "").lower()
    if any(k in low for k in ("aggressive hybrid", "equity & debt", "balanced hybrid", "hybrid", "multi asset", "arbitrage", "dynamic asset", "balanced advantage")):
        return "Hybrid Mutual Funds"
    if any(k in low for k in ("small cap", "smallcap")):
        return "Small Cap Funds"
    if any(k in low for k in ("mid cap", "midcap")):
        return "Mid Cap Funds"
    if any(k in low for k in ("large & mid", "large and mid")):
        return "Large & Mid Cap Funds"
    if any(k in low for k in ("large cap", "largecap", "bluechip", "nifty 50", "sensex", "index fund", "nifty next")):
        return "Large Cap / Index Funds"
    if any(k in low for k in ("flexi cap", "flexicap", "multi cap", "multicap", "focused")):
        return "Flexi / Multi Cap Funds"
    if any(k in low for k in ("elss", "tax saver", "long term equity")):
        return "ELSS Tax Saver Funds"
    if any(k in low for k in ("liquid", "overnight", "money market", "ultra short", "short duration", "corporate bond", "gilt", "debt", "banking & psu")):
        return "Debt / Liquid Funds"
    if any(k in low for k in ("gold", "silver")):
        return "Gold / Commodities"
    if any(k in low for k in ("nasdaq", "s&p", "us ", "international", "global", "overseas")):
        return "International Funds"
    return "Mutual Funds (Other)"


def _clean_scheme_name(raw_header: str) -> Tuple[str, str]:
    """Return (scheme_code, clean_scheme_name) from CAMS/KFintech header line."""
    txt = re.sub(r"\s+", " ", (raw_header or "")).strip()
    # Remove trailing Registrar tag
    txt = re.split(r"Registrar\s*:", txt, flags=re.IGNORECASE)[0].strip()
    # Remove ISIN & Advisor suffix
    txt = re.split(r"-\s*ISIN\s*:", txt, flags=re.IGNORECASE)[0].strip()
    txt = re.split(r"ISIN\s*:", txt, flags=re.IGNORECASE)[0].strip()
    txt = re.sub(r"\(Advisor\s*:[^)]*\)", "", txt, flags=re.IGNORECASE).strip()
    txt = re.sub(r"\(Non-?Demat\)", "", txt, flags=re.IGNORECASE).strip()
    txt = re.sub(r"\(Demat\)", "", txt, flags=re.IGNORECASE).strip()
    txt = re.sub(r"\(formerly[^)]*\)", "", txt, flags=re.IGNORECASE).strip()
    txt = re.sub(r"\s*-\s*$", "", txt).strip()

    code = ""
    m = re.match(r"^([A-Z0-9]{2,12})\s*-\s*(.+)$", txt)
    if m:
        code, name = m.group(1).strip(), m.group(2).strip()
    else:
        name = txt
    return code, re.sub(r"\s+", " ", name).strip()


def parse_cams_text(text: str) -> List[dict]:
    """Parse extracted text from a CAMS / KFintech CAS PDF into structured holdings."""
    if not text or not text.strip():
        return []

    # Normalize line endings & fix line-wrapped ISINs like "ISIN: INF109K\n01Y07"
    norm = text.replace("\r\n", "\n").replace("\r", "\n")
    norm = re.sub(r"(INF[A-Z0-9]{3,8})\s*\n\s*([A-Z0-9]{3,8})", r"\1\2", norm, flags=re.IGNORECASE)
    norm = re.sub(r"(INE[A-Z0-9]{3,8})\s*\n\s*([A-Z0-9]{3,8})", r"\1\2", norm, flags=re.IGNORECASE)

    holdings: List[dict] = []

    # Locate every "Closing Unit Balance:" anchor — guaranteed in every CAMS/KFintech MF folio block!
    closing_pat = re.compile(
        r"Closing\s+Unit\s+Balance\s*:\s*([0-9,]+\.?\d*)"
        r"(?:.*?NAV\s+on\s+([0-9A-Za-z-]+)\s*:\s*(?:INR|Rs\.?)?\s*([0-9,]+\.?\d*))?"
        r"(?:.*?Total\s+Cost\s+Value\s*:\s*(?:INR|Rs\.?)?\s*([0-9,]+\.?\d*))?"
        r"(?:.*?Market\s+Value\s+on\s+[0-9A-Za-z-]+\s*:\s*(?:INR|Rs\.?)?\s*([0-9,]+\.?\d*))?",
        flags=re.IGNORECASE | re.DOTALL,
    )

    # Track ISIN matches so each closing block links to the closest preceding scheme header
    isin_pat = re.compile(r"ISIN\s*:\s*(INF[A-Z0-9]{9})", flags=re.IGNORECASE)
    isin_hits = list(isin_pat.finditer(norm))

    prev_end = 0
    seen_keys = set()

    for cm in closing_pat.finditer(norm):
        units = _to_float(cm.group(1))
        if units <= 0:
            prev_end = cm.end()
            continue

        nav_date = (cm.group(2) or "").strip()
        nav = _to_float(cm.group(3) or "0")
        cost_val = _to_float(cm.group(4) or "0")
        mkt_val = _to_float(cm.group(5) or "0")

        # Sometimes Cost Value / Market Value appear on the same line in a slightly different order
        tail_snip = norm[cm.start():min(len(norm), cm.end() + 180)]
        if cost_val <= 0:
            mc = re.search(r"Cost\s+Value\s*:\s*(?:INR|Rs\.?)?\s*([0-9,]+\.?\d*)", tail_snip, flags=re.IGNORECASE)
            if mc:
                cost_val = _to_float(mc.group(1))
        if mkt_val <= 0:
            mm = re.search(r"Market\s+Value(?:\s+on\s+[0-9A-Za-z-]+)?\s*:\s*(?:INR|Rs\.?)?\s*([0-9,]+\.?\d*)", tail_snip, flags=re.IGNORECASE)
            if mm:
                mkt_val = _to_float(mm.group(1))
        if nav <= 0 and mkt_val > 0 and units > 0:
            nav = mkt_val / units
        if mkt_val <= 0 and nav > 0 and units > 0:
            mkt_val = nav * units

        # Find closest preceding ISIN hit
        best_isin = None
        for ih in isin_hits:
            if ih.start() < cm.start() and ih.start() >= max(0, prev_end - 80):
                best_isin = ih
        if best_isin is None:
            # Fallback: search slightly further back
            for ih in reversed(isin_hits):
                if ih.start() < cm.start():
                    best_isin = ih
                    break

        isin = ""
        scheme_code = ""
        scheme_name = "Mutual Fund Scheme"
        advisor = ""
        registrar = "CAMS"

        if best_isin is not None:
            isin = best_isin.group(1).upper()
            win_start = max(0, best_isin.start() - 280)
            win_end = min(len(norm), best_isin.end() + 120)
            hdr_window = norm[win_start:win_end]

            # Look for the line(s) right before ISIN that start with scheme code like "P8017-" or "128F-"
            before = norm[win_start:best_isin.start()]
            lines = [ln.strip() for ln in before.split("\n") if ln.strip()]
            # Pick last 1–2 lines avoiding folio/nominee/opening noise
            hdr_lines: List[str] = []
            for ln in reversed(lines):
                low_ln = ln.lower()
                if any(skip in low_ln for skip in ("nominee", "folio no", "pan:", "kyc", "email", "mobile", "address", "exit load", "entry load", "closing unit")):
                    if hdr_lines:
                        break
                    continue
                hdr_lines.append(ln)
                if re.match(r"^[A-Z0-9]{2,12}\s*-\s*", ln) or len(hdr_lines) >= 2:
                    break
            raw_hdr = " ".join(reversed(hdr_lines))
            scheme_code, scheme_name = _clean_scheme_name(raw_hdr)

            ma = re.search(r"Advisor\s*:\s*([A-Z0-9-]+)", hdr_window, flags=re.IGNORECASE)
            if ma:
                advisor = ma.group(1).strip()
            mr = re.search(r"Registrar\s*:\s*(CAMS|KFINTECH|FTAMIL|KARVY)", hdr_window, flags=re.IGNORECASE)
            if mr:
                registrar = mr.group(1).upper()

        avg_nav = (cost_val / units) if (cost_val > 0 and units > 0) else nav
        plan = "direct" if "direct" in scheme_name.lower() else "regular"
        key = f"{isin}|{round(units, 3)}|{round(cost_val, 0)}"
        if key in seen_keys:
            prev_end = cm.end()
            continue
        seen_keys.add(key)

        holdings.append({
            "symbol": isin or scheme_code or scheme_name[:18].upper().replace(" ", ""),
            "name": scheme_name or isin,
            "scheme_code": scheme_code,
            "isin": isin,
            "asset_type": "mf",
            "sector": _infer_mf_category(scheme_name),
            "qty": round(units, 3),
            "avg_price": round(avg_nav, 4),
            "price": round(nav, 4),
            "cost_value": round(cost_val, 2),
            "market_value": round(mkt_val, 2),
            "nav_date": nav_date,
            "plan": plan,
            "advisor": advisor,
            "registrar": registrar,
        })
        prev_end = cm.end()

    return holdings


def parse_cams_pdf_bytes(pdf_bytes: bytes, password: str = "") -> Dict:
    """Unlock (if needed) and parse a CAMS / KFintech CAS PDF entirely in memory."""
    try:
        import pymupdf
    except Exception:
        return {"ok": False, "error": "PDF parser (pymupdf) is not installed on the server.", "holdings": []}

    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        return {"ok": False, "error": f"Could not open PDF file: {exc}", "holdings": []}

    if doc.needs_pass:
        if not password:
            doc.close()
            return {
                "ok": False,
                "password_required": True,
                "error": "This CAS PDF is password-protected. Please enter your CAS password (usually the one set on CAMS/KFintech email request) and click Import again.",
                "holdings": [],
            }
        auth = doc.authenticate(password)
        if not auth:
            doc.close()
            return {
                "ok": False,
                "password_required": True,
                "error": "Incorrect PDF password. Please double-check and try again (processed in memory only — never saved).",
                "holdings": [],
            }

    pages_text = "\n".join(page.get_text("text") for page in doc)
    page_count = len(doc)
    doc.close()

    holdings = parse_cams_text(pages_text)
    if not holdings:
        return {
            "ok": False,
            "pages": page_count,
            "error": "Unlocked PDF successfully, but no CAMS/KFintech Closing Unit Balance blocks were found. Make sure you uploaded a Detailed/Summary CAS statement.",
            "holdings": [],
        }

    return {
        "ok": True,
        "pages": page_count,
        "count": len(holdings),
        "holdings": holdings,
    }
