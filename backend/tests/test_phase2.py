import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from alembic import command
from backend.app.adapters.polymarket import (
    finance_events,
    price_history,
    search_markets,
)
from backend.app.collectors.polymarket import PolymarketJobs
from backend.app.config import Settings, Sources
from backend.app.db import MacroEvent, make_engine
from backend.app.main import create_app
from backend.app.polymarket_models import Outcome, Snapshot

BASE = "/api/v1/polymarket"
CLOCK = datetime(2026, 11, 22, 12, tzinfo=UTC)


@pytest.fixture
def phase2(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'phase2.db').as_posix()}"
    monkeypatch.setenv("DATABASE_URL", url)
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "0001")
    engine = make_engine(url)
    with Session(engine) as session, session.begin():
        session.add(
            MacroEvent(
                source_name="bls",
                source_url="https://example.org",
                source_record_id="ics-id",
                fetched_at_utc=CLOCK,
                title="Release",
                event_code="CPI",
                status="scheduled",
                start_at_utc=CLOCK.replace(hour=23, minute=30),
                time_precision="instant",
            )
        )
    command.upgrade(cfg, "head")
    command.check(cfg)
    settings = Settings(
        _env_file=None, database_url=url, sources_path=tmp_path / "missing.yaml"
    )
    monkeypatch.setattr("backend.app.collectors.polymarket.now_utc", lambda: CLOCK)
    monkeypatch.setattr("backend.app.main.now_utc", lambda: CLOCK)
    try:
        with TestClient(
            create_app(settings),
            base_url="http://localhost",
            client=("127.0.0.1", 1234),
        ) as client:
            yield client, sessionmaker(engine)
    finally:
        engine.dispose()


def payload(market_id, version):
    return {
        "id": market_id,
        "question": f"Question {market_id}?",
        "slug": f"question-{market_id}",
        "version": version,
        "active": True,
        "closed": False,
        "outcomes": '["Yes","No"]',
        "clobTokenIds": '["111","222"]' if version == "v1" else None,
        "positionIds": ["333", "444"] if version == "v2" else None,
        "volume24hr": 100,
    }


def test_watchlist_collect_remove_preserve_and_reactivate(phase2):
    client, sessions = phase2
    midpoint_requests = []
    markets_requested = []

    def respond(request):
        if request.url.host == "gamma-api.polymarket.com":
            market_id = request.url.params["id"]
            markets_requested.append(market_id)
            return httpx.Response(
                200, json=[payload(market_id, "v1" if market_id == "10" else "v2")]
            )
        assert request.url.path == "/midpoints"
        assert "authorization" not in request.headers
        requested = {row["token_id"] for row in json.loads(request.content)}
        midpoint_requests.append(requested)
        return httpx.Response(200, json={item: "0.625" for item in requested})

    for gamma_id in ("10", "11"):
        response = client.post(f"{BASE}/watchlist", json={"gamma_market_id": gamma_id})
        assert response.status_code == 200
        assert response.json()["status"] == "pending_metadata"
    with httpx.Client(transport=httpx.MockTransport(respond)) as transport:
        jobs = PolymarketJobs(sessions, transport, Sources())
        assert jobs.metadata() == (2, 2, None)
        assert jobs.prices() == (4, 4, None)
        assert jobs.prices() == (4, 4, None)
        listed = client.get(f"{BASE}/markets", params={"limit": 1}).json()
        assert listed["next_offset"] == 1
        yes = listed["items"][0]["outcomes"][0]
        assert yes["latest"]["probability_ppm"] == 625_000
        assert yes["change_24h"]["status"] == "insufficient_history"
        assert yes["change_7d"]["change_pp"] is None

        assert client.delete(f"{BASE}/watchlist/10").status_code == 204
        assert jobs.metadata() == (1, 1, None)
        assert jobs.prices() == (2, 2, None)
        assert markets_requested == ["10", "11", "11"]
        assert midpoint_requests == [
            {"111", "222", "333", "444"},
            {"111", "222", "333", "444"},
            {"333", "444"},
        ]
        assert [
            item["gamma_market_id"]
            for item in client.get(f"{BASE}/markets").json()["items"]
        ] == [
            "11",
        ]
        assert len(client.get(f"{BASE}/markets/10/history").json()["items"]) == 2
        assert client.post(f"{BASE}/watchlist", json={"gamma_market_id": "10"}).json()[
            "active"
        ]
    with sessions() as session:
        assert session.scalar(select(func.count()).select_from(Snapshot)) == 4
        assert set(session.scalars(select(Outcome.asset_id_type))) == {
            "clob_token_id",
            "position_id",
        }


