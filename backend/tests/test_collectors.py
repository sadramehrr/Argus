from datetime import UTC, date, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from sqlalchemy import inspect, select, text
from sqlalchemy.orm import sessionmaker

from alembic import command
from backend.app.adapters.unlocks import CuratedUnlocks
from backend.app.collectors.jobs import Jobs
from backend.app.config import Settings
from backend.app.db import (
    CollectorRun,
    EarningsEvent,
    EarningsResult,
    MacroEvent,
    ProviderBudget,
    TokenUnlock,
    WatchlistItem,
    make_engine,
    now_utc,
)
from backend.app.seed import seed_watchlist

BLS = b"""BEGIN:VCALENDAR
VERSION:2.0
PRODID:-//BLS test//EN
BEGIN:VEVENT
UID:cpi-summer
DTSTART;TZID=America/New_York:20260714T083000
SUMMARY:Consumer Price Index for June 2026
END:VEVENT
BEGIN:VEVENT
UID:jobs-winter
DTSTART:20260109T083000
SUMMARY:Employment Situation for December 2025
END:VEVENT
BEGIN:VEVENT
UID:jobs-date
DTSTART;VALUE=DATE:20260206
SUMMARY:Employment Situation
STATUS:TENTATIVE
END:VEVENT
END:VCALENDAR"""
UNLOCK_HEADER = (
    "source_record_id,source_url,token_canonical_id,unlock_date,unlocks_at,amount,"
    "amount_unit,status\n"
)


