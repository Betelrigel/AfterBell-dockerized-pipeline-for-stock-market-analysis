"""Ingestion: fetch prices / earnings / profiles for tickers and store them.

Used by both the Dagster jobs (scheduled refresh) and the Streamlit "Data"
page (on-demand fetch), so there is one code path.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Callable, List, Optional

import pandas as pd

from . import config, db
from .providers import ProviderError, alpha_vantage, demo, yahoo

log = logging.getLogger(__name__)


@dataclass
class IngestResult:
    symbol: str
    prices: int = 0
    earnings: int = 0
    errors: List[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.errors


def _need_key(source: str) -> str:
    key = config.alpha_vantage_key()
    if not key:
        raise ProviderError(f"{source} needs ALPHA_VANTAGE_API_KEY in .env")
    return key


def fetch_prices(symbol: str, source: str, start: str) -> pd.DataFrame:
    if source == "yahoo":
        return yahoo.fetch_prices(symbol, start)
    if source == "alphavantage":
        return alpha_vantage.fetch_prices(symbol, _need_key(source), start)
    raise ProviderError(f"Unknown price source {source!r}")


def fetch_earnings(symbol: str, source: str) -> pd.DataFrame:
    if source == "alphavantage":
        return alpha_vantage.fetch_earnings(symbol, _need_key(source))
    if source == "yahoo":
        return yahoo.fetch_earnings(symbol)
    raise ProviderError(f"Unknown earnings source {source!r}")


def fetch_profile(symbol: str, source: str) -> dict:
    if source == "alphavantage" and config.alpha_vantage_key():
        return alpha_vantage.fetch_profile(symbol, config.alpha_vantage_key())
    return yahoo.fetch_profile(symbol)


def ingest_symbol(engine, symbol: str, *, price_source: Optional[str] = None,
                  earnings_source: Optional[str] = None, start: Optional[str] = None,
                  is_benchmark: bool = False, refresh_profile: bool = False) -> IngestResult:
    symbol = symbol.strip().upper()
    price_source = price_source or config.price_source()
    earnings_source = earnings_source or config.earnings_source()
    start = start or config.history_start()
    res = IngestResult(symbol)

    # Company profile (sector / industry) - fetched once, it rarely changes.
    existing = db.read_securities(engine)
    known = existing[existing["symbol"] == symbol]
    need_profile = refresh_profile or known.empty or (not is_benchmark and known["sector"].isna().all())
    profile = {"symbol": symbol}
    if need_profile:
        try:
            profile = fetch_profile(symbol, earnings_source)
        except ProviderError as e:
            res.errors.append(f"profile: {e}")
            db.log_ingest(engine, symbol, "profile", earnings_source, "error", 0, str(e))
    db.upsert_security(engine, profile, is_benchmark=is_benchmark)

    try:
        p = fetch_prices(symbol, price_source, start)
        p["source"] = price_source
        res.prices = db.upsert(engine, db.prices, p)
        db.log_ingest(engine, symbol, "prices", price_source, "ok", res.prices)
    except Exception as e:  # keep going with other data / symbols
        res.errors.append(f"prices: {e}")
        db.log_ingest(engine, symbol, "prices", price_source, "error", 0, str(e))

    if not is_benchmark:
        try:
            e_df = fetch_earnings(symbol, earnings_source)
            e_df["source"] = earnings_source
            res.earnings = db.upsert(engine, db.earnings, e_df)
            db.log_ingest(engine, symbol, "earnings", earnings_source, "ok", res.earnings)
        except Exception as e:
            res.errors.append(f"earnings: {e}")
            db.log_ingest(engine, symbol, "earnings", earnings_source, "error", 0, str(e))
    log.info("%s: %s price rows, %s earnings rows, errors=%s", symbol, res.prices, res.earnings, res.errors)
    return res


def ingest_many(engine, symbols: List[str], benchmark: Optional[str] = None,
                progress: Optional[Callable[[int, int, str], None]] = None, **kw) -> List[IngestResult]:
    symbols = [s.strip().upper() for s in symbols if s.strip()]
    todo = ([(benchmark.upper(), True)] if benchmark else []) + [(s, False) for s in symbols if s != (benchmark or "").upper()]
    out = []
    for i, (sym, is_bm) in enumerate(todo):
        if progress:
            progress(i, len(todo), sym)
        out.append(ingest_symbol(engine, sym, is_benchmark=is_bm, **kw))
    if progress:
        progress(len(todo), len(todo), "done")
    return out


def load_demo(engine) -> dict:
    """Write the synthetic demo dataset (clearly labelled DEMO_*)."""
    p, e, prof = demo.generate()
    p["source"] = "demo"
    e["source"] = "demo"
    n_p = db.upsert(engine, db.prices, p)
    n_e = db.upsert(engine, db.earnings, e)
    for _, r in prof.iterrows():
        db.upsert_security(engine, r.to_dict(), is_benchmark=bool(r["is_benchmark"]), is_demo=True)
    db.log_ingest(engine, "DEMO_*", "demo", "demo", "ok", n_p + n_e, "Synthetic demo data loaded")
    return {"prices": n_p, "earnings": n_e, "symbols": len(prof)}


def remove_demo(engine) -> None:
    sec = db.read_securities(engine)
    for s in sec.loc[sec["is_demo"].fillna(False).astype(bool), "symbol"]:
        db.delete_symbol(engine, s)


# ------------------------------------------------------------- CSV import
PRICE_COLS = {"symbol", "date", "close"}
EARN_COLS = {"symbol", "reported_date"}


def import_prices_csv(engine, df: pd.DataFrame, is_benchmark: bool = False) -> int:
    df = df.rename(columns=lambda c: str(c).strip().lower().replace(" ", "_"))
    missing = PRICE_COLS - set(df.columns)
    if missing:
        raise ValueError(f"Price CSV is missing columns: {sorted(missing)}")
    df["symbol"] = df["symbol"].astype(str).str.upper().str.strip()
    df["date"] = pd.to_datetime(df["date"]).dt.date
    if "adj_close" not in df:
        df["adj_close"] = df["close"]
    if "volume" not in df:
        df["volume"] = None
    df["source"] = "csv"
    for s in df["symbol"].unique():
        db.upsert_security(engine, {"symbol": s}, is_benchmark=is_benchmark)
    return db.upsert(engine, db.prices, df)


def import_earnings_csv(engine, df: pd.DataFrame) -> int:
    df = df.rename(columns=lambda c: str(c).strip().lower().replace(" ", "_"))
    missing = EARN_COLS - set(df.columns)
    if missing:
        raise ValueError(f"Earnings CSV is missing columns: {sorted(missing)}")
    df["symbol"] = df["symbol"].astype(str).str.upper().str.strip()
    df["reported_date"] = pd.to_datetime(df["reported_date"]).dt.date
    if "fiscal_date_ending" in df:
        df["fiscal_date_ending"] = pd.to_datetime(df["fiscal_date_ending"]).dt.date
    df["source"] = "csv"
    for s in df["symbol"].unique():
        prof = {"symbol": s}
        for k in ("name", "sector", "industry"):
            if k in df:
                vals = df.loc[df["symbol"] == s, k].dropna()
                if len(vals):
                    prof[k] = str(vals.iloc[0])
        db.upsert_security(engine, prof)
    return db.upsert(engine, db.earnings, df)
