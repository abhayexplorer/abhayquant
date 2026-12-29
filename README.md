# AbhayQuant — Equity Research & Algo Terminal

**Engineered by Abhay Thakur**

[![Open Live App](https://img.shields.io/badge/Live%20App-Open%20AbhayQuant-00b386?style=for-the-badge)](https://arthaquant-production.up.railway.app)
[![GitHub Pages](https://img.shields.io/badge/GitHub%20Pages-Launcher-387ed1?style=for-the-badge)](https://abhayexplorer.github.io/abhayquant/)

- **Live Website (FastAPI on Railway):** https://arthaquant-production.up.railway.app
- **GitHub Pages Launcher:** https://abhayexplorer.github.io/abhayquant/

A unified, Groww/Zerodha-inspired Indian equity research & zero-lookahead Fibonacci algorithmic trading terminal built with **FastAPI**, **Python**, **TradingView Lightweight Charts**, and **multi-source live market intelligence**.

## Key Features

- **Stock Hub (All-in-One)** — Open any of **2,678+ active NSE stocks** (plus BSE scrip codes like `500325.BO`) on a single page:
  - **TradingView Lightweight Charts** with zoom, pan, crosshair OHLC HUD, EMA trend line, and horizontal Fibonacci price lines (`0.0`, `0.382 BUY`, `0.500`, `0.618 SELL`, `1.0`).
  - **6 Multi-Timeframe Trading Horizons** (zero-lookahead causal HTF→LTF): `Intraday (1h→15m)`, `Short Swing (D→4h)`, `Positional (W→D)`, `3 Months (M→W)`, `6 Months (M→W)`, `12 Months (Q→W)`.
  - **8 Institutional Valuation Models** with plain-English `Gist` & median consensus: Graham Number, Peter Lynch Value, Conservative P/E (`18×`/`22×`), Sector Peer P/E, Sector Peer P/B, EV/EBITDA (`10×`), Earnings Power Value (EPV), and 5-Year DCF.
  - **4-Source Cross-Filled Fundamentals** (parallel fetch + RAM/disk cache): Screener.in, Tickertape, Yahoo Finance, and Moneycontrol.
  - **Auto-Fetched Multi-Year Financials**: Quarterly Results, Annual P&L, Balance Sheet, Cash Flow (incl. Free Cash Flow), and Shareholding Pattern.
  - **Know This Company in 30 Seconds**: Plain-English business story, margin translation, FCF cash check, ownership bar, sector drivers, risk level, and 3 pre-buy checks.
  - **Peers (Auto)**: Automatically detects and ranks direct sector competitors with the watched stock pinned at the top.
  - **News & Actions**: Upcoming earnings date, analyst targets (`Buy`/`Hold`/`Sell`), stock news, sector-tailored India government policy news, dividends/splits/bonus, and official Screener.in filings.
- **Market Outlook** — Next-day, weekly, and monthly directional bias with full index constituent breadth (Adv/Dec, EMA 20/50/200, top gainers/losers/3M leaders).
- **Algo** — Zero-lookahead MTF Fibonacci signal engine, backtester, market scanner, paper trading journal (live P&L, lots, R:R), Telegram alerts, and broker feed configuration.
- **Groww Light & Zerodha Kite Dark Themes** — Seamless 1-click theme toggle synced across every tab and chart.

## Quick Start

```bash
pip install -r requirements.txt
pytest -v
uvicorn api.server:app --host 0.0.0.0 --port 8000
```

Open `http://127.0.0.1:8000/`.

## Deploy to Cloud (Railway / Render)

Included `Procfile` and `railway.json` start the FastAPI app automatically on `$PORT`.

- **Secrets Safety:** Local credentials (`data/whatsapp_config.json`, `data/broker_config.json`, `.env`) and caches (`data/cache/`, `data/fundamentals_cache/`, `data/intel_cache/`, `data/nse_master.json`) are excluded via `.gitignore` and never committed.

> **Disclaimer:** Educational research tool only — not investment advice.
