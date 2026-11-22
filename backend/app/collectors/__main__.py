import argparse
import json
import logging
import os
from contextlib import contextmanager
from functools import partial
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from apscheduler.schedulers.blocking import BlockingScheduler
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from backend.app.adapters.unlocks import CuratedUnlocks
from backend.app.collectors.jobs import Jobs
from backend.app.config import Settings, Sources, load_yaml
from backend.app.db import CollectorRun, make_engine, now_utc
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


def status_for(session, names):
    for name, (_, hours) in names.items():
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
            if age > hours * 3600:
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the local Phase 1 collectors.")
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
    sources = (
        Sources.model_validate(load_yaml(settings.sources_path))
        if (settings.sources_path.is_file())
        else Sources()
    )
    engine = make_engine(settings.database_url)
    sessions = sessionmaker(engine)
    with httpx.Client(
        timeout=15, headers={"User-Agent": "MarketIntelligenceHub/0.1"}
    ) as client:
        jobs = Jobs(sessions, settings, client, CuratedUnlocks(settings.unlocks_path))
        collectors = {
            "earnings_calendar": (
                jobs.earnings_calendar,
                sources.earnings_calendar_hours,
            ),
            "earnings_eps": (jobs.earnings_eps, sources.earnings_eps_hours),
            "bls": (partial(jobs.macro, "bls"), sources.bls_hours),
            "fed": (partial(jobs.macro, "fed"), sources.fed_hours),
            "unlocks": (jobs.import_unlocks, sources.unlocks_hours),
        }
        if args.status:
            with sessions() as session:
                print(
                    json.dumps(
                        list(status_for(session, collectors)), default=str, indent=2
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
            LOG.info("watchlist_items_seeded=%s", seeded)
            if args.seed:
                return 0
            if args.once:
                names = collectors if args.once == "all" else (args.once,)
                statuses = [jobs.run(name, collectors[name][0]) for name in names]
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
            for name, (collect, hours) in collectors.items():
                scheduler.add_job(
                    jobs.run,
                    "interval",
                    args=(name, collect),
                    hours=hours,
                    id=name,
                    next_run_time=start,
                )
            try:
                scheduler.start()
            except (KeyboardInterrupt, SystemExit):
                if scheduler.running:
                    scheduler.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
