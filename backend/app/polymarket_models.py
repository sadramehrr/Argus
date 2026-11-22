from datetime import datetime
from decimal import Decimal

from sqlalchemy import CheckConstraint, ForeignKey, Index, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db import Base, Provenance, now_utc


class Market(Provenance, Base):
    __tablename__ = "polymarket_markets"
    __table_args__ = (Index("ix_polymarket_status_end", "status", "end_at_utc"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    gamma_market_id: Mapped[str] = mapped_column(unique=True)
    gamma_event_id: Mapped[str | None]
    condition_id: Mapped[str | None]
    protocol_version: Mapped[str]
    slug: Mapped[str]
    question: Mapped[str]
    category: Mapped[str]
    end_at_utc: Mapped[datetime | None]
    status: Mapped[str]
    volume_24h: Mapped[Decimal | None]
    volume_total: Mapped[Decimal | None]
    currency: Mapped[str | None]
    last_metadata_at_utc: Mapped[datetime]


class Outcome(Base):
    __tablename__ = "polymarket_outcomes"
    __table_args__ = (UniqueConstraint("market_id", "asset_id_type", "asset_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    market_id: Mapped[int] = mapped_column(ForeignKey("polymarket_markets.id"))
    label: Mapped[str]
    asset_id: Mapped[str]
    asset_id_type: Mapped[str]
    sort_order: Mapped[int]
    active: Mapped[bool] = mapped_column(default=True)


class Snapshot(Provenance, Base):
    __tablename__ = "polymarket_snapshots"
    __table_args__ = (
        UniqueConstraint("outcome_id", "sample_bucket_utc", "quote_basis"),
        CheckConstraint("probability_ppm BETWEEN 0 AND 1000000"),
        Index("ix_polymarket_outcome_sample", "outcome_id", "sampled_at_utc"),
        Index("ix_polymarket_sample_retention", "sampled_at_utc"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    outcome_id: Mapped[int] = mapped_column(ForeignKey("polymarket_outcomes.id"))
    sampled_at_utc: Mapped[datetime]
    sample_bucket_utc: Mapped[datetime]
    probability_ppm: Mapped[int]
    quote_basis: Mapped[str]
    provider_asof_utc: Mapped[datetime | None]


class FollowedMarket(Base):
    __tablename__ = "polymarket_watchlist"

    gamma_market_id: Mapped[str] = mapped_column(primary_key=True)
    added_at_utc: Mapped[datetime] = mapped_column(default=now_utc)
    active: Mapped[bool] = mapped_column(default=True)
    notes: Mapped[str | None]
