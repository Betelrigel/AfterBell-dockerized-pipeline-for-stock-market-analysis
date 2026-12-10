"""Database schema and helpers (PostgreSQL in Docker, SQLite also works locally).

Tables
------
securities  one row per ticker: name, sector, industry, benchmark flag
prices      daily OHLCV + adjusted close, PK (symbol, date)
earnings    quarterly announcements, PK (symbol, reported_date)
ingest_log  one row per fetch attempt, so failures are visible in the app

Upserts write a whole batch in one transaction, so a bad row no longer
discards earlier rows silently (a gap in the original script).
"""
from __future__ import annotations

from datetime import datetime, timezone
from functools import lru_cache
from typing import Iterable, Optional

import numpy as np
import pandas as pd
from sqlalchemy import (Boolean, Column, Date, DateTime, Float, Integer, MetaData, BigInteger,
                        String, Table, Text, create_engine, delete, select)
from sqlalchemy.engine import Engine

from .config import database_url

metadata = MetaData()

securities = Table(
    "securities", metadata,
    Column("symbol", String(20), primary_key=True),
    Column("name", Text),
    Column("sector", Text),
    Column("industry", Text),
    Column("is_benchmark", Boolean, default=False),
    Column("is_demo", Boolean, default=False),
    Column("updated_at", DateTime(timezone=True)),
)

prices = Table(
    "prices", metadata,
    Column("symbol", String(20), primary_key=True),
    Column("date", Date, primary_key=True),
    Column("open", Float), Column("high", Float), Column("low", Float),
    Column("close", Float), Column("adj_close", Float),
    Column("volume", BigInteger),
    Column("source", String(20)),
)

earnings = Table(
    "earnings", metadata,
    Column("symbol", String(20), primary_key=True),
    Column("reported_date", Date, primary_key=True),
    Column("fiscal_date_ending", Date),
    Column("report_time", String(20)),
    Column("reported_eps", Float),
    Column("estimated_eps", Float),
    Column("surprise", Float),
    Column("surprise_pct", Float),
    Column("source", String(20)),
)

ingest_log = Table(
    "ingest_log", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("run_at", DateTime(timezone=True)),
    Column("symbol", String(20)),
    Column("kind", String(20)),
    Column("source", String(20)),
    Column("status", String(10)),
    Column("rows", Integer),
    Column("message", Text),
)


@lru_cache(maxsize=4)
def get_engine(url: Optional[str] = None) -> Engine:
    eng = create_engine(url or database_url(), pool_pre_ping=True, future=True)
    metadata.create_all(eng)
    return eng


def _insert(engine: Engine):
    if engine.dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif engine.dialect.name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:  # pragma: no cover
        raise RuntimeError(f"Unsupported database dialect {engine.dialect.name}")
    return insert


def _clean_records(df: pd.DataFrame, cols: Iterable[str]) -> list:
    df = df[[c for c in cols if c in df.columns]].copy()
    df = df.astype(object).where(pd.notna(df), None)
    recs = df.to_dict("records")
    for r in recs:
        for k, v in r.items():
            if isinstance(v, (np.integer,)):
                r[k] = int(v)
            elif isinstance(v, (np.floating,)):
                r[k] = float(v)
            elif isinstance(v, pd.Timestamp):
                r[k] = v.date()
    return recs


def upsert(engine: Engine, table: Table, df: pd.DataFrame, chunk: int = 5000) -> int:
    if df is None or df.empty:
        return 0
    pk = [c.name for c in table.primary_key.columns]
    df = df.drop_duplicates(subset=pk, keep="last")
    recs = _clean_records(df, [c.name for c in table.columns])
    insert = _insert(engine)
    cols = list(recs[0].keys())
    stmt = insert(table)
    update_cols = {c: stmt.excluded[c] for c in cols if c not in pk}
    stmt = stmt.on_conflict_do_update(index_elements=pk, set_=update_cols) if update_cols \
        else stmt.on_conflict_do_nothing(index_elements=pk)
    with engine.begin() as conn:  # one transaction: all rows or none
        for i in range(0, len(recs), chunk):
            conn.execute(stmt, recs[i:i + chunk])  # executemany
    return len(recs)


def upsert_security(engine: Engine, profile: dict, is_benchmark: bool = False, is_demo: bool = False) -> None:
    """Insert/update a security without wiping fields the new profile lacks."""
    sym = profile["symbol"]
    with engine.connect() as conn:
        existing = conn.execute(select(securities).where(securities.c.symbol == sym)).mappings().first()
    row = dict(existing) if existing else {"symbol": sym}
    for k in ("name", "sector", "industry"):
        if profile.get(k):
            row[k] = profile[k]
    row["is_benchmark"] = bool(is_benchmark or (existing and existing["is_benchmark"]))
    row["is_demo"] = bool(is_demo)
    row["updated_at"] = datetime.now(timezone.utc)
    upsert(engine, securities, pd.DataFrame([row]))


def log_ingest(engine: Engine, symbol: str, kind: str, source: str, status: str, rows: int = 0,
               message: str = "") -> None:
    with engine.begin() as conn:
        conn.execute(ingest_log.insert().values(
            run_at=datetime.now(timezone.utc), symbol=symbol, kind=kind, source=source,
            status=status, rows=rows, message=(message or "")[:2000]))


def delete_symbol(engine: Engine, symbol: str) -> None:
    with engine.begin() as conn:
        for t in (prices, earnings, securities):
            conn.execute(delete(t).where(t.c.symbol == symbol))


# ------------------------------------------------------------------ reads
def read_securities(engine: Engine) -> pd.DataFrame:
    return pd.read_sql(select(securities).order_by(securities.c.symbol), engine)


def read_prices(engine: Engine, symbols: Optional[list] = None) -> pd.DataFrame:
    q = select(prices.c.symbol, prices.c.date, prices.c.close, prices.c.adj_close, prices.c.volume)
    if symbols:
        q = q.where(prices.c.symbol.in_(symbols))
    df = pd.read_sql(q, engine)
    df["date"] = pd.to_datetime(df["date"])
    df["price"] = df["adj_close"].fillna(df["close"])
    return df


def read_earnings(engine: Engine, symbols: Optional[list] = None) -> pd.DataFrame:
    q = select(earnings)
    if symbols:
        q = q.where(earnings.c.symbol.in_(symbols))
    df = pd.read_sql(q, engine)
    df["reported_date"] = pd.to_datetime(df["reported_date"])
    return df


def coverage(engine: Engine) -> pd.DataFrame:
    sql = """
        SELECT s.symbol, s.name, s.sector, s.industry, s.is_benchmark, s.is_demo,
               p.first_date, p.last_date, p.n_days, e.n_earnings, e.first_report, e.last_report
        FROM securities s
        LEFT JOIN (SELECT symbol, MIN(date) first_date, MAX(date) last_date, COUNT(*) n_days
                   FROM prices GROUP BY symbol) p ON p.symbol = s.symbol
        LEFT JOIN (SELECT symbol, COUNT(*) n_earnings, MIN(reported_date) first_report,
                          MAX(reported_date) last_report
                   FROM earnings GROUP BY symbol) e ON e.symbol = s.symbol
        ORDER BY s.is_benchmark DESC, s.symbol
    """
    return pd.read_sql(sql, engine)


def read_log(engine: Engine, limit: int = 200) -> pd.DataFrame:
    return pd.read_sql(select(ingest_log).order_by(ingest_log.c.id.desc()).limit(limit), engine)
