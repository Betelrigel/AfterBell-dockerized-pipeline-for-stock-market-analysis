"""Backward-compatible entry point from the original pipeline.

    python scripts/fetch_stock_data.py IBM MSFT

now fetches prices + earnings + profile for each symbol (plus the benchmark)
into the new tables. See pipeline/ingest.py.
"""
import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pipeline import config, db, ingest  # noqa: E402


def fetch_and_store_stock_data(symbol: str):
    return ingest.ingest_symbol(db.get_engine(), symbol)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    syms = sys.argv[1:] or config.load_universe()
    results = ingest.ingest_many(db.get_engine(), syms, benchmark=config.default_benchmark())
    bad = [r for r in results if not r.ok]
    for r in results:
        print(f"{r.symbol:8s} prices={r.prices:6d} earnings={r.earnings:4d} {'; '.join(r.errors)}")
    sys.exit(1 if bad else 0)
