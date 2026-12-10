"""Alpha Vantage provider (extends the original fetch_stock_data.py logic).

Free keys: TIME_SERIES_DAILY returns only the latest ~100 trading days
(outputsize=full needs a premium key), so for event studies use it for
earnings (EARNINGS) and company profiles (OVERVIEW), and take prices from
Yahoo, unless you set ALPHA_VANTAGE_PREMIUM=true.
"""
from __future__ import annotations

import logging
import os
import time

import pandas as pd
import requests
from requests.exceptions import RequestException

from . import ProviderError

log = logging.getLogger(__name__)
BASE_URL = "https://www.alphavantage.co/query"
_last_call = [0.0]


def _premium() -> bool:
    return os.getenv("ALPHA_VANTAGE_PREMIUM", "false").lower() in ("1", "true", "yes")


def _get(params: dict, api_key: str, max_retries: int = 3) -> dict:
    """GET with retry/backoff and a minimum spacing between calls (rate limits)."""
    min_gap = float(os.getenv("ALPHA_VANTAGE_MIN_SECONDS_BETWEEN_CALLS", "1.5"))
    wait = _last_call[0] + min_gap - time.time()
    if wait > 0:
        time.sleep(wait)
    for attempt in range(1, max_retries + 1):
        try:
            _last_call[0] = time.time()
            resp = requests.get(BASE_URL, params={**params, "apikey": api_key}, timeout=20)
            resp.raise_for_status()
            data = resp.json()
            break
        except (RequestException, ValueError) as e:
            log.warning("Alpha Vantage attempt %s for %s failed: %s", attempt, params, e)
            if attempt == max_retries:
                raise ProviderError(f"Alpha Vantage request failed: {e}") from e
            time.sleep(2 ** attempt)
    msg = data.get("Note") or data.get("Information") or data.get("Error Message")
    if msg and len(data) <= 2:
        raise ProviderError(f"Alpha Vantage: {msg}")
    return data


def fetch_prices(symbol: str, api_key: str, start: str | None = None) -> pd.DataFrame:
    params = {"function": "TIME_SERIES_DAILY", "symbol": symbol,
              "outputsize": "full" if _premium() else "compact"}
    data = _get(params, api_key)
    ts = data.get("Time Series (Daily)")
    if not ts:
        raise ProviderError(f"No daily time series returned for {symbol}")
    rows = []
    for d, v in ts.items():
        rows.append({
            "symbol": symbol, "date": d,
            "open": v.get("1. open"), "high": v.get("2. high"), "low": v.get("3. low"),
            "close": v.get("4. close"), "volume": v.get("5. volume"),
        })
    df = pd.DataFrame(rows)
    for c in ("open", "high", "low", "close", "volume"):
        df[c] = pd.to_numeric(df[c], errors="coerce")
    # Free endpoint is not split-adjusted; adj_close falls back to close.
    df["adj_close"] = df["close"]
    df["date"] = pd.to_datetime(df["date"]).dt.date
    if start:
        df = df[df["date"] >= pd.Timestamp(start).date()]
    return df.dropna(subset=["close"])


def fetch_earnings(symbol: str, api_key: str) -> pd.DataFrame:
    data = _get({"function": "EARNINGS", "symbol": symbol}, api_key)
    q = data.get("quarterlyEarnings") or []
    if not q:
        raise ProviderError(f"No quarterly earnings returned for {symbol}")
    df = pd.DataFrame(q)

    def num(col):
        return pd.to_numeric(df.get(col), errors="coerce") if col in df else pd.Series(pd.NA, index=df.index)

    out = pd.DataFrame({
        "symbol": symbol,
        "fiscal_date_ending": pd.to_datetime(df.get("fiscalDateEnding"), errors="coerce").dt.date,
        "reported_date": pd.to_datetime(df.get("reportedDate"), errors="coerce").dt.date,
        "report_time": df["reportTime"] if "reportTime" in df else None,
        "reported_eps": num("reportedEPS"),
        "estimated_eps": num("estimatedEPS"),
        "surprise": num("surprise"),
        "surprise_pct": num("surprisePercentage"),
    })
    return out.dropna(subset=["reported_date"])


def fetch_profile(symbol: str, api_key: str) -> dict:
    data = _get({"function": "OVERVIEW", "symbol": symbol}, api_key)
    if not data or "Symbol" not in data:
        return {"symbol": symbol}
    return {"symbol": symbol, "name": data.get("Name"),
            "sector": (data.get("Sector") or "").title() or None,
            "industry": (data.get("Industry") or "").title() or None}
