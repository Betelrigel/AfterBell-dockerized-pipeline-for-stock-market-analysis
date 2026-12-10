# AfterBell: Earnings Announcement Event Study (Streamlit + Dagster + PostgreSQL)

A Streamlit website that measures how stocks react to quarterly earnings announcements, built on
top of the original *Dockerized stock-market data pipeline* (Alpha Vantage → Dagster → PostgreSQL).

**What it measures**

| Question | How |
|---|---|
| Abnormal returns around the announcement | Market model (OLS α, β over trading days −250…−31), market-adjusted or constant-mean model; AR and CAR |
| Pre-announcement drift | CAR [−10, −1] |
| Announcement reaction | CAR [0, +1] (and [−1, +1]) |
| Post-announcement drift / recovery | CAR [+2, +20], reversal vs continuation, share of reaction reversed, days to full reversal |
| Volatility change | Abnormal-return volatility before [−20, −1] vs after [+1, +20]; F-test per event, t/Wilcoxon across events; day-0 abnormal variance |
| Trading volume | Abnormal log volume vs estimation-window normal (day 0, each window) |
| Surprise direction | Positive / Neutral / Negative from reported vs estimated EPS (neutral band ±2%, adjustable) |
| Cross-company / industry comparison | CAAR paths and tables by surprise group, sector, industry, company; ANOVA / Welch / Kruskal-Wallis / Mann-Whitney |
| Significance | Cross-sectional t, Patell Z, BMP standardized test, Wilcoxon signed-rank, sign test; earnings-response regression with robust SEs |

All windows, the model, the benchmark and the surprise band can be changed in the sidebar.

## Architecture

```
Yahoo Finance (prices, no key) ─────┐
Alpha Vantage (EARNINGS, OVERVIEW) ─┼─> pipeline/ingest.py ──> PostgreSQL ──> analytics/event_study.py ──> Streamlit (app/)
CSV upload / demo data ─────────────┘          ▲             (securities, prices,
                                     Dagster job + schedule    earnings, ingest_log)
                                     (jobs/definitions.py)
```

| Service | URL | Purpose |
|---|---|---|
| `streamlit` | http://localhost:8501 | the website |
| `dagster-webserver` | http://localhost:8081 | run / schedule the data refresh |
| `dagster-daemon` | – | runs the schedule |
| `postgres` | localhost:5432 | data + Dagster run history |

## Quick start

Prerequisites: Docker Desktop (or Docker Engine + Compose v2).

```bash
cp .env.example .env          # then edit: set POSTGRES_PASSWORD, optionally ALPHA_VANTAGE_API_KEY
docker compose up --build -d
```

Open **http://localhost:8501**, then on the **Data** page either:

* **Fetch tickers**: enter tickers (e.g. `AAPL, MSFT, NVDA, JPM, BAC, JNJ, PFE, XOM`) and press *Fetch data*.
  The benchmark (default `SPY`) is fetched too. Prices come from Yahoo (long, split-adjusted history);
  earnings come from Alpha Vantage when `ALPHA_VANTAGE_API_KEY` is set, otherwise from Yahoo.
* **Demo data**: load a *synthetic* dataset (tickers `DEMO_*`, benchmark `DEMO_MKT`) to try the app
  without any network or API key. It is simulated; do not draw conclusions from it.
* **Import CSV**: bring your own prices / earnings (column formats are shown on the page).

Then explore **Overview**, **Company analysis**, **Cross-section**, **Event table** (CSV download) and
**Methodology**.

Stop: `docker compose down` (keep data) or `docker compose down -v` (delete the database volume).

## Data sources and limits

| Source | Used for | Notes |
|---|---|---|
| Yahoo Finance (`yfinance`) | daily prices (default), fallback earnings + sector | no key; earnings history only covers the last few years |
| Alpha Vantage `EARNINGS` | reported date, report time (pre/post-market), reported & estimated EPS, surprise | free key; long history |
| Alpha Vantage `OVERVIEW` | name, sector, industry | fetched once per ticker |
| Alpha Vantage `TIME_SERIES_DAILY` | prices (optional) | free keys get ~100 days only and no split adjustment, too short for a 250-day estimation window; set `ALPHA_VANTAGE_PREMIUM=true` with a premium key for full history |

Free Alpha Vantage keys allow about 25 requests per day: each new ticker costs 2 (EARNINGS + OVERVIEW).

## Scheduled refresh with Dagster

`jobs/definitions.py` defines `earnings_data_job` (refreshes every ticker in `config/universe.csv`, or the
`TICKERS` env var, plus the benchmark) and `daily_refresh_schedule` (weekdays 23:00 UTC, created **stopped**).
Enable it in Dagster → *Automation*. Launch a one-off run from the Launchpad, optionally with config:

```yaml
ops:
  refresh_market_data:
    config:
      tickers: [AAPL, MSFT]
      benchmark: SPY
```

Command line alternative: `docker exec streamlit_app python scripts/fetch_stock_data.py AAPL MSFT`.

## What changed from the original pipeline

* One ticker (IBM) → any list of tickers + a market benchmark; earnings and company profiles added.
* New tables `securities`, `prices` (with adjusted close), `earnings`, `ingest_log`. The old `stock_data`
  table is left untouched if it exists.
* Failed fetches now **fail the Dagster run** (previously they logged an error and reported success), and
  every attempt is logged in `ingest_log` (visible on the Data page).
* Each batch is written in one transaction with upserts, so one bad row no longer silently drops earlier rows.
* `.env.example`, `.gitignore` and `.dockerignore` added; pinned dependency versions on Python 3.12; the
  Postgres health check gates the other services; Dagster upgraded to `dagster-webserver` 1.13 with a
  `Definitions` object; unused Airflow DAG and committed `__pycache__` removed.

## Project layout

```
analytics/event_study.py     event-study engine (pure pandas/numpy/scipy)
pipeline/                    config, database schema, providers (alpha_vantage, yahoo, demo), ingestion
jobs/definitions.py          Dagster job + schedule
app/Home.py, app/pages/      Streamlit website
config/universe.csv          tickers for the scheduled refresh
scripts/fetch_stock_data.py  command-line fetch (kept from the original)
tests/                       known-answer tests:  docker exec streamlit_app pytest -q tests
```

## Running without Docker (optional)

```bash
python -m venv .venv && source .venv/bin/activate      # Python 3.12+
pip install -r requirements.txt
export DATABASE_URL=sqlite:///local.db                  # or a Postgres URL
streamlit run app/Home.py
```

## Methodological caveats

* Event clustering (many firms reporting in the same weeks) makes cross-sectional tests over-reject;
  compare with the non-parametric tests.
* Day 0 for post-market reports is the next trading day only when the report time is known
  (Alpha Vantage `reportTime` or Yahoo's timestamp). Unknown times use the report date.
* Surprise % is unstable when the EPS estimate is near zero; the regression winsorises it at 1%/99%.
