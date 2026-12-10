"""Dagster definitions: scheduled refresh of prices + earnings for the universe.

Replaces the original single-ticker ``stock_data_job`` (IBM only). The op now
fails the run when any ticker fails, instead of logging and reporting success.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from dagster import (Config, DefaultScheduleStatus, Definitions, Failure, MetadataValue,
                     OpExecutionContext, ScheduleDefinition, job, op)

from pipeline import config as settings, db, ingest


class RefreshConfig(Config):
    tickers: list[str] = []          # empty = config/universe.csv (or TICKERS env)
    benchmark: str = ""              # empty = BENCHMARK_SYMBOL env (default SPY)
    price_source: str = ""           # yahoo | alphavantage (empty = PRICE_SOURCE env)
    earnings_source: str = ""        # alphavantage | yahoo (empty = EARNINGS_SOURCE env)
    start: str = ""                  # YYYY-MM-DD (empty = HISTORY_START env)


@op
def refresh_market_data(context: OpExecutionContext, config: RefreshConfig) -> None:
    engine = db.get_engine()
    tickers = config.tickers or settings.load_universe()
    benchmark = config.benchmark or settings.default_benchmark()
    context.log.info(f"Refreshing {len(tickers)} tickers (benchmark {benchmark})")
    results = ingest.ingest_many(
        engine, tickers, benchmark=benchmark,
        price_source=config.price_source or None, earnings_source=config.earnings_source or None,
        start=config.start or None,
        progress=lambda i, n, s: context.log.info(f"[{i}/{n}] {s}"),
    )
    failed = {r.symbol: r.errors for r in results if not r.ok}
    summary = {r.symbol: f"{r.prices} prices, {r.earnings} earnings" for r in results}
    context.log.info(f"Summary: {summary}")
    if failed:
        raise Failure(
            description=f"{len(failed)} of {len(results)} tickers had errors",
            metadata={"errors": MetadataValue.json(failed), "summary": MetadataValue.json(summary)},
        )


@job
def earnings_data_job():
    """Fetch prices, quarterly earnings and company profiles for every ticker."""
    refresh_market_data()


# Weekdays 23:00 UTC (after US close, so post-market reports are picked up next run).
# Created STOPPED; switch it on in the Dagster UI under Automation.
daily_refresh_schedule = ScheduleDefinition(
    job=earnings_data_job, cron_schedule="0 23 * * 1-5",
    default_status=DefaultScheduleStatus.STOPPED,
)

defs = Definitions(jobs=[earnings_data_job], schedules=[daily_refresh_schedule])
