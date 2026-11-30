import logging
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from decimal import InvalidOperation

import httpx
from sqlalchemy import select, text
from sqlalchemy.orm import Session, sessionmaker

from backend.app.adapters.earnings import SOURCE_URL, AlphaVantage, Earnings
from backend.app.adapters.http import SourceError, get
from backend.app.adapters.macro import BLS_URL, FED_URL, parse_bls, parse_fed
from backend.app.adapters.unlocks import UnlockProvider, to_utc
from backend.app.config import Settings
from backend.app.db import (
    CollectorRun,
    EarningsEvent,
    EarningsResult,
    MacroEvent,
    ProviderBudget,
    TokenUnlock,
    WatchlistItem,
    now_utc,
)

LOG = logging.getLogger(__name__)
ALPHA = "alpha_vantage"
DATA_ERRORS = (ValueError, TypeError, KeyError, AttributeError, InvalidOperation)


def upsert(session, model, identity, values):
    current = session.scalar(select(model).filter_by(**identity))
    if current is None:
        current = model(**identity)
        session.add(current)
    for key, value in values.items():
        setattr(current, key, value)
    return current


def eps_outcome(row: Earnings) -> str | None:
    if row.eps_estimate is None or row.eps_actual is None:
        return None
    if row.eps_actual == row.eps_estimate:
        return "in_line"
    return "beat" if row.eps_actual > row.eps_estimate else "miss"


def reserve_alpha_request(sessions, daily_budget):
    now = now_utc()
    day = now.date()
    tomorrow = datetime.combine(
        day + timedelta(days=1), datetime.min.time(), tzinfo=UTC
    )
    with sessions.begin() as session:
        if session.get_bind().dialect.name == "sqlite":
            session.execute(text("BEGIN IMMEDIATE"))
        cooldown = session.scalar(
            select(CollectorRun.rate_limit_until_utc)
            .where(
                CollectorRun.collector_name.in_(("earnings_calendar", "earnings_eps")),
                CollectorRun.rate_limit_until_utc > now,
            )
            .order_by(CollectorRun.rate_limit_until_utc.desc())
            .limit(1)
        )
        if cooldown is not None:
            raise SourceError("rate_limited", cooldown)
        budget = session.get(ProviderBudget, (ALPHA, day))
        if budget is None:
            budget = ProviderBudget(provider=ALPHA, day_utc=day, requests=0)
            session.add(budget)
        if budget.requests >= daily_budget:
            raise SourceError("local_alpha_vantage_budget", tomorrow)
        budget.requests += 1