@pytest.fixture
def database(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'phase1.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config("alembic.ini")
    command.upgrade(config, "head")
    engine = make_engine(url)
    try:
        yield config, engine, sessionmaker(engine)
    finally:
        engine.dispose()


@pytest.fixture
def setup_jobs(database, tmp_path):
    _, _, sessions = database
    settings = Settings(
        _env_file=None,
        watchlist_path=Path("watchlist.example.yaml"),
        unlocks_path=tmp_path / "unlocks.csv",
        alpha_vantage_api_key="fixture-key",
        alpha_vantage_daily_budget=5,
    )
    with sessions.begin() as session:
        seed_watchlist(session, settings)

    def create(handler):
        client = httpx.Client(transport=httpx.MockTransport(handler))
        return Jobs(sessions, settings, client, CuratedUnlocks(settings.unlocks_path))

    return sessions, settings, create


def test_migrate_and_seed_is_one_time(database):
    config, engine, sessions = database
    settings = Settings(_env_file=None, watchlist_path=Path("watchlist.example.yaml"))
    with engine.connect() as connection:
        assert connection.scalar(text("PRAGMA foreign_keys")) == 1
        assert connection.scalar(text("PRAGMA journal_mode")) == "wal"
    with sessions.begin() as session:
        assert seed_watchlist(session, settings) == 2
    with sessions.begin() as session:
        item = session.scalar(
            select(WatchlistItem).where(WatchlistItem.symbol == "AAPL")
        )
        item.active = False
    with sessions.begin() as session:
        assert seed_watchlist(session, settings) == 0
        assert (
            session.scalar(
                select(WatchlistItem.active).where(WatchlistItem.symbol == "AAPL")
            )
            is False
        )
    command.check(config)
    command.downgrade(config, "base")
    assert "watchlist_items" not in inspect(engine).get_table_names()
    command.upgrade(config, "head")


def test_earnings_reschedule_and_report_without_guessing(setup_jobs):
    sessions, _, create = setup_jobs
    today = now_utc().date()
    report_date = today - timedelta(days=1)
    scheduled_date = today - timedelta(days=2)
    function_calls = []

    def respond(request):
        function = request.url.params["function"]
        function_calls.append(function)
        if function == "EARNINGS_CALENDAR":
            return httpx.Response(
                200,
                text="symbol,reportDate,fiscalDateEnding,estimate\n"
                f"AAPL,{scheduled_date},2025-12-31,1.25\n"
                "MSFT,2026-01-01,2025-12-31,2\n",
            )
        return httpx.Response(
            200,
            json={
                "symbol": "AAPL",
                "quarterlyEarnings": [
                    {
                        "reportedDate": str(report_date),
                        "fiscalDateEnding": "2025-12-31",
                        "reportedEPS": "1.50",
                        "estimatedEPS": "1.25",
                    }
                ],
            },
        )

    jobs = create(respond)
    assert jobs.run("earnings_calendar", jobs.earnings_calendar) == "success"
    scheduled_date = report_date
    assert jobs.run("earnings_calendar", jobs.earnings_calendar) == "success"
    for _ in range(2):
        assert jobs.run("earnings_eps", jobs.earnings_eps) == "success"
    assert jobs.run("earnings_calendar", jobs.earnings_calendar) == "success"
    assert jobs.run("earnings_eps", jobs.earnings_eps) == "failed"
    assert len(function_calls) == 5
    with sessions() as session:
        event = session.scalars(select(EarningsEvent)).one()
        result = session.scalars(select(EarningsResult)).one()
        assert (event.ticker, event.report_date, event.status) == (
            "AAPL",
            report_date,
            "reported",
        )
        assert event.report_at_utc is None
        assert event.revenue_estimate is None
        assert event.source_published_at_utc is None
        assert event.fetched_at_utc.tzinfo == UTC
        assert event.time_of_day == "unknown"
        assert result.eps_actual == Decimal("1.50")
        assert result.eps_outcome == "beat"
        assert result.revenue_actual is None
        assert session.scalars(select(ProviderBudget)).one().requests == 5


def test_alpha_missing_key_and_denied_entitlement(setup_jobs):
    sessions, settings, create = setup_jobs
    jobs = create(
        lambda _: httpx.Response(200, json={"Information": "Premium endpoint"})
    )
    assert jobs.run("earnings_calendar", jobs.earnings_calendar) == "failed"
    settings.alpha_vantage_api_key = type(settings.alpha_vantage_api_key)("")
    jobs = create(lambda _: pytest.fail("Missing key must prevent HTTP requests"))
    assert jobs.run("earnings_calendar", jobs.earnings_calendar) == "skipped"
    with sessions() as session:
        runs = session.scalars(select(CollectorRun).order_by(CollectorRun.id)).all()
        assert [run.error_summary for run in runs] == [
            "alpha_vantage_unavailable",
            "missing_alpha_vantage_key",
        ]
        assert all(run.freshness == "unavailable" for run in runs)


def test_bls_preserves_date_precision_and_existing_data(setup_jobs):
    sessions, _, create = setup_jobs
    payload = BLS
    jobs = create(lambda _: httpx.Response(200, content=payload))
    assert jobs.run("bls", lambda: jobs.macro("bls")) == "success"
    assert jobs.run("bls", lambda: jobs.macro("bls")) == "success"
    payload = b"bad payload"
    assert jobs.run("bls", lambda: jobs.macro("bls")) == "failed"
    with sessions() as session:
        events = {
            event.source_record_id: event
            for event in session.scalars(select(MacroEvent))
        }
        assert len(events) == 3
        assert events["cpi-summer"].start_at_utc.hour == 12
        assert events["jobs-winter"].start_at_utc.hour == 13
        assert events["jobs-date"].start_at_utc is None
        assert events["jobs-date"].date_only == date(2026, 2, 6)
        assert events["jobs-date"].status == "tentative"
        last = session.scalar(select(CollectorRun).order_by(CollectorRun.id.desc()))
        assert last.freshness == "stale"


def test_fed_reschedule_keeps_date_range_and_identity(setup_jobs):
    sessions, _, create = setup_jobs
    month = "Apr/May"
    span = "30-1*"

    def respond(_):
        return httpx.Response(
            200,
            text=f"""
        <div class="panel"><div class="panel-heading"><h4>{date.today().year + 1}
        FOMC Meetings</h4></div><div class="fomc-meeting">
        <span class="fomc-meeting__month">{month}</span>
        <span class="fomc-meeting__date">{span}</span></div></div>
        """.replace("\n        FOMC", " FOMC"),
        )

    jobs = create(respond)
    assert jobs.run("fed", lambda: jobs.macro("fed")) == "success"
    month, span = "May", "1-2*"
    assert jobs.run("fed", lambda: jobs.macro("fed")) == "success"
    with sessions() as session:
        event = session.scalars(select(MacroEvent)).one()
        assert (event.date_only.month, event.date_only.day, event.end_date.day) == (
            5,
            1,
            2,
        )
        assert event.status == "tentative"
        assert event.start_at_utc is None


def test_bls_not_modified_reuses_validated_records(setup_jobs):
    sessions, _, create = setup_jobs

    def respond(request):
        if request.headers.get("If-None-Match") == '"test-feed"':
            return httpx.Response(304)
        return httpx.Response(200, content=BLS, headers={"ETag": '"test-feed"'})

    jobs = create(respond)
    assert jobs.run("bls", lambda: jobs.macro("bls")) == "success"
    assert jobs.run("bls", lambda: jobs.macro("bls")) == "success"
    with sessions() as session:
        assert len(session.scalars(select(MacroEvent)).all()) == 3
        last = session.scalar(select(CollectorRun).order_by(CollectorRun.id.desc()))
        assert last.records_upserted == 0
        assert last.freshness == "fresh"


def test_curated_unlocks_are_exact_and_invalid_import_is_atomic(setup_jobs):
    sessions, settings, create = setup_jobs
    jobs = create(lambda _: pytest.fail("CSV must not make HTTP requests"))
    row = "u1,https://example.com/vesting,ethereum,2026-12-01,,123456789012.123456789,ETH,scheduled\n"
    settings.unlocks_path.write_text(UNLOCK_HEADER + row, encoding="utf-8")
    assert jobs.run("unlocks", jobs.import_unlocks) == "success"
    settings.unlocks_path.write_text(
        UNLOCK_HEADER + row.replace("2026-12-01", "2026-12-02"), encoding="utf-8"
    )
    assert jobs.run("unlocks", jobs.import_unlocks) == "success"
    settings.unlocks_path.write_text(
        UNLOCK_HEADER + row + row.replace("https://", "file://"), encoding="utf-8"
    )
    assert jobs.run("unlocks", jobs.import_unlocks) == "failed"
    with sessions() as session:
        unlock = session.scalars(select(TokenUnlock)).one()
        assert unlock.amount_decimal_text == "123456789012.123456789"
        assert unlock.unlock_date == date(2026, 12, 2)
        assert unlock.unlocks_at_utc is None
        assert unlock.coverage == "curated"
        assert unlock.watchlist_item_id is not None


@pytest.mark.parametrize("failure", [500, httpx.ReadTimeout])
def test_transient_http_retries(setup_jobs, monkeypatch, failure):
    _, _, create = setup_jobs
    monkeypatch.setattr("backend.app.adapters.http.sleep", lambda _: None)
    requests = []

    def respond(request):
        requests.append(request)
        if len(requests) == 3:
            return httpx.Response(200, content=BLS)
        if failure == 500:
            return httpx.Response(500)
        raise failure("timeout", request=request)

    jobs = create(respond)
    assert jobs.run("bls", lambda: jobs.macro("bls")) == "success"
    assert len(requests) == 3


def test_rate_limit_applies_across_alpha_jobs(setup_jobs):
    sessions, _, create = setup_jobs
    requests = []

    def respond(request):
        requests.append(request)
        return httpx.Response(429, headers={"Retry-After": "600"})

    jobs = create(respond)
    assert jobs.run("earnings_calendar", jobs.earnings_calendar) == "failed"
    assert jobs.run("earnings_calendar", jobs.earnings_calendar) == "failed"
    assert len(requests) == 1
    with sessions() as session:
        runs = session.scalars(select(CollectorRun)).all()
        assert all(run.error_summary == "rate_limited" for run in runs)
        assert runs[0].rate_limit_until_utc == runs[1].rate_limit_until_utc
