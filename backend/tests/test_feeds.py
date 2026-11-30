import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from alembic.config import Config
from defusedxml.common import DTDForbidden
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from alembic import command
from backend.app.adapters.crypto_networks import CachedFeed
from backend.app.adapters.curated_events import CuratedEvents
from backend.app.adapters.etfs import EtfFeed
from backend.app.adapters.feeds import parse_feed
from backend.app.adapters.taiwan import heatmap_records
from backend.app.collectors.feeds import FeedJobs
from backend.app.collectors.jobs import Jobs
from backend.app.config import Settings, Sources
from backend.app.db import WatchlistItem, make_engine
from backend.app.feed_models import Alert, NewsItem, NewsLink
from backend.app.main import create_app
from backend.app.seed import seed_watchlist

CLOCK = datetime(2026, 11, 22, 12, tzinfo=UTC)
RSS = b"""<rss version="2.0"><channel>
  <item><guid>one</guid><title>AAPL and ether update</title>
   <link>https://example.org/news/one?utm_source=mail</link>
   <description>&lt;strong&gt;A short note&lt;/strong&gt;</description>
   <pubDate>Sun, 22 Nov 2026 09:00:00 -0500</pubDate></item>
  <item><guid>two</guid><title>Unrelated regulatory release</title>
   <link>https://example.org/news/two</link></item>
</channel></rss>"""
ATOM = b"""<feed xmlns="http://www.w3.org/2005/Atom"><entry><id>dup</id>
  <title>Ethereum update</title><link href="https://example.org/news/one"/>
  <updated>2026-11-22T15:00:00Z</updated></entry></feed>"""


