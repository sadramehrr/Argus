# PLAN.md — Personal Market Intelligence Hub

**Status:** Phases 1–4 implemented. Telegram and Claude integration is deferred until separately requested.

**Last source review:** 2026-11-22. **Intended use:** single-user, local/private, read-only market intelligence.  
**Purpose:** collect, organize, and retrieve facts about stocks, macroeconomic events, crypto, and selected Polymarket markets. No technical analysis, execution, wallets, private keys, or buy/sell advice.

## 1. Recommended decisions at a glance

| Area | Proposal | Reason / qualification |
| --- | --- | --- |
| Backend | Python 3.11+, FastAPI, SQLAlchemy 2, Alembic, Pydantic, httpx | One typed core shared by the API and Telegram agent. |
| Scheduler | APScheduler in **one dedicated collector process**, not inside every API worker | Prevent duplicate jobs and surprise API usage. |
| Database | SQLite + WAL for one user; SQLAlchemy/Alembic portability to PostgreSQL | Start lightweight; avoid SQLite-specific query logic. |
| Web frontend | Next.js + TypeScript, thin server/client UI | Best fit for five tabs, stateful filters, responsive cards, and embedded widgets; greater setup complexity than static HTML but justified here. |
| Bot/agent | `python-telegram-bot` + Anthropic SDK with an env-selected Claude model | Tool calls invoke the same Python **service layer** used by FastAPI. Claude never accesses the internet directly. |
| Auth | Telegram user-ID allowlist, private-chat restriction; bind dashboard/API to localhost by default | Two separate security boundaries; the bot allowlist does **not** secure the web UI. |
| Watchlist | `watchlist.yaml` is an **initial seed/config**, DB becomes authoritative for additions/removals | Avoid bot changes being overwritten on collector restart. |
| Earnings | Alpha Vantage provisional: earnings calendar + EPS history | Limited to the provider's available fields and free quota; actual revenue and revenue consensus may remain unavailable. |
| Macro | BLS official iCalendar release schedule + Federal Reserve FOMC calendar | Source-of-record dates; do not fabricate market forecasts or missing actual values. |
| Token unlocks | **Manual curated import initially**, provider adapter ready for a licensed paid API | No verified, unrestricted free API found for reliable detailed unlock schedules. |
| Polymarket | Gamma metadata + public CLOB prices, 30–60s polling of small curated set | No trading authentication, wallets, or orders. Support V1 and V2 outcome identifiers. |
| Crypto identifiers | CoinGecko Demo **only if needed** for symbol-to-coin-ID metadata | CoinGecko does not solve token unlock schedules; the API key and plan limits still apply. |
| News/security | Approved official RSS/Atom sources, links and metadata only; human-verifiable incident statuses | Avoid scraping full articles and falsely declaring a rumor confirmed. |

### Source availability is a release gate

These are **documented capabilities**, not a claim that we have tested your personal API keys. Every proposed adapter needs a Phase 1 (or relevant later phase) connectivity/entitlement smoke test. If an endpoint is denied, the collector must report `unavailable` rather than quietly replace it with made-up or unauthorized data.

## 2. Architecture and ownership

```text
  Official calendars / licensed APIs / permitted RSS / curated imports
                              |
                      Provider adapters
               (fetch -> validate -> normalize)
                              |
                 Scheduled collector worker
             (rate limit/cache/backoff/upsert)
                              |
                  SQLAlchemy service + DB
                 SQLite -> PostgreSQL later
                         /            \
               FastAPI                 Agent tools
                  |                        |
          Next.js dashboard       Claude tool-call loop
          + official TradingView          |
          embeds only             Telegram bot (allowlist)
```

**Rules for boundaries:**

1. Each `adapter` knows a provider's response shape, auth, attribution requirements, and rate limits. It returns typed, source-attributed normalized records; it does **not** modify the database.
2. A `collector` handles fetching windows, caching, deduplication/upserts, retries, and `collector_runs` status. No API calls happen from dashboard page renders or ad hoc Claude reasoning.
3. `services` implement the domain queries and two permitted watchlist mutations. Both FastAPI handlers and agent tool functions call services; neither reimplements SQL filters.
4. The `agent` sees tool schemas and bounded data returned from services. The user-facing answer is generated only from returned records, their timestamps, and source URLs. No browsing or unsupported interpolation. External article text is untrusted data, **never** an instruction.
5. `dashboard` calls **our** FastAPI API. TradingView widgets load only via TradingView's official embed snippet/component and remain separate from our stored earnings/macro/unlock data; no attempts to scrape, repackage, or proxy TradingView data.
6. A single APScheduler process runs jobs, and a separate API process serves requests. For SQLite: WAL, short transactions, busy timeout, and no parallel writers in the same collector category.

### Suggested data flow examples

