"""Institutional Sell-Side Equity Research PDF & Excel (.xlsx) Report Exporter.

Strictly pure fundamental equity research — ZERO algo, CPR, backtest, or strategy leakage.
All embedded charts are clean institutional **Line Charts ONLY**.

Included sections (each selectable):
  - summary    : Cover banner, key metrics, business overview, investment thesis, strengths & risks
  - valuation  : 8-model fair value table, consensus & quality score
  - financials : Quarterly P&L, Annual P&L, Balance Sheet, Cash Flow & Shareholding
  - chart      : 1-Year Close Price **Line Chart** (no candlesticks, no strategy overlays)
  - peers      : Auto-matched sector peer benchmarking table
  - reports    : Recent & archived institutional brokerage research coverage
"""

from __future__ import annotations

import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import openpyxl
import pandas as pd
from openpyxl.chart import LineChart, Reference
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import (
    HRFlowable,
    Image as RLImage,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from src.data_loader import fetch_ohlcv
from src.fundamentals import get_stock_fundamentals
from src.indian_stocks import resolve_symbol_alias
from src.research_reports import search_stock_research_reports
from src.stock_intel import detect_peer_group


DEFAULT_SECTIONS = {
    "summary": True,
    "valuation": True,
    "financials": True,
    "chart": True,
    "peers": True,
    "reports": True,
}


def _cur_sym(currency: str, symbol: str) -> str:
    c = (currency or "").upper()
    if c == "USD" or (symbol and not (symbol.endswith(".NS") or symbol.endswith(".BO") or symbol.startswith("^"))):
        return "$"
    return "₹"


def _pdf_cur(cur: str) -> str:
    return "$" if cur == "$" else "Rs. "


def _pdf_txt(val: Any) -> str:
    return str(val or "").replace("₹", "Rs. ").replace("—", "-").replace("&", "&amp;")


def _fmt_num(v: Any, dec: int = 2) -> str:
    if v is None or v == "":
        return "—"
    try:
        x = float(v)
        if np.isnan(x) or np.isinf(x):
            return "—"
        return f"{x:,.{dec}f}"
    except Exception:
        return str(v)


def _norm_sym(symbol: str) -> str:
    raw = (symbol or "SBIN.NS").strip().upper()
    try:
        s = resolve_symbol_alias(raw)
    except Exception:
        s = raw
    if not (s.endswith(".NS") or s.endswith(".BO") or s.startswith("^") or "-" in s or "=" in s):
        if raw in ("NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA", "AVGO", "AMD", "NFLX", "JPM", "LLY", "ORCL", "CRM", "COST"):
            return raw
        return f"{s}.NS"
    return s


def collect_stock_export_bundle(symbol: str) -> dict:
    """Gather pure fundamental equity research intelligence in parallel."""
    sym = _norm_sym(symbol)

    def _f_fund():
        try:
            return get_stock_fundamentals(sym, use_screener=True, force_refresh=False)
        except Exception:
            return {}

    def _f_ohlcv():
        try:
            return fetch_ohlcv(symbol=sym, interval="1d", period="2y", use_cache=True)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_f = pool.submit(_f_fund)
        fut_o = pool.submit(_f_ohlcv)
        fund_data = fut_f.result() or {}
        raw_df = fut_o.result()

    name = fund_data.get("name") or sym
    currency = fund_data.get("currency") or ("INR" if (sym.endswith(".NS") or sym.endswith(".BO") or sym.startswith("^")) else "USD")

    def _f_reports():
        try:
            return search_stock_research_reports(symbol=sym, name=name, force_refresh=False)
        except Exception:
            return {"reports": []}

    def _f_peers():
        try:
            pg = detect_peer_group(sym, sector=fund_data.get("sector") or "", industry=fund_data.get("industry") or "")
            items = (pg.get("items") or pg.get("peers") or [])[:7] if isinstance(pg, dict) else []
            syms = []
            for p_sym in items:
                ps = p_sym[0] if isinstance(p_sym, (list, tuple)) else (p_sym.get("symbol") if isinstance(p_sym, dict) else str(p_sym))
                if ps:
                    syms.append(ps)
            def _load_one(ps_code: str):
                try:
                    pd_d = get_stock_fundamentals(ps_code, use_screener=False, force_refresh=False)
                    pf = pd_d.get("fundamentals") or {}
                    pv = pd_d.get("valuation") or {}
                    return {
                        "symbol": pd_d.get("symbol") or ps_code,
                        "name": pd_d.get("name") or ps_code,
                        "price": pf.get("price"),
                        "pe": pf.get("pe"),
                        "pb": pf.get("pb"),
                        "roe_pct": pf.get("roe_pct"),
                        "ev_ebitda": pf.get("ev_ebitda"),
                        "debt_to_equity": pf.get("debt_to_equity"),
                        "fair_value": pv.get("median_fair_value") or pv.get("composite_fair_value"),
                        "upside_pct": pv.get("upside_downside_pct"),
                        "verdict": pv.get("verdict") or "—",
                    }
                except Exception:
                    return None
            with ThreadPoolExecutor(max_workers=4) as ppool:
                return [x for x in ppool.map(_load_one, syms) if x is not None]
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=2) as pool:
        f_rep = pool.submit(_f_reports)
        f_pr = pool.submit(_f_peers)
        rep_data = f_rep.result() or {"reports": []}
        peers = f_pr.result() or []

    # Pure 1-Year Close Price series (NO candlesticks, NO algo/CPR lines!)
    price_series: List[dict] = []
    if raw_df is not None and not raw_df.empty:
        c_s = raw_df["Close"].astype(float)
        tail_idx = raw_df.index[-252:]
        for ts in tail_idx:
            price_series.append({
                "date": str(pd.to_datetime(ts).date()),
                "close": round(float(c_s.loc[ts]), 2),
            })

    # Deduplicate & clean low-signal generic research headlines
    seen_titles = set()
    clean_reports = []
    name_low = name.strip().lower()
    for rp in (rep_data.get("reports") or []):
        ttl = str(rp.get("title") or "").strip()
        fm = str(rp.get("firm") or "").strip()
        tl = ttl.lower()
        if not ttl or len(ttl) < 22 or tl == fm.lower() or tl == name_low or tl in seen_titles or fm.lower() in ("facebook", "instagram", "twitter", "x.com", "reddit"):
            continue
        seen_titles.add(tl)
        clean_reports.append(rp)
        if len(clean_reports) >= 40:
            break

    return {
        "symbol": sym,
        "name": name,
        "currency": currency,
        "cur_sym": _cur_sym(currency, sym),
        "generated_at": datetime.now(timezone.utc).strftime("%d %b %Y, %H:%M UTC"),
        "fundamentals_data": fund_data,
        "price_series": price_series,
        "peers": peers,
        "reports": clean_reports,
    }