@pytest.fixture
def feeds_db(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'feeds.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    config = Config("alembic.ini")
    command.upgrade(config, "0002")
    engine = make_engine(url)
    settings = Settings(
        _env_file=None,
        database_url=url,
        watchlist_path=Path("watchlist.example.yaml"),
        curated_events_path=tmp_path / "events.yaml",
        sources_path=tmp_path / "sources.yaml",
    )
    sessions = sessionmaker(engine)
    with sessions.begin() as session:
        assert seed_watchlist(session, settings) == 3
        ethereum = session.scalar(
            select(WatchlistItem).filter_by(canonical_id="ethereum")
        )
        ethereum.aliases_json = ["ether"]
    command.upgrade(config, "head")
    command.check(config)
    monkeypatch.setattr("backend.app.collectors.feeds.now_utc", lambda: CLOCK)
    monkeypatch.setattr("backend.app.main.now_utc", lambda: CLOCK)
    try:
        yield settings, sessions
    finally:
        engine.dispose()


def test_feed_parsing_balanced_dates_and_xml_guard():
    record = parse_feed(RSS, "https://example.org/feed")[0]
    assert record.published_at == CLOCK.replace(hour=14)
    assert record.excerpt == "A short note"
    assert record.url == "https://example.org/news/one"
    assert parse_feed(ATOM, "https://example.org/feed")[0].published_at is None
    with pytest.raises(DTDForbidden):
        parse_feed(
            b'<!DOCTYPE rss><rss version="2.0"><channel/></rss>', "https://example.org/"
        )


def test_etf_asset_breakdown_preserves_reported_zero_and_omits_missing_flows():
    feeds = EtfFeed()
    data = {"btc": 125, "eth": -25, "sol": 0, "hype": None}

    def fixture(value):
        return CachedFeed(
            lambda _: {"points": [{"date": "2026-11-27", "total": value}]}, 60
        )

    feeds.flow_history = {asset: fixture(value) for asset, value in data.items()}
    assert feeds.flow_by_asset(None) == {
        "points": [
            {
                "date": "2026-11-27",
                "total": 100,
                "funds": {"btc": 125, "eth": -25, "sol": 0},
            }
        ],
        "tickers": ["btc", "eth", "sol"],
        "stale": False,
    }


def test_feeds_dedupe_match_and_reuse_validators(feeds_db):
    settings, sessions = feeds_db
    sources = Sources(
        feeds=[
            {"id": "rss", "category": "stock", "url": "https://example.org/rss"},
            {"id": "atom", "category": "crypto", "url": "https://example.org/atom"},
        ]
    )
    history = []

    def respond(request):
        history.append((request.url.path, request.headers.get("if-none-match")))
        if request.headers.get("if-none-match"):
            return httpx.Response(304)
        return httpx.Response(
            200,
            headers={"ETag": "example"},
            content=RSS if request.url.path == "/rss" else ATOM,
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        worker = FeedJobs(sessions, client, settings, sources)
        runner = Jobs(sessions, settings, client, None)
        assert runner.run("news", worker.news) == "success"
        assert worker.news() == (0, 0, None)
        assert history == [
            ("/rss", None),
            ("/atom", None),
            ("/rss", "example"),
            ("/atom", "example"),
        ]
    with sessions() as session:
        item = session.scalars(select(NewsItem)).one()
        assert item.headline == "AAPL and ether update"
        assert item.match_confidence == "exact"
        assert len(session.scalars(select(NewsLink)).all()) == 2

    with TestClient(
        create_app(settings), base_url="http://localhost", client=("127.0.0.1", 1234)
    ) as api:
        assert api.get("/api/v1/news").json()["items"][0]["headline"] == item.headline
        assert (
            api.get("/api/v1/news", params={"category": "crypto"}).json()["items"] == []
        )


def test_decrypt_collects_crypto_headlines_without_needing_an_asset_match(feeds_db):
    settings, sessions = feeds_db
    feed = next(feed for feed in Sources().feeds if feed.id == "decrypt")
    rss = b"""<rss version="2.0"><channel>
      <item><title>Bank moves to stablecoins</title><category>Business</category>
        <link>https://decrypt.co/1/bank-update</link></item>
      <item><title>A treasury reserve update</title><category>Coins</category>
        <link>https://decrypt.co/2/reserve-update</link></item>
      <item><title>New laptop arrives</title><category>Technology</category>
        <link>https://decrypt.co/3/new-laptop</link></item>
    </channel></rss>"""

    def respond(request):
        assert str(request.url) == "https://decrypt.co/feed"
        return httpx.Response(200, content=rss)

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        worker = FeedJobs(sessions, client, settings, Sources(feeds=[feed]))
        assert worker.news() == (3, 2, None)
    with sessions() as session:
        rows = list(session.scalars(select(NewsItem).order_by(NewsItem.id)))
        assert [row.headline for row in rows] == [
            "Bank moves to stablecoins",
            "A treasury reserve update",
        ]
        assert all(row.general_market and row.category == "crypto" for row in rows)
        assert all(
            row.source_name == "decrypt"
            and row.source_url.startswith("https://decrypt.co/")
            for row in rows
        )


def test_governance_curated_events_and_deduped_alerts(feeds_db):
    settings, sessions = feeds_db
    sources = Sources(snapshot_spaces={"example.eth": "crypto:ethereum"})
    publish = CLOCK - timedelta(hours=2)
    upgrade = CLOCK + timedelta(hours=3)
    deadline = CLOCK + timedelta(hours=5)
    incident = {
        "id": "incident-1",
        "asset_key": "crypto:ethereum",
        "title": "Review pending",
        "source_url": "https://example.org/disclosure",
        "published_at": publish.isoformat(),
    }
    upgrade_row = {
        "id": "upgrade-1",
        "asset_key": "crypto:ethereum",
        "title": "Network upgrade",
        "source_url": "https://example.org/upgrade",
        "status": "scheduled",
        "starts_at": upgrade.isoformat(),
    }

    def write_curated():
        settings.curated_events_path.write_text(
            json.dumps({"incidents": [incident], "upgrades": [upgrade_row]}),
            encoding="utf-8",
        )

    def respond(request):
        payload = json.loads(request.content)
        assert payload["variables"]["spaces"] == ["example.eth"]
        assert payload["variables"]["floor"] == int(
            (CLOCK - timedelta(days=30)).timestamp()
        )
        return httpx.Response(
            200,
            json={
                "data": {
                    "proposals": [
                        {
                            "id": "proposal-1",
                            "title": "A governance vote",
                            "space": {"id": "example.eth"},
                            "state": "active",
                            "start": int(publish.timestamp()),
                            "end": int(deadline.timestamp()),
                            "created": int(publish.timestamp()),
                        }
                    ]
                }
            },
        )

    write_curated()
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        worker = FeedJobs(sessions, client, settings, sources)
        assert worker.curated() == (2, 2, None)
        assert worker.governance() == (1, 1, None)
        assert worker.alerts() == (3, 3, None)
        assert worker.alerts() == (3, 3, None)
        with TestClient(
            create_app(settings),
            base_url="http://localhost",
            client=("127.0.0.1", 1234),
        ) as api:
            response = api.get(
                "/api/v1/calendar",
                params={
                    "types": "protocol",
                    "start": "2026-11-22",
                    "end": "2026-11-22",
                },
            )
            assert response.status_code == 200
            assert [row["event_type"] for row in response.json()["items"]] == [
                "upgrade",
                "governance_vote",
            ]
            assert (
                api.get("/api/v1/protocol-events").json()["items"][0]["proposal_id"]
                == "proposal-1"
            )
            assert (
                api.get("/api/v1/security-incidents").json()["items"][0][
                    "incident_status"
                ]
                == "reported"
            )
            alerts = api.get("/api/v1/alerts").json()["items"]
            assert len(alerts) == 3
            target = next(
                row["id"] for row in alerts if row["alert_type"] == "security"
            )
            assert (
                api.patch(
                    f"/api/v1/alerts/{target}", json={"status": "dismissed"}
                ).status_code
                == 200
            )
            assert len(api.get("/api/v1/alerts").json()["items"]) == 2
            incident.update(
                status="confirmed",
                primary_confirmation_url="https://example.org/confirmation",
            )
            write_curated()
            worker.curated()
            worker.alerts()
            assert (
                api.get("/api/v1/security-incidents").json()["items"][0][
                    "incident_status"
                ]
                == "confirmed"
            )
            dismissed = api.get(
                "/api/v1/alerts", params={"status": "dismissed"}
            ).json()["items"]
            assert dismissed[0]["title"].startswith("Confirmed incident")
            assert (
                api.patch(
                    f"/api/v1/alerts/{target}",
                    json={"status": "new"},
                    headers={"Origin": "https://example.org"},
                ).status_code
                == 403
            )
    with sessions() as session:
        assert len(session.scalars(select(Alert)).all()) == 3


def test_confirmation_requires_primary_evidence():
    with pytest.raises(ValueError, match="primary confirmation"):
        CuratedEvents.model_validate(
            {
                "incidents": [
                    {
                        "id": "1",
                        "asset_key": "crypto:ethereum",
                        "title": "Incident",
                        "source_url": "https://example.org/report",
                        "status": "confirmed",
                    }
                ]
            }
        )


def test_new_stock_filing_is_linked_to_its_calendar(feeds_db, monkeypatch):
    settings, sessions = feeds_db
    published = CLOCK.replace(hour=9)
    monkeypatch.setattr("backend.app.adapters.edgar.sleep", lambda _: None)

    def respond(request):
        if request.url.path == "/files/company_tickers_exchange.json":
            return httpx.Response(
                200, json={"fields": ["cik", "ticker"], "data": [[1045810, "NVDA"]]}
            )
        assert request.url.path == "/submissions/CIK0001045810.json"
        return httpx.Response(
            200,
            json={
                "filings": {
                    "recent": {
                        "form": ["8-K"],
                        "acceptanceDateTime": [published.isoformat()],
                        "accessionNumber": ["0001045810-26-000001"],
                        "primaryDocument": ["filing.htm"],
                    }
                }
            },
        )

    with sessions() as session:
        asset_id = session.scalar(select(WatchlistItem.id).filter_by(symbol="NVDA"))
    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        worker = FeedJobs(sessions, client, settings, Sources())
        assert worker.filings({asset_id}) == (1, 1, None)
        assert worker.filings({asset_id}) == (1, 1, None)

    with TestClient(
        create_app(settings), base_url="http://localhost", client=("127.0.0.1", 1234)
    ) as api:
        filters = {
            "types": "news",
            "watchlist_item_id": asset_id,
            "start": "2026-11-22",
            "end": "2026-11-22",
        }
        rows = api.get("/api/v1/calendar", params=filters).json()["items"]
        assert [row["title"] for row in rows] == ["NVDA filed Form 8-K"]
        assert api.delete(f"/api/v1/watchlist/{asset_id}").status_code == 204
        assert api.get("/api/v1/calendar", params=filters).json()["items"] == []


def test_taiwan_heatmap_uses_latest_session_and_previous_close():
    base = {
        "Date": "1151120",
        "Code": "2330",
        "Name": "TSMC",
        "TradeValue": "123000",
        "ClosingPrice": "105",
        "Change": "5",
    }
    result = heatmap_records(
        [
            {**base, "Date": "1151119", "Code": "2317"},
            {**base, "Code": "0050"},
            base,
        ]
    )
    assert result == {
        "date": "2026-11-20",
        "items": [
            {"symbol": "2330", "name": "TSMC", "close": 105.0, "change_pct": 5.0}
        ],
    }