class Jobs:
    def __init__(
        self,
        sessions: sessionmaker[Session],
        settings: Settings,
        client: httpx.Client,
        unlocks: UnlockProvider,
    ):
        self.sessions = sessions
        self.settings = settings
        self.client = client
        self.unlocks = unlocks
        self.macro_headers: dict[str, dict[str, str]] = {}
        self.alpha = AlphaVantage(
            client,
            settings.alpha_vantage_api_key.get_secret_value(),
            self.reserve_alpha,
        )

    def reserve_alpha(self):
        reserve_alpha_request(self.sessions, self.settings.alpha_vantage_daily_budget)

    def tracked(self, asset_type: str) -> dict[str, int]:
        with self.sessions() as session:
            items = session.scalars(
                select(WatchlistItem).where(
                    WatchlistItem.active.is_(True),
                    WatchlistItem.asset_type == asset_type,
                )
            )
            if asset_type == "crypto":
                return {item.canonical_id: item.id for item in items}
            by_symbol = {}
            for item in items:
                by_symbol.setdefault(item.symbol, []).append(item.id)
            return {
                symbol: ids[0] for symbol, ids in by_symbol.items() if len(ids) == 1
            }

    def apply_earnings(self, tracked, rows, reported):
        fetched = now_utc()
        written = 0
        with self.sessions.begin() as session:
            for row in rows:
                identity = {
                    "source_name": ALPHA,
                    "ticker": row.ticker,
                    "fiscal_period_end": row.fiscal_period_end,
                }
                provenance = {
                    "source_record_id": f"{row.ticker}:{row.fiscal_period_end}",
                    "source_url": SOURCE_URL,
                    "fetched_at_utc": fetched,
                }
                event = session.scalar(select(EarningsEvent).filter_by(**identity))
                if event is not None and event.status == "reported" and not reported:
                    continue
                written += 1
                if event is None:
                    event = EarningsEvent(**identity)
                    session.add(event)
                event.watchlist_item_id = tracked[row.ticker]
                event.report_date = row.report_date
                event.eps_estimate = row.eps_estimate
                event.status = "reported" if reported else "estimated"
                for field, value in provenance.items():
                    setattr(event, field, value)
                if reported:
                    session.flush()
                    upsert(
                        session,
                        EarningsResult,
                        {"earnings_event_id": event.id, "source_name": ALPHA},
                        dict(
                            **provenance,
                            eps_actual=row.eps_actual,
                            eps_estimate_at_report=row.eps_estimate,
                            eps_outcome=eps_outcome(row),
                        ),
                    )
        return written

    def earnings_calendar(self):
        tracked = self.tracked("stock")
        if not tracked:
            raise SourceError("no_unambiguous_watched_stocks")
        rows = self.alpha.calendar(set(tracked))
        return len(rows), self.apply_earnings(tracked, rows, reported=False), None

    def earnings_eps(self):
        tracked = self.tracked("stock")
        if not self.settings.alpha_vantage_api_key.get_secret_value():
            raise SourceError("missing_alpha_vantage_key")
        today = now_utc().date()
        with self.sessions() as session:
            tickers = sorted(
                set(
                    session.scalars(
                        select(EarningsEvent.ticker).where(
                            EarningsEvent.source_name == ALPHA,
                            EarningsEvent.ticker.in_(tracked),
                            EarningsEvent.report_date.between(
                                today - timedelta(days=14), today
                            ),
                        )
                    )
                )
            )
        if not tickers:
            raise SourceError("no_recent_watched_earnings")
        capacity = self.settings.alpha_vantage_daily_budget - 1
        if capacity == 0:
            raise SourceError("earnings_budget_reserved_for_calendar")
        start = (today.toordinal() * capacity) % len(tickers)
        rotated = (tickers[start:] + tickers[:start])[:capacity]
        rows = []
        issue = None
        completed = 0
        for ticker in rotated:
            try:
                rows.extend(self.alpha.results(ticker))
                completed += 1
            except SourceError as error:
                issue = error
                break
            except DATA_ERRORS:
                issue = SourceError("invalid_provider_payload")
        if issue is not None and not completed:
            raise issue
        return len(rows), self.apply_earnings(tracked, rows, reported=True), issue

    def macro(self, name):
        url = BLS_URL if name == "bls" else FED_URL
        response = get(self.client, url, headers=self.macro_headers.get(name))
        if response.status_code == 304:
            return 0, 0, None
        if name == "bls":
            rows = parse_bls(response.content)
        else:
            rows = parse_fed(response.content, now_utc().date())
        fetched = now_utc()
        with self.sessions.begin() as session:
            for row in rows:
                values = asdict(row)
                identity = {
                    key: values.pop(key) for key in ("source_name", "source_record_id")
                }
                upsert(
                    session,
                    MacroEvent,
                    identity,
                    dict(**values, fetched_at_utc=fetched),
                )
        validator_headers = {
            "ETag": "If-None-Match",
            "Last-Modified": "If-Modified-Since",
        }
        self.macro_headers[name] = {
            request: response.headers[validator]
            for validator, request in validator_headers.items()
            if validator in response.headers
        }
        return len(rows), len(rows), None

    def import_unlocks(self):
        try:
            records = list(self.unlocks.records())
        except FileNotFoundError:
            raise SourceError("missing_unlock_file") from None
        tracked = self.tracked("crypto")
        fetched = now_utc()
        with self.sessions.begin() as session:
            for row in records:
                values = row.model_dump(
                    exclude={
                        "source_name",
                        "source_record_id",
                        "source_url",
                        "unlocks_at",
                        "supply_basis_asof",
                        "amount",
                    }
                )
                upsert(
                    session,
                    TokenUnlock,
                    {
                        "source_name": row.source_name,
                        "source_record_id": row.source_record_id,
                    },
                    dict(
                        **values,
                        source_url=str(row.source_url),
                        fetched_at_utc=fetched,
                        watchlist_item_id=tracked.get(row.token_canonical_id),
                        unlocks_at_utc=to_utc(row.unlocks_at),
                        time_precision="instant"
                        if row.unlocks_at is not None
                        else "date",
                        supply_basis_asof_utc=to_utc(row.supply_basis_asof),
                        amount_decimal_text=str(row.amount)
                        if row.amount is not None
                        else None,
                    ),
                )
        return len(records), len(records), None

    def run(self, name, collect):
        with self.sessions.begin() as session:
            retry_at = session.scalar(
                select(CollectorRun.rate_limit_until_utc)
                .where(
                    CollectorRun.collector_name == name,
                    CollectorRun.rate_limit_until_utc > now_utc(),
                )
                .order_by(CollectorRun.rate_limit_until_utc.desc())
                .limit(1)
            )
            if retry_at and (
                name.startswith("polymarket_") or name in {"governance", "filings"}
            ):
                return "skipped"
            previous = session.scalar(
                select(CollectorRun.last_success_at_utc)
                .where(
                    CollectorRun.collector_name == name,
                    CollectorRun.last_success_at_utc.is_not(None),
                )
                .order_by(CollectorRun.last_success_at_utc.desc())
                .limit(1)
            )
            run = CollectorRun(
                collector_name=name,
                status="running",
                last_success_at_utc=previous,
            )
            session.add(run)
            session.flush()
            run_id = run.id

        issue = None
        fetched = upserted = 0
        try:
            fetched, upserted, issue = collect()
            status = "partial" if issue else "success"
        except SourceError as error:
            issue = error
            status = (
                "skipped" if error.code.startswith(("missing_", "no_")) else "failed"
            )
        except DATA_ERRORS:
            issue = SourceError("invalid_provider_payload")
            status = "failed"
        except Exception as error:  # noqa: BLE001 - Record all job failures without payloads.
            issue = SourceError(type(error).__name__)
            status = "failed"

        with self.sessions.begin() as session:
            run = session.get(CollectorRun, run_id)
            run.finished_at_utc = now_utc()
            run.status = status
            run.records_fetched = fetched
            run.records_upserted = upserted
            if status == "success":
                run.last_success_at_utc = run.finished_at_utc
                run.freshness = "fresh"
            else:
                run.freshness = "stale" if previous else "unavailable"
                run.error_class = type(issue).__name__
                run.error_summary = issue.code
                if issue.code == "alpha_vantage_quota":
                    tomorrow = now_utc().date() + timedelta(days=1)
                    issue.retry_at = datetime.combine(
                        tomorrow, datetime.min.time(), tzinfo=UTC
                    )
                run.rate_limit_until_utc = issue.retry_at
            duration = (run.finished_at_utc - run.started_at_utc).total_seconds()
        LOG.info(
            "job=%s run=%s status=%s fetched=%s upserted=%s duration=%.2fs error=%s",
            name,
            run_id,
            status,
            fetched,
            upserted,
            duration,
            issue.code if issue else "-",
        )
        return status