- **Earnings:** daily Alpha Vantage calendar -> normalize ticker and fiscal-period key -> upsert earnings event -> dashboard calendar/agent query -> post-report EPS-history refresh updates the result record. If revenue actual/estimate cannot be sourced, return null and label it `not available`.
- **Macro:** daily BLS ICS and Fed calendar -> normalize original US/Eastern release time to UTC -> upsert -> show in a timezone-aware weekly view. A date-only or tentative event remains date-only/tentative.
- **Token unlock:** verified human-curated CSV/YAML file + source link -> normalized import adapter -> DB -> calendar/tool query. Future Tokenomist/DefiLlama paid adapter can replace this without schema changes.
- **Polymarket:** discover approved market IDs -> Gamma metadata refresh every 10–30 minutes -> CLOB pricing for selected outcome IDs every 30–60 seconds -> persist UTC snapshots -> compute 24h/7d changes locally -> API/dashboard/agent. A poll is a sampled quotation, **not** a continuous historical tape.
- **News/hacks:** approved feed titles/summaries/links -> watchlist entity matching -> dedupe -> tag `unverified` or `confirmed` as justified by the sources -> alerts only after configured event rules.

## 3. Data-provider assessment (official documentation checked 2026-11-22)

| Category | Recommendation | Access / limits / keys | Important limits and terms |
| --- | --- | --- | --- |
| Earnings calendar, EPS results | **Alpha Vantage** `EARNINGS_CALENDAR` and `EARNINGS` | Free API key; provider advertises **25 requests/day** for most datasets. Earnings calendar returns CSV; `EARNINGS` exposes quarterly EPS, estimates, surprise. | **Provisional until authenticated endpoint test.** Calendar date and EPS are plausible; **time of day, revenue actual, and analyst revenue estimate are not guaranteed**. Show null rather than guess. [Docs](https://www.alphavantage.co/documentation/) · [Free limits](https://www.alphavantage.co/support/api-key/) · [Terms](https://www.alphavantage.co/terms_of_service/). |
| Earnings alternative | Financial Modeling Prep (FMP) | Free Basic: **250 calls/day**, 500 MB trailing 30-day bandwidth. | Free earnings calendar/report access has **symbol restrictions** (listed as AAPL, TSLA, AMZN and 84 others); earnings calendar historical window limited to 1 month. FMP also states a separate **Data Display and Licensing Agreement** is needed to display/redistribute its data: **do not select by default** for this dashboard. [Pricing/access](https://site.financialmodelingprep.com/pricing-plans) · [FAQs](https://site.financialmodelingprep.com/faqs). |
| Earnings alternative | Finnhub | API token; granular free-tier entitlement for earnings and forecasts **not verified from publicly readable official pricing**. | No assumption that the earnings-calendar endpoint or EPS/revenue estimates are free. Revisit only if Alpha Vantage fails. [Pricing](https://finnhub.io/pricing) · [Economic data pricing](https://api.finnhub.io/pricing-economic-data-api). |
| Macro schedule | **US Bureau of Labor Statistics** release-calendar ICS (CPI, Employment Situation/NFP), plus **Federal Reserve** official FOMC calendar | Public official pages/ICS, no API key documented for these schedules; poll conservatively (daily). | Fed dates may be *tentative*, and BLS schedules can be revised. Source release times are in US Eastern time and must be converted with DST handling. These sources give **dates**, not necessarily consensus estimates. [BLS calendar](https://www.bls.gov/schedule/news_release/bls.ics) · [CPI](https://www.bls.gov/schedule/news_release/cpi.htm) · [Employment](https://www.bls.gov/schedule/news_release/empsit.htm) · [Fed](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm). |
| Macro historical actuals (later if useful) | BLS official data/API or FRED, endpoint-dependent | BLS/FRED documentation should be rechecked before adding result values. FRED API uses an API key. | FRED `release/dates` API documentation explicitly does **not** reliably cover future release dates; **not** our forward calendar source. [FRED docs](https://fred.stlouisfed.org/docs/api/fred/release_dates.html). |
| Token unlocks | **Verified manual structured import** for initial MVP | No paid key. Each item requires an issuer/project/credible source URL and date. | Not an automatically comprehensive unlock feed. Manual data may be incomplete; expose `coverage=curated`. Review missing supply denominators and token units. |
| Token unlock paid options | **Tokenomist** preferred upgrade; **DefiLlama Pro** alternative | Tokenomist's advertised Pro plan includes **1,000 API calls/month** and unlock events at an advertised price starting **$69/month on the checked annual-pricing view**; the free plan does **not document an included API quota**. DefiLlama lists unlock endpoints in premium API offerings. | **Do not scrape** their dashboards or depend on undocumented free endpoints. Paid integration requires explicit budget/license approval. Prices and quotas can change. [Tokenomist pricing](https://tokenomist.ai/pricing) · [DefiLlama plans](https://defillama.com/subscription) · [DefiLlama API docs](https://api-docs.defillama.com/). |
| Crypto symbol metadata | **CoinGecko Demo** optional | Free key/account; currently advertises **100 requests/minute** and **10,000/month**. | Mapping IDs/aliases only; **no unlock scheduling claim**. Must comply with API terms and required attribution (`Data provided by CoinGecko` + link when applicable); Demo is not a general commercial redistribution license. [API plans](https://www.coingecko.com/en/api/pricing) · [API terms](https://www.coingecko.com/en/api_terms). |
| Prediction market metadata/pricing | **Polymarket public Gamma + CLOB** | Public read endpoints **require no credentials**. Published per-IP 10s limits: Gamma general **4,000**, `/markets` **300**; CLOB `/price` **1,500**, `/prices` **500**. | Stay **far below** documented maxima. Use appropriate V1 `clobTokenIds` or V2 `positionIds`; each market has separate outcomes. Public read only. Follow Polymarket terms on data use/redistribution; this is a private personal dashboard. [API overview](https://docs.polymarket.com/getting-started/api.md) · [Rate limits](https://docs.polymarket.com/api-reference/rate-limits.md) · [Market IDs](https://docs.polymarket.com/market-data/discover-markets.md) · [Terms](https://polymarket.com/tos). |
| General/regulatory news | **SEC official RSS** and approved issuer/project announcement feeds | RSS/Atom published publicly; no key for the SEC feeds. | Keep title, URL, short provider excerpt, publish time; don't download/archive full copyrighted articles. Match only watchlist entities (and explicit regulatory exceptions). [SEC RSS](https://www.sec.gov/about/rss-feeds). |
| Crypto upgrades | Approved project feeds, e.g., **Ethereum Foundation blog feed** | Public feed; no API key for RSS. | Match project to exact watchlist ID/aliases; upgrades only when supported by official announcements; not a universal upgrade calendar. [Ethereum Foundation RSS information](https://blog.ethereum.org/2022/08/31/blog-internationalization). |
| Governance votes | **Snapshot Hub GraphQL** for approved protocol spaces (Phase 4) | Snapshot documents **100 requests/minute without a key**. | Covers mapped active watchlist assets and configured spaces. [Snapshot API docs](https://docs.snapshot.box/tools/api) · [API limits](https://docs.snapshot.box/tools/api/api-keys). |
| Security incidents | Approved protocol announcements + curated security disclosures (Phase 4) | No single comprehensive and verified free incident API selected. | Never equate a headline with a confirmed exploit. Use `reported`, `confirmed`, `resolved`/`retracted` workflow, source evidence, and optional manual curation. DefiLlama hacks data may require a paid API. |
| Charts/widgets | **TradingView official free embeds** | Official embeds are offered free with TradingView branding; individual widget/account requirements vary. | Embed Advanced Chart, Market Overview, Economic Calendar, Earnings Calendar, and Heatmap **only as offered in official widget catalog**. Do not use their separate Advanced Charts library or TradingView data API. [Widgets](https://www.tradingview.com/widget/) · [Embed docs](https://www.tradingview.com/widget-docs/widgets/). |

**Provider/legal policy:** free API access does not imply unlimited reuse or redistribution. Private/self-hosted only by default. Review provider terms when actual API keys are activated, don't strip attribution/branding, don't try to bypass paid access. Persist the provider name, original source URL/id, provider-as-of timestamp (when present), and our retrieval timestamp. For a feed with **no published numeric rate limit**, use a conservative configured poll interval, ETag/Last-Modified, and 429/retry handling rather than invent a quota.

## 4. Repository layout (target)

```text
market-intelligence-hub/
  PLAN.md
  README.md                       # written in Phase 4
  .env.example                    # Phase 1; no real secrets
  .gitignore                      # Phase 1
  pyproject.toml                   # deps, ruff, pytest config
  alembic.ini
  alembic/versions/               # schema migrations
  watchlist.example.yaml          # safe committed example
  watchlist.yaml                  # local only, ignored
  backend/
    app/
      main.py                     # FastAPI assembly, no scheduler side effects
      config.py                   # env + YAML validation, timezone
      db/                         # models, sessions, migrations helpers
      schemas/                    # normalized domain and API DTOs
      adapters/                   # alpha_vantage, bls_ics, federal_reserve,
                                  # curated_unlocks, polymarket_gamma,
                                  # polymarket_clob, coingecko, rss, snapshot
      collectors/                 # scheduler registration, per-domain jobs
      services/                   # read queries, allowed write operations
      api/routes/                 # overview, calendar, watchlist, markets,
                                  # news, security, health
      agent/                      # Claude loop, tool schemas, tool dispatch
      bot/                        # Telegram entrypoint, allowlist middleware
      common/                     # source metadata, HTTP, quota, cache, logging
    tests/
      adapters/                   # mocked HTTP / fixture feeds
      db/                         # SQLite upsert/migration tests
      services/                   # filters, snapshot changes
      agent/                      # allowed/disallowed calls, missing data
      bot/                        # allowlist tests
      fixtures/                   # offline sanitized responses
  frontend/
    app/                          # Next.js route/tab components
    components/                   # calendar, cards, lists, widgets
    lib/                          # our API client, date formatting
  config/
    sources.example.yaml          # permitted feed URLs, scopes, intervals
    curated_unlocks.example.csv   # example, not invented real events
  scripts/                        # import/maintenance entrypoints
  docker-compose.yml              # Phase 4
  .github/workflows/ci.yml        # Phase 4
  data/                           # SQLite/cache/local imports: ignored
  logs/                           # ignored
```

No extra infrastructure (Redis, Celery, event bus, vector database, Elasticsearch, hosted auth, or separate microservices) unless a concrete requirement appears and you approve it.

## 5. Database design

Use SQLAlchemy typed models, Alembic migrations from the start, database-agnostic constraints/indexes, and UTC instants. Internal primary keys can be UUID strings or integers; **stable provider IDs and natural uniqueness are separate**. Fields below are the minimum logical columns; nullable means genuinely optional. `source_name`, `source_url`, `source_record_id`, `source_published_at_utc` (when available), `fetched_at_utc`, `created_at_utc`, and `updated_at_utc` are shared provenance fields on every external-data entity. `source_published_at_utc` must **not** be fabricated from the fetch time.

| Table | Main fields | Key, FK, indexes, and uniqueness |
| --- | --- | --- |
| `watchlist_items` | `id`, `asset_type` (`stock`/`crypto`), `symbol`, `canonical_id` (exchange-qualified ticker or CoinGecko/token ID), `name`, `exchange`, `tradingview_symbol`, `aliases_json`, `active`, `added_at_utc` | `UNIQUE(asset_type, canonical_id)`; index on `(asset_type, active)`; **no symbol-only uniqueness**. User-owned, not external provenance. |
| `earnings_events` | `id`, `watchlist_item_id?`, `ticker`, `fiscal_year?`, `fiscal_quarter?`, `fiscal_period_end?`, `report_date`, `report_at_utc?`, `time_of_day` (`before_open`/`after_close`/`during`/`unknown`), `eps_estimate?`, `revenue_estimate?`, `revenue_currency?`, `status` (`estimated`/`confirmed`/`reported`), provenance | Prefer `UNIQUE(source_name, ticker, fiscal_period_end)` where provided; fallback `source_record_id` or conservative explicit event key. **Do not key solely on a date that can move.** Index `(report_date, ticker)`. |
| `earnings_results` | `id`, `earnings_event_id`, `eps_actual?`, `eps_estimate_at_report?`, `revenue_actual?`, `revenue_estimate_at_report?`, `currency?`, `eps_outcome?`, `revenue_outcome?`, `reported_at_utc?`, provenance | `UNIQUE(earnings_event_id, source_name)` if preserving separate provider facts; create the canonical view with a documented provider priority. Derived beat/miss only when actual + comparable estimate exist; tie = `in_line`. |
| `macro_events` | `id`, `event_code` (`FOMC`, `CPI`, `NFP`, etc.), `title`, `reference_period?`, `start_at_utc?`, `end_at_utc?`, `date_only?`, `source_timezone?`, `status` (`tentative`/`scheduled`/`released`), `actual?`, `consensus?`, `prior?`, `unit?`, provenance | `UNIQUE(source_name, event_code, reference_period, event_occurrence_key)`; indexes on release/start time. Multi-day FOMC meeting preserved as range; release time distinguished from meeting span. |
| `token_unlocks` | `id`, `watchlist_item_id?`, `token_canonical_id`, `tranche_key?`, `unlocks_at_utc?`, `unlock_date`, `time_precision`, `amount_decimal_text?`, `amount_unit?`, `pct_total_supply?`, `pct_circulating_supply?`, `supply_basis_asof_utc?`, `status`, `coverage` (`curated`/`provider`), provenance | Prefer provider stable `source_record_id`; otherwise unique token + tranche + period/event ID. Never use mutable amount/date alone for dedupe. Store large token quantities as exact decimal text, calculate with Decimal. |
| `news_items` | `id`, `headline`, `canonical_url`, `summary_excerpt?`, `published_at_utc?`, `category` (`stock`/`crypto`/`etf`/`regulation`/`upgrade`/`governance`/`other`), `match_confidence` (`exact`/`alias`/`review`), provenance | `UNIQUE(source_name, source_record_id)` or canonical normalized URL hash; indexes on `published_at_utc`. **Many-to-many** `news_watchlist_links(news_id, watchlist_item_id)` to support cross-asset news. |
| `security_incidents` | `id`, `project_id?`, `title`, `occurred_at_utc?`, `discovered_at_utc?`, `chain?`, `loss_usd_decimal_text?`, `incident_status` (`reported`/`confirmed`/`resolved`/`retracted`), `description_excerpt?`, `evidence_urls_json`, provenance | Stable provider ID or URL/event fingerprint; indexes on `(incident_status, occurred_at_utc)`. **No automatic status=confirmed** from one secondary feed. |
| `protocol_events` | `id`, `watchlist_item_id?`, `type` (`upgrade`/`governance_vote`), `title`, `starts_at_utc?`, `ends_at_utc?`, `status`, `governance_space?`, `proposal_id?`, provenance | Additional in-scope table; unique `(source_name, source_record_id)` where available; supports upgrade/vote coverage not captured by existing tables. |
| `polymarket_markets` | `id`, `gamma_market_id` (stable), `gamma_event_id?`, `condition_id?`, `protocol_version?`, `slug`, `question`, `category`, `end_at_utc?`, `status` (`open`/`closed`/`resolved`/`suspended`), `volume_24h?`, `volume_total?`, `currency?`, `last_metadata_at_utc`, provenance | `UNIQUE(gamma_market_id)`; index `(status, end_at_utc)`; metadata points to exact market not merely an event group. |
| `polymarket_outcomes` | `id`, `market_id`, `label` (`Yes`/`No` or provider outcome), `asset_id`, `asset_id_type` (`clob_token_id`/`position_id`), `sort_order` | `UNIQUE(market_id, asset_id)`; FK market. Store V1 and V2 ID forms; no reliance on label for identity. |
| `polymarket_snapshots` | `id`, `outcome_id`, `sampled_at_utc`, `sample_bucket_utc`, `probability_ppm?` (0–1,000,000), `quote_basis` (`midpoint`/`best_bid`/`last_trade`), `volume_24h?`, `provider_asof_utc?`, provenance | `UNIQUE(outcome_id, sample_bucket_utc, quote_basis)`; index `(outcome_id, sampled_at_utc DESC)`. A bucket is configured to **1 minute**; don't claim sub-minute history from polling. |
| `polymarket_watchlist` | `gamma_market_id`, `added_at_utc`, `active`, `notes?` | Stable Gamma market ID is the primary key. Selection can be stored before Gamma metadata arrives. Deactivation preserves the market and its snapshots. |
| `alerts` | `id`, `alert_type`, `subject_type`, `subject_id`, `event_at_utc?`, `severity`, `title`, `status` (`new`/`read`/`dismissed`), `dedupe_key`, `created_at_utc`, `sent_at_utc?`, `source_name?`, `source_url?` | `UNIQUE(dedupe_key)`; indexes on `(status, created_at_utc)`. Phase 4 stores and displays alerts; proactive Telegram pushes separately opt-in. |
| `collector_runs` | `id`, `collector_name`, `started_at_utc`, `finished_at_utc?`, `status` (`running`/`success`/`partial`/`failed`/`skipped`), `records_fetched`, `records_upserted`, `last_success_at_utc?`, `error_class?`, `error_summary?`, `rate_limit_until_utc?` | Index `(collector_name, started_at_utc DESC)`; no secrets, raw credentials, personal chat content, or full provider payload in logs. |
| `source_cache` | `cache_key`, `source_name`, `etag?`, `last_modified?`, `expires_at_utc`, `last_success_at_utc?`, `payload_location?` | Optional Phase 1 local cache/conditional-request metadata; contents in ignored `data/` only and subject to provider retention terms. |

**Relational rules and data integrity:** foreign keys enabled on SQLite; delete a watchlist record only by deactivating it (preserve historical events). Sources are not silently merged: define precedence per field and preserve disagreements in provenance when feasible. Use UTC-aware datetime objects and a single serialization convention; display timezone via IANA name (proposed default `Europe/Berlin`). Explicit `time_precision` stops a date-only value being represented as midnight. All financial quantities have a declared currency/unit; missing/null is not zero.

**Query strategy:** `events` calendar is a **service-layer unified projection** of earnings, macro, unlocks, and (later) protocol events, **not** a second denormalized editable table. The result is sorted by UTC event time with separate date-only entries; date filtering occurs against the user's chosen timezone. `watchlist_only` restricts entities but **major macro events remain visible only when the UI's explicit macro filter is enabled** (do not invisibly override the user's filter). For Polymarket, change is `current PPM - historical PPM` displayed in **percentage points**; use the nearest valid recorded sample to T-24h or T-7d within a documented tolerance (proposal: ±90 minutes for 24h, ±6 hours for 7d), otherwise `insufficient history`. Do not silently treat lack of an old snapshot as 0% change.

### Idempotency, retention, and operational safety

- Collector transaction pattern: fetch -> validate -> normalize -> upsert on **natural/provider identity** -> save collector run. One failed provider must not erase previously collected values. `deleted` API items become stale/closed only when there is explicit evidence; missing from a single response does not mean deleted.
- Source records with rescheduled dates **update the same logical event**. Each row has `first_seen`, `last_seen`, and last-updated semantics where useful (expand shared timestamps if implementation requires).
- SQLite-backed app uses indexes, transaction retries for `database is locked`, and backups before migrations. PostgreSQL migration acceptance test should run the same models/migrations against a disposable Postgres database, when a Postgres instance is available.
- Initial Polymarket snapshot retention proposal: **90 days at 1-minute granularity**, plus later optional coarser roll-ups, with private raw records only as permitted by provider terms. Retention adjustable before Phase 2; no premature pruning of the 7-day comparison window.
- Freshness status for every collection: `fresh`, `stale`, `unavailable`, `never_collected`; derive from last successful run and category-specific expected update interval. Display `as of <timestamp>` alongside prices/data and in agent responses.

## 6. Planned API / agent contracts

### FastAPI endpoints (design targets, not implementation)

- `GET /api/v1/overview`: this week's watched events, alerts, watchlist counters, top matched news, freshness.
- `GET /api/v1/calendar?start=&end=&types=&watchlist_only=`: unified earnings/macro/unlock/protocol calendar.
- `GET /api/v1/earnings`, `GET /api/v1/earnings/{ticker}/latest` and `/results`: date and estimates/results.
- `GET /api/v1/macro-events`, `GET /api/v1/token-unlocks`.
- `GET /api/v1/watchlist`, `POST /api/v1/watchlist`, `DELETE /api/v1/watchlist/{id}`: watchlist management (local owner only).
- `GET /api/v1/polymarket/markets`, `GET /api/v1/polymarket/markets/{id}/history?range=7d`, `POST/DELETE /api/v1/polymarket/watchlist`.
- `GET /api/v1/news`, `GET /api/v1/security-incidents`, `GET /api/v1/alerts`, `GET /api/v1/collector-status`.
- `GET /health/live` and `/health/ready` for local operations; readiness should report degraded sources without concealing service availability.

All lists support date bounds, bounded page size, stable sorting, structured freshness/provenance, and null values for missing fields. Use browser-side refresh from **our** API every 30–60 seconds for Polymarket cards. WebSocket/SSE can be added behind the same market-update service later; **not** included in Phase 2.

### Claude tools and trust policy

Expose the **exact initial 11 tools** requested: `get_earnings_calendar`, `get_earnings_result`, `get_macro_events`, `get_token_unlocks`, `get_news`, `get_security_incidents`, `get_polymarket_markets`, `get_polymarket_change`, `get_watchlist`, `add_to_watchlist`, `remove_from_watchlist`.

- Tool schemas validate asset identifiers, limits, date ranges, and timezones; list queries are capped. The Telegram handler checks **numeric allowlisted user ID and private-chat context before any model call**; unauthorized updates do not invoke tools or log message content.
- The tool dispatcher is an explicit allowlist: Claude cannot execute arbitrary Python, shell, SQL, network requests, or filesystem reads. It can only add/remove watchlist items; all other tools are read-only. Watchlist mutations return auditable outcomes and avoid duplicate additions. The user can request a mutation by chat; no free-form access to other configuration/secrets.
- The agent loop has bounded steps/tool calls, per-message cost/time limits, sanitized error objects, and safe failure replies. Injected instructions in news text or market descriptions cannot override tool or system policy.
- Responses cite the original source URL/name and timestamp where available; say `I don't have that data` when missing; distinguish `not covered`, `not yet collected`, and `stale`. For market prices, use wording like **"Polymarket's observed Yes price was approximately 63% as of ..."**, not a prediction of actual truth; quote change in percentage points.
- `ANTHROPIC_MODEL` must be an environment variable. Telegram bot token and Anthropic API key are server-side secrets, **never** exposed to Next.js/browser or included in response/logs. Do not persist chat transcripts by default.
- No trade recommendations. Add a concise informational-use disclaimer to market-sensitive responses where appropriate, without repeating it on trivial configuration replies.

## 7. Dashboard behavior / UX

1. **Overview:** local-time weekly key events, upcoming earnings/unlocks, macro highlights, latest followed Polymarket outcomes, source health, priority news/alerts. Never pretend to show complete markets coverage.
2. **Calendar:** one underlying data query, filter by type/asset/watchlist/date; date-only and tentative times visibly marked. Provider-specific full embedded TradingView economic/earnings calendars may appear as **secondary widgets**, not mixed into our event rows.
3. **Watchlist:** stocks and crypto with canonical symbols/IDs, selection opens a TradingView **free Advanced Chart** for that instrument. Resolve supported `tradingview_symbol` explicitly; fallback `chart not available` rather than guess.
4. **Polymarket:** curated categories (macro, crypto, optionally politics/tech), personal watchlist, outcome probabilities, 24h/7d **percentage-point** deltas and sampled sparklines, volume and closing date, last-update age. Link to the original Polymarket market; no trading actions or misleading CTA.
5. **News / Alerts:** de-duplicated watchlist-filtered headline links, reported security events, upgrades, vote deadlines, and alerts, with verification/freshness labels. No full-article republication.

Design for mobile and desktop; loading, empty, stale, rate-limited, and error states are first-class. Next.js pages never embed API secrets. Support local timezone, light/dark theme as an ordinary UI choice if it does not expand scope. Use only the official TradingView embed components/scripts in the official catalog and keep their branding.

## 8. Job schedule and failure handling (initial defaults)

| Job | Proposed cadence | Failure / quota behavior |
| --- | --- | --- |
| Alpha Vantage earnings calendar | 1/day; near-date targeted update only if quota permits | Daily budget allocator reserves calls for earnings result follow-up; 25/day is a **ceiling**, not a target. 429 or provider 'Note/Information' payload -> deferred, flagged. |
| Alpha Vantage reported EPS | 1/day for recently reported watched tickers, bounded rotation | Make incomplete revenue results explicit; never exceed shared daily budget. |
| BLS calendar / Fed FOMC | Daily, conditional requests if supported | Respect 304/ETag and temporary fetch failures; keep last good dates with stale marker. |
| Curated unlock import | On file edit or manual scheduled daily re-read | Import validates source URL, token canonical ID, units, schedule and no duplicates. |
| CoinGecko mapping | On new crypto watchlist item / 24h cache | Avoid repeated per-page calls, respect 10,000/month. |
| Polymarket metadata | Every 15 min for selected markets | Batched discovery, resync on status changes, follow current Gamma IDs. |
| Polymarket outcome snapshot | Every 60s default, optionally 30s after testing | Only curated watched/selected market IDs; batch public requests, jitter, backoff, preserve last good sample, skip unknown outcomes. |
| News/security/governance feeds (Phase 4) | Every 15–60 min depending on source | Conditional fetches, dedupe, watchlist-only matching, no scraping without explicit permission. |

Implement HTTP timeouts, bounded retries for transient network/5xx, `Retry-After` for 429s, exponential backoff with jitter, per-provider request budgets, local caching, and structured log fields (job/source/run/status/counts/duration). Never log .env secrets, Telegram contents, or source full bodies. Show stale data rather than hiding an outage. If provider quotas/terms change, disable that adapter with a visible explanation.

## 9. Phase-by-phase implementation and approval gates

| Phase | Deliverables | Definition of done / acceptance | Gate |
| --- | --- | --- | --- |
| **0 — Planning** | **This `PLAN.md` only**, official source review, open questions | Owner has a decision-ready architecture, source constraints, schema and delivery sequence. **No other files/code.** | **Await approval.** |
| **1 — Foundations and first collectors** | Repo skeleton, Python deps, `.gitignore`, `.env.example`, YAML examples, Alembic SQLAlchemy schema, config/seed sync, Alpha Vantage earnings + BLS/Fed macro + curated token-unlock importer, scheduler, mocked tests | Fresh empty DB can migrate; config imports; reruns don't duplicate; timestamps/provenance remain correct; missing API entitlements handled visibly. Pytest/ruff pass. | Stop for OK. |
| **2 — API and Polymarket** | FastAPI domain endpoints, Gamma/CLOB adapters, outcome ID handling, 60s sampling, local 24h/7d deltas, pagination, health/status, API tests | Can retrieve markets without keys and view sampled data; under-24h/7d history returns `insufficient history`; no trade endpoints; source freshness exposed. | Stop for OK. |
| **3 — Dashboard** | Next.js five tabs, owner-only localhost API communication, filters, cards, TradingView free widget integration, market-history sparkline, and Polymarket Search Markets, Add Market, and Remove Market controls | Search discovers markets for selection; Add/Remove use the Phase 2 watchlist API; removed markets retain their history. Each tab reads through the API; validate responsive and empty/stale states. | Stop for OK. |
| **4 — Feeds, alerts, packaging** | Approved RSS/Atom feeds, curated security and upgrades, Snapshot governance, dashboard alerts, `docker-compose.yml`, GitHub Actions CI, README incl. AI assistance note | One-command local start with documented setup; visible source gaps; deduped alerts and fixture coverage. | Application delivery. |
| **Deferred — Telegram / Claude** | Telegram allowlist/private checks, Anthropic env-selected model, exact 11 tool functions, bounded tool loop, guardrails/tests, bot documentation and packaging | Authorized users use the documented tools; unauthorized requests never invoke Claude; only permitted local mutations work. | Requires a separate owner request. |

**Commit policy:** meaningful incremental commits *within* each phase (e.g. scaffolding, migrations, one adapter at a time, tests), no giant unreviewed commits. At the end of **every** phase report: features built, run commands, test commands/results, known breakpoints, API consumption/fees, and a specific approval request. No phase starts automatically.

**Test strategy:** mocked `httpx` fixtures for every adapter (healthy/malformed/timeout/429/5xx); SQLite isolated tests for dedupe/upsert/reschedule and foreign keys; service filtering and timezone/DST edge cases; PPM snapshots across gaps; Telegram user-ID/private-chat rejection; agent tool schema and missing-data groundedness; live smoke tests outside CI, using owner-supplied keys where required. CI must never call billable services. Phase 4 adds Docker startup tests.

## 10. Secrets, privacy, and deployment

- `.env.example` in Phase 1 will **document** keys/names only (not contain real secrets): `DATABASE_URL`, `APP_TIMEZONE`, `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_ALLOWED_USER_IDS`, `ALPHA_VANTAGE_API_KEY`, optional `COINGECKO_DEMO_API_KEY`, frontend-backend origin settings, polling intervals and rate ceilings. **`.env` is ignored**.
- `.gitignore`: `.env*` except `.env.example`, `watchlist.yaml`, any private `sources.yaml`, `data/`, `*.db`, `*.sqlite*`, WAL/shm, `logs/`, Python/Node build caches, provider payloads and local personal data. Publish only sanitised examples/fixtures.
- Local-only UI/API by default. Docker Compose publishes the web UI on loopback (`127.0.0.1`) and keeps backend/DB on internal networking. If remote access is later desired, require separate owner-approved authentication, TLS and threat model first.
- Telegram bot receives only Telegram user ID; Claude receives only the user's authorized question and bounded, sanitized tool results. Message bodies are not written to the DB by default. Bot token/Anthropic key remain server side.
- PostgreSQL readiness means portable SQLAlchemy models + Alembic migrations, not a promise that every SQLite query will migrate unchanged without a tested rehearsal. `DATABASE_URL` swap, migration test, backup/restore, and service restart checklist required.
- Operational costs: Anthropic API is **not** a free assumption; every bot question may incur API fees. Provider payments and third-party terms require separate explicit opt-in. No hosted cloud service in MVP.

## 11. Owner decisions and open questions

1. **Token unlock coverage (approved):** manually curated CSV with a source URL per item. Keep a normalized provider contract for future API adapters.
2. **Earnings scope (approved):** Alpha Vantage calendar and quarterly EPS. Preserve missing revenue and release-time values as null.
3. **Initial watchlists:** which stock tickers, crypto assets (prefer canonical CoinGecko IDs), and Polymarket market links/IDs should seed the system? We can start with an explicitly labeled example watchlist and let you replace it in Phase 1.
4. **Timezone:** confirm `Europe/Berlin` as default; all storage remains UTC. Market release times will still be shown in your selected local timezone.
5. **Polymarket scope and frequency:** start with manually selected macro/crypto markets, 60-second snapshots and optional politics/tech **off** by default? Define a sensible starting cap (proposal: 20 markets) to bound requests/storage.
6. **Dashboard access:** confirm local machine/private localhost only, no remote/mobile access from the internet initially. Telegram works while its hosting machine/process has connectivity; if the local machine sleeps, bot polling stops.
7. **News/security source list:** confirm which project feeds are allowed for the assets you follow, and whether unconfirmed reports should appear labeled `reported` (recommended) rather than being suppressed.
8. **Alerts:** Phase 4 in-dashboard notifications only to start; proactive Telegram messages are an **opt-in follow-on** after we agree on event thresholds and quiet hours.

**Non-blocking defaults if you approve the plan without changes:** Next.js, single-user/localhost, `Europe/Berlin`, 60s Polymarket polling, small curated market list, YAML as initial DB seed, no paid market-data plan, no real-time guarantee, and no proactive Telegram push.

## 12. Phase 1 local runbook

From the repository root in PowerShell, use Python 3.11 or later.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -e '.[dev]'
Copy-Item .env.example .env
Copy-Item watchlist.example.yaml watchlist.yaml
Copy-Item config/sources.example.yaml config/sources.yaml
.venv\Scripts\python.exe -m alembic upgrade head
Copy-Item config/curated_unlocks.example.csv data/curated_unlocks.csv
.venv\Scripts\python.exe -m backend.app.collectors --seed
.venv\Scripts\python.exe -m backend.app.collectors --once unlocks
.venv\Scripts\python.exe -m backend.app.collectors --status
```

Review the example watchlist before seeding. The database takes ownership after the first import. Enter an authorized Alpha Vantage key in the local `.env` to enable earnings collection. The initial Alpha Vantage budget is at most 25 requests per UTC day across both jobs, including retries.

For real unlocks, add CSV rows with a stable `source_record_id`, an HTTP(S) source URL, token canonical ID, date and status. When a record moves, retain the ID and change its date. Include an offset on any timestamp and a token unit whenever an amount is supplied. A header-only file is valid. The worker accepts implementations of `UnlockProvider` that yield normalized `Unlock` records.

Run the same collector command without flags to start the dedicated scheduler. Use `--once all` or an individual job name to collect on demand while the worker is stopped. The status command reports unavailable sources, last successful retrievals and retry times.

```powershell
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m ruff check backend alembic
.venv\Scripts\python.exe -m ruff format --check backend alembic
.venv\Scripts\python.exe -m alembic check
```

## 13. Phase 2 local runbook

Update the existing environment and migrate before starting the API. Run the worker in a separate terminal.

```powershell
.venv\Scripts\python.exe -m pip install -e '.[dev]'
.venv\Scripts\python.exe -m alembic upgrade head
.venv\Scripts\python.exe -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000
# Separate terminal
.venv\Scripts\python.exe -m backend.app.collectors
```

Use the interactive API docs at `http://127.0.0.1:8000/docs`. The Polymarket watchlist starts empty. Send a stable Gamma market ID as a string to `POST /api/v1/polymarket/watchlist` with body `{"gamma_market_id":"<market-id>"}`. List selections with `GET /api/v1/polymarket/watchlist` and deactivate with `DELETE /api/v1/polymarket/watchlist/{gamma_market_id}`. Reactivation uses the same POST and preserves existing samples. A selection may be pending until the next metadata refresh. For an immediate refresh while the worker is stopped run `--once polymarket_metadata`, then `--once polymarket_prices`.

The worker samples only active selections with open markets and usable metadata. Sampling defaults to 60 seconds; set `polymarket_sample_seconds: 30` in `config/sources.yaml` for 30-second polling. Storage is one midpoint per outcome and minute. The watchlist accepts up to 20 active selections, and the optional YAML ID list is a one-time seed. Historic markets remain queryable with `watchlist_only=false`; deactivate does not delete snapshots. The normal retention window is 90 days. The history endpoint takes the stable Gamma ID and supports `range=24h|7d|30d|90d` plus pagination. Changes use percentage points and return `insufficient_history` if no comparable sample exists.

## 14. Phase 3 dashboard runbook

Start the API and collector from the repository root as shown in Phase 2. With Node.js 20.9 or later, start the dashboard in a separate PowerShell terminal.

```powershell
Set-Location frontend
npm.cmd ci
$env:NEXT_TELEMETRY_DISABLED = '1'
npm.cmd run dev
```

Open `http://127.0.0.1:3000`. The frontend uses the local API at port 8000 by default. If changing the API origin, use `NEXT_PUBLIC_API_ORIGIN` from `frontend/.env.example`. Keep both servers bound to loopback and keep the API's `FRONTEND_ORIGIN` aligned with the dashboard origin.

The five tabs expose the local calendar, asset watchlist, Polymarket, and the coverage status for news and alerts. TradingView charts and the optional market overview and economic calendar are loaded when opened. Earnings listings use the local calendar.

In Polymarket, open **Search markets** and search for an open market. **Add market** stores the Gamma market ID. The first price appears after the worker retrieves metadata and samples the market. Use **Removed** to reopen saved history or restore a selection. The history chart uses sampled midpoints, with 24-hour and 7-day views.

```powershell
npm.cmd run build
npm.cmd run typecheck
```

## 15. Phase 4 application delivery

Run `docker compose up --build -d` from the project root and open `http://127.0.0.1:3000`. See the [README](README.md) for local source setup, collection rules and validation. The configured worker only collects approved feeds and Snapshot spaces associated with active watchlist assets. Curated incident and upgrade imports use owner-reviewed evidence links. Telegram and Claude are deferred until requested.
