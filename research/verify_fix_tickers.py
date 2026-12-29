"""Verify fixed ampersand tickers (ARE&M.NS, M&M.NS) and post-demerger Tata Motors (TMPV.NS)."""

from src.fundamentals import get_stock_fundamentals

for sym in ("ARE&M.NS", "M&M.NS", "TMPV.NS"):
    d = get_stock_fundamentals(sym, use_screener=True, force_refresh=True)
    f = d["fundamentals"]
    v = d["valuation"]
    print(f"\n=== {sym} ===")
    print(f"Name: {d['name']} | signal_symbol: {d['signal_symbol']} | nse_symbol: {d['nse_symbol']}")
    print(f"Sources: {d['sources']} | Tickertape URL: {d['research_links'].get('tickertape')}")
    print(f"Price: {f['price']} | P/E: {f['pe']} | P/B: {f['pb']} | ROE: {f['roe_pct']}% | Fair Value: {v['median_fair_value']} ({v['upside_downside_pct']}%) | Verdict: {v['verdict']}")
