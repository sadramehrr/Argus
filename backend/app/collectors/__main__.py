import argparse
import json
import logging
import os
from contextlib import contextmanager
from datetime import timedelta
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy.orm import sessionmaker

from backend.app.adapters.unlocks import CuratedUnlocks
from backend.app.collector_status import intervals, status_for
from backend.app.collectors.feeds import FeedJobs
from backend.app.collectors.jobs import Jobs
from backend.app.collectors.polymarket import PolymarketJobs, seed_markets
from backend.app.config import Settings, load_sources
from backend.app.db import make_engine, now_utc
from backend.app.seed import seed_watchlist

LOG = logging.getLogger(__name__)


@contextmanager
def worker_lock(path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a+b") as stream:
        try:
            if os.name == "nt":
                import msvcrt

                stream.seek(0)
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl

                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            raise SystemExit("Another collector command is already running.") from error
        yield


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the local market data collectors."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--once",
        nargs="?",
        const="all",
        choices=(
            "all",
            "earnings_calendar",
            "earnings_eps",
            "bls",
            "fed",
            "unlocks",
            "polymarket_metadata",
            "polymarket_prices",
            "news",
            "filings",
            "curated_events",
            "governance",
            "alerts",
        ),
    )
    mode.add_argument("--status", action="store_true")
    mode.add_argument("--seed", action="store_true")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s"
    )
    for logger_name in ("httpx", "httpcore"):
        logging.getLogger(logger_name).setLevel(logging.WARNING)

    settings = Settings()
    sources = load_sources(settings)
    cadence = intervals(sources)
    engine = make_engine(settings.database_url)
    sessions = sessionmaker(engine)
    with httpx.Client(
        timeout=15, headers={"User-Agent": "MarketIntelligenceHub/0.1"}
    ) as client:
        jobs = Jobs(sessions, settings, client, CuratedUnlocks(settings.unlocks_path))
        polymarket = PolymarketJobs(sessions, client, sources)
        feeds = FeedJobs(sessions, client, settings, sources)
        collectors = {
            "polymarket_metadata": polymarket.metadata,
            "polymarket_prices": polymarket.prices,
            "earnings_calendar": jobs.earnings_calendar,
            "earnings_eps": jobs.earnings_eps,
            "bls": partial(jobs.macro, "bls"),
            "fed": partial(jobs.macro, "fed"),
            "unlocks": jobs.import_unlocks,
            "news": feeds.news,
            "filings": feeds.filings,
            "curated_events": feeds.curated,
            "governance": feeds.governance,
            "alerts": feeds.alerts,
        }
        if args.status:
            with sessions() as session:
                print(
                    json.dumps(
                        list(status_for(session, cadence)), default=str, indent=2
                    )
                )
            return 0

        lock = Path("data/collector.lock")
        if engine.dialect.name == "sqlite" and engine.url.database not in (
            None,
            ":memory:",
        ):
            lock = (
                Path(engine.url.database)
                .resolve()
                .with_suffix(Path(engine.url.database).suffix + ".collector.lock")
            )
        with worker_lock(lock):
            with sessions.begin() as session:
                seeded = seed_watchlist(session, settings)
                seed_markets(session, sources)
            LOG.info("watchlist_items_seeded=%s", seeded)
            if args.seed:
                return 0
            if args.once:
                names = collectors if args.once == "all" else (args.once,)
                statuses = [jobs.run(name, collectors[name]) for name in names]
                return int(any(status in {"failed", "partial"} for status in statuses))

            scheduler = BlockingScheduler(
                timezone=ZoneInfo(settings.app_timezone),
                executors={"default": {"type": "threadpool", "max_workers": 1}},
                job_defaults={
                    "max_instances": 1,
                    "coalesce": True,
                    "misfire_grace_time": 900,
                },
            )
            start = now_utc()
            watched = {asset.id for asset in feeds.active_assets().values()}

            def refresh_added_assets():
                nonlocal watched
                assets = list(feeds.active_assets().values())
                current = {asset.id for asset in assets}
                added = [asset for asset in assets if asset.id not in watched]
                watched = current
                if not added:
                    return
                jobs.run("news", feeds.news)
                stock_ids = {asset.id for asset in added if asset.asset_type == "stock"}
                if stock_ids:
                    jobs.run("filings", partial(feeds.filings, stock_ids))
                    if settings.alpha_vantage_api_key.get_secret_value():
                        jobs.run("earnings_calendar", jobs.earnings_calendar)
                if any(asset.asset_type == "crypto" for asset in added):
                    jobs.run("curated_events", feeds.curated)
                    jobs.run("governance", feeds.governance)

            scheduler.add_job(
                refresh_added_assets, "interval", seconds=30, id="watchlist_refresh"
            )
            for index, (name, collect) in enumerate(collectors.items()):
                scheduler.add_job(
                    jobs.run,
                    "interval",
                    args=(name, collect),
                    seconds=cadence[name],
                    jitter=2 if name == "polymarket_metadata" else None,
                    id=name,
                    next_run_time=start + timedelta(milliseconds=index),
                )
            try:
                scheduler.start()
            except (KeyboardInterrupt, SystemExit):
                if scheduler.running:
                    scheduler.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
