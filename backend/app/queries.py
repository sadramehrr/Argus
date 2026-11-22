from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select

from backend.app.db import EarningsEvent, MacroEvent, TokenUnlock
from backend.app.feed_models import NewsItem, NewsLink, ProtocolEvent
from backend.app.polymarket_models import Outcome, Snapshot


def fields(row, *, omit=()):
    return {
        column.key: getattr(row, column.key)
        for column in row.__table__.columns
        if column.key not in omit
    }


def date_window(column, start, end):
    return [
        clause
        for clause in (
            column >= start if start is not None else None,
            column <= end if end is not None else None,
        )
        if clause is not None
    ]


def utc_window(start, end, zone):
    floor = (
        datetime.combine(start, datetime.min.time(), zone).astimezone(UTC)
        if start
        else None
    )
    ceiling = (
        datetime.combine(end + timedelta(days=1), datetime.min.time(), zone).astimezone(
            UTC
        )
        if end
        else None
    )
    return floor, ceiling


def macro_range(start, end, zone):
    from sqlalchemy import and_, func, or_

    floor, ceiling = utc_window(start, end, zone)
    timed = [MacroEvent.start_at_utc.is_not(None)]
    untimed = [MacroEvent.date_only.is_not(None)]
    if floor:
        timed.append(
            func.coalesce(MacroEvent.end_at_utc, MacroEvent.start_at_utc) >= floor
        )
        untimed.append(
            func.coalesce(MacroEvent.end_date, MacroEvent.date_only) >= start
        )
    if ceiling:
        timed.append(MacroEvent.start_at_utc < ceiling)
        untimed.append(MacroEvent.date_only <= end)
    return or_(and_(*timed), and_(*untimed))


def calendar(
    session,
    start: date,
    end: date,
    zone: ZoneInfo,
    types,
    watchlist_only,
    limit,
    offset,
    *,
    watchlist_item_id=None,
):
    rows = []
    if "earnings" in types:
        stmt = select(EarningsEvent).where(
            *date_window(EarningsEvent.report_date, start, end)
        )
        if watchlist_only:
            from backend.app.db import WatchlistItem

            stmt = stmt.join(WatchlistItem).where(WatchlistItem.active.is_(True))
        if watchlist_item_id is not None:
            stmt = stmt.where(EarningsEvent.watchlist_item_id == watchlist_item_id)
        rows.extend(
            {
                "type": "earnings",
                "date": row.report_date,
                "at_utc": row.report_at_utc,
                **fields(row),
            }
            for row in session.scalars(stmt)
        )
    if "macro" in types and watchlist_item_id is None:
        rows.extend(
            {
                "type": "macro",
                "date": row.date_only or row.start_at_utc.astimezone(zone).date(),
                "at_utc": row.start_at_utc,
                **fields(row),
            }
            for row in session.scalars(
                select(MacroEvent).where(macro_range(start, end, zone))
            )
        )
    if "unlocks" in types:
        stmt = select(TokenUnlock)
        if watchlist_only:
            from backend.app.db import WatchlistItem

            stmt = stmt.join(WatchlistItem).where(WatchlistItem.active.is_(True))
        floor, ceiling = utc_window(start, end, zone)
        if watchlist_item_id is not None:
            stmt = stmt.where(TokenUnlock.watchlist_item_id == watchlist_item_id)
        from sqlalchemy import and_, or_

        stmt = stmt.where(
            or_(
                and_(
                    TokenUnlock.unlocks_at_utc.is_(None),
                    *date_window(TokenUnlock.unlock_date, start, end),
                ),
                and_(
                    TokenUnlock.unlocks_at_utc >= floor,
                    TokenUnlock.unlocks_at_utc < ceiling,
                ),
            )
        )
        rows.extend(
            {
                "type": "unlocks",
                "date": row.unlocks_at_utc.astimezone(zone).date()
                if row.unlocks_at_utc
                else row.unlock_date,
                "at_utc": row.unlocks_at_utc,
                **fields(row),
            }
            for row in session.scalars(stmt)
        )
    if "protocol" in types:
        from sqlalchemy import case, func

        from backend.app.db import WatchlistItem

        stamp = case(
            (ProtocolEvent.type == "governance_vote", ProtocolEvent.ends_at_utc),
            else_=func.coalesce(ProtocolEvent.starts_at_utc, ProtocolEvent.ends_at_utc),
        )
        floor, ceiling = utc_window(start, end, zone)
        stmt = (
            select(ProtocolEvent, stamp)
            .join(WatchlistItem)
            .where(
                WatchlistItem.active.is_(True),
                stamp >= floor,
                stamp < ceiling,
            )
        )
        if watchlist_item_id is not None:
            stmt = stmt.where(ProtocolEvent.watchlist_item_id == watchlist_item_id)
        rows.extend(
            {
                **fields(row),
                "type": "protocol",
                "event_type": row.type,
                "date": at.astimezone(zone).date(),
                "at_utc": at,
            }
            for row, at in session.execute(stmt)
        )
    if "news" in types:
        from backend.app.db import WatchlistItem

        floor, ceiling = utc_window(start, end, zone)
        linked = (
            select(NewsLink.news_id)
            .join(WatchlistItem)
            .where(
                NewsLink.news_id == NewsItem.id,
                WatchlistItem.active.is_(True),
            )
        )
        if watchlist_item_id is not None:
            linked = linked.where(NewsLink.watchlist_item_id == watchlist_item_id)
        stmt = select(NewsItem).where(
            linked.exists(),
            NewsItem.published_at_utc >= floor,
            NewsItem.published_at_utc < ceiling,
        )
        rows.extend(
            {
                "id": row.id,
                "type": "news",
                "title": row.headline,
                "status": row.category,
                "date": row.published_at_utc.astimezone(zone).date(),
                "at_utc": row.published_at_utc,
                "source_url": row.source_url,
                "source_name": row.source_name,
            }
            for row in session.scalars(stmt)
        )
    rows.sort(
        key=lambda row: (
            row["date"],
            row["at_utc"] is None,
            row["at_utc"],
            row["type"],
            row["id"],
        )
    )
    return rows[offset : offset + limit + 1]


