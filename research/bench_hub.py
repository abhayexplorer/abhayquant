"""Benchmark parallelized fundamentals + unified /api/stock-hub speed."""

import time
from src.fundamentals import get_stock_fundamentals
from fastapi.testclient import TestClient
from api.server import app

# 1. Cold parallel fetch for a fresh stock (INFY.NS)
t0 = time.perf_counter()
d = get_stock_fundamentals("INFY.NS", use_screener=True, force_refresh=True)
t1 = time.perf_counter()
print(f"Parallel COLD fundamentals (INFY.NS): {(t1-t0)*1000:.0f} ms | sources={d['sources']} | coverage={d['summary']['coverage_filled']}/20")

# 2. Warm RAM cache hit
t0 = time.perf_counter()
d2 = get_stock_fundamentals("INFY.NS", use_screener=True, force_refresh=False)
t1 = time.perf_counter()
print(f"RAM CACHE fundamentals (INFY.NS): {(t1-t0)*1000:.2f} ms")

# 3. Unified /api/stock-hub (cold + warm) for alias RIL
client = TestClient(app)
t0 = time.perf_counter()
r1 = client.get("/api/stock-hub?symbol=RIL&pair=W_to_D")
t1 = time.perf_counter()
j1 = r1.json()
print(f"/api/stock-hub?symbol=RIL (first): HTTP {r1.status_code} | {(t1-t0)*1000:.0f} ms | server load_ms={j1.get('load_ms')} | sym={j1.get('symbol')} | candles={len((j1.get('technical') or {}).get('candles', []))}")

t0 = time.perf_counter()
r2 = client.get("/api/stock-hub?symbol=RIL&pair=W_to_D")
t1 = time.perf_counter()
j2 = r2.json()
print(f"/api/stock-hub?symbol=RIL (cached): HTTP {r2.status_code} | {(t1-t0)*1000:.1f} ms | server load_ms={j2.get('load_ms')}")

# 4. Route check /stock/RIL
rp = client.get("/stock/RIL")
print(f"GET /stock/RIL -> HTTP {rp.status_code} ({len(rp.text)} bytes)")