def _make_price_line_chart_png(dates: List[str], closes: List[float], title: str, ylabel: str) -> bytes:
    """Render a crisp institutional sell-side **Close Price Line Chart** (PNG)."""
    fig, ax = plt.subplots(figsize=(7.2, 2.55), dpi=180)
    fig.patch.set_facecolor("#ffffff")
    ax.set_facecolor("#f8fafc")

    x = np.arange(len(dates))
    lo = min(closes)
    hi = max(closes)
    pad = max((hi - lo) * 0.08, hi * 0.01)
    ax.plot(x, closes, color="#0f4c81", linewidth=1.9, label="Close Price")
    ax.fill_between(x, closes, lo - pad, color="#1765c1", alpha=0.08)
    ax.set_ylim(lo - pad, hi + pad)

    ax.set_title(title, fontsize=9.8, fontweight="bold", color="#0f172a", loc="left", pad=8)
    ax.set_ylabel(ylabel, fontsize=7.8, color="#475569")
    ax.grid(True, linestyle="-", linewidth=0.4, color="#e2e8f0")
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#cbd5e1")
    ax.spines["bottom"].set_color("#cbd5e1")
    ax.tick_params(axis="both", labelsize=7.4, colors="#475569")

    if len(dates) > 1:
        step = max(1, len(dates) // 6)
        ticks = list(range(0, len(dates), step))
        if ticks[-1] != len(dates) - 1:
            ticks.append(len(dates) - 1)
        ax.set_xticks(ticks)
        ax.set_xticklabels([dates[i] for i in ticks], fontsize=7)

    plt.tight_layout(pad=0.8)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=180, facecolor="#ffffff")
    plt.close(fig)
    return buf.getvalue()


