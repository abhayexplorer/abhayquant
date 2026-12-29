"""Verify 4-source fundamentals + Decision Summary coverage across NSE, BSE, and mid/new stocks."""

from src.fundamentals import get_stock_fundamentals

for sym in ("RELIANCE.NS", "TCS.NS", "500325.BO", "TATACAP.NS"):
    print(f"\n=== {sym} ===")
    try:
        d = get_stock_fundamentals(sym, use_screener=True, force_refresh=True)
        f = d["fundamentals"]
        v = d["valuation"]
        s = d["summary"]
        print(f"Name: {d['name']} | NSE: {d['nse_symbol']} | Sources: {d['sources']}")
        print(f"Status: {d['source_status']}")
        print(f"Coverage: {s['coverage_filled']}/{s['coverage_total']} ({s['coverage_pct']}%) | Rating: {s['rating']}")
        print(f"Price: {f['price']} | P/E: {f['pe']} (Peer: {f['industry_pe']}) | P/B: {f['pb']} | D/E: {f['debt_to_equity']} | OPM: {f['operating_margin_pct']}% | PM: {f['profit_margin_pct']}%")
        print(f"Fair Value: {v['composite_fair_value']} ({v['upside_downside_pct']}%) | Verdict: {v['verdict']} | Quality: {v['quality_score']}/100")
        print(f"Models: {[(m['name'], m['fair_value']) for m in v['models']]}")
    except Exception as exc:
        print(f"ERROR: {exc}")
