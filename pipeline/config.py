"""Runtime configuration read from environment variables (see .env.example)."""
from __future__ import annotations

import os
from pathlib import Path
from typing import List

ROOT = Path(__file__).resolve().parent.parent


def database_url() -> str:
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    user = os.getenv("POSTGRES_USER", "postgres")
    pwd = os.getenv("POSTGRES_PASSWORD", "postgres")
    host = os.getenv("POSTGRES_HOST", "postgres")
    port = os.getenv("POSTGRES_PORT", "5432")
    db = os.getenv("POSTGRES_DB", "stock_market")
    return f"postgresql+psycopg2://{user}:{pwd}@{host}:{port}/{db}"


def alpha_vantage_key() -> str | None:
    key = os.getenv("ALPHA_VANTAGE_API_KEY", "").strip()
    return key or None


def price_source() -> str:
    return os.getenv("PRICE_SOURCE", "yahoo").strip().lower()


def earnings_source() -> str:
    # docker-compose passes EARNINGS_SOURCE="" when it is blank in .env, so treat blank as unset.
    source = os.getenv("EARNINGS_SOURCE", "").strip().lower()
    return source or ("alphavantage" if alpha_vantage_key() else "yahoo")


def history_start() -> str:
    return os.getenv("HISTORY_START", "2015-01-01")


def default_benchmark() -> str:
    return os.getenv("BENCHMARK_SYMBOL", "SPY").strip().upper()


def universe_file() -> Path:
    return Path(os.getenv("UNIVERSE_FILE", ROOT / "config" / "universe.csv"))


def load_universe() -> List[str]:
    """Tickers the scheduled Dagster job refreshes (config/universe.csv or TICKERS env)."""
    env = os.getenv("TICKERS")
    if env:
        return [t.strip().upper() for t in env.split(",") if t.strip()]
    path = universe_file()
    if not path.exists():
        return ["IBM"]
    syms = []
    for line in path.read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if not line or line.lower().startswith("symbol"):
            continue
        syms.append(line.split(",")[0].strip().upper())
    return syms
