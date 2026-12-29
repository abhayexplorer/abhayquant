"""Multi-source fundamental data fetcher and intrinsic valuation engine.

Clean public sources (in priority / cross-fill order):
  1. Screener.in   : Primary Indian fundamentals, 3Y CAGRs, Balance Sheet D/E, P&L margins, NSE/BSE links
  2. Tickertape    : Public JSON API — Industry P/E, Industry P/B, Beta, 1M/1Y returns, Market Cap tier
  3. Yahoo Finance : Structured JSON — Forward P/E, PEG, EV/EBITDA, Current Ratio, Analyst Target, OHLCV
  4. Moneycontrol  : Public priceapi JSON — Live quote fallback, day change %, Industry P/E, sub-sector

Outbound research links provided for every stock:
  Screener.in, Tickertape, Moneycontrol, Value Research Online, Google Finance.

Valuation Models:
  1. Benjamin Graham Number : sqrt(22.5 * EPS * Book Value)
  2. Peter Lynch Fair Value : EPS * clamped(3Y Earnings Growth %, 8..25)
  3. Conservative P/E Value : EPS * 18 (or 22x for high-ROE/ROCE >= 18%)
  4. Sector Peer P/E Value  : EPS * clamped(Industry P/E, 8..45)
"""

from __future__ import annotations

import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import quote, unquote

import requests
from requests.adapters import HTTPAdapter
from bs4 import BeautifulSoup

FUND_CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "fundamentals_cache"
CACHE_TTL_SEC = 12 * 3600  # 12-hour cache to respect rate limits
CACHE_VERSION = 5

