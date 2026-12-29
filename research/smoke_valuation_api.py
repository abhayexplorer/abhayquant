"""In-sandbox FastAPI TestClient smoke check for new Stocks & Valuation endpoints."""

from fastapi.testclient import TestClient
from api.server import app

client = TestClient(app)

for path in ("/", "/outlook", "/valuation", "/pro"):
    r = client.get(path)
    assert r.status_code == 200, f"{path} returned {r.status_code}"
    if path == "/valuation":
        assert "Stocks &amp; Valuation" in r.text or "Stocks & Valuation" in r.text
    print(f"GET {path} -> {r.status_code} ({len(r.text)} bytes)")

stats = client.get("/api/stocks/stats").json()
print("GET /api/stocks/stats ->", stats)
assert stats["nse_count"] > 2000

hits = client.get("/api/stocks/search?q=reliance&limit=5").json()
print("GET /api/stocks/search?q=reliance ->", [(h["symbol"], h["exchange"]) for h in hits])
assert any(h["symbol"] == "RELIANCE.NS" for h in hits)

fund = client.get("/api/fundamentals?symbol=RELIANCE.NS&refresh=false").json()
print("GET /api/fundamentals?symbol=RELIANCE.NS ->", fund["name"], fund["sources"], fund["valuation"]["verdict"], fund["valuation"]["composite_fair_value"])
assert fund["valuation"]["composite_fair_value"] is not None

print("ALL SMOKE CHECKS PASSED")