def test_snapshot_deltas_tolerance_and_basis(phase2):
    client, sessions = phase2
    client.post(f"{BASE}/watchlist", json={"gamma_market_id": "10"})

    def respond(request):
        if request.method == "GET":
            return httpx.Response(200, json=[payload("10", "v1")])
        return httpx.Response(200, json={"111": "0.6"})

    with httpx.Client(transport=httpx.MockTransport(respond)) as transport:
        jobs = PolymarketJobs(sessions, transport, Sources())
        jobs.metadata()
        assert jobs.prices()[2].code == "polymarket_missing_midpoints"

    with sessions.begin() as session:
        outcome = session.scalar(select(Outcome).filter_by(asset_id="111"))
        for hours, price, basis in (
            (25, 450_000, "midpoint"),
            (23, 500_000, "midpoint"),
            (168, 300_000, "last_trade"),
            (180, 250_000, "midpoint"),
        ):
            at = CLOCK - timedelta(hours=hours)
            session.add(
                Snapshot(
                    outcome_id=outcome.id,
                    sampled_at_utc=at,
                    sample_bucket_utc=at,
                    probability_ppm=price,
                    quote_basis=basis,
                    source_name="fixture",
                    source_url="https://example.org",
                    source_record_id=f"{hours}:{basis}",
                    fetched_at_utc=at,
                )
            )

    outcomes = client.get(f"{BASE}/markets").json()["items"][0]["outcomes"]
    yes = next(item for item in outcomes if item["asset_id"] == "111")
    assert yes["change_24h"]["change_pp"] == 15
    assert yes["change_7d"]["status"] == "insufficient_history"
    chart = client.get(
        f"{BASE}/markets/10/history",
        params={"outcome_id": yes["id"], "range": "24h", "chart_points": 2},
    ).json()
    assert [sample["probability_ppm"] for sample in chart["items"]] == [
        500_000,
        600_000,
    ]
    assert (
        client.get(f"{BASE}/markets/10/history", params={"chart_points": 2}).status_code
        == 422
    )


def test_local_api_health_and_calendar_timezone(phase2):
    client, _ = phase2
    assert client.get("/health/live").json() == {"status": "ok"}
    assert client.get("/health/ready").json()["status"] == "degraded"
    assert (
        client.get(f"{BASE}/markets", headers={"Host": "example.org"}).status_code
        == 400
    )
    assert (
        client.post(
            f"{BASE}/watchlist",
            json={"gamma_market_id": "10"},
            headers={"Origin": "https://example.org"},
        ).status_code
        == 403
    )
    assert (
        client.post(
            f"{BASE}/watchlist", json={"gamma_market_id": "../test"}
        ).status_code
        == 422
    )
    params = {
        "start": "2026-11-23",
        "end": "2026-11-23",
        "types": "macro",
        "watchlist_only": True,
    }
    assert (
        client.get("/api/v1/calendar", params=params).json()["items"][0][
            "source_record_id"
        ]
        == "ics-id"
    )
    del params["types"]
    assert client.get("/api/v1/calendar", params=params).json()["items"] == []
    assert client.get("/api/v1/news").json()["coverage"] == "not_collected"


def test_selection_limit_and_idempotency(phase2):
    client, _ = phase2
    for number in range(1, 21):
        assert (
            client.post(
                f"{BASE}/watchlist", json={"gamma_market_id": str(number)}
            ).status_code
            == 200
        )
    assert (
        client.post(f"{BASE}/watchlist", json={"gamma_market_id": "20"}).status_code
        == 200
    )
    assert (
        client.post(f"{BASE}/watchlist", json={"gamma_market_id": "21"}).status_code
        == 409
    )
    assert client.delete(f"{BASE}/watchlist/20").status_code == 204
    assert (
        client.post(f"{BASE}/watchlist", json={"gamma_market_id": "21"}).status_code
        == 200
    )


