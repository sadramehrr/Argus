from datetime import timedelta

from sqlalchemy import delete, func, select

from backend.app.adapters.http import SourceError
from backend.app.adapters.polymarket import MIDPOINTS, market_metadata, midpoints
from backend.app.collectors.jobs import DATA_ERRORS, upsert
from backend.app.db import SeedState, now_utc
from backend.app.polymarket_models import FollowedMarket, Market, Outcome, Snapshot


def seed_markets(session, sources):
    if not sources.polymarket_ids or session.get(SeedState, "polymarket_watchlist"):
        return
    existing = set(session.scalars(select(FollowedMarket.gamma_market_id)))
    active_count = session.scalar(
        select(func.count())
        .select_from(FollowedMarket)
        .where(FollowedMarket.active.is_(True))
    )
    for market_id in sorted(sources.polymarket_ids - existing)[
        : max(0, 20 - active_count)
    ]:
        session.add(FollowedMarket(gamma_market_id=market_id))
    session.add(SeedState(name="polymarket_watchlist"))


class PolymarketJobs:
    def __init__(self, sessions, client, sources):
        self.sessions = sessions
        self.client = client
        self.sources = sources

    def selected(self, session):
        return list(
            session.scalars(
                select(FollowedMarket.gamma_market_id)
                .where(FollowedMarket.active.is_(True))
                .order_by(FollowedMarket.gamma_market_id)
                .limit(20)
            )
        )

    def metadata(self):
        with self.sessions() as session:
            selected = self.selected(session)
        if not selected:
            raise SourceError("no_polymarket_selected")
        issue = None
        count = 0
        for market_id in selected:
            try:
                metadata = market_metadata(self.client, market_id)
            except SourceError as error:
                issue = error
                if error.retry_at or error.code in {
                    "transport_error",
                    "http_403",
                    "http_503",
                }:
                    break
                continue
            except DATA_ERRORS:
                issue = SourceError("invalid_provider_payload")
                continue
            fetched = now_utc()
            with self.sessions.begin() as session:
                market = upsert(
                    session,
                    Market,
                    {"gamma_market_id": market_id},
                    {
                        **metadata.fields,
                        "source_name": "polymarket_gamma",
                        "source_record_id": market_id,
                        "fetched_at_utc": fetched,
                        "last_metadata_at_utc": fetched,
                    },
                )
                session.flush()
                outcomes = {
                    (row.asset_id_type, row.asset_id): row
                    for row in session.scalars(
                        select(Outcome).where(Outcome.market_id == market.id)
                    )
                }
                for row in outcomes.values():
                    row.active = False
                for index, (label, asset, kind) in enumerate(metadata.outcomes):
                    row = outcomes.get((kind, asset))
                    if row is None:
                        row = Outcome(
                            market_id=market.id, asset_id=asset, asset_id_type=kind
                        )
                        session.add(row)
                    row.label, row.sort_order, row.active = label, index, True
            count += 1
        if not count and issue:
            raise issue
        return count, count, issue

    def prices(self):
        with self.sessions.begin() as session:
            session.execute(
                delete(Snapshot).where(
                    Snapshot.sampled_at_utc
                    < now_utc() - timedelta(days=self.sources.polymarket_retention_days)
                )
            )
            selected = self.selected(session)
            freshness_floor = now_utc() - timedelta(
                minutes=2 * self.sources.polymarket_metadata_minutes
            )
            outcomes = session.execute(
                select(Outcome.id, Outcome.asset_id, Market.gamma_market_id)
                .join(Market)
                .where(
                    Market.gamma_market_id.in_(selected),
                    Market.status == "open",
                    Market.last_metadata_at_utc >= freshness_floor,
                    Outcome.active.is_(True),
                )
            ).all()
        if not outcomes:
            raise SourceError("no_open_polymarket_outcomes")
        ids = {row.asset_id for row in outcomes}
        prices = midpoints(self.client, ids)
        if not prices:
            raise SourceError("polymarket_no_midpoints")
        sampled = now_utc()
        bucket = sampled.replace(second=0, microsecond=0)
        written = 0
        with self.sessions.begin() as session:
            selected = set(self.selected(session))
            for outcome_id, asset, market_id in outcomes:
                if market_id not in selected or asset not in prices:
                    continue
                upsert(
                    session,
                    Snapshot,
                    {
                        "outcome_id": outcome_id,
                        "sample_bucket_utc": bucket,
                        "quote_basis": "midpoint",
                    },
                    {
                        "sampled_at_utc": sampled,
                        "probability_ppm": prices[asset],
                        "source_name": "polymarket_clob",
                        "source_url": MIDPOINTS,
                        "source_record_id": f"{asset}:{bucket.isoformat()}",
                        "fetched_at_utc": sampled,
                    },
                )
                written += 1
        issue = (
            SourceError("polymarket_missing_midpoints")
            if len(prices) < len(ids)
            else None
        )
        return len(prices), written, issue
