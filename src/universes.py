"""Comprehensive Indian & Global Index + Constituent Stock Universes (Yahoo Finance tickers)."""

from __future__ import annotations

from typing import Dict, List, Tuple

Item = Tuple[str, str]  # (symbol, display_name)

UNIVERSES: Dict[str, dict] = {
    "indices": {
        "label": "All Major Indices (India + Global)",
        "cost_profile": "india_intraday",
        "items": [
            ("^NSEI", "NIFTY 50"),
            ("^NSEBANK", "BANK NIFTY"),
            ("^CNXIT", "NIFTY IT"),
            ("^CNXAUTO", "NIFTY AUTO"),
            ("^CNXPHARMA", "NIFTY PHARMA"),
            ("^CNXFMCG", "NIFTY FMCG"),
            ("^CNXMETAL", "NIFTY METAL"),
            ("^CNXFIN", "NIFTY FIN SERVICE"),
            ("^BSESN", "BSE SENSEX"),
            ("^GSPC", "S&P 500"),
            ("^IXIC", "NASDAQ Composite"),
            ("^DJI", "Dow Jones"),
        ],
    },
    "nifty50": {
        "label": "NIFTY 50 (All 50 Stocks)",
        "cost_profile": "india_equity",
        "items": [
            ("ADANIENT.NS", "Adani Enterprises"),
            ("ADANIPORTS.NS", "Adani Ports"),
            ("APOLLOHOSP.NS", "Apollo Hospitals"),
            ("ASIANPAINT.NS", "Asian Paints"),
            ("AXISBANK.NS", "Axis Bank"),
            ("BAJAJ-AUTO.NS", "Bajaj Auto"),
            ("BAJFINANCE.NS", "Bajaj Finance"),
            ("BAJAJFINSV.NS", "Bajaj Finserv"),
            ("BEL.NS", "Bharat Electronics"),
            ("BPCL.NS", "BPCL"),
            ("BHARTIARTL.NS", "Bharti Airtel"),
            ("BRITANNIA.NS", "Britannia"),
            ("CIPLA.NS", "Cipla"),
            ("COALINDIA.NS", "Coal India"),
            ("DRREDDY.NS", "Dr. Reddy's"),
            ("EICHERMOT.NS", "Eicher Motors"),
            ("GRASIM.NS", "Grasim"),
            ("HCLTECH.NS", "HCL Tech"),
            ("HDFCBANK.NS", "HDFC Bank"),
            ("HDFCLIFE.NS", "HDFC Life"),
            ("HEROMOTOCO.NS", "Hero MotoCorp"),
            ("HINDALCO.NS", "Hindalco"),
            ("HINDUNILVR.NS", "Hindustan Unilever"),
            ("ICICIBANK.NS", "ICICI Bank"),
            ("ITC.NS", "ITC"),
            ("INDUSINDBK.NS", "IndusInd Bank"),
            ("INFY.NS", "Infosys"),
            ("JSWSTEEL.NS", "JSW Steel"),
            ("KOTAKBANK.NS", "Kotak Mahindra Bank"),
            ("LT.NS", "Larsen & Toubro"),
            ("M&M.NS", "Mahindra & Mahindra"),
            ("MARUTI.NS", "Maruti Suzuki"),
            ("NTPC.NS", "NTPC"),
            ("NESTLEIND.NS", "Nestle India"),
            ("ONGC.NS", "ONGC"),
            ("POWERGRID.NS", "Power Grid"),
            ("RELIANCE.NS", "Reliance Industries"),
            ("SBILIFE.NS", "SBI Life"),
            ("SHRIRAMFIN.NS", "Shriram Finance"),
            ("SBIN.NS", "State Bank of India"),
            ("SUNPHARMA.NS", "Sun Pharma"),
            ("TCS.NS", "TCS"),
            ("TATACONSUM.NS", "Tata Consumer"),
            ("TMPV.NS", "Tata Motors Passenger Vehicles"),
            ("TATASTEEL.NS", "Tata Steel"),
            ("TECHM.NS", "Tech Mahindra"),
            ("TITAN.NS", "Titan"),
            ("TRENT.NS", "Trent"),
            ("ULTRACEMCO.NS", "UltraTech Cement"),
            ("WIPRO.NS", "Wipro"),
        ],
    },
    "banknifty": {
        "label": "BANK NIFTY (12 Bank Stocks)",
        "cost_profile": "india_equity",
        "items": [
            ("HDFCBANK.NS", "HDFC Bank"),
            ("ICICIBANK.NS", "ICICI Bank"),
            ("SBIN.NS", "State Bank of India"),
            ("KOTAKBANK.NS", "Kotak Mahindra Bank"),
            ("AXISBANK.NS", "Axis Bank"),
            ("INDUSINDBK.NS", "IndusInd Bank"),
            ("BANKBARODA.NS", "Bank of Baroda"),
            ("PNB.NS", "Punjab National Bank"),
            ("FEDERALBNK.NS", "Federal Bank"),
            ("IDFCFIRSTB.NS", "IDFC First Bank"),
            ("AUBANK.NS", "AU Small Finance"),
            ("BANDHANBNK.NS", "Bandhan Bank"),
        ],
    },
    "nifty_it": {
        "label": "NIFTY IT (10 IT Stocks)",
        "cost_profile": "india_equity",
        "items": [
            ("TCS.NS", "TCS"),
            ("INFY.NS", "Infosys"),
            ("HCLTECH.NS", "HCL Tech"),
            ("WIPRO.NS", "Wipro"),
            ("TECHM.NS", "Tech Mahindra"),
            ("LTIM.NS", "LTIMindtree"),
            ("PERSISTENT.NS", "Persistent Systems"),
            ("COFORGE.NS", "Coforge"),
            ("MPHASIS.NS", "Mphasis"),
            ("LTTS.NS", "L&T Tech Services"),
        ],
    },
    "nifty_auto": {
        "label": "NIFTY AUTO (10 Auto Stocks)",
        "cost_profile": "india_equity",
        "items": [
            ("M&M.NS", "Mahindra & Mahindra"),
            ("TMPV.NS", "Tata Motors Passenger Vehicles"),
            ("MARUTI.NS", "Maruti Suzuki"),
            ("BAJAJ-AUTO.NS", "Bajaj Auto"),
            ("EICHERMOT.NS", "Eicher Motors"),
            ("HEROMOTOCO.NS", "Hero MotoCorp"),
            ("TVSMOTOR.NS", "TVS Motor"),
            ("ASHOKLEY.NS", "Ashok Leyland"),
            ("BHARATFORG.NS", "Bharat Forge"),
            ("MOTHERSON.NS", "Samvardhana Motherson"),
        ],
    },
    "nifty_pharma": {
        "label": "NIFTY PHARMA (10 Pharma Stocks)",
        "cost_profile": "india_equity",
        "items": [
            ("SUNPHARMA.NS", "Sun Pharma"),
            ("CIPLA.NS", "Cipla"),
            ("DRREDDY.NS", "Dr. Reddy's"),
            ("DIVISLAB.NS", "Divi's Labs"),
            ("LUPIN.NS", "Lupin"),
            ("AUROPHARMA.NS", "Aurobindo Pharma"),
            ("TORNTPHARM.NS", "Torrent Pharma"),
            ("ALKEM.NS", "Alkem Labs"),
            ("ZYDUSLIFE.NS", "Zydus Lifesciences"),
            ("BIOCON.NS", "Biocon"),
        ],
    },
    "nifty_fmcg": {
        "label": "NIFTY FMCG (10 FMCG Stocks)",
        "cost_profile": "india_equity",
        "items": [
            ("ITC.NS", "ITC"),
            ("HINDUNILVR.NS", "Hindustan Unilever"),
            ("NESTLEIND.NS", "Nestle India"),
            ("BRITANNIA.NS", "Britannia"),
            ("TATACONSUM.NS", "Tata Consumer"),
            ("GODREJCP.NS", "Godrej Consumer"),
            ("DABUR.NS", "Dabur"),
            ("MARICO.NS", "Marico"),
            ("COLPAL.NS", "Colgate-Palmolive"),
            ("VBL.NS", "Varun Beverages"),
        ],
    },
    "nifty_metal": {
        "label": "NIFTY METAL (10 Metal Stocks)",
        "cost_profile": "india_equity",
        "items": [
            ("TATASTEEL.NS", "Tata Steel"),
            ("JSWSTEEL.NS", "JSW Steel"),
            ("HINDALCO.NS", "Hindalco"),
            ("VEDL.NS", "Vedanta"),
            ("COALINDIA.NS", "Coal India"),
            ("NMDC.NS", "NMDC"),
            ("SAIL.NS", "SAIL"),
            ("JINDALSTEL.NS", "Jindal Steel"),
            ("NATIONALUM.NS", "NALCO"),
            ("APLAPOLLO.NS", "APL Apollo Tubes"),
        ],
    },
    "nifty_fin": {
        "label": "NIFTY FIN SERVICE (10 Finance Stocks)",
        "cost_profile": "india_equity",
        "items": [
            ("HDFCBANK.NS", "HDFC Bank"),
            ("ICICIBANK.NS", "ICICI Bank"),
            ("BAJFINANCE.NS", "Bajaj Finance"),
            ("SBIN.NS", "State Bank of India"),
            ("KOTAKBANK.NS", "Kotak Mahindra Bank"),
            ("AXISBANK.NS", "Axis Bank"),
            ("BAJAJFINSV.NS", "Bajaj Finserv"),
            ("JIOFIN.NS", "Jio Financial"),
            ("HDFCLIFE.NS", "HDFC Life"),
            ("SBILIFE.NS", "SBI Life"),
        ],
    },
    "global_us": {
        "label": "US Market ETFs & Mega-Caps",
        "cost_profile": "us_equity",
        "items": [
            ("SPY", "S&P 500 ETF"),
            ("QQQ", "Nasdaq 100 ETF"),
            ("NVDA", "Nvidia"),
            ("AAPL", "Apple"),
            ("MSFT", "Microsoft"),
            ("AMZN", "Amazon"),
            ("GOOGL", "Alphabet"),
            ("META", "Meta"),
            ("TSLA", "Tesla"),
            ("AMD", "AMD"),
        ],
    },
    "crypto_fx_cmd": {
        "label": "Crypto, Commodities & Forex",
        "cost_profile": "crypto",
        "items": [
            ("BTC-USD", "Bitcoin"),
            ("ETH-USD", "Ethereum"),
            ("SOL-USD", "Solana"),
            ("GC=F", "Gold Futures"),
            ("SI=F", "Silver Futures"),
            ("CL=F", "Crude Oil WTI"),
            ("EURUSD=X", "EUR/USD"),
            ("USDINR=X", "USD/INR"),
        ],
    },
    "core10": {
        "label": "Core 10 Watchlist (Pre-Cached)",
        "cost_profile": "india_equity",
        "items": [
            ("^NSEI", "NIFTY 50"),
            ("^NSEBANK", "BANK NIFTY"),
            ("RELIANCE.NS", "Reliance"),
            ("TCS.NS", "TCS"),
            ("SPY", "S&P 500"),
            ("QQQ", "Nasdaq 100"),
            ("BTC-USD", "Bitcoin"),
            ("ETH-USD", "Ethereum"),
            ("GC=F", "Gold"),
            ("EURUSD=X", "EUR/USD"),
        ],
    },
}

TICKER_STRIP: List[Item] = [
    ("^NSEI", "NIFTY 50"),
    ("^NSEBANK", "BANK NIFTY"),
    ("^BSESN", "SENSEX"),
    ("^GSPC", "S&P 500"),
    ("GC=F", "GOLD"),
    ("BTC-USD", "BTC"),
    ("USDINR=X", "USD/INR"),
]


def get_symbol_name(symbol: str) -> str:
    s = symbol.upper().strip()
    for grp in UNIVERSES.values():
        for sym, name in grp["items"]:
            if sym.upper() == s:
                return name
    return s


def list_universe_meta() -> List[dict]:
    return [
        {"id": key, "label": val["label"], "count": len(val["items"])}
        for key, val in UNIVERSES.items()
    ]


def get_universe_items(group_id: str) -> List[Item]:
    if group_id not in UNIVERSES:
        return UNIVERSES["core10"]["items"]
    return UNIVERSES[group_id]["items"]
