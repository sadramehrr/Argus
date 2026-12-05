# Argus

Argus is a private, single-user dashboard for market calendars, asset watchlists, Polymarket prices, and source-linked news and alerts. It uses FastAPI, Next.js, SQLite and one collector process.

[Watch the Argus demo on X](https://x.com/0Xsadra/status/2127398965754929489) for a quick tour of the web dashboard, including the Crypto tab, ETF flows, the economic calendar, Polymarket, and heatmaps.

## Run locally with Docker

Install Docker with Compose v2. From the repository root run:

```powershell
docker compose up --build -d
```

Open [Argus](http://127.0.0.1:3000). Compose runs database migrations before the API and worker start. The dashboard is the only published port, bound to loopback. It forwards local API calls over the dashboard container's own loopback to FastAPI. The database and import files live under `data/`.

```powershell
docker compose ps
docker compose logs -f api worker
docker compose down
```

For an existing installation, stop any manually started worker before switching to Compose. Preserve a copy of the existing SQLite database and local input files before migrating. To run directly with Python and Node, follow the [local setup in PLAN.md](PLAN.md#12-phase-1-local-runbook) and the [dashboard runbook](PLAN.md#14-phase-3-dashboard-runbook).

## Add data sources

- **Crypto liquidations** — Set `COINALYZE_API_KEY` in the local `.env`, then restart the API. The heatmap groups reported USD liquidations from one supported perpetual contract per coin and exchange for BTC, ETH, SOL and XRP on Binance, Bybit, OKX and Hyperliquid. It refreshes every minute while the Crypto tab is visible and marks windows with incomplete data. [Coinalyze API documentation](https://api.coinalyze.net/v1/doc/)

- **Watchlist** — Add assets in the dashboard. Optional YAML imports run once at startup. For Compose, copy the sample to `config/watchlist.yaml`, review its entries, then start the worker.
- **Earnings** — Set `ALPHA_VANTAGE_API_KEY` in a repository-root `.env` to enable collection. The two earnings jobs share a default budget of 25 calls per UTC day, including retries. Provider entitlements can vary. Unprovided fields remain empty. [Alpha Vantage documentation](https://www.alphavantage.co/documentation/)
- **Macro** — The BLS and Fed calendars use public release schedules. Release values and consensus are shown only when available from a supported source. [BLS schedule](https://www.bls.gov/schedule/news_release/) · [FOMC calendar](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm)
- **Token unlocks** — Copy `config/curated_unlocks.example.csv` to `data/curated_unlocks.csv` and add source-linked records. Keep a record ID unchanged when correcting its date.
- **Polymarket** — Find a market in the dashboard and add it by Gamma ID. The worker collects midpoints for up to 20 open selections every 60 seconds by default. Removing a selection keeps its snapshots under normal 90-day retention. Changes display in percentage points when sufficient comparable history exists. [Polymarket public market data](https://docs.polymarket.com/market-data/discover-markets.md)
- **News** — Defaults include general SEC and Fed bulletins, crypto headlines from Decrypt, and feeds from NVIDIA, Ethereum Foundation and Bitcoin Optech when their assets are watched. To change feeds, copy `config/sources.example.yaml` to `config/sources.yaml` and supply a `feeds` list. Headlines keep links, short excerpts and source timestamps. Adding a watchlist symbol triggers a refresh in the collector. For SEC feeds, `FEED_USER_AGENT` can identify the application and a contact you choose to share with configured feeds. [Decrypt RSS](https://decrypt.co/feed) · [SEC RSS catalog](https://www.sec.gov/about/rss-feeds) · [SEC EDGAR data](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
- **Upgrades and incidents** — Copy `config/curated_events.example.yaml` to `data/curated_events.yaml`. Each item requires a stable `id`, active-watchlist `asset_key`, `title`, and `source_url`. A security incident defaults to `reported`. A `confirmed`, `resolved` or `retracted` status requires a `primary_confirmation_url` from an authoritative source. For upgrades, add a status and offset-aware start or end times when published by the project.
- **Governance** — Map approved Snapshot spaces to active watchlist keys in `snapshot_spaces`. The worker retrieves proposals with future deadlines or deadlines in the past 30 days, up to five pages per cycle. Snapshot documents 100 requests per minute without an API key. Coverage is limited to those configured spaces. [Snapshot Hub](https://docs.snapshot.box/tools/api) · [API limits](https://docs.snapshot.box/tools/api/api-keys)

Feed jobs run every 45 minutes by default. The dashboard shows upcoming confirmed-schedule upgrades, active vote deadlines and recent incident reports as in-app alerts within the configured 24-hour window. Alerts can be marked read, dismissed, or restored. Stable dedupe keys preserve those actions during refreshes.

## Operate and verify

Check **Overview → Data sources** for freshness and collector errors. Missing configuration is reported as unavailable. The worker preserves prior data through provider failures. The API readiness check stays available when external sources are degraded. A database or migration failure returns HTTP 503.

To run one job manually, stop the scheduled worker first:

```powershell
docker compose stop worker
docker compose run --rm worker python -m backend.app.collectors --once news
docker compose start worker
```

Local development checks:

```powershell
python -m pytest -q
python -m ruff check backend alembic
python -m ruff format --check backend alembic
python -m alembic check
npm --prefix frontend ci
npm --prefix frontend run build
npm --prefix frontend run typecheck
```

GitHub Actions runs the backend, frontend and Compose startup checks. Provider tests use fixtures; Compose startup verification runs without starting the scheduled collector.

Overview shows stock indices, crypto market cap and commodities independently of the watchlist. TradingView charts and per-symbol daily moves render inside the dashboard. Argus saves the selected light or dark theme locally. The Heatmap tab shows 24-hour moves for cryptocurrencies using CoinMarketCap data and daily performance for U.S. S&P 500 stocks using TradingView.

Search Watchlist by symbol or company. U.S. stock lookup uses the Nasdaq symbol directories. An optional `COINGECKO_DEMO_API_KEY` expands crypto lookup. TradingView watchlist transfer uses their TXT format. Account login and automatic synchronization are unavailable through the embedded widget. [Nasdaq symbol directory](https://www.nasdaqtrader.com/trader.aspx?id=symboldirdefs) · [TradingView watchlist transfer](https://www.tradingview.com/support/solutions/43000487233-how-to-import-or-export-a-watchlist/)

Keep local data and credentials out of Git. Follow each provider's attribution and licensing terms. TradingView charts and calendars retain the embedded attribution. Argus displays source-linked information for private research. [TradingView widgets](https://www.tradingview.com/widget-docs/widgets/) · [Polymarket terms](https://polymarket.com/tos)

AI assistance was used to implement and verify this project. Source coverage and assumptions are documented in [PLAN.md](PLAN.md).