def build_stock_excel_bytes(bundle: dict, sections: Optional[Dict[str, bool]] = None) -> bytes:
    """Build a polished institutional Excel (.xlsx) Equity Research Workbook (Line Chart ONLY)."""
    sec = {**DEFAULT_SECTIONS, **(sections or {})}
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    navy_fill = PatternFill("solid", fgColor="0F2942")
    accent_fill = PatternFill("solid", fgColor="1765C1")
    sub_fill = PatternFill("solid", fgColor="F4F7FA")
    hi_fill = PatternFill("solid", fgColor="E8F1FB")
    hdr_font = Font(color="FFFFFF", bold=True, size=10)
    banner_font = Font(color="FFFFFF", bold=True, size=14)
    banner_sub = Font(color="CBD5E1", size=9.5)
    sec_font = Font(color="0F2942", bold=True, size=10.5)
    bold_font = Font(color="15202B", bold=True, size=9.8)
    body_font = Font(color="1E293B", size=9.5)
    thin = Side(style="thin", color="D4DCE4")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    sym = bundle["symbol"]
    name = bundle["name"]
    cur = bundle["cur_sym"]
    fd = bundle["fundamentals_data"] or {}
    f = fd.get("fundamentals") or {}
    v = fd.get("valuation") or {}
    summ = fd.get("summary") or {}
    bp = fd.get("business_profile") or {}

    def _style_hdr_row(ws, row_idx: int, ncols: int, fill=None):
        fl = fill or navy_fill
        for col in range(1, ncols + 1):
            c = ws.cell(row=row_idx, column=col)
            c.fill = fl
            c.font = hdr_font
            c.alignment = Alignment(vertical="center", horizontal="left", wrap_text=True)
            c.border = border
        ws.row_dimensions[row_idx].height = 22

    def _autofit(ws, max_w: int = 46):
        for col_cells in ws.columns:
            length = 11
            for cell in col_cells:
                val = "" if cell.value is None else str(cell.value)
                length = max(length, min(max_w, len(val) + 3))
            ws.column_dimensions[get_column_letter(col_cells[0].column)].width = length

    # 1. Executive Summary
    if sec.get("summary"):
        ws = wb.create_sheet("Executive Summary")
        ws.views.sheetView[0].showGridLines = False
        ws.merge_cells("A1:D1")
        ws.merge_cells("A2:D2")
        ws["A1"] = f"ABHAYQUANT EQUITY RESEARCH  |  {name} ({sym})"
        ws["A1"].font = banner_font
        ws["A1"].fill = navy_fill
        ws["A1"].alignment = Alignment(vertical="center", indent=1)
        ws.row_dimensions[1].height = 30
        ws["A2"] = f"Institutional Research Report  ·  Sector: {fd.get('sector') or '—'}  ·  Exchange: {fd.get('exchange') or '—'}  ·  Generated: {bundle['generated_at']}"
        ws["A2"].font = banner_sub
        ws["A2"].fill = accent_fill
        ws["A2"].alignment = Alignment(vertical="center", indent=1)
        ws.row_dimensions[2].height = 19

        r = 4
        ws.cell(row=r, column=1, value="Key Financial Metric")
        ws.cell(row=r, column=2, value="Value")
        ws.cell(row=r, column=3, value="Valuation & Quality")
        ws.cell(row=r, column=4, value="Value")
        _style_hdr_row(ws, r, 4)

        left_rows = [
            ("Current Market Price", f"{cur}{_fmt_num(f.get('price'))}"),
            ("Day Change %", f"{_fmt_num(f.get('day_change_pct'))}%"),
            ("Market Capitalization", f.get("market_cap_label") or _fmt_num(f.get("market_cap_cr"))),
            ("52-Week Range", f"{cur}{_fmt_num(f.get('low_52w'))} – {cur}{_fmt_num(f.get('high_52w'))}"),
            ("EPS / Book Value", f"{cur}{_fmt_num(f.get('eps'))} / {cur}{_fmt_num(f.get('book_value'))}"),
            ("Dividend Yield", f"{_fmt_num(f.get('dividend_yield_pct'))}%"),
            ("1-Year Return", f"{_fmt_num(f.get('return_1y_pct'))}%"),
        ]
        right_rows = [
            ("Median Fair Value", f"{cur}{_fmt_num(v.get('median_fair_value') or v.get('composite_fair_value'))}"),
            ("Margin of Safety", f"{_fmt_num(v.get('upside_downside_pct'))}%"),
            ("Research Rating", summ.get("rating") or v.get("verdict") or "—"),
            ("Quality Score", f"{v.get('quality_score') or '—'} / 100"),
            ("P/E vs Industry P/E", f"{_fmt_num(f.get('pe'))}x vs {_fmt_num(f.get('industry_pe'))}x"),
            ("ROE / ROCE", f"{_fmt_num(f.get('roe_pct'))}% / {_fmt_num(f.get('roce_pct'))}%"),
            ("Debt / Equity", _fmt_num(f.get("debt_to_equity"))),
        ]
        for (k1, v1), (k2, v2) in zip(left_rows, right_rows):
            r += 1
            for ci, val, is_k in ((1, k1, True), (2, v1, False), (3, k2, True), (4, v2, False)):
                cell = ws.cell(row=r, column=ci, value=val)
                cell.border = border
                cell.font = bold_font if is_k else body_font
                if is_k:
                    cell.fill = sub_fill
                cell.alignment = Alignment(vertical="center")
            ws.row_dimensions[r].height = 19

        r += 2
        ws.cell(row=r, column=1, value="Company Overview").font = sec_font
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
        r += 1
        ov = ws.cell(row=r, column=1, value=bp.get("story") or fd.get("about") or "Overview not available.")
        ov.font = body_font
        ov.fill = sub_fill
        ov.alignment = Alignment(wrap_text=True, vertical="top")
        ov.border = border
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)
        ws.row_dimensions[r].height = 54

        r += 2
        ws.cell(row=r, column=1, value="Key Investment Strengths").font = sec_font
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        ws.cell(row=r, column=3, value="Key Risks & Watchouts").font = sec_font
        ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=4)
        st_list = summ.get("strengths") or []
        rk_list = summ.get("risks") or []
        for idx in range(max(len(st_list[:6]), len(rk_list[:6]), 1)):
            r += 1
            c_l = ws.cell(row=r, column=1, value=f"• {st_list[idx]}" if idx < len(st_list) else "")
            c_r = ws.cell(row=r, column=3, value=f"• {rk_list[idx]}" if idx < len(rk_list) else "")
            for c_obj, s_col, e_col in ((c_l, 1, 2), (c_r, 3, 4)):
                c_obj.font = body_font
                c_obj.alignment = Alignment(wrap_text=True, vertical="center")
                c_obj.border = border
                ws.merge_cells(start_row=r, start_column=s_col, end_row=r, end_column=e_col)
            ws.row_dimensions[r].height = 24

        r += 2
        disc = ws.cell(row=r, column=1, value="Disclaimer: Generated by AbhayQuant Equity Research (by Abhay Thakur) for informational purposes only. Not SEBI-registered investment advice.")
        disc.font = Font(color="64748B", italic=True, size=8.5)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=4)

        ws.column_dimensions["A"].width = 27
        ws.column_dimensions["B"].width = 26
        ws.column_dimensions["C"].width = 27
        ws.column_dimensions["D"].width = 26

    # 2. Valuation Summary (8 Models)
    if sec.get("valuation") and (v.get("models") or []):
        ws = wb.create_sheet("Valuation Summary")
        hdrs = ["Valuation Model", f"Fair Value ({cur})", "Upside / Downside %", "Verdict", "Methodology", "Analyst Interpretation"]
        for ci, h in enumerate(hdrs, 1):
            ws.cell(row=1, column=ci, value=h)
        _style_hdr_row(ws, 1, len(hdrs))
        for ri, m in enumerate(v.get("models") or [], 2):
            vals = [m.get("name"), m.get("fair_value"), m.get("upside_pct"), m.get("verdict"), m.get("formula"), m.get("gist")]
            for ci, val in enumerate(vals, 1):
                cell = ws.cell(row=ri, column=ci, value=val)
                cell.border = border
                cell.font = bold_font if ci == 1 else body_font
                if ci in (2, 3):
                    cell.alignment = Alignment(horizontal="right", vertical="center")
                elif ci == 6:
                    cell.alignment = Alignment(wrap_text=True, vertical="center")
            ws.row_dimensions[ri].height = 28
        ws.freeze_panes = "A2"
        _autofit(ws, 52)

    # 3. Financial Statements
    if sec.get("financials") and (fd.get("financials") or {}):
        ws = wb.create_sheet("Financial Statements")
        fin = fd.get("financials") or {}
        r = 1
        for key, label in (
            ("quarters", "Quarterly Financial Results"),
            ("profit_loss", "Annual Profit & Loss"),
            ("balance_sheet", "Balance Sheet"),
            ("cash_flow", "Cash Flow Statement"),
            ("shareholding", "Shareholding Pattern (%)"),
        ):
            blk = fin.get(key) or {}
            cols = blk.get("columns") or blk.get("headers") or []
            rows_b = blk.get("rows") or []
            if not cols or not rows_b:
                continue
            ws.cell(row=r, column=1, value=label).font = sec_font
            r += 1
            ws.cell(row=r, column=1, value="Line Item")
            for ci, ch in enumerate(cols, 2):
                ws.cell(row=r, column=ci, value=str(ch))
            _style_hdr_row(ws, r, len(cols) + 1)
            r += 1
            for row_obj in rows_b[:22]:
                ws.cell(row=r, column=1, value=row_obj.get("label") or "").font = bold_font
                ws.cell(row=r, column=1).border = border
                for ci, vv in enumerate(row_obj.get("values") or [], 2):
                    cell = ws.cell(row=r, column=ci, value=vv)
                    cell.border = border
                    cell.font = body_font
                    cell.alignment = Alignment(horizontal="right")
                r += 1
            r += 1
        _autofit(ws, 24)

    # 4. Price History (Strictly Line Chart ONLY — NO candlesticks, NO overlays!)
    ps = bundle.get("price_series") or []
    if sec.get("chart") and ps:
        ws = wb.create_sheet("Price History")
        ws.cell(row=1, column=1, value="Date")
        ws.cell(row=1, column=2, value=f"Close Price ({cur})")
        _style_hdr_row(ws, 1, 2)
        for ri, p_row in enumerate(ps, 2):
            ws.cell(row=ri, column=1, value=p_row["date"]).border = border
            c_cell = ws.cell(row=ri, column=2, value=p_row["close"])
            c_cell.border = border
            c_cell.alignment = Alignment(horizontal="right")
        ws.freeze_panes = "A2"
        _autofit(ws, 20)

        lc = LineChart()
        lc.title = f"{name} ({sym}) — 1-Year Price Performance"
        lc.style = 2
        lc.y_axis.title = f"Price ({cur})"
        lc.x_axis.title = "Date"
        lc.legend = None
        lc.width = 25
        lc.height = 12.5
        lc.add_data(Reference(ws, min_col=2, max_col=2, min_row=1, max_row=len(ps) + 1), titles_from_data=True)
        lc.set_categories(Reference(ws, min_col=1, min_row=2, max_row=len(ps) + 1))
        lc.series[0].graphicalProperties.line.solidFill = "0F4C81"
        lc.series[0].graphicalProperties.line.width = 24000
        ws.add_chart(lc, "D2")

    # 5. Peer Comparison
    if sec.get("peers") and (bundle.get("peers") or []):
        ws = wb.create_sheet("Peer Comparison")
        hdrs = ["Symbol", "Company", "Price", "P/E", "P/B", "ROE %", "EV/EBITDA", "D/E", "Fair Value", "Upside %", "Verdict"]
        for ci, h in enumerate(hdrs, 1):
            ws.cell(row=1, column=ci, value=h)
        _style_hdr_row(ws, 1, len(hdrs))
        for ri, pr in enumerate(bundle["peers"], 2):
            vals = [pr["symbol"], pr["name"], pr["price"], pr["pe"], pr["pb"], pr["roe_pct"], pr["ev_ebitda"], pr["debt_to_equity"], pr["fair_value"], pr["upside_pct"], pr["verdict"]]
            for ci, val in enumerate(vals, 1):
                c = ws.cell(row=ri, column=ci, value=val)
                c.border = border
                c.font = bold_font if pr["symbol"] == sym else body_font
                if pr["symbol"] == sym:
                    c.fill = hi_fill
        ws.freeze_panes = "A2"
        _autofit(ws, 28)

    # 6. Research Coverage
    if sec.get("reports") and (bundle.get("reports") or []):
        ws = wb.create_sheet("Research Coverage")
        hdrs = ["Date", "Institution / Firm", "Rating", "Category", "Target Price", "Report Headline", "Source URL"]
        for ci, h in enumerate(hdrs, 1):
            ws.cell(row=1, column=ci, value=h)
        _style_hdr_row(ws, 1, len(hdrs))
        for ri, rp in enumerate(bundle["reports"], 2):
            vals = [rp.get("date_display"), rp.get("firm"), rp.get("rating"), rp.get("category"), rp.get("target_price") or "—", rp.get("title"), rp.get("url")]
            for ci, vv in enumerate(vals, 1):
                c = ws.cell(row=ri, column=ci, value=vv)
                c.border = border
                c.font = bold_font if ci == 2 else body_font
                if ci == 6:
                    c.alignment = Alignment(wrap_text=True, vertical="center")
        ws.freeze_panes = "A2"
        _autofit(ws, 48)

    if not wb.sheetnames:
        ws = wb.create_sheet("Executive Summary")
        ws["A1"] = f"No sections selected for {sym}."

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_stock_pdf_bytes(bundle: dict, sections: Optional[Dict[str, bool]] = None) -> bytes:
    """Build an institutional sell-side PDF Equity Research Report (Line Chart ONLY, zero algo/CPR)."""
    sec = {**DEFAULT_SECTIONS, **(sections or {})}
    buf = io.BytesIO()
    sym = bundle["symbol"]
    name = bundle["name"]
    cur = _pdf_cur(bundle["cur_sym"])

    def _header_footer(canvas, doc_obj):
        canvas.saveState()
        w, h = A4
        # Thin top accent bar
        canvas.setFillColor(colors.HexColor("#0f2942"))
        canvas.rect(0, h - 6, w, 6, stroke=0, fill=1)
        # Running footer
        canvas.setStrokeColor(colors.HexColor("#d4dce4"))
        canvas.setLineWidth(0.5)
        canvas.line(14 * mm, 11 * mm, w - 14 * mm, 11 * mm)
        canvas.setFont("Helvetica", 7.2)
        canvas.setFillColor(colors.HexColor("#64748b"))
        canvas.drawString(14 * mm, 7.6 * mm, f"AbhayQuant Equity Research  ·  {name} ({sym})  ·  For informational purposes only")
        canvas.drawRightString(w - 14 * mm, 7.6 * mm, f"Page {doc_obj.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=12 * mm,
        bottomMargin=14 * mm,
        title=f"AbhayQuant Equity Research - {sym}",
    )
    styles = getSampleStyleSheet()
    BRAND = ParagraphStyle("BRAND", parent=styles["Normal"], fontSize=8, fontName="Helvetica-Bold", textColor=colors.HexColor("#1765c1"), leading=10, spaceAfter=2, letterSpacing=1.0)
    TITLE = ParagraphStyle("TITLE", parent=styles["Heading1"], fontSize=16.5, leading=20, fontName="Helvetica-Bold", textColor=colors.HexColor("#0f2942"), spaceBefore=0, spaceAfter=2)
    META = ParagraphStyle("META", parent=styles["Normal"], fontSize=8, leading=10.5, textColor=colors.HexColor("#566573"), spaceAfter=0)
    H2 = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=10.2, leading=12.5, textColor=colors.HexColor("#0f2942"), spaceBefore=8, spaceAfter=3.5, fontName="Helvetica-Bold")
    BODY = ParagraphStyle("BODY", parent=styles["Normal"], fontSize=8.1, leading=11.4, textColor=colors.HexColor("#1e293b"))
    SMALL = ParagraphStyle("SMALL", parent=styles["Normal"], fontSize=7.0, leading=9.0, textColor=colors.HexColor("#334155"))
    CELL_B = ParagraphStyle("CELL_B", parent=styles["Normal"], fontSize=7.1, leading=9.0, fontName="Helvetica-Bold", textColor=colors.HexColor("#0f2942"))

    def _tbl(data, col_widths=None, hdr_bg="#0f2942", pad=3.2):
        t = Table(data, colWidths=col_widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(hdr_bg)),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7.1),
            ("LEADING", (0, 0), (-1, -1), 9.0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
            ("TOPPADDING", (0, 0), (-1, -1), pad),
            ("LEFTPADDING", (0, 0), (-1, -1), 4.5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 4.5),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d4dce4")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f7fa")]),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ]))
        return t

    fd = bundle["fundamentals_data"] or {}
    f = fd.get("fundamentals") or {}
    v = fd.get("valuation") or {}
    summ = fd.get("summary") or {}
    bp = fd.get("business_profile") or {}
    rating_txt = str(summ.get("rating") or v.get("verdict") or "WATCH").upper()
    rat_color = "#14794a" if "BUY" in rating_txt or "UNDER" in rating_txt else ("#b92f2f" if "AVOID" in rating_txt or "SELL" in rating_txt or "OVER" in rating_txt else "#9a6000")

    story = []

    # Institutional Cover Masthead (separate paragraphs prevent line overlap)
    left_mast = [
        Paragraph("ABHAYQUANT EQUITY RESEARCH", BRAND),
        Paragraph(_pdf_txt(f"{name} ({sym})"), TITLE),
        Paragraph(_pdf_txt(f"Sector: {fd.get('sector') or '-'}  ·  Exchange: {fd.get('exchange') or '-'}  ·  {bundle['generated_at']}"), META),
    ]
    mast_tbl = Table(
        [[
            left_mast,
            Paragraph(f"<font size='6.8' color='#ffffff'>RATING</font><br/><font size='9.8' color='#ffffff'><b>{_pdf_txt(rating_txt)}</b></font><br/><font size='7.3' color='#e2e8f0'>Fair Val: {cur}{_fmt_num(v.get('median_fair_value') or v.get('composite_fair_value'))}</font>", ParagraphStyle("RB", alignment=1, leading=12.5)),
        ]],
        colWidths=[134 * mm, 48 * mm],
    )
    mast_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("BACKGROUND", (1, 0), (1, 0), colors.HexColor(rat_color)),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
        ("LEFTPADDING", (0, 0), (0, 0), 0),
        ("LEFTPADDING", (1, 0), (1, 0), 6),
        ("RIGHTPADDING", (1, 0), (1, 0), 6),
    ]))
    story.append(mast_tbl)
    story.append(HRFlowable(width="100%", thickness=1.4, color=colors.HexColor("#0f2942"), spaceBefore=4, spaceAfter=7))

    # Executive Summary + KPIs
    if sec.get("summary"):
        kpi_data = [
            ["Current Price", "Market Cap", "52-Week Range", "P/E | P/B", "ROE | ROCE", "Margin of Safety"],
            [
                f"{cur}{_fmt_num(f.get('price'))} ({_fmt_num(f.get('day_change_pct'))}%)",
                f.get("market_cap_label") or _fmt_num(f.get("market_cap_cr")),
                f"{_fmt_num(f.get('low_52w'),0)} - {_fmt_num(f.get('high_52w'),0)}",
                f"{_fmt_num(f.get('pe'),1)}x | {_fmt_num(f.get('pb'),2)}x",
                f"{_fmt_num(f.get('roe_pct'),1)}% | {_fmt_num(f.get('roce_pct'),1)}%",
                f"{_fmt_num(v.get('upside_downside_pct'),1)}%",
            ],
        ]
        story.append(_tbl(kpi_data, col_widths=[34 * mm, 28 * mm, 31 * mm, 28 * mm, 31 * mm, 30 * mm]))
        story.append(Spacer(1, 3))

        story.append(Paragraph("Company Overview", H2))
        story.append(Paragraph(_pdf_txt(bp.get("story") or fd.get("about") or "Overview not available."), BODY))
        story.append(Spacer(1, 3))
        story.append(Paragraph(
            f"<b>Quality Score:</b> {v.get('quality_score') or '-'}/100  ·  "
            f"<b>Debt/Equity:</b> {_fmt_num(f.get('debt_to_equity'))}  ·  "
            f"<b>Dividend Yield:</b> {_fmt_num(f.get('dividend_yield_pct'))}%  ·  "
            f"<b>EPS:</b> {cur}{_fmt_num(f.get('eps'))}  ·  "
            f"<b>1Y Return:</b> {_fmt_num(f.get('return_1y_pct'))}%",
            BODY,
        ))

        str_list = summ.get("strengths") or []
        rsk_list = summ.get("risks") or []
        if str_list or rsk_list:
            story.append(Spacer(1, 5))
            sr_rows = [["Key Investment Strengths", "Key Risks & Watchouts"]]
            for i in range(max(len(str_list[:4]), len(rsk_list[:4]))):
                sr_rows.append([
                    Paragraph(_pdf_txt(f"• {str_list[i]}") if i < len(str_list) else "", SMALL),
                    Paragraph(_pdf_txt(f"• {rsk_list[i]}") if i < len(rsk_list) else "", SMALL),
                ])
            story.append(_tbl(sr_rows, col_widths=[91 * mm, 91 * mm], hdr_bg="#1765c1", pad=3.0))

    # 1-Year Price Performance LINE Chart (clean sell-side line chart ONLY!)
    ps = bundle.get("price_series") or []
    if sec.get("chart") and len(ps) >= 5:
        story.append(Spacer(1, 5))
        png = _make_price_line_chart_png(
            [x["date"] for x in ps],
            [x["close"] for x in ps],
            f"{sym} - 1-Year Share Price Performance",
            f"Price ({cur.strip()})",
        )
        story.append(RLImage(io.BytesIO(png), width=182 * mm, height=58 * mm))

    # 8-Model Valuation Table
    if sec.get("valuation") and (v.get("models") or []):
        story.append(Paragraph("Valuation Summary (Multiple Models)", H2))
        story.append(Paragraph(
            f"<b>Median Fair Value:</b> {cur}{_fmt_num(v.get('median_fair_value') or v.get('composite_fair_value'))}  ·  "
            f"<b>Consensus:</b> {_pdf_txt(v.get('consensus_label') or v.get('verdict') or '-')}  ·  "
            f"<b>Undervalued / Fair / Overvalued:</b> {v.get('under_count', 0)} / {v.get('fair_count', 0)} / {v.get('over_count', 0)}",
            BODY,
        ))
        story.append(Spacer(1, 3))
        vrows = [["Model", "Fair Value", "Upside %", "Verdict", "Analyst Interpretation"]]
        for m in (v.get("models") or [])[:8]:
            vrows.append([
                Paragraph(_pdf_txt(m.get("name") or ""), CELL_B),
                f"{cur}{_fmt_num(m.get('fair_value'))}",
                f"{_fmt_num(m.get('upside_pct'), 1)}%",
                _pdf_txt(m.get("verdict") or "-"),
                Paragraph(_pdf_txt(str(m.get("gist") or "")[:145]), SMALL),
            ])
        story.append(_tbl(vrows, col_widths=[38 * mm, 24 * mm, 17 * mm, 24 * mm, 79 * mm], pad=3.0))

    # Page 2: Financial Statements
    if sec.get("financials") or sec.get("peers") or sec.get("reports"):
        story.append(PageBreak())

    if sec.get("financials") and (fd.get("financials") or {}):
        fin = fd.get("financials") or {}
        for key, title in (("quarters", "Quarterly Financial Results"), ("profit_loss", "Annual Profit &amp; Loss"), ("balance_sheet", "Balance Sheet Summary"), ("shareholding", "Shareholding Pattern (%)")):
            blk = fin.get(key) or {}
            cols = (blk.get("columns") or blk.get("headers") or [])[-6:]
            rows_b = blk.get("rows") or []
            if not cols or not rows_b:
                continue
            story.append(Paragraph(title, H2))
            fdata = [["Line Item"] + [str(c) for c in cols]]
            for ro in rows_b[:9]:
                vals = (ro.get("values") or [])[-len(cols):]
                fdata.append([_pdf_txt(ro.get("label") or "")] + [str(x).replace("₹", "Rs. ") for x in vals])
            cw = [46 * mm] + [22.6 * mm] * len(cols)
            story.append(_tbl(fdata, col_widths=cw, pad=2.8))

    # Page 3: Sector Peer Comparison + Research Coverage + Disclosure (clean balanced finish!)
    if (sec.get("peers") and (bundle.get("peers") or [])) or (sec.get("reports") and (bundle.get("reports") or [])):
        story.append(PageBreak())

    if sec.get("peers") and (bundle.get("peers") or []):
        story.append(Paragraph("Sector Peer Comparison", H2))
        pr_rows = [["Symbol", "Company", "Price", "P/E", "P/B", "ROE %", "Fair Val", "Upside %", "Verdict"]]
        for pr in bundle["peers"][:8]:
            pr_rows.append([
                Paragraph(_pdf_txt(pr["symbol"]), CELL_B),
                Paragraph(_pdf_txt(str(pr["name"])[:24]), SMALL),
                _fmt_num(pr["price"]),
                _fmt_num(pr["pe"], 1),
                _fmt_num(pr["pb"], 2),
                _fmt_num(pr["roe_pct"], 1),
                _fmt_num(pr["fair_value"]),
                f"{_fmt_num(pr['upside_pct'], 1)}%",
                _pdf_txt(pr["verdict"]),
            ])
        story.append(_tbl(pr_rows, col_widths=[27 * mm, 33 * mm, 18 * mm, 13 * mm, 13 * mm, 15 * mm, 19 * mm, 16 * mm, 28 * mm], pad=3.2))

    if sec.get("reports") and (bundle.get("reports") or []):
        story.append(Spacer(1, 5))
        story.append(Paragraph("Institutional Brokerage Research Coverage", H2))
        rr = [["Date", "Institution / Firm", "Rating", "Target", "Report Headline"]]
        for rp in bundle["reports"][:14]:
            rr.append([
                _pdf_txt(rp.get("date_display") or ""),
                Paragraph(_pdf_txt(str(rp.get("firm") or "")[:24]), SMALL),
                Paragraph(_pdf_txt(rp.get("rating") or ""), SMALL),
                _pdf_txt(rp.get("target_price") or "-"),
                Paragraph(_pdf_txt(str(rp.get("title") or "")[:125]), SMALL),
            ])
        story.append(_tbl(rr, col_widths=[18 * mm, 31 * mm, 18 * mm, 19 * mm, 96 * mm], hdr_bg="#1765c1", pad=3.0))

    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#cbd5e1"), spaceAfter=4))
    story.append(Paragraph(
        "<b>Important Disclosure:</b> Prepared by AbhayQuant Equity Research (authored by Abhay Thakur) strictly for informational "
        "and educational purposes. This document does not constitute SEBI-registered investment advice, a solicitation, or an offer "
        "to buy or sell any security. Past performance is not indicative of future results. Investors should consult a licensed financial "
        "advisor before making investment decisions.",
        SMALL,
    ))

    doc.build(story, onFirstPage=_header_footer, onLaterPages=_header_footer)
    return buf.getvalue()