_MEM_CACHE: Dict[str, dict] = {}
_SESSION = requests.Session()
_SESSION.mount("https://", HTTPAdapter(pool_connections=16, pool_maxsize=16))
_SESSION.mount("http://", HTTPAdapter(pool_connections=8, pool_maxsize=8))

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml,application/json,*/*",
    "Accept-Language": "en-US,en;q=0.9",
}


def _to_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        if math.isnan(val) or math.isinf(val):
            return None
        return float(val)
    s = (
        str(val)
        .replace(",", "")
        .replace("₹", "")
        .replace("%", "")
        .replace("Cr.", "")
        .replace("Cr", "")
        .replace("+", "")
        .strip()
    )
    if not s or s in ("-", "—", "N/A", "NA", "null", "None"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _clean_code(symbol: str) -> str:
    return symbol.upper().strip().replace(".NS", "").replace(".BO", "")


def _parse_screener_full_table(section_el: Any, keep_cols: int = 6, skip_labels: tuple = ("raw pdf", "cfo/ebitda")) -> Dict[str, Any]:
    """Extract clean multi-year/quarterly table columns and rows from a Screener.in section."""
    if not section_el:
        return {"columns": [], "rows": []}
    tbl = section_el.find("table", class_="data-table")
    if not tbl or not tbl.find("thead") or not tbl.find("tbody"):
        return {"columns": [], "rows": []}

    all_heads = [th.get_text(" ", strip=True) for th in tbl.find("thead").find_all("th")]
    data_heads = all_heads[1:] if len(all_heads) > 1 else []
    if not data_heads:
        return {"columns": [], "rows": []}
    start_idx = max(0, len(data_heads) - keep_cols)
    cols = data_heads[start_idx:]

    rows: List[dict] = []
    for tr in tbl.find("tbody").find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if len(cells) < 2:
            continue
        raw_lbl = cells[0].get_text(" ", strip=True).replace("+", "").strip()
        if not raw_lbl:
            continue
        low = raw_lbl.lower()
        if any(s in low for s in skip_labels):
            continue
        # Shorten noisy labels
        lbl = raw_lbl.split("Share of operating profit")[0].strip()
        vals = [td.get_text(" ", strip=True) for td in cells[1:]]
        vals = vals[start_idx:start_idx + len(cols)]
        while len(vals) < len(cols):
            vals.append("")
        rows.append({"label": lbl, "values": vals})
    return {"columns": cols, "rows": rows}


def _parse_screener_table_latest(section_el: Any) -> Dict[str, Optional[float]]:
    """Extract the rightmost (latest / TTM) numeric value for each row in a Screener table."""
    out: Dict[str, Optional[float]] = {}
    if not section_el:
        return out
    for tr in section_el.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if len(cells) < 2:
            continue
        key = cells[0].get_text(" ", strip=True).replace("+", "").strip().lower()
        if not key:
            continue
        # Walk from right to left to grab the latest non-empty value (ignore trailing blank)
        for td in reversed(cells[1:]):
            val = _to_float(td.get_text(" ", strip=True))
            if val is not None:
                out[key] = val
                break
    return out


def _fetch_screener_ratios(code: str) -> Dict[str, Any]:
    """Politely fetch rich top ratios + Balance Sheet + P&L + NSE/BSE links from Screener.in."""
    data: Dict[str, Any] = {}
    for suffix in ("consolidated/", ""):
        url = f"https://www.screener.in/company/{quote(code)}/{suffix}"
        r = _SESSION.get(url, headers=HTTP_HEADERS, timeout=8)
        if r.status_code != 200 or "top-ratios" not in r.text:
            continue

        soup = BeautifulSoup(r.text, "lxml")
        name_el = soup.find("h1")
        if name_el:
            data["company_name"] = name_el.get_text(strip=True)

        # Exchange links (reveals real NSE symbol when user searches a numeric BSE code)
        for a in soup.find_all("a", href=True):
            href = a.get("href", "")
            if "nseindia.com/get-quotes/equity?symbol=" in href and not data.get("nse_symbol"):
                m = re.search(r"symbol=([A-Za-z0-9&\-]+)", unquote(href))
                if m:
                    data["nse_symbol"] = m.group(1).upper()
            elif "bseindia.com/stock-share-price/" in href and not data.get("bse_code"):
                m = re.search(r"/(\d{5,6})/?$", href)
                if m:
                    data["bse_code"] = m.group(1)

        # Sector / Industry breadcrumb
        peers = soup.find("section", id="peers")
        if peers:
            p_sub = peers.find("p", class_="sub")
            if p_sub:
                parts = [x.strip() for x in p_sub.get_text(" > ", strip=True).split(">") if x.strip()]
                if parts:
                    data["sector"] = parts[0]
                if len(parts) > 1:
                    data["industry"] = parts[-1]

        # About snippet
        about_el = soup.find("div", class_="about")
        if about_el:
            txt = about_el.get_text(" ", strip=True)
            data["about"] = txt[:280] + ("…" if len(txt) > 280 else "")

        # Top Ratios
        ul = soup.find("ul", id="top-ratios")
        if ul:
            for li in ul.find_all("li"):
                nm = li.find("span", class_="name")
                if not nm:
                    continue
                label = nm.get_text(" ", strip=True).lower()
                val_el = li.find("span", class_="value") or li
                nums = [_to_float(x.get_text(strip=True)) for x in val_el.find_all("span", class_="number")]
                nums = [x for x in nums if x is not None]
                if not nums:
                    continue
                if "market cap" in label:
                    data["market_cap_cr"] = nums[0]
                elif "current price" in label:
                    data["price"] = nums[0]
                elif "high / low" in label:
                    data["high_52w"] = nums[0]
                    if len(nums) > 1:
                        data["low_52w"] = nums[1]
                elif "stock p/e" in label:
                    data["pe"] = nums[0]
                elif "book value" in label:
                    data["book_value"] = nums[0]
                elif "dividend yield" in label:
                    data["dividend_yield_pct"] = nums[0]
                elif "roce" in label:
                    data["roce_pct"] = nums[0]
                elif "roe" in label:
                    data["roe_pct"] = nums[0]
                elif "face value" in label:
                    data["face_value"] = nums[0]

        # 3Y / 5Y compounded growth tables
        for tbl in soup.find_all("table", class_="ranges-table"):
            th = tbl.find("th")
            if not th:
                continue
            title = th.get_text(" ", strip=True).lower()
            for tr in tbl.find_all("tr"):
                tds = [td.get_text(" ", strip=True) for td in tr.find_all("td")]
                if len(tds) == 2:
                    val = _to_float(tds[1])
                    if val is None:
                        continue
                    row_k = tds[0].lower()
                    if "profit growth" in title and "3 year" in row_k:
                        data["profit_growth_3y_pct"] = val
                    elif "sales growth" in title and "3 year" in row_k:
                        data["sales_growth_3y_pct"] = val
                    elif "stock price cagr" in title and "1 year" in row_k:
                        data["return_1y_pct"] = val

        # Balance Sheet -> exact Debt / Equity & Assets
        bs = _parse_screener_table_latest(soup.find("section", id="balance-sheet"))
        eq_cap = bs.get("equity capital")
        reserves = bs.get("reserves")
        borrowings = bs.get("borrowings")
        total_assets = bs.get("total assets")
        if eq_cap is not None and reserves is not None and borrowings is not None and (eq_cap + reserves) > 0:
            data["debt_to_equity"] = round(borrowings / (eq_cap + reserves), 2)

        # Profit & Loss -> exact Margins, EPS, ROA
        pl = _parse_screener_table_latest(soup.find("section", id="profit-loss"))
        sales = pl.get("sales") or pl.get("revenue")
        net_profit = pl.get("net profit")
        opm = pl.get("opm %")
        eps_rs = pl.get("eps in rs")
        if eps_rs is not None and eps_rs > 0:
            data["eps"] = round(eps_rs, 2)
        if opm is not None:
            data["operating_margin_pct"] = round(opm, 2)
        if sales and sales > 0 and net_profit is not None:
            data["profit_margin_pct"] = round((net_profit / sales) * 100.0, 2)
        if total_assets and total_assets > 0 and net_profit is not None:
            data["roa_pct"] = round((net_profit / total_assets) * 100.0, 2)

        # Extract full auto-fetched Financial Statements (zero extra HTTP requests!)
        data["financials"] = {
            "quarters": _parse_screener_full_table(soup.find("section", id="quarters"), keep_cols=6),
            "profit_loss": _parse_screener_full_table(soup.find("section", id="profit-loss"), keep_cols=6),
            "balance_sheet": _parse_screener_full_table(soup.find("section", id="balance-sheet"), keep_cols=6),
            "cash_flow": _parse_screener_full_table(soup.find("section", id="cash-flow"), keep_cols=6),
            "shareholding": _parse_screener_full_table(soup.find("section", id="shareholding"), keep_cols=6),
        }

        # Extract Screener.in #documents (Announcements, Annual Reports, Credit Ratings, Concalls)
        docs_out: Dict[str, List[dict]] = {}
        docs_sec = soup.find("section", id="documents")
        if docs_sec:
            for box in docs_sec.find_all("div", class_="documents"):
                h3 = box.find("h3")
                cat = h3.get_text(" ", strip=True) if h3 else ""
                if not cat:
                    continue
                items_d = []
                for a in box.find_all("a", href=True):
                    txt = a.get_text(" ", strip=True)
                    href = a.get("href", "")
                    if not txt or txt.lower() == "all" or not href.startswith("http"):
                        continue
                    items_d.append({"title": txt[:110], "url": href})
                    if len(items_d) >= 5:
                        break
                if items_d:
                    docs_out[cat] = items_d
        data["documents"] = docs_out

        if data.get("price") or data.get("market_cap_cr"):
            data["screener_url"] = url
            data["source_screener"] = True
            return data
    return data


def _fetch_tickertape_info(query_code: str) -> Dict[str, Any]:
    """Fetch public Tickertape stock ratios (gives Industry P/E, P/B, Beta, Cap Tier)."""
    sr = _SESSION.get(
        f"https://api.tickertape.in/search?text={quote(query_code)}&types=stock&pageNumber=0",
        headers=HTTP_HEADERS,
        timeout=7,
    )
    if sr.status_code != 200:
        return {}
    stocks = sr.json().get("data", {}).get("stocks") or []
    if not stocks:
        return {}

    q_up = query_code.upper().strip()
    pick = next((s for s in stocks if str(s.get("ticker", "")).upper().strip() == q_up), None)
    if pick is None:
        return {}
    sid = pick.get("sid")
    if not sid:
        return {}

    ir = _SESSION.get(f"https://api.tickertape.in/stocks/info/{quote(sid)}", headers=HTTP_HEADERS, timeout=7)
    if ir.status_code != 200:
        return {}
    d = ir.json().get("data") or {}
    rat = d.get("ratios") or {}
    info = d.get("info") or {}
    slug = d.get("slug") or pick.get("slug") or ""

    out: Dict[str, Any] = {
        "company_name": info.get("name") or pick.get("name"),
        "sector": pick.get("sector") or info.get("sector"),
        "market_cap_label": rat.get("marketCapLabel"),
        "price": _to_float(rat.get("lastPrice")),
        "market_cap_cr": _to_float(rat.get("marketCap")),
        "pe": _to_float(rat.get("ttmPe") or rat.get("pe")),
        "pb": _to_float(rat.get("pb") or rat.get("pbr")),
        "eps": _to_float(rat.get("eps")),
        "book_value": _to_float(rat.get("bps")),
        "roe_pct": round(_to_float(rat.get("roe")), 2) if _to_float(rat.get("roe")) is not None else None,
        "dividend_yield_pct": round(_to_float(rat.get("divYield")), 2) if _to_float(rat.get("divYield")) is not None else None,
        "high_52w": _to_float(rat.get("52wHigh")),
        "low_52w": _to_float(rat.get("52wLow")),
        "industry_pe": round(_to_float(rat.get("indpe")), 2) if _to_float(rat.get("indpe")) is not None else None,
        "industry_pb": round(_to_float(rat.get("indpb")), 2) if _to_float(rat.get("indpb")) is not None else None,
        "industry_dy_pct": round(_to_float(rat.get("inddy")), 2) if _to_float(rat.get("inddy")) is not None else None,
        "beta": round(_to_float(rat.get("beta")), 2) if _to_float(rat.get("beta")) is not None else None,
        "return_1m_pct": round(_to_float(rat.get("4wpct")), 2) if _to_float(rat.get("4wpct")) is not None else None,
        "return_1y_pct": round(_to_float(rat.get("52wpct")), 2) if _to_float(rat.get("52wpct")) is not None else None,
        "tickertape_url": f"https://www.tickertape.in{slug}" if slug.startswith("/") else None,
    }
    return {k: v for k, v in out.items() if v is not None}


def _fetch_moneycontrol_info(query_code: str) -> Dict[str, Any]:
    """Fetch public Moneycontrol priceapi data (live price, day %, sub-sector, Industry P/E fallback)."""
    sr = _SESSION.get(
        f"https://www.moneycontrol.com/mccode/common/autosuggestion_solr.php?classic=true&query={quote(query_code)}&type=1&format=json",
        headers=HTTP_HEADERS,
        timeout=7,
    )
    if sr.status_code != 200:
        return {}
    items = sr.json() or []
    if not items:
        return {}
    first = items[0]
    sc_id = first.get("sc_id")
    link = first.get("link_src")
    if not sc_id:
        return {}

    pr = _SESSION.get(
        f"https://priceapi.moneycontrol.com/pricefeed/nse/equitycash/{quote(sc_id)}",
        headers={**HTTP_HEADERS, "Referer": "https://www.moneycontrol.com/"},
        timeout=7,
    )
    if pr.status_code != 200:
        return {}
    pd_data = (pr.json() or {}).get("data") or {}
    if not pd_data:
        return {}
    # Guard against wrong autocomplete match (e.g. "ARE&M" matching an unrelated company)
    q_up = query_code.upper().strip()
    mc_nse = str(pd_data.get("NSEID") or "").upper().strip()
    mc_bse = str(pd_data.get("BSEID") or "").strip()
    if mc_nse and not q_up.isdigit() and mc_nse != q_up:
        return {}
    if mc_bse and q_up.isdigit() and mc_bse != q_up:
        return {}

    out: Dict[str, Any] = {
        "company_name": pd_data.get("SC_FULLNM") or first.get("name"),
        "price": _to_float(pd_data.get("pricecurrent")),
        "day_change_pct": round(_to_float(pd_data.get("pricepercentchange")), 2) if _to_float(pd_data.get("pricepercentchange")) is not None else None,
        "market_cap_cr": _to_float(pd_data.get("MKTCAP")),
        "pe": _to_float(pd_data.get("PE")),
        "pb": _to_float(pd_data.get("PB")),
        "book_value": _to_float(pd_data.get("BV")),
        "dividend_yield_pct": _to_float(pd_data.get("DY")),
        "high_52w": _to_float(pd_data.get("52H")),
        "low_52w": _to_float(pd_data.get("52L")),
        "industry_pe": _to_float(pd_data.get("IND_PE")),
        "industry": pd_data.get("SC_SUBSEC"),
        "nse_symbol": pd_data.get("NSEID"),
        "bse_code": pd_data.get("BSEID"),
        "moneycontrol_url": link if isinstance(link, str) and link.startswith("http") else None,
    }
    return {k: v for k, v in out.items() if v is not None}


def _fetch_yfinance_info(symbol: str) -> Dict[str, Any]:
    import yfinance as yf

    info = yf.Ticker(symbol).info or {}
    mcap = _to_float(info.get("marketCap"))
    mcap_cr = (
        round(mcap / 1e7, 2)
        if (mcap and (symbol.endswith(".NS") or symbol.endswith(".BO")))
        else (round(mcap / 1e9, 2) if mcap else None)
    )

    def _pct(v: Any) -> Optional[float]:
        f = _to_float(v)
        return round(f * 100.0, 2) if f is not None else None

    de_raw = _to_float(info.get("debtToEquity"))
    return {
        "company_name": info.get("longName") or info.get("shortName") or symbol,
        "sector": info.get("sector") or "",
        "industry": info.get("industry") or "",
        "currency": info.get("currency") or ("INR" if symbol.endswith((".NS", ".BO")) else "USD"),
        "price": _to_float(info.get("currentPrice") or info.get("regularMarketPrice")),
        "high_52w": _to_float(info.get("fiftyTwoWeekHigh")),
        "low_52w": _to_float(info.get("fiftyTwoWeekLow")),
        "market_cap_cr": mcap_cr,
        "pe": _to_float(info.get("trailingPE")),
        "forward_pe": _to_float(info.get("forwardPE")),
        "pb": _to_float(info.get("priceToBook")),
        "peg": _to_float(info.get("pegRatio")),
        "ev_ebitda": _to_float(info.get("enterpriseToEbitda")),
        "eps": _to_float(info.get("trailingEps")),
        "forward_eps": _to_float(info.get("forwardEps")),
        "book_value": _to_float(info.get("bookValue")),
        "roe_pct": _pct(info.get("returnOnEquity")),
        "roa_pct": _pct(info.get("returnOnAssets")),
        "profit_margin_pct": _pct(info.get("profitMargins")),
        "operating_margin_pct": _pct(info.get("operatingMargins")),
        "revenue_growth_pct": _pct(info.get("revenueGrowth")),
        "earnings_growth_pct": _pct(info.get("earningsGrowth")),
        "dividend_yield_pct": _pct(info.get("dividendYield")),
        "debt_to_equity": round(de_raw / 100.0, 2) if de_raw is not None else None,
        "current_ratio": _to_float(info.get("currentRatio")),
        "beta": round(_to_float(info.get("beta")), 2) if _to_float(info.get("beta")) is not None else None,
        "analyst_target": _to_float(info.get("targetMeanPrice")),
        "business_summary": str(info.get("longBusinessSummary") or "").strip(),
    }


def _model_verdict(upside: Optional[float]) -> str:
    if upside is None:
        return "N/A"
    if upside >= 15.0:
        return "UNDERVALUED"
    if upside <= -15.0:
        return "OVERVALUED"
    return "FAIR"


def calculate_valuation(f: Dict[str, Any]) -> Dict[str, Any]:
    """Compute 8 institutional valuation models, each with a plain-English gist."""
    price = _to_float(f.get("price"))
    eps = _to_float(f.get("eps"))
    bv = _to_float(f.get("book_value"))
    pe = _to_float(f.get("pe"))
    ind_pe = _to_float(f.get("industry_pe"))
    ind_pb = _to_float(f.get("industry_pb"))
    ev_ebitda = _to_float(f.get("ev_ebitda"))
    roe = _to_float(f.get("roe_pct"))
    roce = _to_float(f.get("roce_pct"))
    de = _to_float(f.get("debt_to_equity"))
    pm = _to_float(f.get("profit_margin_pct"))
    # Prefer Screener's 3-year compounded growth (less noisy than single-quarter YoY spike)
    eg = _to_float(f.get("profit_growth_3y_pct"))
    if eg is None:
        eg = _to_float(f.get("earnings_growth_pct"))
    rev_g = _to_float(f.get("sales_growth_3y_pct"))
    if rev_g is None:
        rev_g = _to_float(f.get("revenue_growth_pct"))

    # Derive EPS if Price & P/E exist but EPS wasn't directly given
    if (eps is None or eps <= 0) and price and pe and pe > 0:
        eps = price / pe

    models: List[dict] = []
    fair_values: List[float] = []

    def _add(name: str, formula: str, fv: float, gist: str) -> None:
        fv_r = round(float(fv), 2)
        if fv_r <= 0:
            return
        up = round((fv_r - price) / price * 100.0, 1) if (price and price > 0) else None
        fair_values.append(fv_r)
        models.append(
            {
                "name": name,
                "formula": formula,
                "fair_value": fv_r,
                "upside_pct": up,
                "verdict": _model_verdict(up),
                "gist": gist,
            }
        )

    # 1. Graham Number (asset + earnings safety floor)
    if eps and bv and eps > 0 and bv > 0:
        _add(
            "Graham Number",
            "sqrt(22.5 × EPS × Book Value)",
            math.sqrt(22.5 * eps * bv),
            "Benjamin Graham's defensive price ceiling combining profits and net assets. Best for banks, manufacturing, and value stocks.",
        )

    # 2. Peter Lynch Fair Value (growth-adjusted P/E)
    if eps and eps > 0 and eg is not None:
        g_mult = max(8.0, min(25.0, eg))
        _add(
            "Peter Lynch Value",
            f"EPS × {g_mult:.1f} (3Y growth capped 8–25×)",
            eps * g_mult,
            "Says a fair P/E should roughly equal the company's earnings growth rate. Low growth means you should not pay a high multiple.",
        )

    # 3. Conservative P/E Multiple
    if eps and eps > 0:
        target_pe = 22.0 if ((roce or roe or 0) >= 18.0) else 18.0
        _add(
            f"Conservative {int(target_pe)}× P/E",
            f"EPS ({eps:.2f}) × {int(target_pe)}",
            eps * target_pe,
            f"Simple sanity check: pays {int(target_pe)}× annual earnings ({'quality bonus for ROE/ROCE ≥ 18%' if target_pe == 22 else 'standard fair market multiple'}).",
        )

    # 4. Sector Peer P/E Value
    if eps and eps > 0 and ind_pe and ind_pe > 0:
        peer_mult = max(8.0, min(45.0, ind_pe))
        _add(
            "Sector Peer P/E",
            f"EPS ({eps:.2f}) × Industry P/E ({peer_mult:.1f}×)",
            eps * peer_mult,
            "Values this stock at the exact same P/E as its industry competitors. Shows if it is cheaper or pricier than direct peers.",
        )

    # 5. Sector Peer P/B Value
    if bv and bv > 0 and ind_pb and ind_pb > 0:
        pb_mult = max(0.8, min(8.0, ind_pb))
        _add(
            "Sector Peer P/B",
            f"Book Value ({bv:.2f}) × Industry P/B ({pb_mult:.2f}×)",
            bv * pb_mult,
            "Compares share price to net assets versus peers. Most reliable for banks, NBFCs, metals, and asset-heavy businesses.",
        )

    # 6. EV / EBITDA Relative Value (debt-neutral benchmark 10x)
    if price and price > 0 and ev_ebitda and ev_ebitda > 0:
        target_ev = 10.0
        ratio = max(0.4, min(2.2, target_ev / ev_ebitda))
        _add(
            "EV / EBITDA Value (10×)",
            f"Price × (10.0 / EV_EBITDA {ev_ebitda:.1f}×)",
            price * ratio,
            "Ignores debt and accounting tricks by comparing total enterprise value to operating cash profit. Strong for telecom, oil, and infra.",
        )

    # 7. Earnings Power Value (EPV — Bruce Greenwald)
    if eps and eps > 0:
        _add(
            "Earnings Power Value (EPV)",
            "EPS / 11% Cost of Equity (0% growth)",
            eps / 0.11,
            "Zero-growth value floor: asks what today's steady profit alone is worth assuming an 11% yearly return with zero future growth.",
        )

    # 8. Simplified 5-Year DCF (Discounted Cash Flow / Earnings)
    if eps and eps > 0:
        g = max(0.03, min(0.18, ((eg if eg is not None else 8.0) / 100.0)))
        r_disc = 0.115
        g_term = 0.035
        pv_sum = 0.0
        cur_eps = eps
        for yr in range(1, 6):
            cur_eps *= (1.0 + g)
            pv_sum += cur_eps / ((1.0 + r_disc) ** yr)
        term_val = min(cur_eps * 16.0, cur_eps * (1.0 + g_term) / (r_disc - g_term))
        pv_term = term_val / ((1.0 + r_disc) ** 5)
        _add(
            "5-Year DCF Estimate",
            f"EPS grown {g*100:.1f}%/yr, discounted @ 11.5%",
            pv_sum + pv_term,
            "Projects the next 5 years of earnings plus terminal value back to today's rupees. Shows intrinsic value if current growth continues.",
        )

    mean_fv = round(sum(fair_values) / len(fair_values), 2) if fair_values else None
    sorted_fv = sorted(fair_values)
    n_fv = len(sorted_fv)
    if n_fv == 0:
        median_fv = None
    elif n_fv % 2 == 1:
        median_fv = round(sorted_fv[n_fv // 2], 2)
    else:
        median_fv = round((sorted_fv[n_fv // 2 - 1] + sorted_fv[n_fv // 2]) / 2.0, 2)

    # Use median as the robust composite fair value (resists one extreme outlier model)
    composite = median_fv
    mos_pct = None
    verdict = "INSUFFICIENT DATA"
    if composite and price and price > 0:
        mos_pct = round((composite - price) / price * 100.0, 1)
        if mos_pct >= 15.0:
            verdict = "UNDERVALUED"
        elif mos_pct <= -15.0:
            verdict = "OVERVALUED"
        else:
            verdict = "FAIRLY VALUED"

    under_c = sum(1 for m in models if m["verdict"] == "UNDERVALUED")
    fair_c = sum(1 for m in models if m["verdict"] == "FAIR")
    over_c = sum(1 for m in models if m["verdict"] == "OVERVALUED")
    if models:
        top_max = max(under_c, fair_c, over_c)
        if under_c == top_max:
            consensus_label = f"{under_c} of {len(models)} models say UNDERVALUED"
        elif over_c == top_max:
            consensus_label = f"{over_c} of {len(models)} models say OVERVALUED"
        else:
            consensus_label = f"{fair_c} of {len(models)} models say FAIRLY VALUED"
    else:
        consensus_label = "Not enough data"

    # Fundamental Quality Score (0–100)
    score = 50
    if roe is not None:
        score += 12 if roe >= 18 else (6 if roe >= 12 else -8)
    if roce is not None:
        score += 12 if roce >= 18 else (6 if roce >= 12 else -8)
    if de is not None:
        score += 10 if de < 0.5 else (4 if de < 1.0 else -10)
    if pm is not None:
        score += 8 if pm >= 15 else (4 if pm >= 8 else -6)
    if eg is not None:
        score += 8 if eg >= 15 else (4 if eg >= 8 else -6)
    if rev_g is not None:
        score += 6 if rev_g >= 12 else (2 if rev_g >= 5 else -4)
    if mos_pct is not None:
        score += 10 if mos_pct >= 15 else (0 if mos_pct >= -15 else -10)
    score = max(0, min(100, int(score)))

    return {
        "eps_used": round(eps, 2) if eps else None,
        "composite_fair_value": composite,
        "mean_fair_value": mean_fv,
        "median_fair_value": median_fv,
        "upside_downside_pct": mos_pct,
        "verdict": verdict,
        "under_count": under_c,
        "fair_count": fair_c,
        "over_count": over_c,
        "consensus_label": consensus_label,
        "quality_score": score,
        "models": models,
    }


_SECTOR_DRIVERS = [
    (("oil", "gas", "refin", "petrol", "energy", "coal"), ("Crude Oil & Refining Margins", "Rupee vs USD exchange rate", "Govt excise duty & clean-energy subsidies", "Retail/digital or expansion capex")),
    (("bank", "nbfc", "financ", "lending", "insur"), ("RBI interest rate decisions", "Loan growth & deposit costs (NIM)", "Bad loans / NPA asset quality", "Credit cycle & economic growth")),
    (("software", "it ", "information technology", "tech"), ("US & Europe client IT budgets", "USD/INR exchange rate (weak rupee helps)", "Large deal wins & AI adoption", "Employee costs & US visa policy")),
    (("auto", "vehicle", "motor", "battery", "tyre", "component"), ("Monthly vehicle sales & festival demand", "EV transition & battery investments", "Raw material prices (steel, lead, aluminium)", "Auto loan interest rates & rural monsoon")),
    (("pharma", "drug", "health", "biotech", "hospital"), ("USFDA plant approvals & inspections", "US generic drug pricing", "New specialty launches & R&D pipeline", "Govt drug price controls & PLI schemes")),
    (("fmcg", "consumer", "food", "beverage", "tobacco"), ("Rural & urban household demand", "Commodity costs (palm oil, wheat, packaging)", "Monsoon & inflation trends", "GST rates & brand pricing power")),
    (("metal", "steel", "alumin", "copper", "mining"), ("Global commodity & China demand", "Import/export duties on steel & ore", "Power & coking coal input costs", "Infrastructure & construction capex")),
    (("telecom", "communicat"), ("Average revenue per user (ARPU) & tariff hikes", "5G capex & spectrum debt", "Subscriber additions vs rivals", "TRAI regulations & AGR dues")),
    (("cement", "construct", "infra", "engineer", "aerospace", "defen"), ("Govt infrastructure & defence budgets", "Order book size & execution speed", "Steel/coal/diesel input costs", "Interest rates & working capital cycle")),
    (("real estate", "realty", "property"), ("Home loan interest rates", "Pre-sales bookings & unsold inventory", "City-specific land prices", "RERA & stamp duty rules")),
    (("chemical", "fertiliz"), ("Crude & feedstock raw material prices", "China competition & dumping duties", "Specialty vs bulk chemical mix", "Export demand & govt subsidies")),
]


def _extract_latest_shareholding(financials: Dict[str, Any]) -> Dict[str, Optional[float]]:
    sh = (financials or {}).get("shareholding") or {}
    out: Dict[str, Optional[float]] = {}
    for row in sh.get("rows", []):
        lbl = str(row.get("label", "")).lower()
        vals = [x for x in row.get("values", []) if x]
        if not vals:
            continue
        v = _to_float(vals[-1])
        if v is None:
            continue
        if "promoter" in lbl:
            out["promoters"] = v
        elif "fii" in lbl:
            out["fiis"] = v
        elif "dii" in lbl:
            out["diis"] = v
        elif "public" in lbl:
            out["public"] = v
        elif "government" in lbl:
            out["government"] = v
    return out


def _extract_latest_fcf(financials: Dict[str, Any]) -> Optional[float]:
    cf = (financials or {}).get("cash_flow") or {}
    for row in cf.get("rows", []):
        if "free cash flow" in str(row.get("label", "")).lower():
            vals = [x for x in row.get("values", []) if x]
            if vals:
                return _to_float(vals[-1])
    return None


def build_business_profile(
    name: str,
    sector: str,
    industry: str,
    about: str,
    long_summary: str,
    f: Dict[str, Any],
    v: Dict[str, Any],
    financials: Dict[str, Any],
    cur: str = "INR",
) -> Dict[str, Any]:
    """Build a beginner-friendly 'Know This Company in 30 Seconds' profile for ANY stock."""
    sym_c = "$" if cur == "USD" else "₹"
    # Clean plain-English story: prefer Yahoo's full multi-segment description (truncated cleanly at sentence boundary)
    raw_story = (long_summary or about or "").strip()
    if len(raw_story) > 460:
        cut = raw_story[:460]
        last_dot = cut.rfind(".")
        raw_story = cut[: last_dot + 1] if last_dot > 180 else (cut + "…")
    if not raw_story:
        raw_story = f"{name} is a publicly listed company operating in the {sector or industry or 'Indian equity'} space."

    # Profit translation: "Out of every ₹100 in sales..."
    opm = _to_float(f.get("operating_margin_pct"))
    pm = _to_float(f.get("profit_margin_pct"))
    if opm is not None and pm is not None:
        profit_line = f"Out of every {sym_c}100 in sales, it keeps ~{sym_c}{opm:.1f} as operating profit and ~{sym_c}{pm:.1f} as final net profit."
    elif pm is not None:
        profit_line = f"Out of every {sym_c}100 in sales, it keeps ~{sym_c}{pm:.1f} as final net profit."
    else:
        profit_line = "Profit margin data is still updating — check the Financials tab for full P&L history."

    # Free Cash Flow plain-English reading
    fcf = _extract_latest_fcf(financials)
    if fcf is not None:
        if fcf > 0:
            cash_line = f"Generates real surplus cash: latest Free Cash Flow is {sym_c}{fcf:,.0f} Cr (good sign for dividends & debt reduction)."
        else:
            cash_line = f"Free Cash Flow is {sym_c}{fcf:,.0f} Cr — spending heavily on expansion/capex or working capital right now."
    else:
        cash_line = "Check the Cash Flow tab to verify whether accounting profits turn into real bank cash."

    # Ownership ("Skin in the Game")
    sh = _extract_latest_shareholding(financials)
    prom = sh.get("promoters")
    inst = (sh.get("fiis") or 0.0) + (sh.get("diis") or 0.0)
    if prom is not None:
        if prom >= 60:
            owner_note = f"Strong promoter skin-in-the-game ({prom:.1f}% owned by founders/group); institutions hold {inst:.1f}%."
        elif prom >= 40:
            owner_note = f"Balanced ownership: promoters hold {prom:.1f}% and big funds (FII+DII) hold {inst:.1f}%."
        else:
            owner_note = f"Professionally managed / widely held: promoters {prom:.1f}%, institutions (FII+DII) {inst:.1f}%."
    else:
        owner_note = "Shareholding breakdown updates quarterly in the Financials tab."

    # Sector drivers (match sector + industry FIRST so words in company name like "Energy" don't hijack Auto Components!)
    si_blob = f"{sector} {industry}".lower()
    full_blob = f"{si_blob} {name}".lower()
    drivers = (
        "Overall Indian GDP & corporate demand",
        "Revenue growth & margin stability",
        "Debt levels & interest rates",
        "Valuation multiple vs sector peers",
    )
    matched_drv = False
    for kws, drvs in _SECTOR_DRIVERS:
        if any(k in si_blob for k in kws):
            drivers = drvs
            matched_drv = True
            break
    if not matched_drv:
        for kws, drvs in _SECTOR_DRIVERS:
            if any(k in full_blob for k in kws):
                drivers = drvs
                break
    blob = si_blob or full_blob

    # Personality & Risk Level
    roe = _to_float(f.get("roe_pct"))
    de = _to_float(f.get("debt_to_equity"))
    beta = _to_float(f.get("beta"))
    dy = _to_float(f.get("dividend_yield_pct"))
    eg = _to_float(f.get("earnings_growth_pct"))
    verdict = v.get("verdict", "")

    risk_pts = 0
    if de is not None and de > 1.0:
        risk_pts += 2
    elif de is not None and de > 0.5:
        risk_pts += 1
    if beta is not None and beta > 1.25:
        risk_pts += 2
    elif beta is not None and beta > 1.0:
        risk_pts += 1
    if pm is not None and pm < 6:
        risk_pts += 1
    if roe is not None and roe < 10:
        risk_pts += 1
    risk_level = "HIGH" if risk_pts >= 4 else ("MODERATE" if risk_pts >= 2 else "LOW")

    if roe is not None and roe >= 18 and (de is None or de < 0.5):
        archetype = "High-Quality Compounder"
        ideal_for = "Long-term wealth builders (on fair dips)"
    elif dy is not None and dy >= 2.5:
        archetype = "Dividend & Income Stock"
        ideal_for = "Steady passive income seekers"
    elif eg is not None and eg >= 18:
        archetype = "Fast-Growth Business"
        ideal_for = "Growth investors watching earnings momentum"
    elif any(k in blob for k in ("oil", "gas", "metal", "steel", "coal", "cement", "chemical")):
        archetype = "Cyclical / Commodity Player"
        ideal_for = "Swing & cycle traders (buy low cycles, sell highs)"
    elif de is not None and de > 1.5:
        archetype = "Debt-Heavy / Capital Intensive"
        ideal_for = "Experienced investors tracking debt reduction"
    else:
        archetype = "Core Sector Business"
        ideal_for = "Positional & medium-term investors"

    # 3 custom beginner checks before buying
    checks: List[str] = []
    if verdict == "OVERVALUED":
        checks.append("Wait for a better price — multiple valuation models say the current price is stretched.")
    elif verdict == "UNDERVALUED":
        checks.append("Confirm the chart trend first — cheap stocks can stay cheap if earnings are falling.")
    if de is not None and de > 1.0:
        checks.append(f"Watch debt ({de:.2f}× D/E): confirm borrowings are shrinking or interest is comfortably covered.")
    if fcf is not None and fcf < 0:
        checks.append("Check why Free Cash Flow is negative — productive factory expansion vs cash burn.")
    if eg is not None and eg < 8:
        checks.append(f"Earnings growth is modest ({eg:+.1f}%): look for a clear catalyst before paying a high P/E.")
    checks.append("Check the 'News & Actions' tab for upcoming earnings dates or government policy changes.")
    checks = checks[:3]

    return {
        "story": raw_story,
        "profit_line": profit_line,
        "cash_line": cash_line,
        "shareholding": sh,
        "owner_note": owner_note,
        "drivers": list(drivers),
        "archetype": archetype,
        "risk_level": risk_level,
        "ideal_for": ideal_for,
        "before_buying": checks,
    }


def build_decision_summary(f: Dict[str, Any], v: Dict[str, Any], cur: str = "INR") -> Dict[str, Any]:
    """Generate a plain-English Decision Summary, Strengths, Risks, and Data Coverage."""
    sym_c = "$" if cur == "USD" else "₹"
    price = _to_float(f.get("price"))
    pe = _to_float(f.get("pe"))
    ind_pe = _to_float(f.get("industry_pe"))
    roe = _to_float(f.get("roe_pct"))
    roce = _to_float(f.get("roce_pct"))
    de = _to_float(f.get("debt_to_equity"))
    pm = _to_float(f.get("profit_margin_pct"))
    eg = _to_float(f.get("earnings_growth_pct"))
    rg = _to_float(f.get("revenue_growth_pct"))
    dy = _to_float(f.get("dividend_yield_pct"))
    h52 = _to_float(f.get("high_52w"))
    l52 = _to_float(f.get("low_52w"))
    fv = _to_float(v.get("composite_fair_value"))
    upside = _to_float(v.get("upside_downside_pct"))
    q = int(v.get("quality_score") or 0)
    verdict = v.get("verdict", "INSUFFICIENT DATA")

    # Data coverage across 20 core metrics
    core_keys = [
        "price", "market_cap_cr", "pe", "pb", "eps", "book_value",
        "roce_pct", "roe_pct", "profit_margin_pct", "operating_margin_pct",
        "revenue_growth_pct", "earnings_growth_pct", "dividend_yield_pct",
        "debt_to_equity", "current_ratio", "high_52w", "low_52w",
        "industry_pe", "beta", "analyst_target",
    ]
    filled = sum(1 for k in core_keys if f.get(k) is not None)
    total = len(core_keys)

    strengths: List[str] = []
    risks: List[str] = []

    if upside is not None:
        if upside >= 15:
            strengths.append(f"Trades {upside:.1f}% below composite fair value ({sym_c}{fv:,.2f}).")
        elif upside <= -15:
            risks.append(f"Trades {abs(upside):.1f}% above composite fair value ({sym_c}{fv:,.2f}).")
    else:
        risks.append("Missing EPS or Book Value — intrinsic valuation models are limited.")

    if pe and ind_pe:
        if pe <= ind_pe * 0.9:
            strengths.append(f"Cheaper than sector peers: Stock P/E {pe:.1f}× vs Industry P/E {ind_pe:.1f}×.")
        elif pe >= ind_pe * 1.25:
            risks.append(f"More expensive than sector peers: Stock P/E {pe:.1f}× vs Industry P/E {ind_pe:.1f}×.")

    if roe is not None:
        if roe >= 18:
            strengths.append(f"Strong shareholder return (ROE {roe:.1f}%).")
        elif roe < 10:
            risks.append(f"Modest return on equity (ROE {roe:.1f}%).")

    if roce is not None:
        if roce >= 18:
            strengths.append(f"High capital efficiency (ROCE {roce:.1f}%).")
        elif roce < 10:
            risks.append(f"Low capital efficiency (ROCE {roce:.1f}%).")

    if de is not None:
        if de < 0.35:
            strengths.append(f"Low debt balance sheet (Debt/Equity {de:.2f}×).")
        elif de > 1.0:
            risks.append(f"High leverage (Debt/Equity {de:.2f}×) — watch interest burden.")

    if pm is not None:
        if pm >= 15:
            strengths.append(f"Healthy net profit margin ({pm:.1f}%).")
        elif pm < 5:
            risks.append(f"Thin net profit margin ({pm:.1f}%).")

    if eg is not None:
        if eg >= 15:
            strengths.append(f"Strong earnings growth ({eg:+.1f}%).")
        elif eg < 5:
            risks.append(f"Slow earnings growth ({eg:+.1f}%).")

    if dy is not None and dy >= 2.0:
        strengths.append(f"Good dividend income ({dy:.2f}% yield).")

    if price and h52 and l52 and h52 > l52:
        pos = (price - l52) / (h52 - l52) * 100.0
        if pos <= 30:
            strengths.append(f"Near 52-week lows ({pos:.0f}% of range) — potential value zone if trend stabilizes.")
        elif pos >= 85:
            risks.append(f"Trading near 52-week highs ({pos:.0f}% of range) — wait for pullback or breakout confirmation.")

    # Fundamental Decision Rating
    if verdict == "INSUFFICIENT DATA":
        rating = "WAIT — NO DATA"
        action = "Insufficient EPS/valuation data. Review the company manually on Screener.in or Value Research before investing."
    elif verdict == "UNDERVALUED" and q >= 70:
        rating = "STRONG BUY CANDIDATE"
        action = "Quality business trading at a discount. Confirm entry timing with a Multi-Timeframe Fib BUY signal before allocating."
    elif verdict == "UNDERVALUED" and q >= 45:
        rating = "ACCUMULATE"
        action = "Attractive price with average quality. Consider staggered buying only after checking risks and chart trend."
    elif verdict == "UNDERVALUED":
        rating = "VALUE TRAP CHECK"
        action = "Looks cheap on paper, but Quality Score is weak. Verify why earnings/margins are lagging before buying."
    elif verdict == "FAIRLY VALUED" and q >= 65:
        rating = "HOLD / BUY ON DIPS"
        action = "High-quality company at a fair price. Hold existing positions or buy on pullbacks toward fair value."
    elif verdict == "FAIRLY VALUED":
        rating = "HOLD / WATCH"
        action = "Price broadly reflects fundamentals. Prefer waiting for a better margin of safety or stronger growth."
    elif verdict == "OVERVALUED" and q >= 65:
        rating = "HOLD — WAIT FOR DIP"
        action = "Strong business, but current price offers no margin of safety. Wait for a pullback or earnings catch-up."
    else:
        rating = "AVOID / REDUCE"
        action = "Expensive valuation combined with weaker profitability/growth metrics. Better opportunities likely exist elsewhere."

    lines = [
        f"Valuation: {verdict}" + (f" ({upside:+.1f}% vs {sym_c}{fv:,.2f} fair value)." if fv and upside is not None else "."),
        f"Business Quality: {q}/100" + (f" · ROE {roe:.1f}%" if roe is not None else "") + (f" · ROCE {roce:.1f}%" if roce is not None else "") + (f" · D/E {de:.2f}×" if de is not None else "") + ".",
        f"Action Guide: {action}",
    ]

    return {
        "rating": rating,
        "action": action,
        "summary_lines": lines,
        "strengths": strengths[:6],
        "risks": risks[:6],
        "coverage_filled": filled,
        "coverage_total": total,
        "coverage_pct": round(filled / total * 100),
    }


def get_stock_fundamentals(
    symbol: str,
    use_screener: bool = True,
    force_refresh: bool = False,
) -> dict:
    """Fetch combined Screener.in + Tickertape + Yahoo Finance + Moneycontrol fundamentals."""
    sym = symbol.upper().strip()
    if not (sym.endswith(".NS") or sym.endswith(".BO") or sym.startswith("^") or "-" in sym or "=" in sym):
        sym = f"{sym}.NS"

    FUND_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    safe = sym.replace("^", "IDX_").replace("=", "_").replace("/", "_")
    cpath = FUND_CACHE_DIR / f"{safe}.json"

    if not force_refresh:
        mc = _MEM_CACHE.get(sym)
        if mc and mc.get("_v") == CACHE_VERSION and (time.time() - float(mc.get("_ts", 0))) < CACHE_TTL_SEC:
            return mc
        if cpath.exists():
            try:
                cached = json.loads(cpath.read_text(encoding="utf-8"))
                if (
                    cached.get("_v") == CACHE_VERSION
                    and (time.time() - float(cached.get("_ts", 0))) < CACHE_TTL_SEC
                ):
                    _MEM_CACHE[sym] = cached
                    return cached
            except Exception:
                pass

    code = _clean_code(sym)
    is_indian = sym.endswith(".NS") or sym.endswith(".BO")
    merged: Dict[str, Any] = {}
    sources: List[str] = []
    source_status: Dict[str, str] = {}
    notes: List[str] = []

    def _fill(src_dict: Dict[str, Any], prefer: bool = False) -> None:
        for k, v in src_dict.items():
            if v is None or v == "":
                continue
            if prefer or k not in merged or merged[k] in (None, ""):
                merged[k] = v

    # Fire all 4 public data sources IN PARALLEL (cuts load time ~3-4x!)
    results: Dict[str, Dict[str, Any]] = {}
    errors: Dict[str, str] = {}

    def _safe_run(name: str, fn: Any, *args: Any) -> None:
        try:
            res = fn(*args)
            results[name] = res or {}
        except Exception as exc:
            errors[name] = exc.__class__.__name__

    tasks = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        if use_screener and is_indian:
            tasks.append(("Screener.in", pool.submit(_safe_run, "Screener.in", _fetch_screener_ratios, code)))
            if not code.isdigit():
                tasks.append(("Tickertape", pool.submit(_safe_run, "Tickertape", _fetch_tickertape_info, code)))
                tasks.append(("Moneycontrol", pool.submit(_safe_run, "Moneycontrol", _fetch_moneycontrol_info, code)))
        else:
            source_status["Screener.in"] = "skipped"
            source_status["Tickertape"] = "skipped"
            source_status["Moneycontrol"] = "skipped"
        if not (sym.endswith(".BO") and code.isdigit()):
            tasks.append(("Yahoo Finance", pool.submit(_safe_run, "Yahoo Finance", _fetch_yfinance_info, sym)))
        for _, fut in tasks:
            fut.result()

    # Cross-exchange bridge: if numeric BSE code (e.g. 500325.BO), Screener gives exact NSE symbol!
    sc_data = results.get("Screener.in") or {}
    alt_nse = str(sc_data.get("nse_symbol") or "").upper().strip()
    if sym.endswith(".BO") and code.isdigit() and use_screener:
        q_code = alt_nse or code
        yf_target = f"{alt_nse}.NS" if alt_nse else sym
        with ThreadPoolExecutor(max_workers=3) as pool:
            futs = [
                pool.submit(_safe_run, "Tickertape", _fetch_tickertape_info, q_code),
                pool.submit(_safe_run, "Moneycontrol", _fetch_moneycontrol_info, q_code),
                pool.submit(_safe_run, "Yahoo Finance", _fetch_yfinance_info, yf_target),
            ]
            for fut in futs:
                fut.result()

    # Merge in deterministic priority order: Screener -> Tickertape -> Yahoo Finance -> Moneycontrol
    for name, prefer in (
        ("Screener.in", True),
        ("Tickertape", False),
        ("Yahoo Finance", False),
        ("Moneycontrol", False),
    ):
        if name in source_status:
            continue
        if name in errors:
            source_status[name] = "error"
            if name == "Screener.in":
                notes.append(f"Screener.in unavailable ({errors[name]}).")
            continue
        d = results.get(name) or {}
        if name == "Yahoo Finance":
            has_data = bool(d.get("price") or d.get("pe") or d.get("eps") or d.get("forward_pe"))
        else:
            has_data = bool(d)
        if has_data:
            _fill(d, prefer=prefer)
            sources.append(name)
            source_status[name] = "ok"
        else:
            source_status[name] = "no_data"

    if not merged and "Yahoo Finance" in errors:
        raise RuntimeError(f"Could not fetch fundamentals for {sym}: {errors['Yahoo Finance']}")

    # Derive P/B if still missing
    if not merged.get("pb") and merged.get("price") and merged.get("book_value") and merged["book_value"] > 0:
        merged["pb"] = round(merged["price"] / merged["book_value"], 2)

    final_nse = (
        str(merged.get("nse_symbol") or "").upper()
        if code.isdigit()
        else code.upper()
    )
    signal_symbol = f"{final_nse}.NS" if (is_indian and final_nse) else sym
    cur = merged.get("currency") or ("INR" if is_indian else "USD")

    valuation = calculate_valuation(merged)
    fundamentals_block = {
        "price": merged.get("price"),
        "day_change_pct": merged.get("day_change_pct"),
        "market_cap_cr": merged.get("market_cap_cr"),
        "market_cap_label": merged.get("market_cap_label"),
        "pe": merged.get("pe"),
        "industry_pe": merged.get("industry_pe"),
        "forward_pe": merged.get("forward_pe"),
        "pb": merged.get("pb"),
        "industry_pb": merged.get("industry_pb"),
        "peg": merged.get("peg"),
        "ev_ebitda": merged.get("ev_ebitda"),
        "eps": valuation["eps_used"] if valuation["eps_used"] is not None else merged.get("eps"),
        "book_value": merged.get("book_value"),
        "roce_pct": merged.get("roce_pct"),
        "roe_pct": merged.get("roe_pct"),
        "roa_pct": merged.get("roa_pct"),
        "profit_margin_pct": merged.get("profit_margin_pct"),
        "operating_margin_pct": merged.get("operating_margin_pct"),
        "revenue_growth_pct": merged.get("sales_growth_3y_pct") if merged.get("sales_growth_3y_pct") is not None else merged.get("revenue_growth_pct"),
        "earnings_growth_pct": merged.get("profit_growth_3y_pct") if merged.get("profit_growth_3y_pct") is not None else merged.get("earnings_growth_pct"),
        "growth_basis": "3Y CAGR (Screener.in)" if (merged.get("profit_growth_3y_pct") is not None or merged.get("sales_growth_3y_pct") is not None) else "YoY (Yahoo Finance)",
        "dividend_yield_pct": merged.get("dividend_yield_pct"),
        "debt_to_equity": merged.get("debt_to_equity"),
        "current_ratio": merged.get("current_ratio"),
        "beta": merged.get("beta"),
        "return_1m_pct": merged.get("return_1m_pct"),
        "return_1y_pct": merged.get("return_1y_pct"),
        "high_52w": merged.get("high_52w"),
        "low_52w": merged.get("low_52w"),
        "analyst_target": merged.get("analyst_target"),
    }

    summary = build_decision_summary(fundamentals_block, valuation, cur=cur)
    business_profile = build_business_profile(
        name=merged.get("company_name") or code,
        sector=merged.get("sector") or "",
        industry=merged.get("industry") or "",
        about=merged.get("about") or "",
        long_summary=merged.get("business_summary") or "",
        f=fundamentals_block,
        v=valuation,
        financials=merged.get("financials") or {},
        cur=cur,
    )

    # Direct research links (incl. Value Research & Google Finance)
    gf_exch = "BSE" if (sym.endswith(".BO") and not final_nse) else "NSE"
    gf_code = final_nse or code
    research_links = {
        "screener": merged.get("screener_url") or (f"https://www.screener.in/company/{quote(code)}/consolidated/" if is_indian else None),
        "tickertape": merged.get("tickertape_url") or (f"https://www.tickertape.in/stocks/{quote(final_nse or code)}" if is_indian else None),
        "moneycontrol": merged.get("moneycontrol_url") or (f"https://www.moneycontrol.com/stocks/cptmarket/compsearchnew.php?search_data={quote(final_nse or code)}" if is_indian else None),
        "valueresearch": f"https://www.valueresearchonline.com/stocks/?search={quote(final_nse or code)}" if is_indian else None,
        "googlefinance": f"https://www.google.com/finance/quote/{quote(gf_code)}:{gf_exch}" if is_indian else f"https://www.google.com/finance/quote/{quote(code)}",
    }

    out = {
        "_v": CACHE_VERSION,
        "symbol": sym,
        "signal_symbol": signal_symbol,
        "code": code,
        "nse_symbol": final_nse or None,
        "bse_code": merged.get("bse_code") or (code if code.isdigit() else None),
        "exchange": "NSE" if sym.endswith(".NS") else ("BSE" if sym.endswith(".BO") else "GLOBAL"),
        "name": merged.get("company_name") or code,
        "sector": merged.get("sector") or "",
        "industry": merged.get("industry") or "",
        "about": merged.get("about") or "",
        "currency": cur,
        "screener_url": research_links["screener"],
        "research_links": research_links,
        "sources": sources,
        "source_status": source_status,
        "note": " ".join(notes),
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "fundamentals": fundamentals_block,
        "financials": merged.get("financials") or {},
        "documents": merged.get("documents") or {},
        "business_profile": business_profile,
        "valuation": valuation,
        "summary": summary,
        "_ts": time.time(),
    }
    cpath.write_text(json.dumps(out, indent=2), encoding="utf-8")
    _MEM_CACHE[sym] = out
    return out
