from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Index, Text, UniqueConstraint, false
from sqlalchemy.orm import Mapped, mapped_column

from backend.app.db import Base, Provenance, now_utc


class NewsItem(Provenance, Base):
    __tablename__ = "news_items"
    __table_args__ = (Index("ix_news_published", "published_at_utc"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    headline: Mapped[str]
    canonical_url: Mapped[str] = mapped_column(Text)
    url_key: Mapped[str] = mapped_column(unique=True)
    summary_excerpt: Mapped[str | None]
    published_at_utc: Mapped[datetime | None]
    category: Mapped[str]
    match_confidence: Mapped[str]
    general_market: Mapped[bool] = mapped_column(default=False, server_default=false())


class NewsLink(Base):
    __tablename__ = "news_watchlist_links"

    news_id: Mapped[int] = mapped_column(ForeignKey("news_items.id"), primary_key=True)
    watchlist_item_id: Mapped[int] = mapped_column(
        ForeignKey("watchlist_items.id"), primary_key=True, index=True
    )


class SecurityIncident(Provenance, Base):
    __tablename__ = "security_incidents"
    __table_args__ = (
        UniqueConstraint("source_name", "source_record_id"),
        Index("ix_incidents_status_at", "incident_status", "occurred_at_utc"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    watchlist_item_id: Mapped[int] = mapped_column(
        ForeignKey("watchlist_items.id"), index=True
    )
    title: Mapped[str]
    occurred_at_utc: Mapped[datetime | None]
    discovered_at_utc: Mapped[datetime | None]
    chain: Mapped[str | None]
    loss_usd_decimal_text: Mapped[str | None]
    incident_status: Mapped[str]
    description_excerpt: Mapped[str | None]
    evidence_urls_json: Mapped[list[str]] = mapped_column(JSON)


class ProtocolEvent(Provenance, Base):
    __tablename__ = "protocol_events"
    __table_args__ = (
        UniqueConstraint("source_name", "source_record_id"),
        Index("ix_protocol_start", "starts_at_utc"),
        Index("ix_protocol_end", "ends_at_utc"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    watchlist_item_id: Mapped[int] = mapped_column(
        ForeignKey("watchlist_items.id"), index=True
    )
    type: Mapped[str]
    title: Mapped[str]
    starts_at_utc: Mapped[datetime | None]
    ends_at_utc: Mapped[datetime | None]
    status: Mapped[str]
    governance_space: Mapped[str | None]
    proposal_id: Mapped[str | None]


class Alert(Base):
    __tablename__ = "alerts"
    __table_args__ = (Index("ix_alerts_status_created", "status", "created_at_utc"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    alert_type: Mapped[str]
    subject_type: Mapped[str]
    subject_id: Mapped[int]
    watchlist_item_id: Mapped[int] = mapped_column(
        ForeignKey("watchlist_items.id"), index=True
    )
    event_at_utc: Mapped[datetime | None]
    severity: Mapped[str]
    title: Mapped[str]
    status: Mapped[str] = mapped_column(default="new")
    dedupe_key: Mapped[str] = mapped_column(unique=True)
    created_at_utc: Mapped[datetime] = mapped_column(default=now_utc)
    sent_at_utc: Mapped[datetime | None]
    source_name: Mapped[str]
    source_url: Mapped[str] = mapped_column(Text)