def snapshot_change(session, latest, duration, tolerance):
    unavailable = {
        "status": "insufficient_history",
        "change_pp": None,
        "reference_at_utc": None,
    }
    if latest is None:
        return unavailable
    target = latest.sampled_at_utc - duration
    stmt = select(Snapshot).where(
        Snapshot.outcome_id == latest.outcome_id,
        Snapshot.quote_basis == latest.quote_basis,
    )
    if session.scalar(stmt.where(Snapshot.sampled_at_utc <= target).limit(1)) is None:
        return unavailable
    candidates = session.scalars(
        stmt.where(
            Snapshot.sampled_at_utc.between(target - tolerance, target + tolerance)
        )
    ).all()
    if not candidates:
        return unavailable
    match = min(
        candidates,
        key=lambda row: (abs(row.sampled_at_utc - target), row.sampled_at_utc),
    )
    return {
        "status": "available",
        "change_pp": Decimal(latest.probability_ppm - match.probability_ppm) / 10_000,
        "reference_at_utc": match.sampled_at_utc,
    }


def market_outcomes(session, market, now, seconds):
    outcomes = session.scalars(
        select(Outcome)
        .where(
            Outcome.market_id == market.id,
            Outcome.active.is_(True) if market.status == "open" else True,
        )
        .order_by(Outcome.sort_order, Outcome.id)
    )
    output = []
    for outcome in outcomes:
        latest = session.scalar(
            select(Snapshot)
            .where(Snapshot.outcome_id == outcome.id)
            .order_by(Snapshot.sampled_at_utc.desc())
            .limit(1)
        )
        freshness = "never_collected"
        if latest:
            freshness = (
                "fresh"
                if now - latest.sampled_at_utc
                <= timedelta(seconds=max(60, 2 * seconds))
                else "stale"
            )
        output.append(
            {
                **fields(outcome),
                "latest": fields(latest) if latest else None,
                "freshness": freshness,
                "change_24h": snapshot_change(
                    session,
                    latest,
                    timedelta(days=1),
                    timedelta(minutes=90),
                ),
                "change_7d": snapshot_change(
                    session,
                    latest,
                    timedelta(days=7),
                    timedelta(hours=6),
                ),
            }
        )
    return output
