"""Verify CACHE_VERSION=3: 8 valuation models with gist + full Screener financial tables."""

from src.fundamentals import get_stock_fundamentals

for sym in ("RELIANCE.NS", "TCS.NS"):
    d = get_stock_fundamentals(sym, use_screener=True, force_refresh=True)
    v = d["valuation"]
    fins = d.get("financials", {})
    print(f"\n=== {sym} | {d['name']} ===")
    print(f"Consensus: {v['consensus_label']} | Median FV: {v['median_fair_value']} | Mean FV: {v['mean_fair_value']} | Live: {d['fundamentals']['price']} | Verdict: {v['verdict']}")
    for m in v["models"]:
        print(f"  - {m['name']}: {m['fair_value']} ({m['upside_pct']}%) [{m['verdict']}]")
    print("Financial tables:", {k: (len(t.get("columns", [])), len(t.get("rows", []))) for k, t in fins.items()})
    if fins.get("profit_loss", {}).get("columns"):
        print("  P&L cols:", fins["profit_loss"]["columns"])
    if fins.get("cash_flow", {}).get("rows"):
        print("  CF rows:", [r["label"] for r in fins["cash_flow"]["rows"][:5]])
