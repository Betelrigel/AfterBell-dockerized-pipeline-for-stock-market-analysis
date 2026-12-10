"""Yahoo Finance provider via the ``yfinance`` package (no API key needed).

Gives long split/dividend-adjusted price histories, which the event study
needs for its 250-day estimation window. Earnings dates/EPS from Yahoo cover
roughly the last few years only; prefer Alpha Vantage EARNINGS when you have
a key.
"""
from __future__ import annotations

import logging

import pandas as pd

from . import ProviderError

log = logging.getLogger(__name__)


def _yf():
    try:
        import yfinance as yf
    except ImportError as e:  # pragma: no cover
        raise ProviderError("yfinance is not installed") from e
    return yf


def fetch_prices(symbol: str, start: str | None = None) -> pd.DataFrame:
    yf = _yf()
    try:
        raw = yf.Ticker(symbol).history(start=start or "2015-01-01", auto_adjust=False, actions=False)
    except Exception as e:  # yfinance raises many types
        raise ProviderError(f"Yahoo price download failed for {symbol}: {e}") from e
    if raw is None or raw.empty:
        raise ProviderError(f"Yahoo returned no prices for {symbol}")
    raw = raw.reset_index()
    cols = {c: str(c).lower().replace(" ", "_") for c in raw.columns}
    raw = raw.rename(columns=cols)
    df = pd.DataFrame({
        "symbol": symbol,
        "date": pd.to_datetime(raw["date"]).dt.tz_localize(None).dt.date,
        "open": raw.get("open"), "high": raw.get("high"), "low": raw.get("low"),
        "close": raw.get("close"),
        "adj_close": raw["adj_close"] if "adj_close" in raw else raw.get("close"),
        "volume": raw.get("volume"),
    })
    return df.dropna(subset=["close"])


def _col(df: pd.DataFrame, *needles: str):
    for c in df.columns:
        lc = str(c).lower()
        if all(n in lc for n in needles):
            return df[c]
    return pd.Series(pd.NA, index=df.index)


def fetch_earnings(symbol: str, limit: int = 40) -> pd.DataFrame:
    yf = _yf()
    try:
        raw = yf.Ticker(symbol).get_earnings_dates(limit=limit)
    except Exception as e:
        raise ProviderError(f"Yahoo earnings download failed for {symbol}: {e}") from e
    if raw is None or raw.empty:
        raise ProviderError(f"Yahoo returned no earnings dates for {symbol}")
    raw = raw.reset_index()
    ts = pd.to_datetime(raw.iloc[:, 0], utc=True).dt.tz_convert("America/New_York")
    hour = ts.dt.hour + ts.dt.minute / 60
    report_time = pd.Series(None, index=raw.index, dtype="object")
    report_time[hour < 9.5] = "pre-market"
    report_time[hour >= 16] = "post-market"
    df = pd.DataFrame({
        "symbol": symbol,
        "reported_date": ts.dt.date,
        "fiscal_date_ending": None,
        "report_time": report_time,
        "estimated_eps": pd.to_numeric(_col(raw, "estimate"), errors="coerce"),
        "reported_eps": pd.to_numeric(_col(raw, "reported"), errors="coerce"),
        "surprise_pct": pd.to_numeric(_col(raw, "surprise"), errors="coerce"),
    })
    df["surprise"] = df["reported_eps"] - df["estimated_eps"]
    # Future (unreported) dates carry no EPS yet; keep only reported quarters.
    df = df[df["reported_eps"].notna()]
    return df


def fetch_profile(symbol: str) -> dict:
    yf = _yf()
    try:
        info = yf.Ticker(symbol).info or {}
    except Exception as e:
        log.warning("Yahoo profile failed for %s: %s", symbol, e)
        info = {}
    return {"symbol": symbol, "name": info.get("longName") or info.get("shortName"),
            "sector": info.get("sector"), "industry": info.get("industry")}
