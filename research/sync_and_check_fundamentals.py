"""Sync full NSE equity list and verify Screener.in + Yahoo Finance fundamentals."""

from src.indian_stocks import sync_nse_master, search_stocks, get_master_stats
from src.fundamentals import get_stock_fundamentals

print("=== Syncing NSE EQUITY_L.csv ===")
res = sync_nse_master()
print("SYNC RESULT:", res)
print("MASTER STATS:", get_master_stats())
print("SEARCH 'tata' (top 5):", [(x["symbol"], x["name"]) for x in search_stocks("tata", limit=5)])
print("SEARCH '500325' (BSE):", search_stocks("500325", limit=5))

for sym in ("RELIANCE.NS", "TCS.NS", "500325.BO"):
    print(f"\n=== Fetching fundamentals: {sym} ===")
    try:
        d = get_stock_fundamentals(sym, use_screener=True, force_refresh=True)
        f = d["fundamentals"]
        v = d["valuation"]
        print(f"Name: {d['name']} | Exchange: {d['exchange']} | Sources: {d['sources']}")
        if d.get("note"):
            print(f"Note: {d['note']}")
        print(f"Price: {f['price']} | P/E: {f['pe']} | P/B: {f['pb']} | EPS: {f['eps']} | BV: {f['book_value']} | ROE: {f['roe_pct']}% | ROCE: {f['roce_pct']}%")
        print(f"Fair Value: {v['composite_fair_value']} | Upside: {v['upside_downside_pct']}% | Verdict: {v['verdict']} | Quality: {v['quality_score']}/100")
        for m in v["models"]:
            print(f"  - {m['name']}: {m['fair_value']} ({m['upside_pct']}%)")
    except Exception as exc:
        print(f"ERROR for {sym}: {exc}")
