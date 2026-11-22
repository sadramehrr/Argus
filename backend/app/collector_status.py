from sqlalchemy import select

from backend.app.db import CollectorRun, now_utc


def intervals(sources):
    return {
        "earnings_calendar": sources.earnings_calendar_hours * 3600,
        "earnings_eps": sources.earnings_eps_hours * 3600,
        "bls": sources.bls_hours * 3600,
        "fed": sources.fed_hours * 3600,
        "unlocks": sources.unlocks_hours * 3600,
        "polymarket_metadata": sources.polymarket_metadata_minutes * 60,
        "polymarket_prices": sources.polymarket_sample_seconds,
        "news": sources.feed_minutes * 60,
        "filings": sources.feed_minutes * 60,
        "curated_events": sources.feed_minutes * 60,
        "governance": sources.feed_minutes * 60,
        "alerts": sources.feed_minutes * 60,
    }


def status_for(session, names):
    for name, seconds in names.items():
        run = session.scalar(
            select(CollectorRun)
            .where(
                CollectorRun.collector_name == name,
            )
            .order_by(CollectorRun.started_at_utc.desc(), CollectorRun.id.desc())
            .limit(1)
        )
        if run is None:
            yield {"job": name, "freshness": "never_collected"}
            continue
        freshness = run.freshness
        if freshness == "fresh":
            age = (now_utc() - run.last_success_at_utc).total_seconds()
            if age > seconds:
                freshness = "stale"
        yield {
            "job": name,
            "status": run.status,
            "freshness": freshness,
            "last_success_at_utc": run.last_success_at_utc,
            "error": run.error_summary,
            "retry_at_utc": run.rate_limit_until_utc,
            "records_fetched": run.records_fetched,
            "records_upserted": run.records_upserted,
        }
