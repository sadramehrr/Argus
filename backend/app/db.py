from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
)
from sqlalchemy.engine import make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column
from sqlalchemy.types import TypeDecorator


def now_utc() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.utcoffset() is None:
            raise ValueError("An explicit timezone is required")
        value = value.astimezone(UTC)
        return value.replace(tzinfo=None) if dialect.name == "sqlite" else value

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return (
            value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)
        )


class Base(DeclarativeBase):
    type_annotation_map = {datetime: UTCDateTime(), Decimal: Numeric(24, 8)}  # noqa: RUF012


class Provenance:
    source_name: Mapped[str] = mapped_column(String(64))
    source_url: Mapped[str] = mapped_column(Text)
    source_record_id: Mapped[str] = mapped_column(String(255))
    source_published_at_utc: Mapped[datetime | None]
    fetched_at_utc: Mapped[datetime]
    created_at_utc: Mapped[datetime] = mapped_column(default=now_utc)
    updated_at_utc: Mapped[datetime] = mapped_column(default=now_utc, onupdate=now_utc)


class WatchlistItem(Base):
    __tablename__ = "watchlist_items"
    __table_args__ = (
        UniqueConstraint("asset_type", "canonical_id"),
        Index("ix_watchlist_type_active", "asset_type", "active"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    asset_type: Mapped[str]
    symbol: Mapped[str]
    canonical_id: Mapped[str]
    name: Mapped[str]
    exchange: Mapped[str | None]
    tradingview_symbol: Mapped[str | None]
    aliases_json: Mapped[list[str]] = mapped_column(JSON)
    active: Mapped[bool] = mapped_column(default=True)
    added_at_utc: Mapped[datetime] = mapped_column(default=now_utc)


class SeedState(Base):
    __tablename__ = "seed_state"

    name: Mapped[str] = mapped_column(primary_key=True)
    imported_at_utc: Mapped[datetime] = mapped_column(default=now_utc)


class ChartLayout(Base):
    __tablename__ = "chart_layouts"

    symbol: Mapped[str] = mapped_column(String(100), primary_key=True)
    layout: Mapped[dict] = mapped_column(JSON)


class EarningsEvent(Provenance, Base):
    __tablename__ = "earnings_events"
    __table_args__ = (
        UniqueConstraint("source_name", "ticker", "fiscal_period_end"),
        Index("ix_earnings_date_ticker", "report_date", "ticker"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    watchlist_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("watchlist_items.id")
    )
    ticker: Mapped[str]
    fiscal_year: Mapped[int | None]
    fiscal_quarter: Mapped[int | None]
    fiscal_period_end: Mapped[date]
    report_date: Mapped[date]
    report_at_utc: Mapped[datetime | None]
    time_of_day: Mapped[str] = mapped_column(default="unknown")
    eps_estimate: Mapped[Decimal | None]
    revenue_estimate: Mapped[Decimal | None]
    revenue_currency: Mapped[str | None]
    status: Mapped[str]


class EarningsResult(Provenance, Base):
    __tablename__ = "earnings_results"
    __table_args__ = (UniqueConstraint("earnings_event_id", "source_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    earnings_event_id: Mapped[int] = mapped_column(ForeignKey("earnings_events.id"))
    eps_actual: Mapped[Decimal | None]
    eps_estimate_at_report: Mapped[Decimal | None]
    revenue_actual: Mapped[Decimal | None]
    revenue_estimate_at_report: Mapped[Decimal | None]
    currency: Mapped[str | None]
    eps_outcome: Mapped[str | None]
    revenue_outcome: Mapped[str | None]
    reported_at_utc: Mapped[datetime | None]


class MacroEvent(Provenance, Base):
    __tablename__ = "macro_events"
    __table_args__ = (
        UniqueConstraint("source_name", "source_record_id"),
        Index("ix_macro_start", "start_at_utc"),
        Index("ix_macro_date", "date_only"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    event_code: Mapped[str]
    title: Mapped[str]
    reference_period: Mapped[str | None]
    start_at_utc: Mapped[datetime | None]
    end_at_utc: Mapped[datetime | None]
    date_only: Mapped[date | None]
    end_date: Mapped[date | None]
    time_precision: Mapped[str]
    source_timezone: Mapped[str | None]
    status: Mapped[str]
    actual: Mapped[Decimal | None]
    consensus: Mapped[Decimal | None]
    prior: Mapped[Decimal | None]
    unit: Mapped[str | None]


class TokenUnlock(Provenance, Base):
    __tablename__ = "token_unlocks"
    __table_args__ = (
        UniqueConstraint("source_name", "source_record_id"),
        Index("ix_unlock_date", "unlock_date"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    watchlist_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("watchlist_items.id")
    )
    token_canonical_id: Mapped[str]
    tranche_key: Mapped[str | None]
    unlocks_at_utc: Mapped[datetime | None]
    unlock_date: Mapped[date]
    time_precision: Mapped[str]
    amount_decimal_text: Mapped[str | None]
    amount_unit: Mapped[str | None]
    pct_total_supply: Mapped[Decimal | None]
    pct_circulating_supply: Mapped[Decimal | None]
    supply_basis_asof_utc: Mapped[datetime | None]
    status: Mapped[str]
    coverage: Mapped[str]


class CollectorRun(Base):
    __tablename__ = "collector_runs"
    __table_args__ = (
        Index("ix_runs_collector_start", "collector_name", "started_at_utc"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    collector_name: Mapped[str]
    started_at_utc: Mapped[datetime] = mapped_column(default=now_utc)
    finished_at_utc: Mapped[datetime | None]
    status: Mapped[str]
    records_fetched: Mapped[int] = mapped_column(default=0)
    records_upserted: Mapped[int] = mapped_column(default=0)
    last_success_at_utc: Mapped[datetime | None]
    error_class: Mapped[str | None]
    error_summary: Mapped[str | None]
    rate_limit_until_utc: Mapped[datetime | None]
    freshness: Mapped[str] = mapped_column(default="never_collected")


class ProviderBudget(Base):
    __tablename__ = "provider_budgets"

    provider: Mapped[str] = mapped_column(primary_key=True)
    day_utc: Mapped[date] = mapped_column(primary_key=True)
    requests: Mapped[int]


def make_engine(database_url: str):
    url = make_url(database_url)
    engine = create_engine(url)
    if url.get_backend_name() == "sqlite":
        if url.database and url.database != ":memory:":
            Path(url.database).parent.mkdir(parents=True, exist_ok=True)

        @event.listens_for(engine, "connect")
        def configure_sqlite(connection, _):
            cursor = connection.cursor()
            try:
                cursor.execute("PRAGMA busy_timeout=5000")
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA journal_mode=WAL")
            finally:
                cursor.close()

    return engine
