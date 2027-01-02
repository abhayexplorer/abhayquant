"""AbhayQuant Investor Pitch Deck & Business Plan PDF Generator (A4 Landscape, 6 Pages).

Clean institutional aesthetic matching AbhayQuant's Slate Navy + Blue design system.
All historical metrics reflect actual verified platform capabilities; financial projections
and seed allocations are explicitly labeled as illustrative target models.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Optional

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4, landscape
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

NAVY = "#0f2942"
BLUE = "#1765c1"
SLATE_BG = "#f4f7fa"
BORDER = "#d4dce4"
TEXT = "#1e293b"
MUTED = "#566573"
GREEN = "#14794a"
AMBER = "#9a6000"
RED = "#b92f2f"


def _make_arr_chart_png() -> bytes:
    """Illustrative Year 1-3 ARR & Paying User Target Model (Matplotlib)."""
    fig, ax1 = plt.subplots(figsize=(5.5, 2.5), dpi=180)
    fig.patch.set_facecolor("#ffffff")
    ax1.set_facecolor("#f8fafc")

    labels = ["Year 1\n(Launch)", "Year 2\n(Scale)", "Year 3\n(B2B + Pro)"]
    x = np.arange(len(labels))
    pro_arr = np.array([20.0, 96.0, 260.0])     # INR Lakhs (illustrative)
    adv_arr = np.array([6.0, 45.0, 180.0])      # INR Lakhs (illustrative)
    totals = pro_arr + adv_arr

    b1 = ax1.bar(x, pro_arr, width=0.46, color=BLUE, label="Pro Subscriptions (Rs. L)")
    b2 = ax1.bar(x, adv_arr, width=0.46, bottom=pro_arr, color=NAVY, label="Advisor / B2B Seats (Rs. L)")

    for i, tot in enumerate(totals):
        ax1.text(i, tot + 12, f"Rs. {tot:.0f}L", ha="center", va="bottom", fontsize=8, fontweight="bold", color=NAVY)

    ax1.set_title("Illustrative Target ARR Mix (Rs. Lakhs) — Not Actual Revenue", fontsize=8.4, fontweight="bold", color=NAVY, loc="left", pad=8)
    ax1.set_xticks(x)
    ax1.set_xticklabels(labels, fontsize=7.6, color=TEXT)
    ax1.set_ylim(0, 540)
    ax1.tick_params(axis="y", labelsize=7.2, colors=MUTED)
    ax1.grid(axis="y", linestyle="-", linewidth=0.4, color="#e2e8f0")
    ax1.set_axisbelow(True)
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.spines["left"].set_color("#cbd5e1")
    ax1.spines["bottom"].set_color("#cbd5e1")
    ax1.legend(loc="upper left", frameon=False, fontsize=7.0)

    plt.tight_layout(pad=0.6)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=180, facecolor="#ffffff")
    plt.close(fig)
    return buf.getvalue()


def _make_proceeds_chart_png() -> bytes:
    """Horizontal bar chart of Seed Funding Use of Proceeds (Illustrative)."""
    fig, ax = plt.subplots(figsize=(5.1, 2.35), dpi=180)
    fig.patch.set_facecolor("#ffffff")
    ax.set_facecolor("#f8fafc")

    cats = [
        "Operating Reserve",
        "Growth & Community",
        "Licensing & Compliance",
        "Product & Mobile UX",
        "Engineering & Data Feeds",
    ]
    pcts = [5, 15, 20, 20, 40]
    cols = ["#94a3b8", "#38bdf8", "#e5b04c", GREEN, BLUE]

    y = np.arange(len(cats))
    ax.barh(y, pcts, height=0.56, color=cols)
    for i, p in enumerate(pcts):
        ax.text(p + 1.0, i, f"{p}%", va="center", ha="left", fontsize=7.8, fontweight="bold", color=NAVY)

    ax.set_yticks(y)
    ax.set_yticklabels(cats, fontsize=7.6, color=TEXT)
    ax.set_xlim(0, 50)
    ax.set_title("Illustrative Seed Allocation Plan (%)", fontsize=8.5, fontweight="bold", color=NAVY, loc="left", pad=8)
    ax.tick_params(axis="x", labelsize=7.0, colors=MUTED)
    ax.grid(axis="x", linestyle="-", linewidth=0.4, color="#e2e8f0")
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#cbd5e1")
    ax.spines["bottom"].set_color("#cbd5e1")

    plt.tight_layout(pad=0.6)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=180, facecolor="#ffffff")
    plt.close(fig)
    return buf.getvalue()


def build_pitch_deck_pdf_bytes() -> bytes:
    """Render the 6-page A4 Landscape AbhayQuant Investor Pitch Deck PDF."""
    buf = io.BytesIO()
    page_w, page_h = landscape(A4)  # 297mm x 210mm

    def _decorate_page(canvas, doc_obj):
        canvas.saveState()
        if doc_obj.page == 1:
            # Executive dark navy cover background
            canvas.setFillColor(colors.HexColor(NAVY))
            canvas.rect(0, 0, page_w, page_h, stroke=0, fill=1)
            # Subtle geometric accent bar at right & bottom
            canvas.setFillColor(colors.HexColor(BLUE))
            canvas.rect(0, 0, page_w, 8, stroke=0, fill=1)
            canvas.setFillColor(colors.HexColor("#1d4e89"))
            canvas.rect(page_w - 14 * mm, 0, 14 * mm, page_h, stroke=0, fill=1)
            canvas.setFont("Helvetica", 7.6)
            canvas.setFillColor(colors.HexColor("#94a3b8"))
            canvas.drawString(16 * mm, 8.5 * mm, "CONFIDENTIAL INVESTOR OVERVIEW  ·  ABHAYQUANT")
            canvas.drawRightString(page_w - 20 * mm, 8.5 * mm, "Slide 1 / 6")
        else:
            # Clean white institutional interior slide
            canvas.setFillColor(colors.HexColor(NAVY))
            canvas.rect(0, page_h - 6, page_w, 6, stroke=0, fill=1)
            canvas.setStrokeColor(colors.HexColor(BORDER))
            canvas.setLineWidth(0.5)
            canvas.line(14 * mm, 11 * mm, page_w - 14 * mm, 11 * mm)
            canvas.setFont("Helvetica", 7.2)
            canvas.setFillColor(colors.HexColor(MUTED))
            canvas.drawString(14 * mm, 7.2 * mm, "AbhayQuant  ·  Product Showcase, Business Model & Roadmap  ·  Founded by Abhay Thakur")
            canvas.drawRightString(page_w - 14 * mm, 7.2 * mm, f"Slide {doc_obj.page} / 6")
        canvas.restoreState()

    doc = SimpleDocTemplate(
        buf,
        pagesize=landscape(A4),
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=13 * mm,
        bottomMargin=15 * mm,
        title="AbhayQuant — Investor Pitch Deck & Business Overview",
        author="Abhay Thakur",
    )

    styles = getSampleStyleSheet()
    KICK = ParagraphStyle("KICK", parent=styles["Normal"], fontSize=8.0, fontName="Helvetica-Bold", textColor=colors.HexColor(BLUE), leading=10, spaceAfter=2)
    H1 = ParagraphStyle("H1", parent=styles["Heading1"], fontSize=18.5, fontName="Helvetica-Bold", textColor=colors.HexColor(NAVY), leading=22, spaceAfter=2)
    SUB = ParagraphStyle("SUB", parent=styles["Normal"], fontSize=8.8, textColor=colors.HexColor(MUTED), leading=12, spaceAfter=6)
    H2 = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=10.5, fontName="Helvetica-Bold", textColor=colors.HexColor(NAVY), leading=13, spaceBefore=4, spaceAfter=3)
    BODY = ParagraphStyle("BODY", parent=styles["Normal"], fontSize=8.0, textColor=colors.HexColor(TEXT), leading=11.4)
    BODY_B = ParagraphStyle("BODY_B", parent=BODY, fontName="Helvetica-Bold", textColor=colors.HexColor(NAVY))
    SMALL = ParagraphStyle("SMALL", parent=styles["Normal"], fontSize=7.0, textColor=colors.HexColor(MUTED), leading=9.4)
    W_KICK = ParagraphStyle("W_KICK", parent=styles["Normal"], fontSize=9.2, fontName="Helvetica-Bold", textColor=colors.HexColor("#62a8f5"), leading=12, spaceAfter=6)
    W_TITLE = ParagraphStyle("W_TITLE", parent=styles["Normal"], fontSize=36, fontName="Helvetica-Bold", textColor=colors.white, leading=41, spaceAfter=8)
    W_SUB = ParagraphStyle("W_SUB", parent=styles["Normal"], fontSize=12.5, textColor=colors.HexColor("#cbd5e1"), leading=17.5, spaceAfter=18)
    W_BODY = ParagraphStyle("W_BODY", parent=styles["Normal"], fontSize=9.2, textColor=colors.HexColor("#e2e8f0"), leading=13.5)
    W_KPI_BIG = ParagraphStyle("W_KPI_BIG", parent=styles["Normal"], fontSize=20, fontName="Helvetica-Bold", textColor=colors.white, leading=24, spaceAfter=3)
    W_KPI_GRN = ParagraphStyle("W_KPI_GRN", parent=W_KPI_BIG, textColor=colors.HexColor("#4cc38a"))
    W_KPI_LBL = ParagraphStyle("W_KPI_LBL", parent=styles["Normal"], fontSize=8.0, textColor=colors.HexColor("#94a3b8"), leading=11)
    PRICE_BIG = ParagraphStyle("PRICE_BIG", parent=styles["Normal"], fontSize=15.5, fontName="Helvetica-Bold", textColor=colors.HexColor(NAVY), leading=19, spaceBefore=2, spaceAfter=2)
    PRICE_SUB = ParagraphStyle("PRICE_SUB", parent=styles["Normal"], fontSize=7.6, textColor=colors.HexColor(MUTED), leading=10, spaceAfter=2)

    def _slide_header(kicker: str, title: str, subtitle: str):
        return [
            Paragraph(kicker.upper(), KICK),
            Paragraph(title, H1),
            Paragraph(subtitle, SUB),
            HRFlowable(width="100%", thickness=1.0, color=colors.HexColor(BORDER), spaceBefore=0, spaceAfter=8),
        ]

    def _card(content, bg=SLATE_BG, border_col=BORDER, pad=9, top_accent: Optional[str] = None):
        t = Table([[content]], colWidths=["100%"])
        ts = [
            ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)),
            ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor(border_col)),
            ("LEFTPADDING", (0, 0), (-1, -1), pad),
            ("RIGHTPADDING", (0, 0), (-1, -1), pad),
            ("TOPPADDING", (0, 0), (-1, -1), pad),
            ("BOTTOMPADDING", (0, 0), (-1, -1), pad),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]
        if top_accent:
            ts.append(("LINEABOVE", (0, 0), (-1, 0), 2.8, colors.HexColor(top_accent)))
        t.setStyle(TableStyle(ts))
        return t

    story = []

    # ============================================================
    # SLIDE 1: COVER & EXECUTIVE THESIS
    # ============================================================
    story.append(Spacer(1, 20 * mm))
    story.append(Paragraph("SEED INVESTOR PRESENTATION  ·  INDIA &amp; GLOBAL WEALTH TECH", W_KICK))
    story.append(Paragraph("AbhayQuant", W_TITLE))
    story.append(Paragraph(
        "Institutional-grade equity research, multi-asset discovery, and wealth planning<br/>"
        "unified in one fast, clean platform built for everyday and professional investors.",
        W_SUB,
    ))
    story.append(HRFlowable(width="62%", thickness=1.6, color=colors.HexColor("#62a8f5"), spaceBefore=2, spaceAfter=14, hAlign="LEFT"))

    kpi_cover = Table(
        [[
            [Paragraph("20+", W_KPI_BIG), Paragraph("Live Research &amp; Wealth Modules", W_KPI_LBL)],
            [Paragraph("13,000+", W_KPI_BIG), Paragraph("NSE, BSE &amp; US Securities Searchable", W_KPI_LBL)],
            [Paragraph("815+", W_KPI_BIG), Paragraph("Archived Brokerage Research Reports", W_KPI_LBL)],
            [Paragraph("54 / 54", W_KPI_GRN), Paragraph("Automated Tests Passing (Live Build)", W_KPI_LBL)],
        ]],
        colWidths=[63 * mm, 63 * mm, 63 * mm, 63 * mm],
    )
    kpi_cover.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#16324f")),
        ("BOX", (0, 0), (-1, -1), 0.7, colors.HexColor("#2c527a")),
        ("INNERGRID", (0, 0), (-1, -1), 0.6, colors.HexColor("#2c527a")),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, -1), 10),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 10),
    ]))
    story.append(kpi_cover)
    story.append(Spacer(1, 22 * mm))
    story.append(Paragraph(
        "<b>Founder:</b> Abhay Thakur  &nbsp;&nbsp;|&nbsp;&nbsp;  "
        "<b>Live Prototype:</b> arthaquant-production.up.railway.app  &nbsp;&nbsp;|&nbsp;&nbsp;  "
        "<b>Codebase:</b> github.com/abhayexplorer/abhayquant",
        W_BODY,
    ))
    story.append(Paragraph("<font size='8.2' color='#94a3b8'>Prepared January 2027  ·  All financial projections and funding allocations are illustrative target models.</font>", W_BODY))

    # ============================================================
    # SLIDE 2: PROBLEM, SOLUTION & COMPETITIVE MATRIX
    # ============================================================
    story.append(PageBreak())
    story.extend(_slide_header(
        "01 · Market Opportunity",
        "Investors Juggle 5+ Disconnected Apps Just to Make One Decision",
        "AbhayQuant unifies fundamental research, multi-asset comparisons, institutional reports, and wealth calculators in one workspace.",
    ))

    prob_sol = Table(
        [[
            _card([
                Paragraph("<b>THE PROBLEM — FRAGMENTED WORKFLOW</b>", ParagraphStyle("PH", fontSize=8.5, fontName="Helvetica-Bold", textColor=colors.HexColor(RED), spaceAfter=4)),
                Paragraph(
                    "• <b>Brokers (Groww/Zerodha)</b> focus on order execution, lacking deep valuation models, cross-asset alternatives, or institutional research archives.<br/>"
                    "• <b>Data Portals (Screener/Tickertape)</b> are either India-equity only, hide key insights behind rigid paywalls, or lack clean sell-side PDF/Excel exports.<br/>"
                    "• <b>Retail &amp; HNI investors</b> bounce across separate sites for US stocks, Mutual Funds, ETFs, Bonds/SGB, IPO GMP, AIF/SIF, FII/DII flows, and SIP tax math.<br/>"
                    "• <b>Complex jargon</b> intimidates new investors who just want a plain-English answer on what a company does and whether its price is fair.",
                    BODY,
                ),
            ], bg="#fdf3f3", border_col="#f1c5c5", pad=9, top_accent=RED),
            "",
            _card([
                Paragraph("<b>THE SOLUTION — ONE UNIFIED PLATFORM</b>", ParagraphStyle("SH", fontSize=8.5, fontName="Helvetica-Bold", textColor=colors.HexColor(GREEN), spaceAfter=4)),
                Paragraph(
                    "• <b>Markets (9 Asset Classes):</b> Indian Stocks, US Stocks, Mutual Funds, ETFs, Bonds &amp; SGB, IPOs (w/ live GMP charts), AIF, SIF, and Market Products.<br/>"
                    "• <b>Research Hub (8 Modules):</b> Multi-factor Screener, Post-Tax Compare, Sector Leaders, Market Outlook, FII/DII Flows, Recommendations, Analyst Calls, and an All-Time Brokerage Research Archive.<br/>"
                    "• <b>Decision Tools (4 Utilities):</b> Strategy &amp; Backtest Lab (Algo), AskBot AI Portfolio Guide, pure institutional PDF &amp; Excel Exporter, and Advanced SIP/SWP Wealth Calculator.<br/>"
                    "• <b>Clean Separation:</b> Markets &amp; PDF/Excel exports remain 100% pure fundamental equity research — proprietary quant models stay strictly inside Research/Tools.",
                    BODY,
                ),
            ], bg="#f1f8f5", border_col="#b7dfc9", pad=9, top_accent=GREEN),
        ]],
        colWidths=[130 * mm, 9 * mm, 130 * mm],
    )
    prob_sol.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    story.append(prob_sol)
    story.append(Spacer(1, 9))

    story.append(Paragraph("Competitive Positioning vs. Leading Indian Platforms", H2))
    comp_rows = [
        ["Capability", "AbhayQuant (Live MVP)", "Screener.in", "Tickertape", "Groww / Zerodha"],
        ["8-Model Intrinsic Valuation + Plain-English Guide", "Yes (Included)", "Limited Ratios", "Score Only", "No"],
        ["Multi-Asset (IN + US + MF + ETF + Bonds + AIF/SIF)", "Yes (9 Markets)", "IN Stocks Only", "Stocks / MF / ETF", "No AIF/SIF Research"],
        ["Live IPO GMP History Chart + Multi-Source Tracking", "Yes", "No", "No", "Apply Only"],
        ["All-Time Brokerage Research Report Archive", "Yes (45+ Firms)", "Links Only", "Limited", "No"],
        ["Pure Institutional PDF & 6-Sheet Excel Export", "Yes (Line Charts)", "Raw CSV / Basic", "No", "No"],
        ["Advanced SIP / Step-Up / Goal / Tax / SWP Suite", "Yes (Built-In)", "No", "Basic SIP Only", "Basic SIP Only"],
        ["Dedicated Quant Backtest & Market Regime Radar", "Yes (Tools/Research)", "No", "No", "No / Add-on"],
    ]
    ct = Table(comp_rows, colWidths=[93 * mm, 44 * mm, 44 * mm, 44 * mm, 44 * mm], repeatRows=1)
    ct.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(NAVY)),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("BACKGROUND", (1, 1), (1, -1), colors.HexColor("#e8f1fb")),
        ("FONTNAME", (1, 1), (1, -1), "Helvetica-Bold"),
        ("TEXTCOLOR", (1, 1), (1, -1), colors.HexColor(NAVY)),
        ("FONTSIZE", (0, 0), (-1, -1), 7.6),
        ("LEADING", (0, 0), (-1, -1), 10),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor(BORDER)),
        ("ROWBACKGROUNDS", (2, 1), (-1, -1), [colors.white, colors.HexColor(SLATE_BG)]),
        ("ROWBACKGROUNDS", (0, 1), (0, -1), [colors.white, colors.HexColor(SLATE_BG)]),
        ("ALIGN", (1, 0), (-1, -1), "CENTER"),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 4.6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.6),
    ]))
    story.append(ct)

    # ============================================================
    # SLIDE 3: HOW ABHAYQUANT WORKS (ARCHITECTURE & PRODUCT)
    # ============================================================
    story.append(PageBreak())
    story.extend(_slide_header(
        "02 · How AbhayQuant Works",
        "Fast, Modular Architecture Built for Speed & Institutional Clarity",
        "End-to-end automated pipeline connecting multi-source financial data to investor-ready dashboards and downloadable reports.",
    ))

    arch_tbl = Table(
        [[
            _card([
                Paragraph("<b>STEP 1 · DATA INGESTION</b>", ParagraphStyle("A1", fontSize=7.8, fontName="Helvetica-Bold", textColor=colors.HexColor(BLUE), spaceAfter=3)),
                Paragraph(
                    "Multi-source public feeds (Equities, US Stocks, MF NAVs, NSE ETF iNAVs, Bonds/SGB, IPO GMP, FII/DII flows, Brokerage RSS &amp; News).<br/><br/>"
                    "<b>Next Phase:</b> Drop-in licensed NSE/BSE/Global vendor APIs.",
                    BODY,
                ),
            ], bg=SLATE_BG, border_col=BORDER, pad=8, top_accent=BLUE),
            Paragraph("<font size='16' color='#1765c1'><b>&rarr;</b></font>", ParagraphStyle("AR", alignment=1)),
            _card([
                Paragraph("<b>STEP 2 · ANALYTICS ENGINE</b>", ParagraphStyle("A2", fontSize=7.8, fontName="Helvetica-Bold", textColor=colors.HexColor(NAVY), spaceAfter=3)),
                Paragraph(
                    "FastAPI + Python parallel engine with GZip compression &amp; TTL caching:<br/>"
                    "• <b>8 Valuation Models</b> (DCF, EPV, Graham, Lynch, Peer P/E &amp; P/B)<br/>"
                    "• <b>Quality &amp; Plain-English Decoder</b><br/>"
                    "• <b>56 ms cold / 0.01 ms cached</b> universal search across 13,000+ tickers.",
                    BODY,
                ),
            ], bg=SLATE_BG, border_col=BORDER, pad=8, top_accent=NAVY),
            Paragraph("<font size='16' color='#1765c1'><b>&rarr;</b></font>", ParagraphStyle("AR", alignment=1)),
            _card([
                Paragraph("<b>STEP 3 · USER EXPERIENCE</b>", ParagraphStyle("A3", fontSize=7.8, fontName="Helvetica-Bold", textColor=colors.HexColor(GREEN), spaceAfter=3)),
                Paragraph(
                    "Responsive Desktop + Mobile App shell (Dark/Light slate theme):<br/>"
                    "• <b>Markets</b> (9 asset classes)<br/>"
                    "• <b>Research</b> (8 deep-dive hubs)<br/>"
                    "• <b>Tools</b> (Algo, AskBot, Export, SIP)<br/>"
                    "• Instant 3-page PDF &amp; 6-sheet Excel Equity Research exports.",
                    BODY,
                ),
            ], bg=SLATE_BG, border_col=BORDER, pad=8, top_accent=GREEN),
        ]],
        colWidths=[82 * mm, 11 * mm, 83 * mm, 11 * mm, 82 * mm],
    )
    arch_tbl.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    story.append(arch_tbl)
    story.append(Spacer(1, 10))

    story.append(Paragraph("Live Platform Inventory (Verified Production Build)", H2))
    pillars = Table(
        [[
            _card([
                Paragraph("<font color='#1765c1'><b>MARKETS (9 Modules)</b></font>", BODY_B),
                Paragraph(
                    "• <b>Indian Stocks:</b> 2,678 NSE/BSE tickers, 30-sec business decoder, 8 models, financials, auto-peers, news &amp; filings.<br/>"
                    "• <b>US Stocks:</b> 10,333 searchable tickers, USD/INR conversion, full financials &amp; analyst targets.<br/>"
                    "• <b>Mutual Funds &amp; ETFs:</b> Deep scoring, rolling returns, iNAV premium/discount traps, holdings overlap.<br/>"
                    "• <b>Bonds &amp; SGB, IPO (GMP Chart), AIF, SIF, Market Products:</b> Complete retail-to-HNI coverage.",
                    BODY,
                ),
            ], bg="#ffffff", border_col=BORDER, pad=8, top_accent=BLUE),
            "",
            _card([
                Paragraph("<font color='#14794a'><b>RESEARCH (8 Modules)</b></font>", BODY_B),
                Paragraph(
                    "• <b>Multi-Factor Screener:</b> Fundamentals + Analyst Targets + Technical filters combined.<br/>"
                    "• <b>Compare &amp; Sector Leaders:</b> Cross-asset post-tax comparison &amp; top sector performers.<br/>"
                    "• <b>Market Outlook:</b> Index health, trend-change radar &amp; reversal levels.<br/>"
                    "• <b>FII/DII Daily Flows, Recommendations, Analyst Calls &amp; Research Reports:</b> Permanent archive of 815+ brokerage notes across 45+ firms.",
                    BODY,
                ),
            ], bg="#ffffff", border_col=BORDER, pad=8, top_accent=GREEN),
            "",
            _card([
                Paragraph("<font color='#9a6000'><b>TOOLS (4 Modules)</b></font>", BODY_B),
                Paragraph(
                    "• <b>Algo &amp; Backtest Lab:</b> Walk-forward validated strategies, historical scenario playbook, out-of-sample badges.<br/>"
                    "• <b>AskBot AI Guide:</b> Natural-language portfolio planner &amp; Q&amp;A assistant.<br/>"
                    "• <b>Equity Research Export:</b> One-click institutional 3-page PDF &amp; 6-sheet Excel report (line charts only, zero algo leakage).<br/>"
                    "• <b>Advanced SIP Calculator:</b> SIP, Step-Up, Lumpsum, Goal, SWP, tax, inflation &amp; fee drag.",
                    BODY,
                ),
            ], bg="#ffffff", border_col=BORDER, pad=8, top_accent=AMBER),
        ]],
        colWidths=[86 * mm, 5.5 * mm, 86 * mm, 5.5 * mm, 86 * mm],
    )
    pillars.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    story.append(pillars)
    story.append(Spacer(1, 9))

    story.append(_card([
        Paragraph(
            "<b>Why It Stands Out in a Pitch:</b>  Every module is live, tested (<b>54/54 automated tests passing</b>), mobile-responsive, and built with institutional polish — "
            "separating pure fundamental research (safe for client-facing PDFs and compliance) from advanced quantitative tools.",
            BODY,
        )
    ], bg="#e8f1fb", border_col="#b8d4f4", pad=8))

    # ============================================================
    # SLIDE 4: BUSINESS MODEL & PRICING TIERS
    # ============================================================
    story.append(PageBreak())
    story.extend(_slide_header(
        "03 · Business Model &amp; Monetization",
        "Freemium-to-SaaS Engine with B2B Advisor Expansion",
        "Free tools drive organic investor acquisition; recurring Pro &amp; Advisor subscriptions monetize deep research, exports, and client workflows.",
    ))

    tiers = Table(
        [[
            _card([
                Paragraph("<font size='7.5' color='#566573'><b>FREE TIER</b></font>", BODY),
                Paragraph("Rs. 0 <font size='8' color='#566573'>/ month</font>", PRICE_BIG),
                Paragraph("Acquisition &amp; Habit Loop", PRICE_SUB),
                HRFlowable(width="100%", thickness=0.6, color=colors.HexColor(BORDER), spaceBefore=3, spaceAfter=5),
                Paragraph(
                    "• Full Markets discovery (9 asset classes)<br/>"
                    "• 30-sec plain-English company decoder<br/>"
                    "• Basic valuation consensus &amp; financials<br/>"
                    "• Live IPO GMP tracker &amp; FII/DII flows<br/>"
                    "• Full Advanced SIP / SWP Calculator<br/>"
                    "• 3 PDF/Excel exports per month (watermarked)<br/>"
                    "• Limited Screener &amp; AskBot queries",
                    BODY,
                ),
            ], bg=SLATE_BG, border_col=BORDER, pad=9, top_accent="#64748b"),
            "",
            _card([
                Paragraph("<font size='7.5' color='#1765c1'><b>PRO INVESTOR (RECOMMENDED)</b></font>", BODY),
                Paragraph("Rs. 499 <font size='7.8' color='#566573'>/ mo · Rs. 3,999 / yr</font>", PRICE_BIG),
                Paragraph("Active Retail &amp; HNI Investors", ParagraphStyle("PSB", parent=PRICE_SUB, textColor=colors.HexColor(BLUE))),
                HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#b8d4f4"), spaceBefore=3, spaceAfter=5),
                Paragraph(
                    "• Everything in Free, plus:<br/>"
                    "• <b>Unlimited</b> clean PDF &amp; 6-sheet Excel exports<br/>"
                    "• Full 8-model valuation &amp; custom screener presets<br/>"
                    "• Unlimited All-Time Research Reports archive<br/>"
                    "• Full Quant Algo Lab, backtests &amp; Trend Radar<br/>"
                    "• Unlimited AskBot AI portfolio guidance<br/>"
                    "• Priority smart alerts &amp; Portfolio X-Ray (Q1)",
                    BODY,
                ),
            ], bg="#e8f1fb", border_col=BLUE, pad=9, top_accent=BLUE),
            "",
            _card([
                Paragraph("<font size='7.5' color='#14794a'><b>ADVISOR / DESK (B2B)</b></font>", BODY),
                Paragraph("Rs. 2,499 <font size='7.8' color='#566573'>/ mo · Rs. 24,999 / yr</font>", PRICE_BIG),
                Paragraph("RIAs, MFDs, Wealth Teams &amp; PMS", ParagraphStyle("PSG", parent=PRICE_SUB, textColor=colors.HexColor(GREEN))),
                HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#b7dfc9"), spaceBefore=3, spaceAfter=5),
                Paragraph(
                    "• Everything in Pro, plus:<br/>"
                    "• <b>White-Label Client PDF/Excel Reports</b> (advisor logo &amp; disclaimer)<br/>"
                    "• Multi-client portfolio overlap &amp; tax-loss audit<br/>"
                    "• Team workspace (up to 5 seats included)<br/>"
                    "• Dedicated API access for research summaries<br/>"
                    "• Priority licensed-data &amp; onboarding support",
                    BODY,
                ),
            ], bg="#f1f8f5", border_col=GREEN, pad=9, top_accent=GREEN),
        ]],
        colWidths=[86 * mm, 5.5 * mm, 86 * mm, 5.5 * mm, 86 * mm],
    )
    tiers.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    story.append(tiers)
    story.append(Spacer(1, 9))

    bottom_biz = Table(
        [[
            RLImage(io.BytesIO(_make_arr_chart_png()), width=136 * mm, height=62 * mm),
            "",
            _card([
                Paragraph("<b>TARGET ECONOMICS &amp; SECONDARY REVENUE</b>", ParagraphStyle("TE", fontSize=8.0, fontName="Helvetica-Bold", textColor=colors.HexColor(NAVY), spaceAfter=4)),
                Paragraph(
                    "<b>Illustrative Scale Assumptions:</b><br/>"
                    "• <b>Year 1:</b> ~500 Pro + 20 Advisor seats &rarr; <b>~Rs. 26L ARR</b><br/>"
                    "• <b>Year 2:</b> ~2,400 Pro + 150 Advisor seats &rarr; <b>~Rs. 1.41 Cr ARR</b><br/>"
                    "• <b>Year 3:</b> ~6,500 Pro + 600 Advisor seats &rarr; <b>~Rs. 4.40 Cr ARR</b><br/><br/>"
                    "<b>Additional Monetization Channels:</b><br/>"
                    "• <b>API Licensing:</b> White-label valuation &amp; PDF export APIs for fintechs.<br/>"
                    "• <b>Compliant Distribution:</b> Direct MF/ETF/Bond partner referrals (post-licensing).<br/>"
                    "• <b>Corporate Workshops:</b> Investor-education &amp; quant-research cohorts.",
                    BODY,
                ),
            ], bg=SLATE_BG, border_col=BORDER, pad=8, top_accent=NAVY),
        ]],
        colWidths=[136 * mm, 6 * mm, 127 * mm],
    )
    bottom_biz.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    story.append(bottom_biz)

    # ============================================================
    # SLIDE 5: GO-TO-MARKET, COMPLIANCE & UNIT ECONOMICS
    # ============================================================
    story.append(PageBreak())
    story.extend(_slide_header(
        "04 · Growth &amp; Compliance",
        "Low-CAC Content Engine with a Clear Regulatory Path",
        "Designed to acquire users organically through high-intent free tools while scaling responsibly into licensed data and SEBI compliance.",
    ))

    gtm_rows = [
        ["Phase", "Primary Channel", "Conversion Hook", "Target Audience"],
        ["Phase 1\n(Months 1-4)", "SEO & Organic Free Tools\n(SIP Calc, IPO GMP, PDF Export)", "Watermarked PDF reports & unlimited CSV/Excel teaser", "First-time & DIY Indian investors"],
        ["Phase 2\n(Months 5-8)", "Finance Creators, YouTube &\nShareable Stock Tear-Sheets", "7-day Pro trial + 33% annual discount (Rs. 3,999/yr)", "Active swing & long-term retail investors"],
        ["Phase 3\n(Months 9-12)", "Direct B2B Outreach to RIAs,\nMFDs & Independent Wealth Desks", "White-label PDF report demo saving 10+ hrs/week", "SEBI RIAs, MFDs, PMS & family offices"],
    ]
    gt = Table(gtm_rows, colWidths=[34 * mm, 76 * mm, 88 * mm, 71 * mm], repeatRows=1)
    gt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(BLUE)),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTNAME", (0, 1), (0, -1), "Helvetica-Bold"),
        ("TEXTCOLOR", (0, 1), (0, -1), colors.HexColor(NAVY)),
        ("FONTSIZE", (0, 0), (-1, -1), 7.8),
        ("LEADING", (0, 0), (-1, -1), 10.6),
        ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor(BORDER)),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(SLATE_BG)]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("TOPPADDING", (0, 0), (-1, -1), 6),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
    ]))
    story.append(gt)
    story.append(Spacer(1, 11))

    ue_comp = Table(
        [[
            _card([
                Paragraph("<b>ILLUSTRATIVE TARGET UNIT ECONOMICS</b>", ParagraphStyle("UE", fontSize=8.2, fontName="Helvetica-Bold", textColor=colors.HexColor(BLUE), spaceAfter=5)),
                Table(
                    [
                        ["Metric", "Pro (B2C)", "Advisor (B2B)"],
                        ["Blended Annual ARPU", "Rs. 3,999 / yr", "Rs. 24,999 / yr"],
                        ["Target Gross Margin", "78% – 84%", "82% – 88%"],
                        ["Target CAC (Organic + Paid)", "Rs. 600 – 900", "Rs. 4,500 – 7,500"],
                        ["Target 24-Month LTV", "Rs. 6,200+", "Rs. 42,000+"],
                        ["Target LTV : CAC Ratio", "~7x – 9x", "~6x – 8x"],
                        ["CAC Payback Period", "< 3 months", "< 4 months"],
                    ],
                    colWidths=[54 * mm, 36 * mm, 36 * mm],
                    style=TableStyle([
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(NAVY)),
                        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                        ("FONTNAME", (0, 1), (0, -1), "Helvetica-Bold"),
                        ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                        ("GRID", (0, 0), (-1, -1), 0.3, colors.HexColor(BORDER)),
                        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor(SLATE_BG)]),
                        ("TOPPADDING", (0, 0), (-1, -1), 4.2),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 4.2),
                        ("ALIGN", (1, 0), (-1, -1), "RIGHT"),
                    ]),
                ),
            ], bg="#ffffff", border_col=BORDER, pad=9, top_accent=BLUE),
            "",
            _card([
                Paragraph("<b>DATA LICENSING &amp; REGULATORY ROADMAP</b>", ParagraphStyle("RR", fontSize=8.2, fontName="Helvetica-Bold", textColor=colors.HexColor(GREEN), spaceAfter=5)),
                Paragraph(
                    "<b>1. Current Stage (MVP / Prototype):</b><br/>"
                    "Educational &amp; informational research workspace using publicly accessible feeds; clear non-advisory disclosures on every page and exported PDF/Excel report.<br/><br/>"
                    "<b>2. Pre-Monetization Upgrade (Seed Funded):</b><br/>"
                    "Transition from public data connectors to <b>authorized commercial market-data APIs</b> (NSE/BSE delayed/live + global equity fundamentals) to ensure SLA uptime and redistribution compliance.<br/><br/>"
                    "<b>3. Advisory &amp; Distribution Licensing:</b><br/>"
                    "Software subscriptions for analytics, tools, and reporting operate separately from personalized advice. Before offering paid buy/sell recommendations, pursue <b>SEBI Research Analyst (RA)</b> registration (deposit-slab regime).",
                    BODY,
                ),
            ], bg="#f1f8f5", border_col="#b7dfc9", pad=9, top_accent=GREEN),
        ]],
        colWidths=[134 * mm, 8 * mm, 127 * mm],
    )
    ue_comp.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    story.append(ue_comp)

    # ============================================================
    # SLIDE 6: 12-MONTH ROADMAP, USE OF PROCEEDS & CONTACT
    # ============================================================
    story.append(PageBreak())
    story.extend(_slide_header(
        "05 · Roadmap &amp; Next Steps",
        "12-Month Execution Plan &amp; Seed Funding Priorities",
        "Disciplined quarterly milestones moving from live MVP to licensed commercial platform with recurring B2C &amp; B2B revenue.",
    ))

    rm_rows = [
        ["Q1 · Foundation & Stickiness", "Q2 · Retention & Alerts", "Q3 · Scale & Compliance", "Q4 · B2B Expansion"],
        [
            "• Cloud Auth + Postgres User DB\n• Portfolio X-Ray & Overlap Analyzer\n• FY Tax-Loss Harvesting Tool\n• Razorpay Billing (Free/Pro)",
            "• Watchlist + Smart Price Alerts\n• Earnings Calendar & Beat/Miss\n• Sector Rotation (RRG) Map\n• Creator Referral Program",
            "• Licensed NSE/BSE/US Data APIs\n• AI Red-Flag & Governance Scanner\n• Mobile PWA & Push Alerts\n• SEBI RA Filing Preparation",
            "• White-Label Advisor Portal\n• Multi-Client Tax & PDF Suites\n• Institutional REST API Tier\n• Series Pre-A Readiness",
        ],
    ]
    rmt = Table(rm_rows, colWidths=[67.25 * mm] * 4, repeatRows=1)
    rmt.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (0, 0), colors.HexColor(BLUE)),
        ("BACKGROUND", (1, 0), (1, 0), colors.HexColor("#1d4e89")),
        ("BACKGROUND", (2, 0), (2, 0), colors.HexColor(NAVY)),
        ("BACKGROUND", (3, 0), (3, 0), colors.HexColor(GREEN)),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
        ("FONTSIZE", (0, 0), (-1, 0), 8.2),
        ("FONTSIZE", (0, 1), (-1, 1), 7.6),
        ("LEADING", (0, 1), (-1, 1), 12.2),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor(BORDER)),
        ("BACKGROUND", (0, 1), (-1, 1), colors.HexColor(SLATE_BG)),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 6.5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 6.5),
        ("LEFTPADDING", (0, 0), (-1, -1), 8),
        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
    ]))
    story.append(rmt)
    story.append(Spacer(1, 11))

    ask_row = Table(
        [[
            RLImage(io.BytesIO(_make_proceeds_chart_png()), width=132 * mm, height=61 * mm),
            "",
            _card([
                Paragraph("<b>SEED FUNDING THESIS (ILLUSTRATIVE ALLOCATION)</b>", ParagraphStyle("SF", fontSize=8.0, fontName="Helvetica-Bold", textColor=colors.HexColor(NAVY), spaceAfter=4)),
                Paragraph(
                    "Capital fuels the transition from a fully working solo-founder prototype to a licensed, revenue-generating fintech platform:<br/><br/>"
                    "• <b>40% Engineering &amp; Data Feeds:</b> Commercial NSE/BSE/US APIs, Postgres infra &amp; 2 full-stack/quant engineers.<br/>"
                    "• <b>20% Product &amp; Mobile UX:</b> Portfolio X-Ray, native-feel PWA &amp; smart alerts.<br/>"
                    "• <b>20% Licensing &amp; Compliance:</b> Legal entity, data contracts, trademark &amp; SEBI RA process.<br/>"
                    "• <b>15% Growth &amp; Community:</b> SEO tools, finance creator partnerships &amp; B2B demos.<br/>"
                    "• <b>5% Operating Reserve:</b> Infrastructure buffer &amp; contingencies.",
                    BODY,
                ),
            ], bg=SLATE_BG, border_col=BORDER, pad=8, top_accent=NAVY),
        ]],
        colWidths=[132 * mm, 6 * mm, 131 * mm],
    )
    ask_row.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0), ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    story.append(ask_row)
    story.append(Spacer(1, 10))

    # Closing founder bar
    close_tbl = Table(
        [[
            Paragraph(
                "<font color='#ffffff' size='9.8'><b>Let's Build India's Cleanest Research &amp; Wealth Terminal</b></font><br/>"
                "<font color='#cbd5e1' size='7.9'>Founder: <b>Abhay Thakur</b>  ·  Live Demo: <b>arthaquant-production.up.railway.app</b>  ·  GitHub: <b>github.com/abhayexplorer/abhayquant</b></font>",
                ParagraphStyle("CL", leading=13.5),
            ),
            Paragraph(
                "<font color='#62a8f5' size='7.5'><b>STATUS</b></font><br/>"
                "<font color='#ffffff' size='9.2'><b>Live MVP Ready for Demo</b></font>",
                ParagraphStyle("CR", alignment=2, leading=12.5),
            ),
        ]],
        colWidths=[200 * mm, 69 * mm],
    )
    close_tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(NAVY)),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
        ("LEFTPADDING", (0, 0), (-1, -1), 12),
        ("RIGHTPADDING", (0, 0), (-1, -1), 12),
        ("TOPPADDING", (0, 0), (-1, -1), 9),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 9),
    ]))
    story.append(close_tbl)

    doc.build(story, onFirstPage=_decorate_page, onLaterPages=_decorate_page)
    return buf.getvalue()


if __name__ == "__main__":
    out_file = Path(r"C:\Users\24239\.gemini\antigravity\brain\6b376574-4ac7-43d7-bdb8-92af8f07d8cd\AbhayQuant_Investor_Pitch_Deck.pdf")
    pdf_data = build_pitch_deck_pdf_bytes()
    out_file.write_bytes(pdf_data)
    print(f"WROTE {out_file} ({len(pdf_data):,} bytes)")
