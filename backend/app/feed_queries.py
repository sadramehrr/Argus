from sqlalchemy import func, or_, select

from backend.app.db import WatchlistItem
from backend.app.feed_models import Alert, NewsItem, NewsLink, SecurityIncident
from backend.app.queries import utc_window


def when_between(stmt, column, dates, zone):
    floor, ceiling = utc_window(*dates, zone)
    if floor is not None:
        stmt = stmt.where(column >= floor)
    if ceiling is not None:
        stmt = stmt.where(column < ceiling)
    return stmt


def news_query(dates, zone, category=None):
    active_match = (
        select(NewsLink.news_id)
        .join(WatchlistItem)
        .where(
            NewsLink.news_id == NewsItem.id,
            WatchlistItem.active.is_(True),
        )
        .exists()
    )
    stmt = select(NewsItem).where(or_(active_match, NewsItem.general_market.is_(True)))
    if category is not None:
        stmt = stmt.where(NewsItem.category == category)
    return when_between(stmt, NewsItem.published_at_utc, dates, zone).order_by(
        NewsItem.published_at_utc.desc().nulls_last(), NewsItem.id.desc()
    )


def security_query(dates, zone, status=None):
    stamp = func.coalesce(
        SecurityIncident.occurred_at_utc,
        SecurityIncident.discovered_at_utc,
        SecurityIncident.source_published_at_utc,
    )
    stmt = (
        select(SecurityIncident)
        .join(WatchlistItem)
        .where(WatchlistItem.active.is_(True))
    )
    if status:
        stmt = stmt.where(SecurityIncident.incident_status == status)
    return when_between(stmt, stamp, dates, zone).order_by(
        stamp.desc().nulls_last(), SecurityIncident.id.desc()
    )


def alerts_query(dates, zone, status=None):
    stmt = select(Alert).join(WatchlistItem).where(WatchlistItem.active.is_(True))
    stmt = stmt.where(Alert.status == status if status else Alert.status != "dismissed")
    return when_between(stmt, Alert.created_at_utc, dates, zone).order_by(
        Alert.created_at_utc.desc(), Alert.id.desc()
    )
