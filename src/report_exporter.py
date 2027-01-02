"""Full-Stock Institutional PDF & Excel (.xlsx) Report Exporter.

Collects all available intelligence for ANY Indian (NSE/BSE) or US stock into one bundle
and exports:
  1. Multi-sheet Excel (.xlsx) workbook with embedded NATIVE Excel Line Charts ONLY.
  2. Multi-page print-ready PDF research tear-sheet with high-DPI matplotlib Line Charts ONLY.

Included sections (each selectable):
  - summary    : Company overview, business profile, verdict, strengths & risks, KPIs
  - valuation  : 8-model fair value table + consensus & quality score
  - financials : Quarterly P&L, Annual P&L, Balance Sheet, Cash Flow, Shareholding
  - chart      : 180-session Close + 20 EMA + 50 EMA **Line Chart** (NO candlesticks)
  - peers      : Auto-matched peer comparison table
  - radar      : Market View & Trend-Change Radar, 5-Gate Check & S2 Key Levels
  - backtest   : S2 v2 Auto-Optimized proof, Walk-Forward OOS check, Equity Curve Line Chart, Playbook & Trades
  - reports    : Archived brokerage research reports for this stock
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

from src.cpr_strategy import (
    compute_trend_change_radar,
    evaluate_cpr_5_gates,
    select_regime_adaptive_cpr,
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
    "radar": True,
    "backtest": True,
    "reports": True,
}


def _cur_sym(currency: str, symbol: str) -> str:
    c = (currency or "").upper()
    if c == "USD" or (symbol and not (symbol.endswith(".NS") or symbol.endswith(".BO") or symbol.startswith("^"))):
        return "$"
    return "₹"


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
        # Leave obvious short US tickers (like NVDA, AAPL) intact if known US format
        if raw in ("NVDA", "AAPL", "MSFT", "AMZN", "GOOGL", "META", "TSLA", "AVGO", "AMD", "NFLX", "JPM", "LLY", "ORCL", "CRM", "COST"):
            return raw
        return f"{s}.NS"
    return s


def collect_stock_export_bundle(
    symbol: str,
    style: str = "longterm",
    capital: float = 100_000.0,
) -> dict:
    """Gather all available stock intelligence in parallel (fault-tolerant per source)."""
    sym = _norm_sym(symbol)
    st = (style or "longterm").strip().lower()
    if st == "intraday":
        iv, period = "15m", "60d"
    elif st == "swing":
        iv, period = "4h", "730d"
    else:
        st, iv, period = "longterm", "1d", "10y"

    def _f_fund():
        try:
            return get_stock_fundamentals(sym, use_screener=True, force_refresh=False)
        except Exception:
            return {}

    def _f_ohlcv():
        try:
            return fetch_ohlcv(symbol=sym, interval=iv, period=period, use_cache=True)
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        fut_f = pool.submit(_f_fund)
        fut_o = pool.submit(_f_ohlcv)
        fund_data = fut_f.result() or {}
        raw_df = fut_o.result()

    name = fund_data.get("name") or sym
    currency = fund_data.get("currency") or ("INR" if (sym.endswith(".NS") or sym.endswith(".BO") or sym.startswith("^")) else "USD")

    # Parallel secondary enrichments: trend radar, 5-gates, regime backtest, research reports, peers
    def _f_radar():
        return compute_trend_change_radar(raw_df, interval=iv) if (raw_df is not None and len(raw_df) >= 25) else {}

    def _f_gates():
        return evaluate_cpr_5_gates(raw_df, interval=iv) if (raw_df is not None and len(raw_df) >= 15) else {}

    def _f_bt():
        try:
            return select_regime_adaptive_cpr(raw_df, interval=iv, capital=capital, risk_pct=1.0) if (raw_df is not None and len(raw_df) >= 50) else {}
        except Exception:
            return {}

    def _f_reports():
        try:
            return search_stock_research_reports(symbol=sym, name=name, force_refresh=False)
        except Exception:
            return {"reports": []}

    def _f_peers():
        try:
            pg = detect_peer_group(sym, sector=fund_data.get("sector") or "", industry=fund_data.get("industry") or "")
            items = (pg.get("peers") or [])[:8] if isinstance(pg, dict) else []
            out = []
            for p_sym in items:
                ps = p_sym[0] if isinstance(p_sym, (list, tuple)) else (p_sym.get("symbol") if isinstance(p_sym, dict) else str(p_sym))
                if not ps:
                    continue
                try:
                    pd_d = get_stock_fundamentals(ps, use_screener=False, force_refresh=False)
                    pf = pd_d.get("fundamentals") or {}
                    pv = pd_d.get("valuation") or {}
                    out.append({
                        "symbol": pd_d.get("symbol") or ps,
                        "name": pd_d.get("name") or ps,
                        "price": pf.get("price"),
                        "pe": pf.get("pe"),
                        "pb": pf.get("pb"),
                        "roe_pct": pf.get("roe_pct"),
                        "ev_ebitda": pf.get("ev_ebitda"),
                        "debt_to_equity": pf.get("debt_to_equity"),
                        "fair_value": pv.get("median_fair_value") or pv.get("composite_fair_value"),
                        "upside_pct": pv.get("upside_downside_pct"),
                        "verdict": pv.get("verdict") or "—",
                    })
                except Exception:
                    continue
            return out
        except Exception:
            return []

    with ThreadPoolExecutor(max_workers=5) as pool:
        f_rad = pool.submit(_f_radar)
        f_g = pool.submit(_f_gates)
        f_bt = pool.submit(_f_bt)
        f_rep = pool.submit(_f_reports)
        f_pr = pool.submit(_f_peers)
        radar = f_rad.result() or {}
        gates = f_g.result() or {}
        bt = f_bt.result() or {}
        rep_data = f_rep.result() or {"reports": []}
        peers = f_pr.result() or []

    # Build clean 180-session line-chart series (Close + 20 EMA + 50 EMA — NO candlesticks!)
    price_series: List[dict] = []
    if raw_df is not None and not raw_df.empty:
        c_s = raw_df["Close"].astype(float)
        e20_s = c_s.ewm(span=20, adjust=False).mean()
        e50_s = c_s.ewm(span=50, adjust=False).mean()
        tail_idx = raw_df.index[-180:]
        for ts in tail_idx:
            price_series.append({
                "date": str(pd.to_datetime(ts).date()),
                "close": round(float(c_s.loc[ts]), 2),
                "ema20": round(float(e20_s.loc[ts]), 2),
                "ema50": round(float(e50_s.loc[ts]), 2),
            })

    return {
        "symbol": sym,
        "name": name,
        "currency": currency,
        "cur_sym": _cur_sym(currency, sym),
        "style": st,
        "capital": round(float(capital), 0),
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
        "fundamentals_data": fund_data,
        "price_series": price_series,
        "radar": radar,
        "gates": gates,
        "backtest": bt,
        "peers": peers,
        "reports": (rep_data.get("reports") or [])[:40],
    }


def _make_line_chart_png(
    dates: List[str],
    series: List[tuple],
    title: str,
    ylabel: str = "",
) -> bytes:
    """Render a crisp institutional high-DPI PNG **line chart** for PDF embedding."""
    fig, ax = plt.subplots(figsize=(7.2, 2.55), dpi=160)
    fig.patch.set_facecolor("#ffffff")
    ax.set_facecolor("#f8fafc")

    x = np.arange(len(dates))
    for lbl, vals, col, lw, ls in series:
        if len(vals) == len(dates):
            ax.plot(x, vals, label=lbl, color=col, linewidth=lw, linestyle=ls)

    ax.set_title(title, fontsize=10, fontweight="bold", color="#15202b", loc="left", pad=8)
    if ylabel:
        ax.set_ylabel(ylabel, fontsize=8, color="#566573")
    ax.grid(True, linestyle="--", linewidth=0.5, color="#cbd5e1", alpha=0.8)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color("#cbd5e1")
    ax.spines["bottom"].set_color("#cbd5e1")
    ax.tick_params(axis="both", labelsize=7.5, colors="#566573")

    if len(dates) > 1:
        step = max(1, len(dates) // 6)
        ticks = list(range(0, len(dates), step))
        if ticks[-1] != len(dates) - 1:
            ticks.append(len(dates) - 1)
        ax.set_xticks(ticks)
        ax.set_xticklabels([dates[i] for i in ticks], fontsize=7)

    if len(series) > 1:
        ax.legend(frameon=False, fontsize=7.5, loc="upper left", ncol=len(series))

    plt.tight_layout(pad=0.8)
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=160, facecolor="#ffffff")
    plt.close(fig)
    return buf.getvalue()


def build_stock_excel_bytes(bundle: dict, sections: Optional[Dict[str, bool]] = None) -> bytes:
    """Build a polished multi-sheet Excel (.xlsx) report with native embedded Line Charts ONLY."""
    sec = {**DEFAULT_SECTIONS, **(sections or {})}
    wb = openpyxl.Workbook()
    wb.remove(wb.active)

    dark_fill = PatternFill("solid", fgColor="16202A")
    blue_fill = PatternFill("solid", fgColor="E4EFFB")
    sub_fill = PatternFill("solid", fgColor="F5F7F9")
    hdr_font = Font(color="FFFFFF", bold=True, size=10.5)
    title_font = Font(color="15202B", bold=True, size=13)
    sec_font = Font(color="1765C1", bold=True, size=10.5)
    bold_font = Font(color="15202B", bold=True, size=10)
    thin = Side(style="thin", color="D9DFE5")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    sym = bundle["symbol"]
    name = bundle["name"]
    cur = bundle["cur_sym"]
    fd = bundle["fundamentals_data"] or {}
    f = fd.get("fundamentals") or {}
    v = fd.get("valuation") or {}
    summ = fd.get("summary") or {}
    bp = fd.get("business_profile") or {}
    rad = bundle.get("radar") or {}
    gates = bundle.get("gates") or {}
    bt = bundle.get("backtest") or {}

    def _style_hdr_row(ws, row_idx: int, ncols: int):
        for col in range(1, ncols + 1):
            c = ws.cell(row=row_idx, column=col)
            c.fill = dark_fill
            c.font = hdr_font
            c.alignment = Alignment(vertical="center", horizontal="left", wrap_text=True)
            c.border = border

    def _autofit(ws, max_w: int = 44):
        for col_cells in ws.columns:
            length = 10
            for cell in col_cells:
                val = "" if cell.value is None else str(cell.value)
                length = max(length, min(max_w, len(val) + 3))
            ws.column_dimensions[get_column_letter(col_cells[0].column)].width = length

    # 1. Executive Summary
    if sec.get("summary"):
        ws = wb.create_sheet("Executive Summary")
        ws["A1"] = f"AbhayQuant Equity Research Report — {name} ({sym})"
        ws["A1"].font = title_font
        ws["A2"] = f"Generated: {bundle['generated_at']}  |  Horizon: {bundle['style'].title()}  |  Sector: {fd.get('sector') or '—'}  |  Engine: S2"
        ws["A2"].font = Font(color="566573", size=9.5)

        r = 4
        ws.cell(row=r, column=1, value="Metric").font = hdr_font
        ws.cell(row=r, column=2, value="Value").font = hdr_font
        _style_hdr_row(ws, r, 2)
        rows = [
            ("Live Price", f"{cur}{_fmt_num(f.get('price'))}"),
            ("Day Change %", f"{_fmt_num(f.get('day_change_pct'))}%"),
            ("Market Cap", f.get("market_cap_label") or _fmt_num(f.get("market_cap_cr"))),
            ("52W Range", f"{cur}{_fmt_num(f.get('low_52w'))} – {cur}{_fmt_num(f.get('high_52w'))}"),
            ("P/E / Industry P/E", f"{_fmt_num(f.get('pe'))}x / {_fmt_num(f.get('industry_pe'))}x"),
            ("P/B / EV-EBITDA", f"{_fmt_num(f.get('pb'))}x / {_fmt_num(f.get('ev_ebitda'))}x"),
            ("ROE % / ROCE %", f"{_fmt_num(f.get('roe_pct'))}% / {_fmt_num(f.get('roce_pct'))}%"),
            ("Debt / Equity", _fmt_num(f.get("debt_to_equity"))),
            ("Dividend Yield %", f"{_fmt_num(f.get('dividend_yield_pct'))}%"),
            ("Median Fair Value", f"{cur}{_fmt_num(v.get('median_fair_value') or v.get('composite_fair_value'))}"),
            ("Margin of Safety %", f"{_fmt_num(v.get('upside_downside_pct'))}%"),
            ("Quality Score", f"{v.get('quality_score') or '—'} / 100"),
            ("Overall Rating", summ.get("rating") or v.get("verdict") or "—"),
            ("Trend View (Radar)", f"{rad.get('view') or '—'} ({rad.get('score') or '—'}/100)" if rad.get("available") else "—"),
            ("Buy Verdict (Timing)", rad.get("buy_verdict") or "—"),
            ("Flip Bullish Above", f"{cur}{_fmt_num((rad.get('triggers') or {}).get('flip_bull', {}).get('price'))}" if rad.get("available") else "—"),
            ("Flip Bearish Below", f"{cur}{_fmt_num((rad.get('triggers') or {}).get('flip_bear', {}).get('price'))}" if rad.get("available") else "—"),
        ]
        for k, val in rows:
            r += 1
            ws.cell(row=r, column=1, value=k).fill = sub_fill
            ws.cell(row=r, column=1).font = bold_font
            ws.cell(row=r, column=1).border = border
            ws.cell(row=r, column=2, value=val).border = border

        r += 2
        ws.cell(row=r, column=1, value="Business Summary").font = sec_font
        r += 1
        ws.cell(row=r, column=1, value=bp.get("story") or fd.get("about") or "—")
        ws.cell(row=r, column=1).alignment = Alignment(wrap_text=True)
        ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        ws.row_dimensions[r].height = 54

        for ttl, lst in (("Key Strengths", summ.get("strengths") or []), ("Key Risks", summ.get("risks") or [])):
            r += 2
            ws.cell(row=r, column=1, value=ttl).font = sec_font
            for item in lst[:6]:
                r += 1
                ws.cell(row=r, column=1, value=f"• {item}").alignment = Alignment(wrap_text=True)
                ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
        ws.column_dimensions["A"].width = 30
        ws.column_dimensions["B"].width = 52
        ws.freeze_panes = "A5"

    # 2. Valuation (8 Models)
    if sec.get("valuation") and (v.get("models") or []):
        ws = wb.create_sheet("Valuation (8 Models)")
        hdrs = ["Model", "Fair Value", "Upside / Downside %", "Verdict", "Formula", "Gist"]
        for ci, h in enumerate(hdrs, 1):
            ws.cell(row=1, column=ci, value=h)
        _style_hdr_row(ws, 1, len(hdrs))
        for ri, m in enumerate(v.get("models") or [], 2):
            vals = [m.get("name"), m.get("fair_value"), m.get("upside_pct"), m.get("verdict"), m.get("formula"), m.get("gist")]
            for ci, val in enumerate(vals, 1):
                cell = ws.cell(row=ri, column=ci, value=val)
                cell.border = border
                if ci == 6:
                    cell.alignment = Alignment(wrap_text=True)
        ws.freeze_panes = "A2"
        _autofit(ws, 50)

    # 3. Financials
    if sec.get("financials") and (fd.get("financials") or {}):
        ws = wb.create_sheet("Financials")
        fin = fd.get("financials") or {}
        r = 1
        for key, label in (("quarters", "Quarterly P&L"), ("profit_loss", "Annual Profit & Loss"), ("balance_sheet", "Balance Sheet"), ("cash_flow", "Cash Flow"), ("shareholding", "Shareholding Pattern %")):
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
                    ws.cell(row=r, column=ci, value=vv).border = border
                r += 1
            r += 1
        _autofit(ws, 24)

    # 4. Price Line Chart (Strictly Line Chart — NO candlesticks!)
    ps = bundle.get("price_series") or []
    if sec.get("chart") and ps:
        ws = wb.create_sheet("Price Line Chart")
        hdrs = ["Date", "Close", "20 EMA", "50 EMA"]
        for ci, h in enumerate(hdrs, 1):
            ws.cell(row=1, column=ci, value=h)
        _style_hdr_row(ws, 1, 4)
        for ri, p_row in enumerate(ps, 2):
            ws.cell(row=ri, column=1, value=p_row["date"]).border = border
            ws.cell(row=ri, column=2, value=p_row["close"]).border = border
            ws.cell(row=ri, column=3, value=p_row["ema20"]).border = border
            ws.cell(row=ri, column=4, value=p_row["ema50"]).border = border
        ws.freeze_panes = "A2"
        _autofit(ws, 18)

        lc = LineChart()
        lc.title = f"{sym} Price History & EMAs (Line Chart)"
        lc.style = 2
        lc.y_axis.title = f"Price ({cur})"
        lc.x_axis.title = "Date"
        lc.width = 24
        lc.height = 12
        data_ref = Reference(ws, min_col=2, max_col=4, min_row=1, max_row=len(ps) + 1)
        cats_ref = Reference(ws, min_col=1, min_row=2, max_row=len(ps) + 1)
        lc.add_data(data_ref, titles_from_data=True)
        lc.set_categories(cats_ref)
        line_cols = ("1765C1", "14794A", "E5B04C")
        for idx, ser in enumerate(lc.series):
            ser.graphicalProperties.line.solidFill = line_cols[idx]
            ser.graphicalProperties.line.width = 22000 if idx == 0 else 15000
        ws.add_chart(lc, "F2")

    # 5. Peers
    if sec.get("peers") and (bundle.get("peers") or []):
        ws = wb.create_sheet("Peers")
        hdrs = ["Symbol", "Company", "Price", "P/E", "P/B", "ROE %", "EV/EBITDA", "D/E", "Fair Value", "Upside %", "Verdict"]
        for ci, h in enumerate(hdrs, 1):
            ws.cell(row=1, column=ci, value=h)
        _style_hdr_row(ws, 1, len(hdrs))
        for ri, pr in enumerate(bundle["peers"], 2):
            vals = [pr["symbol"], pr["name"], pr["price"], pr["pe"], pr["pb"], pr["roe_pct"], pr["ev_ebitda"], pr["debt_to_equity"], pr["fair_value"], pr["upside_pct"], pr["verdict"]]
            for ci, val in enumerate(vals, 1):
                c = ws.cell(row=ri, column=ci, value=val)
                c.border = border
                if pr["symbol"] == sym:
                    c.fill = blue_fill
        ws.freeze_panes = "A2"
        _autofit(ws, 28)

    # 6. Trend-Change Radar & Key Levels
    if sec.get("radar") and (rad.get("available") or gates.get("available")):
        ws = wb.create_sheet("Trend Radar & Levels")
        r = 1
        ws.cell(row=r, column=1, value="Parameter").font = hdr_font
        ws.cell(row=r, column=2, value="Value").font = hdr_font
        ws.cell(row=r, column=3, value="Notes").font = hdr_font
        _style_hdr_row(ws, r, 3)
        tg = rad.get("triggers") or {}
        em = rad.get("emas") or {}
        rm = rad.get("room_check") or {}
        trows = [
            ("Market View", f"{rad.get('view')} ({rad.get('score')}/100)", rad.get("buy_advice") or ""),
            ("Buy Verdict", rad.get("buy_verdict"), rm.get("status") or ""),
            ("Flip Bullish Above", (tg.get("flip_bull") or {}).get("price"), (tg.get("flip_bull") or {}).get("label") or ""),
            ("Early Warning", (tg.get("early_warn") or {}).get("price"), (tg.get("early_warn") or {}).get("label") or ""),
            ("Flip Bearish Below", (tg.get("flip_bear") or {}).get("price"), (tg.get("flip_bear") or {}).get("label") or ""),
            ("Major Support Floor", (tg.get("major_floor") or {}).get("price"), (tg.get("major_floor") or {}).get("label") or ""),
            ("8 / 20 / 50 / 200 EMA", f"{_fmt_num(em.get('e8'))} / {_fmt_num(em.get('e20'))} / {_fmt_num(em.get('e50'))} / {_fmt_num(em.get('e200'))}", "Momentum & trend ladder"),
            ("Zone Width / Value Shift", f"{gates.get('width_type') or '—'} ({gates.get('width_pct') or '—'}%)", gates.get("value_rel") or ""),
            ("Top / Center / Bottom Band", f"{_fmt_num(gates.get('tc'))} / {_fmt_num(gates.get('pivot'))} / {_fmt_num(gates.get('bc'))}", gates.get("position") or ""),
        ]
        for k, v1, v2 in trows:
            r += 1
            ws.cell(row=r, column=1, value=k).font = bold_font
            ws.cell(row=r, column=1).border = border
            ws.cell(row=r, column=2, value=v1).border = border
            ws.cell(row=r, column=3, value=v2).border = border
        if gates.get("gates"):
            r += 2
            ws.cell(row=r, column=1, value="5-Gate Check").font = sec_font
            r += 1
            for ci, hh in enumerate(("Check", "Detail", "Status"), 1):
                ws.cell(row=r, column=ci, value=hh)
            _style_hdr_row(ws, r, 3)
            for gg in gates["gates"]:
                r += 1
                ws.cell(row=r, column=1, value=gg.get("label")).border = border
                ws.cell(row=r, column=2, value=gg.get("detail")).border = border
                ws.cell(row=r, column=3, value=gg.get("status")).border = border
        _autofit(ws, 46)

    # 7. Backtest Proof, Scenario Playbook & Equity Curve Line Chart
    ch = bt.get("chosen") if isinstance(bt, dict) else None
    if sec.get("backtest") and ch:
        ws = wb.create_sheet("Backtest & Playbook")
        bm = ch.get("metrics") or {}
        wf = bt.get("walk_forward") or {}
        eq = ch.get("equity_curve") or []
        r = 1
        ws.cell(row=r, column=1, value="Backtest Metric").font = hdr_font
        ws.cell(row=r, column=2, value="Value").font = hdr_font
        _style_hdr_row(ws, r, 2)
        for k, val in (
            ("Total Return %", bm.get("total_return_pct")),
            ("Net P&L", bm.get("net_pnl")),
            ("Max Drawdown %", bm.get("max_drawdown_pct")),
            ("Win Rate %", bm.get("win_rate_pct")),
            ("Profit Factor", bm.get("profit_factor")),
            ("Trades", bm.get("trades")),
            ("Models Tested", bt.get("models_tested")),
            ("Today's Scenario", bt.get("live_scenario_label")),
            ("Walk-Forward Check", wf.get("honesty_badge")),
            ("Unseen OOS Return %", wf.get("oos_return_pct")),
            ("Unseen OOS PF", wf.get("oos_pf")),
        ):
            r += 1
            ws.cell(row=r, column=1, value=k).font = bold_font
            ws.cell(row=r, column=1).border = border
            ws.cell(row=r, column=2, value=val).border = border

        r += 2
        ws.cell(row=r, column=1, value="Historical Scenario Playbook").font = sec_font
        r += 1
        for ci, hh in enumerate(("Scenario", "Today?", "Mode", "Trades", "Win Rate %", "PF", "Net P&L", "Rule"), 1):
            ws.cell(row=r, column=ci, value=hh)
        _style_hdr_row(ws, r, 8)
        for pr in bt.get("playbook") or []:
            r += 1
            vals = [pr["label"], "TODAY" if pr["is_current"] else "—", pr["direction_mode"], pr["trades"], pr["win_rate_pct"], pr["profit_factor"], pr["net_pnl"], pr["action_hint"]]
            for ci, vv in enumerate(vals, 1):
                ws.cell(row=r, column=ci, value=vv).border = border

        if eq:
            eq_ws = wb.create_sheet("Equity Line Chart")
            eq_ws.cell(row=1, column=1, value="Date")
            eq_ws.cell(row=1, column=2, value="Equity")
            _style_hdr_row(eq_ws, 1, 2)
            for ri, pt in enumerate(eq, 2):
                eq_ws.cell(row=ri, column=1, value=pt.get("time")).border = border
                eq_ws.cell(row=ri, column=2, value=pt.get("equity")).border = border
            ec = LineChart()
            ec.title = f"{sym} Strategy Equity Curve (Line Chart)"
            ec.style = 2
            ec.y_axis.title = "Equity (₹)"
            ec.width = 24
            ec.height = 12
            ec.add_data(Reference(eq_ws, min_col=2, max_col=2, min_row=1, max_row=len(eq) + 1), titles_from_data=True)
            ec.set_categories(Reference(eq_ws, min_col=1, min_row=2, max_row=len(eq) + 1))
            ec.series[0].graphicalProperties.line.solidFill = "14794A"
            ec.series[0].graphicalProperties.line.width = 24000
            eq_ws.add_chart(ec, "D2")
            _autofit(eq_ws, 18)
        _autofit(ws, 26)

    # 8. Research Reports
    if sec.get("reports") and (bundle.get("reports") or []):
        ws = wb.create_sheet("Research Reports")
        hdrs = ["Date", "Firm", "Rating", "Category", "Target", "Title", "URL"]
        for ci, h in enumerate(hdrs, 1):
            ws.cell(row=1, column=ci, value=h)
        _style_hdr_row(ws, 1, len(hdrs))
        for ri, rp in enumerate(bundle["reports"], 2):
            vals = [rp.get("date_display"), rp.get("firm"), rp.get("rating"), rp.get("category"), rp.get("target_price") or "—", rp.get("title"), rp.get("url")]
            for ci, vv in enumerate(vals, 1):
                c = ws.cell(row=ri, column=ci, value=vv)
                c.border = border
                if ci == 6:
                    c.alignment = Alignment(wrap_text=True)
        ws.freeze_panes = "A2"
        _autofit(ws, 48)

    if not wb.sheetnames:
        ws = wb.create_sheet("Summary")
        ws["A1"] = f"No sections selected for {sym}."

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def build_stock_pdf_bytes(bundle: dict, sections: Optional[Dict[str, bool]] = None) -> bytes:
    """Build a crisp multi-page institutional PDF tear-sheet with embedded Line Charts ONLY."""
    sec = {**DEFAULT_SECTIONS, **(sections or {})}
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=14 * mm,
        rightMargin=14 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"AbhayQuant Report - {bundle['symbol']}",
    )
    styles = getSampleStyleSheet()
    H1 = ParagraphStyle("H1", parent=styles["Heading1"], fontSize=16, textColor=colors.HexColor("#15202b"), spaceAfter=2)
    SUB = ParagraphStyle("SUB", parent=styles["Normal"], fontSize=8.5, textColor=colors.HexColor("#566573"), spaceAfter=8)
    H2 = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=11, textColor=colors.HexColor("#1765c1"), spaceBefore=10, spaceAfter=4)
    BODY = ParagraphStyle("BODY", parent=styles["Normal"], fontSize=8.5, leading=12, textColor=colors.HexColor("#15202b"))
    SMALL = ParagraphStyle("SMALL", parent=styles["Normal"], fontSize=7.2, leading=9.5, textColor=colors.HexColor("#566573"))

    def _tbl(data, col_widths=None, hdr_bg="#16202a"):
        t = Table(data, colWidths=col_widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor(hdr_bg)),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7.4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("GRID", (0, 0), (-1, -1), 0.35, colors.HexColor("#d9dfe5")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f5f7f9")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]))
        return t

    sym = bundle["symbol"]
    name = bundle["name"]
    cur = bundle["cur_sym"]
    fd = bundle["fundamentals_data"] or {}
    f = fd.get("fundamentals") or {}
    v = fd.get("valuation") or {}
    summ = fd.get("summary") or {}
    bp = fd.get("business_profile") or {}
    rad = bundle.get("radar") or {}
    gates = bundle.get("gates") or {}
    bt = bundle.get("backtest") or {}

    story = []
    story.append(Paragraph(f"AbhayQuant  |  {name} ({sym})", H1))
    story.append(Paragraph(
        f"Equity Research &amp; Algo Report  ·  by Abhay Thakur  ·  Generated {bundle['generated_at']}  ·  "
        f"Sector: {fd.get('sector') or '—'}  ·  Horizon: {bundle['style'].title()}",
        SUB,
    ))
    story.append(HRFlowable(width="100%", thickness=1.2, color=colors.HexColor("#1765c1"), spaceAfter=8))

    # KPI Strip
    if sec.get("summary"):
        kpi_data = [
            ["Live Price", "Market Cap", "P/E | P/B", "ROE | ROCE", "Fair Value", "Margin of Safety"],
            [
                f"{cur}{_fmt_num(f.get('price'))} ({_fmt_num(f.get('day_change_pct'))}%)",
                f.get("market_cap_label") or _fmt_num(f.get("market_cap_cr")),
                f"{_fmt_num(f.get('pe'))}x | {_fmt_num(f.get('pb'))}x",
                f"{_fmt_num(f.get('roe_pct'))}% | {_fmt_num(f.get('roce_pct'))}%",
                f"{cur}{_fmt_num(v.get('median_fair_value') or v.get('composite_fair_value'))}",
                f"{_fmt_num(v.get('upside_downside_pct'))}%",
            ],
        ]
        story.append(_tbl(kpi_data, col_widths=[32 * mm, 29 * mm, 28 * mm, 29 * mm, 32 * mm, 32 * mm]))
        story.append(Spacer(1, 6))

        story.append(Paragraph("Business Overview &amp; Decision Verdict", H2))
        verdict_txt = f"<b>Rating:</b> {summ.get('rating') or v.get('verdict') or '—'}  ·  <b>Quality:</b> {v.get('quality_score') or '—'}/100"
        story.append(Paragraph(verdict_txt, BODY))
        story.append(Spacer(1, 3))
        story.append(Paragraph((bp.get("story") or fd.get("about") or "Summary unavailable.").replace("&", "&amp;"), BODY))
        str_list = summ.get("strengths") or []
        rsk_list = summ.get("risks") or []
        if str_list or rsk_list:
            story.append(Spacer(1, 4))
            sr_rows = [["Key Strengths", "Key Risks"]]
            for i in range(max(len(str_list[:4]), len(rsk_list[:4]))):
                sr_rows.append([
                    f"• {str_list[i]}" if i < len(str_list) else "",
                    f"• {rsk_list[i]}" if i < len(rsk_list) else "",
                ])
            story.append(_tbl(sr_rows, col_widths=[91 * mm, 91 * mm], hdr_bg="#1765c1"))

    # Price LINE Chart (Strictly Line Chart — NO candlesticks!)
    ps = bundle.get("price_series") or []
    if sec.get("chart") and len(ps) >= 5:
        story.append(Spacer(1, 6))
        png = _make_line_chart_png(
            [x["date"] for x in ps],
            [
                ("Close", [x["close"] for x in ps], "#1765c1", 1.7, "-"),
                ("20 EMA", [x["ema20"] for x in ps], "#14794a", 1.0, "--"),
                ("50 EMA", [x["ema50"] for x in ps], "#9a6000", 1.0, ":"),
            ],
            f"{sym} Price History & Moving Averages (Line Chart)",
            f"Price ({cur})",
        )
        story.append(RLImage(io.BytesIO(png), width=182 * mm, height=64 * mm))

    # 8-Model Valuation Table
    if sec.get("valuation") and (v.get("models") or []):
        story.append(Paragraph("8-Model Valuation Summary", H2))
        vrows = [["Model", "Fair Value", "Upside %", "Verdict", "Summary"]]
        for m in (v.get("models") or [])[:8]:
            vrows.append([
                m.get("name") or "",
                f"{cur}{_fmt_num(m.get('fair_value'))}",
                f"{_fmt_num(m.get('upside_pct'), 1)}%",
                m.get("verdict") or "—",
                Paragraph(str(m.get("gist") or "")[:130].replace("&", "&amp;"), SMALL),
            ])
        story.append(_tbl(vrows, col_widths=[32 * mm, 24 * mm, 18 * mm, 24 * mm, 84 * mm]))

    # Page 2: Trend-Change Radar + 5-Gate + Backtest Equity Line Chart
    if sec.get("radar") or sec.get("backtest"):
        story.append(PageBreak())
    if sec.get("radar") and rad.get("available"):
        story.append(Paragraph("Market View &amp; Trend-Change Radar", H2))
        tg = rad.get("triggers") or {}
        em = rad.get("emas") or {}
        rm = rad.get("room_check") or {}
        story.append(Paragraph(
            f"<b>View:</b> {rad.get('view')} ({rad.get('score')}/100)  ·  "
            f"<b>Verdict:</b> {rad.get('buy_verdict')}  ·  <b>Room:</b> {rm.get('status')}<br/>"
            f"{str(rad.get('buy_advice') or '').replace('&', '&amp;')}",
            BODY,
        ))
        story.append(Spacer(1, 4))
        t_data = [
            ["Flip Bullish Above", "Early Warning", "Flip Bearish Below", "Major Floor", "8 / 20 / 50 / 200 EMA"],
            [
                f"{cur}{_fmt_num((tg.get('flip_bull') or {}).get('price'))} ({(tg.get('flip_bull') or {}).get('pct', 0):+}%)",
                f"{cur}{_fmt_num((tg.get('early_warn') or {}).get('price'))} ({(tg.get('early_warn') or {}).get('pct', 0):+}%)",
                f"{cur}{_fmt_num((tg.get('flip_bear') or {}).get('price'))} ({(tg.get('flip_bear') or {}).get('pct', 0):+}%)",
                f"{cur}{_fmt_num((tg.get('major_floor') or {}).get('price'))}",
                f"{_fmt_num(em.get('e8'),0)} / {_fmt_num(em.get('e20'),0)} / {_fmt_num(em.get('e50'),0)} / {_fmt_num(em.get('e200'),0)}",
            ],
        ]
        story.append(_tbl(t_data, col_widths=[34 * mm, 33 * mm, 34 * mm, 29 * mm, 52 * mm]))
        if gates.get("gates"):
            story.append(Spacer(1, 5))
            grows = [["5-Gate Setup Check", "Detail", "Status"]]
            for gg in gates["gates"]:
                grows.append([gg.get("label") or "", str(gg.get("detail") or "").replace("&", "&amp;"), gg.get("status") or ""])
            story.append(_tbl(grows, col_widths=[56 * mm, 108 * mm, 18 * mm], hdr_bg="#1765c1"))

    ch = bt.get("chosen") if isinstance(bt, dict) else None
    if sec.get("backtest") and ch:
        bm = ch.get("metrics") or {}
        wf = bt.get("walk_forward") or {}
        story.append(Paragraph("Backtest Proof &amp; Historical Scenario Playbook", H2))
        bt_rows = [
            ["Total Return", "Net P&L", "Max Drawdown", "Win Rate", "Profit Factor", "Walk-Forward (30% OOS)"],
            [
                f"{bm.get('total_return_pct', 0):+.2f}%",
                f"₹{_fmt_num(bm.get('net_pnl'), 0)}",
                f"-{_fmt_num(bm.get('max_drawdown_pct'))}%",
                f"{_fmt_num(bm.get('win_rate_pct'), 1)}%",
                _fmt_num(bm.get("profit_factor")),
                f"{wf.get('honesty_badge') or '—'} ({wf.get('oos_return_pct', 0):+.2f}%)" if wf.get("available") else "—",
            ],
        ]
        story.append(_tbl(bt_rows, col_widths=[24 * mm, 24 * mm, 24 * mm, 20 * mm, 22 * mm, 68 * mm]))

        eq = ch.get("equity_curve") or []
        if len(eq) >= 5:
            story.append(Spacer(1, 5))
            eq_png = _make_line_chart_png(
                [p.get("time") or "" for p in eq],
                [("Account Equity", [float(p.get("equity") or 0) for p in eq], "#14794a", 1.7, "-")],
                f"{sym} Backtest Equity Curve (Line Chart)",
                "Equity (₹)",
            )
            story.append(RLImage(io.BytesIO(eq_png), width=182 * mm, height=62 * mm))

        pb = bt.get("playbook") or []
        if pb:
            story.append(Spacer(1, 4))
            pbr = [["Scenario", "Today?", "Mode", "Trades", "Win %", "PF", "Net P&L (₹)", "Signal Rule"]]
            for pr in pb:
                pbr.append([
                    pr["label"], "TODAY" if pr["is_current"] else "—", pr["direction_mode"],
                    str(pr["trades"]), f"{pr['win_rate_pct']}%", str(pr["profit_factor"]),
                    f"{pr['net_pnl']:+,.0f}", pr["action_hint"],
                ])
            story.append(_tbl(pbr, col_widths=[36 * mm, 14 * mm, 23 * mm, 14 * mm, 15 * mm, 13 * mm, 25 * mm, 42 * mm]))

    # Page 3: Financials, Peers & Research Reports
    if sec.get("financials") or sec.get("peers") or sec.get("reports"):
        story.append(PageBreak())
    if sec.get("financials") and (fd.get("financials") or {}):
        qblk = (fd.get("financials") or {}).get("quarters") or {}
        cols = (qblk.get("columns") or qblk.get("headers") or [])[-6:]
        qrows = qblk.get("rows") or []
        if cols and qrows:
            story.append(Paragraph("Quarterly Financial Results", H2))
            fdata = [["Line Item"] + [str(c) for c in cols]]
            for ro in qrows[:10]:
                vals = (ro.get("values") or [])[-len(cols):]
                fdata.append([ro.get("label") or ""] + [str(x) for x in vals])
            cw = [44 * mm] + [23 * mm] * len(cols)
            story.append(_tbl(fdata, col_widths=cw))

    if sec.get("peers") and (bundle.get("peers") or []):
        story.append(Paragraph("Auto-Matched Peer Comparison", H2))
        pr_rows = [["Symbol", "Company", "Price", "P/E", "P/B", "ROE %", "Fair Val", "Upside %", "Verdict"]]
        for pr in bundle["peers"][:8]:
            pr_rows.append([
                pr["symbol"], str(pr["name"])[:22], _fmt_num(pr["price"]),
                _fmt_num(pr["pe"], 1), _fmt_num(pr["pb"], 2), _fmt_num(pr["roe_pct"], 1),
                _fmt_num(pr["fair_value"]), f"{_fmt_num(pr['upside_pct'], 1)}%", pr["verdict"],
            ])
        story.append(_tbl(pr_rows, col_widths=[22 * mm, 35 * mm, 19 * mm, 13 * mm, 13 * mm, 15 * mm, 19 * mm, 17 * mm, 29 * mm]))

    if sec.get("reports") and (bundle.get("reports") or []):
        story.append(Paragraph("Recent &amp; Archived Brokerage Research Reports", H2))
        rr = [["Date", "Firm", "Rating", "Target", "Report Title"]]
        for rp in bundle["reports"][:16]:
            rr.append([
                rp.get("date_display") or "",
                str(rp.get("firm") or "")[:20],
                rp.get("rating") or "",
                rp.get("target_price") or "—",
                Paragraph(str(rp.get("title") or "")[:115].replace("&", "&amp;"), SMALL),
            ])
        story.append(_tbl(rr, col_widths=[19 * mm, 31 * mm, 15 * mm, 18 * mm, 99 * mm], hdr_bg="#1765c1"))

    story.append(Spacer(1, 10))
    story.append(HRFlowable(width="100%", thickness=0.6, color=colors.HexColor("#d9dfe5"), spaceAfter=4))
    story.append(Paragraph(
        "Disclaimer: Generated by AbhayQuant (by Abhay Thakur) for informational &amp; research purposes only. "
        "Not SEBI-registered investment advice. Market investments carry risk.",
        SMALL,
    ))

    doc.build(story)
    return buf.getvalue()
