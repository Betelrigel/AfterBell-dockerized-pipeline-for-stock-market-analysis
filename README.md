# AfterBell

**How do stocks react to quarterly earnings?** AfterBell is a Streamlit app that runs an event study on earnings announcements. It measures how much a stock moved beyond what the market explains, before, during and after each report, and tests whether the pattern is statistically significant.

![Average cumulative abnormal return by EPS surprise](docs/overview-demo.png)

*Built-in demo data, which is synthetic. Positive surprises drift up and negative ones drift down because the demo is designed that way.*

## Contents

- [What it answers](#what-it-answers)
- [Quick start with Docker](#quick-start-with-docker)
- [Using the app](#using-the-app)
- [Settings](#settings)
- [Deploy on Streamlit Community Cloud](#deploy-on-streamlit-community-cloud)
- [Run without Docker](#run-without-docker)
- [Data sources and limits](#data-sources-and-limits)
- [Scheduled refresh with Dagster](#scheduled-refresh-with-dagster)
- [How it works](#how-it-works)
- [Tests](#tests)
- [Troubleshooting](#troubleshooting)
- [Limitations](#limitations)

## What it answers

Day 0 is the first trading day on which the market can react to the report. Windows count trading days from day 0.

| Question | What the app measures | Default window |
|---|---|---|
| Does the price move before the report? | Pre-announcement drift | −10 to −1 |
| How big is the reaction? | Announcement reaction | 0 to +1 |
| Does the move continue or reverse? | Post-announcement drift and recovery | +2 to +20 |
| Does the stock become more volatile? | Volatility before and after | −20 to −1, +1 to +20 |
| Do more shares trade than usual? | Abnormal trading volume | Day 0 and each window above |
| Do beats and misses behave differently? | Comparison by surprise group, sector, industry and company | All of the above |

Three terms appear throughout the app:

- **Abnormal return (AR):** the stock's return minus the return expected from the market's move that day.
- **Cumulative abnormal return (CAR):** abnormal returns added up over a window. The average across announcements is the **CAAR**.
- **EPS surprise:** how far reported earnings per share landed from the estimate, as a percentage. Within ±2% counts as neutral.

## Quick start with Docker

You need [Docker Desktop](https://www.docker.com/products/docker-desktop/) (Windows or Mac), or Docker Engine with the Compose plugin (Linux).

**1. Get the code**

```
git clone https://github.com/Betelrigel/AfterBell-dockerized-pipeline-for-stock-market-analysis.git
cd AfterBell-dockerized-pipeline-for-stock-market-analysis
```

**2. Create your settings file**

| Windows | Mac or Linux |
|---|---|
| `copy .env.example .env` | `cp .env.example .env` |

Open `.env` and set:

- `POSTGRES_PASSWORD`: choose a password using only letters and numbers.
- `ALPHA_VANTAGE_API_KEY` (optional): add a free [Alpha Vantage key](https://www.alphavantage.co/support/#api-key) for a longer earnings history. Without one, the app uses Yahoo.

**3. Start the app**

```
docker compose up --build -d
```

The first build takes a few minutes. `docker compose ps` should then list four running services.

| Service | Address | Purpose |
|---|---|---|
| `streamlit` | http://localhost:8501 | The AfterBell website |
| `dagster-webserver` | http://localhost:8081 | Runs and schedules data refreshes |
| `dagster-daemon` | none | Triggers the schedule |
| `postgres` | `localhost:5432` | Stores the data and Dagster's run history |

**4. Load some data**

Open http://localhost:8501 and go to the **Data** page. For a quick look, open the **Demo data** tab and press **Load demo data**. For real companies, enter tickers such as `AAPL, MSFT, JPM` and press **Fetch data**.

**Stopping:** `docker compose down` stops everything and keeps your data. `docker compose down -v` also **deletes the database**.

## Using the app

| Page | What it is for |
|---|---|
| **Home** | Headline numbers and the average price path for each surprise group |
| **Data** | Fetch tickers, load or remove demo data, import CSVs, check coverage and fetch errors |
| **Company analysis** | One company's announcements, price paths, volatility, volume and tests |
| **Cross section** | Compare surprise groups, sectors, industries and companies; drift, recovery and the surprise regression |
| **Event table** | Every announcement with its metrics, the ones that were skipped and why, and CSV downloads |
| **Methodology** | Formulas and definitions of the tests |

The sidebar on the analysis pages controls the benchmark, companies, return model, windows and neutral band. Results update when you change them.

### Importing your own data

Use **Data → Import CSV**.

| File | Required columns | Optional columns |
|---|---|---|
| Prices | `symbol`, `date`, `close` | `adj_close`, `volume`, `open`, `high`, `low` |
| Earnings | `symbol`, `reported_date` | `reported_eps`, `estimated_eps`, `surprise_pct`, `report_time`, `fiscal_date_ending`, `name`, `sector`, `industry` |

`report_time` is `pre-market` or `post-market`. Import your benchmark's prices too, with **These are benchmark/index prices** ticked.

## Settings

With Docker, these go in `.env`. Never commit that file; `.gitignore` already excludes it.

| Setting | Default | Meaning |
|---|---|---|
| `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | `postgres`, `change_me`, `stock_market` in `.env.example` | Database login and name |
| `ALPHA_VANTAGE_API_KEY` | empty | Needed only for Alpha Vantage data |
| `ALPHA_VANTAGE_PREMIUM` | `false` | Set to `true` only with a premium key, for full price history |
| `PRICE_SOURCE` | `yahoo` | `yahoo` or `alphavantage` |
| `EARNINGS_SOURCE` | blank | `yahoo` or `alphavantage`. Blank means Alpha Vantage if a key is set, otherwise Yahoo |
| `BENCHMARK_SYMBOL` | `SPY` | Market benchmark; SPY tracks the S&P 500 |
| `HISTORY_START` | `2015-01-01` | Earliest date to fetch prices from |

After changing `.env`, run `docker compose up -d` to apply it.

Outside Docker, `DATABASE_URL` sets the database and replaces the `POSTGRES_*` settings.

## Deploy on Streamlit Community Cloud

Streamlit Cloud runs only the website. Postgres and Dagster don't run there, so the app needs a different database.

1. Push this repository to GitHub and create an app from it at [share.streamlit.io](https://share.streamlit.io).
2. Set **Main file path** to `app/Home.py`, and choose **Python 3.12** in the advanced settings.
3. Paste this into the app's **Secrets**:

```toml
DATABASE_URL = "sqlite:///afterbell.db"
ALPHA_VANTAGE_API_KEY = "your_key_here"
BENCHMARK_SYMBOL = "SPY"
HISTORY_START = "2015-01-01"
```

Every value needs straight double quotes. If you have no Alpha Vantage key, delete that line and the app uses Yahoo.

**SQLite data is temporary on Streamlit Cloud.** It can be lost whenever the app restarts or redeploys. To keep it, create a hosted Postgres database (for example on Neon or Supabase) and use its connection string as `DATABASE_URL`, starting with `postgresql+psycopg2://`.

Anyone who can open the app can also use its Data page, including fetching with your API key and deleting tickers.

## Run without Docker

You need Python 3.12 or newer. This uses a local SQLite file, and Dagster isn't started.

**Windows PowerShell**

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
$env:DATABASE_URL = "sqlite:///afterbell.db"
streamlit run app/Home.py
```

**Mac or Linux**

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
export DATABASE_URL=sqlite:///afterbell.db
streamlit run app/Home.py
```

The app doesn't read `.env` when run this way, so set any other settings as environment variables too.

## Data sources and limits

| Source | Used for | Key | Limits |
|---|---|---|---|
| Yahoo Finance (`yfinance`) | Prices, and earnings and sectors when chosen | None | Earnings cover roughly the last few years |
| Alpha Vantage | Earnings with report timing, company sector and industry | Free | About 25 requests a day; a new ticker uses 2 |
| Alpha Vantage prices | Optional alternative to Yahoo | Premium for full history | Free keys return about 100 days, too short for the default model, and prices aren't split-adjusted |

The recommended setup is Yahoo for prices and Alpha Vantage for earnings.

## Scheduled refresh with Dagster

Dagster starts with Docker at http://localhost:8081.

- **Refresh now:** open **Jobs → earnings_data_job → Launchpad** and press **Launch run**.
- **Refresh automatically:** turn on `daily_refresh_schedule` under **Automation**. It is off by default and runs on weekdays at 23:00 UTC.

Both refresh the tickers in `config/universe.csv`, which you can edit. If any ticker fails, the run is marked as failed and the reason appears in the Data page's **Fetch log**.

To refresh specific tickers once, paste this into the Launchpad:

```yaml
ops:
  refresh_market_data:
    config:
      tickers: [AAPL, MSFT]
      benchmark: SPY
```

Or use the command line:

```
docker exec streamlit_app python scripts/fetch_stock_data.py AAPL MSFT
```

## How it works

```mermaid
flowchart LR
    A[Yahoo Finance] --> D[Ingestion]
    B[Alpha Vantage] --> D
    C[CSV or demo data] --> D
    S[Dagster schedule] -.-> D
    D --> E[(PostgreSQL or SQLite)]
    E --> F[Event-study engine]
    F --> G[Streamlit pages]
```

For each announcement, the engine:

1. **Finds day 0.** Reports after the close move to the next trading day.
2. **Learns normal behaviour.** By default it fits a market model over trading days −250 to −31 and needs at least 120 observations. Market-adjusted and constant-mean models are also available.
3. **Measures the difference.** It computes abnormal returns, volatility and volume in each window.
4. **Tests the result.** Averages get cross-sectional t, Patell, BMP, Wilcoxon and sign tests. Groups are compared with Welch and Mann-Whitney tests, or ANOVA and Kruskal-Wallis for three or more. Significance stars use the BMP test.

### Project layout

```
analytics/event_study.py     Event-study calculations
app/Home.py, app/pages/      Streamlit website
app/common.py                Sidebar, charts and shared helpers
pipeline/                    Settings, database and ingestion
pipeline/providers/          Yahoo, Alpha Vantage and demo data
jobs/definitions.py          Dagster job and schedule
scripts/fetch_stock_data.py  Command-line fetch
config/universe.csv          Tickers for the scheduled refresh
tests/                       Tests with known answers
docker-compose.yml           The four services
```

The database has four tables: `securities`, `prices`, `earnings` and `ingest_log`.

## Tests

```
docker exec streamlit_app pytest -q tests
```

Without Docker, run `pytest -q`. The tests plant a known effect in simulated prices and check that the engine recovers it.

## Troubleshooting

| Problem | Fix |
|---|---|
| `Unknown earnings source ''` | You have an older version. Run `git pull`, then `docker compose up --build -d` |
| `Cannot reach the database` on Streamlit Cloud | Add `DATABASE_URL` to the app's Secrets |
| `Invalid format: please enter valid TOML` | Put straight double quotes around every value and remove lines with nothing after `=` |
| Password fails after you changed `POSTGRES_PASSWORD` | The database keeps its first password. Change it back, or run `docker compose down -v`, which deletes all data |
| `No announcement could be analysed` | Fetch an earlier price history. The model needs about 250 trading days before a report |
| A port is already in use | Close the other program, or change the first number of that port in `docker-compose.yml` |
| Alpha Vantage limit message | Wait until the next day, or choose Yahoo as the earnings source |
| Anything else | Check **Data → Fetch log**, then `docker compose logs streamlit` |

## Limitations

- Many companies report in the same weeks, so their results aren't independent and the tests can look more significant than they should. Check the Wilcoxon and sign tests too.
- Surprise percentages become extreme when the EPS estimate is close to zero.
- If the report time is unknown, day 0 is the report date, which may be a day early.
- Results depend on the accuracy of free data sources.

AfterBell is for learning and research. It is not investment advice.
