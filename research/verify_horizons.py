"""Verify all 6 trading horizons (Intraday, Short Swing, Positional, 3M, 6M, 12M) return clean real data."""

from fastapi.testclient import TestClient
from api.server import app

client = TestClient(app)
for pair in ("1h_to_15m", "D_to_4h", "W_to_D", "3m_W", "6m_W", "12m_W"):
    r = client.get(f"/api/stock-hub?symbol=RELIANCE.NS&pair={pair}")
    j = r.json()
    tech = j.get("technical")
    if r.status_code != 200 or not tech:
        print(f"FAIL {pair}: HTTP {r.status_code} | err={j.get('technical_error')}")
        continue
    m = tech["mtf"]
    p = m["plan"]
    fp = m["full_proof"]
    print(f"OK {pair:10s} | type={m['trade_type']:10s} | hold={m['holding_time']:24s} | candles={len(tech['candles']):3d} | score={m['score']}/5 | verdict={m['verdict']:5s} | RR={p['rr_ratio']} | WR={fp['wr']}% PF={fp['pf']}")
