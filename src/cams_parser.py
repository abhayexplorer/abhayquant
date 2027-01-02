"""In-Memory CAMS / KFintech CAS PDF & Text Parser (Row-Locked, Multi-Folio Safe).

Key accuracy guarantees:
  1. Visual row reconstruction via PyMuPDF word coordinates (`y0` baseline grouping)
     so multi-column summary & closing-balance rows never scramble vertically.
  2. Strict single-block bounding — ZERO cross-folio `re.DOTALL` bleed!
  3. Supports BOTH Detailed CAS (`Closing Unit Balance:`) AND Summary CAS tables.
  4. Handles multiple folios under the same ISIN (tracks `folio_no` accurately).
  5. Cross-checks every scheme (`units * nav ≈ market_value`) and compares against
     the PDF's own `Total` row from Page 1 Portfolio Summary.

Security: Bytes & passwords are processed strictly in memory and never written to disk.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple


def _to_float(val: str) -> float:
    if val is None:
        return 0.0
    s = str(val).strip()
    if not s:
        return 0.0
    neg = False
    if s.startswith("(") and s.endswith(")"):
        neg = True
        s = s[1:-1]
    s = (
        s.replace("INR", "")
        .replace("Rs.", "")
        .replace("Rs", "")
        .replace("₹", "")
        .replace("$", "")
        .replace(",", "")
        .strip()
    )
    s = re.sub(r"\s+", "", s)
    if s.startswith("-"):
        neg = True
        s = s[1:]
    try:
        num = float(s)
        return -num if neg else num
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
    """Return (scheme_code, clean_scheme_name) from a CAMS / KFintech header line."""
    txt = re.sub(r"\s+", " ", (raw_header or "")).strip()
    txt = re.split(r"Registrar\s*:", txt, flags=re.IGNORECASE)[0].strip()
    txt = re.split(r"-\s*ISIN\s*:", txt, flags=re.IGNORECASE)[0].strip()
    txt = re.split(r"\bISIN\s*:", txt, flags=re.IGNORECASE)[0].strip()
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


def _extract_pdf_lines_sorted(doc) -> List[str]:
    """Reconstruct exact horizontal visual lines using PyMuPDF word coordinates."""
    all_lines: List[str] = []
    for page in doc:
        words = page.get_text("words")  # (x0, y0, x1, y1, word, block, line, word_no)
        if not words:
            continue
        # Sort roughly top-to-bottom then left-to-right
        words.sort(key=lambda w: (round(w[1] / 3.5), w[0]))
        rows: List[Tuple[float, List[Tuple[float, str]]]] = []
        for x0, y0, x1, y1, txt, *_ in words:
            ym = (y0 + y1) / 2.0
            if rows and abs(rows[-1][0] - ym) <= 3.8:
                rows[-1][1].append((x0, txt))
            else:
                rows.append((ym, [(x0, txt)]))
        for _, items in rows:
            items.sort(key=lambda t: t[0])
            line_str = " ".join(t[1] for t in items).strip()
            if line_str:
                all_lines.append(line_str)
    return all_lines


def _extract_summary_totals(lines: List[str]) -> Dict[str, Optional[float]]:
    """Read the official Page-1 Portfolio Summary `Total <cost> <market>` row if present."""
    for ln in lines[:120]:
        low = ln.lower()
        if re.match(r"^total\s+", low) and "cost" not in low:
            nums = re.findall(r"[0-9,]+\.\d{2}", ln)
            if len(nums) >= 2:
                vals = [_to_float(x) for x in nums]
                # Usually [cost_value, market_value]
                if vals[0] > 0 and vals[-1] > 0:
                    return {"summary_cost": vals[0], "summary_market": vals[-1]}
    return {"summary_cost": None, "summary_market": None}


def _extract_folio_from_context(ctx_lines: List[str]) -> str:
    for ln in reversed(ctx_lines):
        m = re.search(r"Folio\s*No\s*:\s*([0-9A-Za-z/\-\s]{3,28}?)(?:\s{2,}|PAN|KYC|Email|Mobile|$)", ln, flags=re.IGNORECASE)
        if m:
            return re.sub(r"\s+", "", m.group(1)).strip()
    return ""


def _parse_summary_table_lines(lines: List[str]) -> List[dict]:
    """Fallback parser for CAMS/KFintech CAS **Summary** tables (no Closing Unit Balance)."""
    holdings: List[dict] = []
    # Match rows containing a mutual fund ISIN (`INF...`) + at least 3 decimal numbers (Cost, Units, NAV, MktVal)
    row_re = re.compile(r"\b(INF[A-Z0-9]{9})\b", flags=re.IGNORECASE)
    for idx, ln in enumerate(lines):
        m_isin = row_re.search(ln)
        if not m_isin:
            continue
        # Combine with next line only if next line has no ISIN and looks like numeric continuation
        combo = ln
        if idx + 1 < len(lines) and not row_re.search(lines[idx + 1]):
            if re.search(r"\d+\.\d{2,4}", lines[idx + 1]) and not re.search(r"closing\s+unit|total\s+", lines[idx + 1], flags=re.IGNORECASE):
                combo = f"{ln} {lines[idx + 1]}"
        # Skip detailed folio headers (which have "ISIN:" and "Registrar :" without summary columns)
        if re.search(r"\bISIN\s*:", ln, flags=re.IGNORECASE) and len(re.findall(r"[0-9,]+\.\d{2,4}", combo)) < 3:
            continue

        nums = re.findall(r"[0-9,]+\.\d{2,4}", combo)
        if len(nums) < 4:
            continue

        # Standard CAMS Summary order after scheme name: Cost Value | Unit Balance | NAV Date | NAV | Market Value
        # Check the last 4 numeric values
        cost_v = _to_float(nums[-4])
        units = _to_float(nums[-3])
        nav = _to_float(nums[-2])
        mkt_v = _to_float(nums[-1])
        if units <= 0 or nav <= 0:
            continue
        # Validate units * nav ≈ market_value (or detect swapped order: units, nav, cost, mkt)
        if mkt_v > 0 and abs(units * nav - mkt_v) > max(5.0, mkt_v * 0.02):
            # Try alternate column order: Cost | Units | NAV | Mkt not matching -> skip unsafe row
            continue

        isin = m_isin.group(1).upper()
        # Extract folio (first token before ISIN if numeric)
        before_isin = combo[:m_isin.start()].strip()
        m_fol = re.search(r"([0-9][0-9/]{3,22})", before_isin)
        folio = m_fol.group(1) if m_fol else ""

        after_isin = combo[m_isin.end():].strip()
        # Strip trailing numbers & date to isolate scheme name
        name_part = re.split(r"\s+[0-9,]+\.\d{2,4}\s+", after_isin)[0].strip()
        name_part = re.sub(r"\b(CAMS|KFINTECH|FTAMIL)\b", "", name_part, flags=re.IGNORECASE).strip(" -|")
        code, clean_name = _clean_scheme_name(name_part or isin)
        m_dt = re.search(r"\b(\d{2}-[A-Za-z]{3}-\d{4})\b", combo)
        nav_date = m_dt.group(1) if m_dt else ""
        m_reg = re.search(r"\b(CAMS|KFINTECH|FTAMIL)\b", combo, flags=re.IGNORECASE)
        registrar = m_reg.group(1).upper() if m_reg else "CAMS"

        avg_nav = (cost_v / units) if cost_v > 0 else nav
        plan = "direct" if "direct" in clean_name.lower() else "regular"
        holdings.append({
            "symbol": isin,
            "name": clean_name or isin,
            "scheme_code": code,
            "isin": isin,
            "folio_no": folio,
            "asset_type": "mf",
            "sector": _infer_mf_category(clean_name),
            "qty": round(units, 3),
            "avg_price": round(avg_nav, 4),
            "price": round(nav, 4),
            "cost_value": round(cost_v, 2),
            "market_value": round(mkt_v, 2),
            "nav_date": nav_date,
            "plan": plan,
            "advisor": "",
            "registrar": registrar,
        })
    return holdings


def parse_cams_lines_detailed(lines: List[str]) -> Tuple[List[dict], List[str]]:
    """Strict line-bounded parser for Detailed CAMS / KFintech CAS statements."""
    # Pre-fix wrapped ISINs across adjacent lines: `ISIN: INF109K` + `01Y07`
    fixed: List[str] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if i + 1 < len(lines):
            if re.search(r"\b(INF|INE)[A-Z0-9]{3,8}\s*$", ln, flags=re.IGNORECASE) and re.match(r"^[A-Z0-9]{3,8}(?:\(|\s|$)", lines[i + 1], flags=re.IGNORECASE):
                ln = re.sub(r"((?:INF|INE)[A-Z0-9]{3,8})\s*$", r"\1", ln, flags=re.IGNORECASE) + lines[i + 1]
                i += 2
                fixed.append(ln)
                continue
        fixed.append(ln)
        i += 1

    holdings: List[dict] = []
    warnings: List[str] = []
    seen_keys = set()

    # Walk line-by-line tracking current scheme block (ZERO cross-folio bleed!)
    cur_folio = ""
    cur_isin = ""
    cur_code = ""
    cur_name = ""
    cur_advisor = ""
    cur_registrar = "CAMS"
    recent_lines: List[str] = []

    for idx, ln in enumerate(fixed):
        recent_lines.append(ln)
        if len(recent_lines) > 12:
            recent_lines.pop(0)

        # Update folio whenever seen
        mf = re.search(r"Folio\s*No\s*:\s*([0-9A-Za-z/\-]+)", ln, flags=re.IGNORECASE)
        if mf:
            cur_folio = mf.group(1).strip()

        # Update scheme header whenever an ISIN line is encountered (inside detailed section)
        mi = re.search(r"\bISIN\s*:\s*(INF[A-Z0-9]{9})\b", ln, flags=re.IGNORECASE)
        if mi:
            cur_isin = mi.group(1).upper()
            # Reconstruct header from previous line + current line (if scheme started on previous line)
            hdr_parts = []
            if idx > 0 and not re.search(r"folio\s*no|pan:|kyc|nominee|closing\s+unit|exit\s+load|email|mobile|address", fixed[idx - 1], flags=re.IGNORECASE):
                if re.match(r"^[A-Z0-9]{2,12}\s*-\s*", fixed[idx - 1]) or "fund" in fixed[idx - 1].lower():
                    hdr_parts.append(fixed[idx - 1])
            hdr_parts.append(ln)
            raw_hdr = " ".join(hdr_parts)
            cur_code, cur_name = _clean_scheme_name(raw_hdr)

            ma = re.search(r"Advisor\s*:\s*([A-Z0-9-]+)", ln, flags=re.IGNORECASE)
            cur_advisor = ma.group(1).strip() if ma else ""
            if not cur_advisor and idx + 1 < len(fixed):
                ma2 = re.search(r"Advisor\s*:\s*([A-Z0-9-]+)", fixed[idx + 1], flags=re.IGNORECASE)
                if ma2:
                    cur_advisor = ma2.group(1).strip()

            mr = re.search(r"Registrar\s*:\s*(CAMS|KFINTECH|FTAMIL|KARVY)", raw_hdr, flags=re.IGNORECASE)
            if mr:
                cur_registrar = mr.group(1).upper()
            else:
                cur_registrar = "CAMS"
            continue

        # Parse ONLY when anchored on `Closing Unit Balance:`
        m_close = re.search(r"Closing\s+Unit\s+Balance\s*:\s*([0-9,]+\.?\d*)", ln, flags=re.IGNORECASE)
        if not m_close:
            continue

        # Build STRICT local row text: current line + at most 1 continuation line IF it doesn't start a new block
        row_txt = ln
        if idx + 1 < len(fixed):
            nxt = fixed[idx + 1]
            if not re.search(r"Closing\s+Unit\s+Balance|Folio\s*No|ISIN\s*:|Opening\s+Unit|Entry\s+Load|Exit\s+Load|Current\s*:", nxt, flags=re.IGNORECASE):
                if re.search(r"NAV\s+on|Cost\s+Value|Market\s+Value|Valuation\s+on", nxt, flags=re.IGNORECASE):
                    row_txt = f"{ln} {nxt}"

        units = _to_float(m_close.group(1))
        if units <= 0:
            # Reset scheme after zero-balance closed folio
            continue

        # Extract NAV + date strictly from `row_txt`
        m_nav = re.search(r"NAV\s+on\s+([0-9A-Za-z-]+)\s*:\s*(?:INR|Rs\.?|₹)?\s*([0-9,]+\.?\d*)", row_txt, flags=re.IGNORECASE)
        nav_date = m_nav.group(1).strip() if m_nav else ""
        nav = _to_float(m_nav.group(2)) if m_nav else 0.0

        # Extract Total Cost Value strictly from `row_txt`
        m_cost = re.search(r"(?:Total\s+)?Cost\s+Value\s*:\s*(?:INR|Rs\.?|₹)?\s*([0-9,]+\.?\d*)", row_txt, flags=re.IGNORECASE)
        cost_val = _to_float(m_cost.group(1)) if m_cost else 0.0

        # Extract Market Value / Valuation strictly from `row_txt`
        m_mkt = re.search(r"(?:Market\s+Value|Valuation)(?:\s+on\s+[0-9A-Za-z-]+)?\s*:\s*(?:INR|Rs\.?|₹)?\s*([0-9,]+\.?\d*)", row_txt, flags=re.IGNORECASE)
        mkt_val = _to_float(m_mkt.group(1)) if m_mkt else 0.0

        # Math sanity cross-checks!
        if nav <= 0 and mkt_val > 0 and units > 0:
            nav = mkt_val / units
            warnings.append(f"{cur_name or cur_isin}: NAV inferred from Market Value / Units.")
        elif mkt_val <= 0 and nav > 0 and units > 0:
            mkt_val = units * nav
            warnings.append(f"{cur_name or cur_isin}: Market Value computed from Units * NAV.")
        elif nav > 0 and mkt_val > 0:
            expected_mkt = units * nav
            if expected_mkt > 0 and abs(expected_mkt - mkt_val) > max(10.0, expected_mkt * 0.02):
                warnings.append(
                    f"{cur_name or cur_isin}: Units*NAV ({expected_mkt:,.2f}) differed from Market Value ({mkt_val:,.2f}) — check folio row."
                )

        if not cur_isin and not cur_name:
            continue

        avg_nav = (cost_val / units) if (cost_val > 0 and units > 0) else nav
        plan = "direct" if "direct" in (cur_name or "").lower() else "regular"
        dedup_key = f"{cur_isin}|{cur_folio}|{round(units, 3)}|{round(cost_val, 0)}"
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)

        holdings.append({
            "symbol": cur_isin or cur_code or cur_name[:18].upper().replace(" ", ""),
            "name": cur_name or cur_isin,
            "scheme_code": cur_code,
            "isin": cur_isin,
            "folio_no": cur_folio,
            "asset_type": "mf",
            "sector": _infer_mf_category(cur_name),
            "qty": round(units, 3),
            "avg_price": round(avg_nav, 4),
            "price": round(nav, 4),
            "cost_value": round(cost_val, 2),
            "market_value": round(mkt_val, 2),
            "nav_date": nav_date,
            "plan": plan,
            "advisor": cur_advisor,
            "registrar": cur_registrar,
        })

    return holdings, warnings


def parse_cams_text(text: str) -> List[dict]:
    """Parse pasted / plain-text CAMS or KFintech CAS text."""
    if not text or not text.strip():
        return []
    lines = [ln.strip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if ln.strip()]
    holdings, _ = parse_cams_lines_detailed(lines)
    if not holdings:
        holdings = _parse_summary_table_lines(lines)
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
                "error": "This CAS PDF is password-protected. Please enter your CAS password and click Unlock & Import.",
                "holdings": [],
            }
        if not doc.authenticate(password):
            doc.close()
            return {
                "ok": False,
                "password_required": True,
                "error": "Incorrect PDF password. Please double-check and try again (in-memory only — never saved).",
                "holdings": [],
            }

    lines = _extract_pdf_lines_sorted(doc)
    page_count = len(doc)
    doc.close()

    summary_totals = _extract_summary_totals(lines)
    holdings, warnings = parse_cams_lines_detailed(lines)
    parser_mode = "Detailed CAS"

    # If no Closing Unit Balance lines were found, try Summary CAS table
    if not holdings:
        holdings = _parse_summary_table_lines(lines)
        parser_mode = "Summary CAS"

    if not holdings:
        return {
            "ok": False,
            "pages": page_count,
            "error": "Unlocked PDF successfully, but no CAMS/KFintech Mutual Fund holdings were detected. Please upload a Detailed or Summary CAS PDF.",
            "holdings": [],
        }

    parsed_cost = round(sum(h["cost_value"] for h in holdings), 2)
    parsed_market = round(sum(h["market_value"] for h in holdings), 2)

    reconciled = True
    if summary_totals["summary_cost"] and abs(summary_totals["summary_cost"] - parsed_cost) > max(50.0, summary_totals["summary_cost"] * 0.01):
        reconciled = False
        warnings.append(
            f"Parsed Cost (₹{parsed_cost:,.2f}) differs from PDF Summary Total (₹{summary_totals['summary_cost']:,.2f})."
        )
    if summary_totals["summary_market"] and abs(summary_totals["summary_market"] - parsed_market) > max(50.0, summary_totals["summary_market"] * 0.01):
        reconciled = False
        warnings.append(
            f"Parsed Market Value (₹{parsed_market:,.2f}) differs from PDF Summary Total (₹{summary_totals['summary_market']:,.2f})."
        )

    return {
        "ok": True,
        "pages": page_count,
        "parser_mode": parser_mode,
        "count": len(holdings),
        "totals": {
            "parsed_cost": parsed_cost,
            "parsed_market": parsed_market,
            "pdf_summary_cost": summary_totals["summary_cost"],
            "pdf_summary_market": summary_totals["summary_market"],
            "reconciled": reconciled,
        },
        "warnings": warnings,
        "holdings": holdings,
    }
