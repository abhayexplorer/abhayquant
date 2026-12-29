"""Historical OHLCV data loader with Yahoo Finance download, CSV caching, and resampling."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import pandas as pd

CACHE_DIR = Path(__file__).resolve().parent.parent / "data" / "cache"


def _normalize_ohlcv(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize column names, index sorting, duplicates, and numeric types."""
    out = df.copy()

    # Flatten MultiIndex columns if returned by newer yfinance
    if isinstance(out.columns, pd.MultiIndex):
        out.columns = [str(col[0]) for col in out.columns]

    rename_map = {}
    for c in out.columns:
        cl = str(c).strip().lower()
        if cl in ("open", "o"):
            rename_map[c] = "Open"
        elif cl in ("high", "h"):
            rename_map[c] = "High"
        elif cl in ("low", "l"):
            rename_map[c] = "Low"
        elif cl in ("close", "adj close", "c") and "Close" not in rename_map.values():
            if cl == "close" or cl == "c":
                rename_map[c] = "Close"
        elif cl in ("volume", "vol", "v"):
            rename_map[c] = "Volume"
        elif cl in ("date", "datetime", "timestamp", "time"):
            rename_map[c] = "_ts"

    out = out.rename(columns=rename_map)
    if "_ts" in out.columns:
        out.index = pd.to_datetime(out.pop("_ts"))
    else:
        out.index = pd.to_datetime(out.index)

    if getattr(out.index, "tz", None) is not None:
        # Keep exchange local wall clock for intraday session boundaries
        out.index = out.index.tz_localize(None)

    needed = ["Open", "High", "Low", "Close"]
    for col in needed:
        if col not in out.columns:
            raise ValueError(f"Missing required OHLCV column {col!r}; found {list(out.columns)}")

    if "Volume" not in out.columns:
        out["Volume"] = 0.0

    out = out[["Open", "High", "Low", "Close", "Volume"]].copy()
    for col in out.columns:
        out[col] = pd.to_numeric(out[col], errors="coerce")

    out = out.dropna(subset=needed)
    out = out[~out.index.duplicated(keep="last")].sort_index()
    # Sanity filter: drop corrupted zero/negative prices or inverted High/Low
    out = out[(out["High"] >= out["Low"]) & (out["Close"] > 0) & (out["Open"] > 0)]
    out.index.name = "Datetime"
    return out


def resample_ohlcv(df: pd.DataFrame, rule: str) -> pd.DataFrame:
    """Resample OHLCV bars safely (e.g., 1h -> 4h, 1d -> 1W, 1d -> 1ME)."""
    agg = {
        "Open": "first",
        "High": "max",
        "Low": "min",
        "Close": "last",
        "Volume": "sum",
    }
    res = df.resample(rule, label="left", closed="left").agg(agg)
    return res.dropna(subset=["Open", "High", "Low", "Close"])


def _cache_path(symbol: str, interval: str, period: str) -> Path:
    safe_sym = symbol.replace("^", "IDX_").replace("=", "_").replace("/", "_")
    return CACHE_DIR / f"{safe_sym}_{interval}_{period}.csv"


def load_csv(path: str | Path) -> pd.DataFrame:
    """Load any OHLCV CSV file (TradingView export, broker export, Yahoo CSV)."""
    df = pd.read_csv(path)
    return _normalize_ohlcv(df)


def fetch_ohlcv(
    symbol: str,
    interval: str = "1d",
    period: str = "10y",
    use_cache: bool = True,
    force_refresh: bool = False,
    csv_path: Optional[str | Path] = None,
) -> pd.DataFrame:
    """Fetch OHLCV data from CSV override, local cache, or Yahoo Finance."""
    if csv_path is not None:
        return load_csv(csv_path)

    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    # 4h is derived from 1h in Yahoo Finance
    if interval == "4h":
        base = fetch_ohlcv(
            symbol=symbol,
            interval="1h",
            period=period,
            use_cache=use_cache,
            force_refresh=force_refresh,
        )
        return resample_ohlcv(base, "4h")

    cpath = _cache_path(symbol, interval, period)
    if use_cache and not force_refresh and cpath.exists():
        return load_csv(cpath)

    try:
        import yfinance as yf
    except ImportError as exc:
        raise RuntimeError(
            "yfinance is not installed. Run: pip install -r requirements.txt"
        ) from exc

    raw = yf.download(
        tickers=symbol,
        interval=interval,
        period=period,
        auto_adjust=True,
        progress=False,
        threads=False,
    )
    if raw is None or raw.empty:
        raise ValueError(f"No data returned from Yahoo Finance for {symbol} ({interval}, {period})")

    norm = _normalize_ohlcv(raw)
    if use_cache:
        norm.to_csv(cpath)
    return norm