def test_monthly_prices_use_polymarkets_named_interval():
    now = int(datetime.now(UTC).timestamp())
    rows = [{"t": now - 86400 * 28, "p": 0.2}, {"t": now - 86400, "p": 0.7}]

    def respond(request):
        assert request.method == "GET"
        assert request.url.host == "data-api.polymarket.com"
        assert request.url.path == "/v2/prices-history"
        assert request.url.params["token_id"] == "123"
        assert request.url.params["interval"] == "1m"
        assert request.url.params["bucket_seconds"] == "1800"
        second = request.url.params.get("cursor") == "next"
        point = rows[1 if second else 0]
        return httpx.Response(
            200,
            json={
                "data": [{"timestamp": point["t"], "price": point["p"]}],
                "pagination": {"next_cursor": None if second else "next"},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert price_history(client, ["123"], "1m") == {
            "series": {"123": rows},
            "partial": False,
        }


def test_public_search_returns_nested_open_market_ids():
    active = {"id": "123", "question": "A market?", "active": True}
    closed = {"id": "124", "question": "Closed?", "closed": True}
    expired = {
        "id": "125",
        "question": "Expired?",
        "active": True,
        "endDate": "2000-01-01T10:00:00Z",
    }

    def respond(request):
        assert request.url.path == "/public-search"
        assert request.url.params["q"] == "a market"
        assert request.url.params["page"] == "2"
        assert request.url.params["events_status"] == "active"
        return httpx.Response(
            200,
            json={
                "events": [
                    {
                        "id": "50",
                        "title": "Event",
                        "markets": [active, closed, expired, active],
                    }
                ],
                "pagination": {"hasMore": True},
            },
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        assert search_markets(client, "a market", 2) == {
            "items": [
                {
                    "gamma_market_id": "123",
                    "question": "A market?",
                    "event_title": "Event",
                    "end_at_utc": None,
                }
            ],
            "has_more": True,
        }


def test_catalog_excludes_past_deadlines_even_when_markets_accept_orders():
    expired = {"id": "125", "question": "Expired?", "acceptingOrders": True}
    future = {"id": "126", "question": "Upcoming?", "endDate": "2099-01-01T10:00:00Z"}

    def respond(request):
        assert request.url.params["tag_slug"] == "earnings"
        return httpx.Response(
            200,
            json=[
                {"id": "1", "endDate": "2000-01-01T10:00:00Z", "markets": [expired]},
                {
                    "id": "2",
                    "endDate": future["endDate"],
                    "markets": [
                        {**expired, "endDate": "2000-01-01T10:00:00Z"},
                        future,
                    ],
                },
            ],
        )

    with httpx.Client(transport=httpx.MockTransport(respond)) as client:
        events = finance_events(client, "earnings")["items"]
    assert [event["id"] for event in events] == ["2"]
    assert [market["id"] for market in events[0]["markets"]] == ["126"]


def test_dashboard_api_origin_and_filters(phase2):
    client, _ = phase2
    allowed = {"Origin": "http://127.0.0.1:3000"}
    selection = client.post(
        f"{BASE}/watchlist", json={"gamma_market_id": "123"}, headers=allowed
    )
    assert selection.status_code == 200
    assert selection.headers["Access-Control-Allow-Origin"] == allowed["Origin"]
    assert client.get(f"{BASE}/search", params={"q": "  x  "}).status_code == 422
    params = {
        "start": "2026-11-23",
        "end": "2026-11-23",
        "types": "macro",
        "watchlist_item_id": 1,
    }
    assert client.get("/api/v1/calendar", params=params).json()["items"] == []


def test_symbol_lookup_and_tradingview_import_use_canonical_ids(phase2, monkeypatch):
    from backend.app.adapters.assets import stock

    client, _ = phase2
    monkeypatch.setattr(
        "backend.app.adapters.assets.AssetDirectory.stocks",
        lambda self, http: ([stock("NASDAQ", "NVDA", "NVIDIA")], True),
    )
    pairs = [
        {
            "asset_type": "crypto",
            "symbol": "ETH",
            "canonical_id": "ethereum",
            "name": "Ethereum",
            "exchange": exchange,
            "tradingview_symbol": f"{exchange}:ETHUSD",
            "pair": "ETH/USD",
        }
        for exchange in ("COINBASE", "KRAKEN")
    ]
    monkeypatch.setattr(
        "backend.app.adapters.assets.AssetDirectory.pairs",
        lambda self, http: (pairs, ["COINBASE", "KRAKEN"]),
    )
    results = client.get("/api/v1/assets/search", params={"q": "nvidia"}).json()
    assert results["items"][0]["canonical_id"] == "NASDAQ:NVDA"
    imported = client.post(
        "/api/v1/watchlist/tradingview-import",
        json={
            "symbols": ["NASDAQ:NVDA", "BITSTAMP:ETHUSD", "UNKNOWN:XYZ"],
        },
    ).json()
    assert imported == {
        "imported": ["NASDAQ:NVDA", "BITSTAMP:ETHUSD"],
        "unresolved": ["UNKNOWN:XYZ"],
    }
    assert {
        row["canonical_id"] for row in client.get("/api/v1/watchlist").json()["items"]
    } == {
        "NASDAQ:NVDA",
        "ethereum",
    }
    suggestions = client.get("/api/v1/assets/search", params={"q": "eth/us"}).json()[
        "items"
    ]
    assert [item["tradingview_symbol"] for item in suggestions] == [
        "COINBASE:ETHUSD",
        "KRAKEN:ETHUSD",
    ]
    changed = client.post("/api/v1/watchlist", json=suggestions[1]).json()
    assert changed["canonical_id"] == "ethereum"
    assert changed["tradingview_symbol"] == "KRAKEN:ETHUSD"
    assert len(client.get("/api/v1/watchlist").json()["items"]) == 2


def test_chart_layout_survives_api_restart_and_stays_with_symbol(phase2):
    client, _ = phase2
    path = "/api/v1/charts/layout"
    symbol = {"symbol": "BITSTAMP:BTCUSD"}
    layout = {
        "style": "line",
        "scale": "log",
        "indicators": ["ema50"],
        "visible_range": {"start": "2026-11-18", "end": "2026-11-23"},
        "annotations": [
            {
                "id": "level-1",
                "tool": "level",
                "start": {"day": "2026-11-23", "price": 62000},
                "end": None,
            }
        ],
    }
    saved = client.patch(path, params=symbol, json=layout)
    assert saved.status_code == 200
    with TestClient(
        create_app(client.app.state.settings),
        base_url="http://localhost",
        client=("127.0.0.1", 1234),
    ) as restarted:
        assert restarted.get(path, params=symbol).json() == layout
        assert restarted.get(path, params={"symbol": "BITSTAMP:ETHUSD"}).json() is None

    layout["annotations"][0]["tool"] = "trend"
    assert client.patch(path, params=symbol, json=layout).status_code == 422
