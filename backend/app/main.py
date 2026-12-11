from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, date, timedelta
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field, StringConstraints
from sqlalchemy import func, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend.app.adapters.assets import (
    AssetDirectory,
    asset_results,
    chart_symbol,
    crypto,
    tradingview_entries,
)
from backend.app.adapters.chart_history import ChartHistory, watch_quote
from backend.app.adapters.coinmarketcap import CryptoHeatmap, CryptoRankings
from backend.app.adapters.crypto_networks import (
    CachedFeed,
    current_network_metrics,
    network_metrics,
    network_releases,
)
from backend.app.adapters.etfs import EtfFeed
from backend.app.adapters.http import SourceError
from backend.app.adapters.liquidations import Liquidations
from backend.app.adapters.polymarket import (
    discover_markets,
    finance_events,
    market_preview,
    price_history,
    search_markets,
)
from backend.app.adapters.sentiment import fear_and_greed, sentiment_is_old
from backend.app.adapters.taiwan import TaiwanHeatmap
from backend.app.adapters.upcoming import UpcomingCalendar
from backend.app.chart_layouts import SavedChartLayout
from backend.app.collector_status import intervals, status_for
from backend.app.collectors.jobs import reserve_alpha_request
from backend.app.config import MarketId, Settings, WatchItem, load_sources
from backend.app.db import (
    ChartLayout,
    EarningsEvent,
    EarningsResult,
    MacroEvent,
    TokenUnlock,
    WatchlistItem,
    make_engine,
    now_utc,
)
from backend.app.feed_models import Alert, NewsItem, ProtocolEvent
from backend.app.feed_queries import (
    alerts_query,
    news_query,
    security_query,
    when_between,
)
from backend.app.polymarket_models import FollowedMarket, Market, Outcome, Snapshot
from backend.app.queries import (
    calendar,
    date_window,
    fields,
    macro_range,
    market_outcomes,
    utc_window,
)

api = APIRouter(prefix="/api/v1")
health = APIRouter()
LOCAL_HOSTS = ["localhost", "127.0.0.1", "[::1]"]


@dataclass
class Page:
    limit: Annotated[int, Query(ge=1, le=500)] = 50
    offset: Annotated[int, Query(ge=0, le=100_000)] = 0

    def envelope(self, rows, **extra):
        return {
            "items": rows[: self.limit],
            "limit": self.limit,
            "offset": self.offset,
            "next_offset": self.offset + self.limit if len(rows) > self.limit else None,
            **extra,
        }

    def read(self, session, stmt):
        return self.envelope(
            [
                fields(row)
                for row in session.scalars(
                    stmt.offset(self.offset).limit(self.limit + 1)
                )
            ]
        )


@dataclass
class Dates:
    start: date | None = None
    end: date | None = None

    def checked(self):
        if self.start and self.end and self.start > self.end:
            raise HTTPException(422, "start must be on or before end")
        if self.end == date.max:
            raise HTTPException(422, "end date is out of range")
        return self.start, self.end


def database(request: Request):
    with Session(request.app.state.engine) as session:
        yield session


DB = Annotated[Session, Depends(database)]
Paging = Annotated[Page, Depends()]
DateParams = Annotated[Dates, Depends()]


def local_write(request: Request):
    client = request.client
    origins = {
        "http://127.0.0.1:8000",
        "http://localhost:8000",
        *request.app.state.frontend_origins,
    }
    if client is None or client.host not in {*LOCAL_HOSTS, "::1"}:
        raise HTTPException(403, "Local access required")
    if request.headers.get("origin") not in {*origins, None}:
        raise HTTPException(403, "Origin not allowed")


def create_app(settings: Settings | None = None):
    settings = settings or Settings()
    origins = {settings.frontend_origin}
    local_origins = {"http://localhost:3000", "http://127.0.0.1:3000"}
    if settings.frontend_origin in local_origins:
        origins = local_origins

    @asynccontextmanager
    async def lifespan(app):
        app.state.engine = make_engine(settings.database_url)
        app.state.zone = ZoneInfo(settings.app_timezone)
        app.state.sources = load_sources(settings)
        app.state.frontend_origins = origins
        app.state.asset_directory = AssetDirectory()
        app.state.coingecko_key = settings.coingecko_demo_api_key
        app.state.taiwan_heatmap = TaiwanHeatmap()
        app.state.chart_history = ChartHistory()
        app.state.settings = settings
        app.state.crypto_heatmap = CryptoHeatmap()
        app.state.crypto_rankings = CryptoRankings()
        app.state.liquidations = Liquidations()
        app.state.crypto_sentiment = CachedFeed(fear_and_greed, 300)
        app.state.upcoming_calendar = UpcomingCalendar()
        app.state.etfs = EtfFeed()
        app.state.crypto_metrics = CachedFeed(network_metrics, 300)
        app.state.current_crypto_metrics = CachedFeed(current_network_metrics, 45)
        app.state.crypto_releases = CachedFeed(network_releases, 3600)
        try:
            yield
        finally:
            app.state.engine.dispose()

    app = FastAPI(title="Argus", version="0.2.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=sorted(origins),
        allow_methods=["GET", "POST", "DELETE", "PATCH"],
        allow_headers=["Content-Type"],
        expose_headers=["Retry-After"],
    )
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=LOCAL_HOSTS)
    app.include_router(api)
    app.include_router(health)
    return app


@health.get("/health/live")
def live():
    return {"status": "ok"}


def statuses(request, session):
    return list(status_for(session, intervals(request.app.state.sources)))


@health.get("/health/ready")
def ready(request: Request, response: Response, session: DB):
    try:
        session.execute(select(Market.id).limit(1))
        session.execute(select(FollowedMarket.gamma_market_id).limit(1))
        session.execute(select(Alert.id).limit(1))
        sources = statuses(request, session)
    except SQLAlchemyError:
        response.status_code = 503
        return {"status": "not_ready", "database": "unavailable_or_migrations_pending"}
    return {
        "status": "degraded"
        if any(row["freshness"] != "fresh" for row in sources)
        else "ready",
        "database": "ready",
        "sources": sources,
    }


@api.get("/collector-status")
def collector_status(request: Request, session: DB):
    return {"items": statuses(request, session)}


@api.get("/earnings")
def earnings(session: DB, page: Paging, dates: DateParams, ticker: str | None = None):
    stmt = select(EarningsEvent).where(
        *date_window(EarningsEvent.report_date, *dates.checked())
    )
    if ticker:
        stmt = stmt.where(EarningsEvent.ticker == ticker.upper())
    return page.read(
        session, stmt.order_by(EarningsEvent.report_date.desc(), EarningsEvent.id)
    )


@api.get("/earnings/{ticker}/latest")
def latest_earnings(ticker: str, session: DB):
    row = session.scalar(
        select(EarningsEvent)
        .where(EarningsEvent.ticker == ticker.upper())
        .order_by(EarningsEvent.report_date.desc(), EarningsEvent.id.desc())
        .limit(1)
    )
    if row is None:
        raise HTTPException(404, "Ticker has no collected earnings")
    result = session.scalar(
        select(EarningsResult)
        .where(EarningsResult.earnings_event_id == row.id)
        .order_by(EarningsResult.fetched_at_utc.desc(), EarningsResult.id)
        .limit(1)
    )
    return {"event": fields(row), "result": fields(result) if result else None}


@api.get("/earnings/{ticker}/results")
def earnings_results(ticker: str, session: DB, page: Paging, dates: DateParams):
    stmt = (
        select(EarningsResult)
        .join(EarningsEvent)
        .where(
            EarningsEvent.ticker == ticker.upper(),
            *date_window(EarningsEvent.report_date, *dates.checked()),
        )
        .order_by(EarningsEvent.report_date.desc(), EarningsResult.id)
    )
    rows = []
    for result in session.scalars(stmt.offset(page.offset).limit(page.limit + 1)):
        event = session.get(EarningsEvent, result.earnings_event_id)
        rows.append(
            {"ticker": event.ticker, "report_date": event.report_date, **fields(result)}
        )
    return page.envelope(rows)


@api.get("/macro-events")
def macro(request: Request, session: DB, page: Paging, dates: DateParams):
    stmt = (
        select(MacroEvent)
        .where(macro_range(*dates.checked(), request.app.state.zone))
        .order_by(
            func.coalesce(MacroEvent.start_at_utc, MacroEvent.date_only), MacroEvent.id
        )
    )
    return page.read(session, stmt)


@api.get("/token-unlocks")
def unlocks(session: DB, page: Paging, dates: DateParams, token: str | None = None):
    stmt = select(TokenUnlock).where(
        *date_window(TokenUnlock.unlock_date, *dates.checked())
    )
    if token:
        stmt = stmt.where(TokenUnlock.token_canonical_id == token)
    return page.read(session, stmt.order_by(TokenUnlock.unlock_date, TokenUnlock.id))


CalendarType = Literal["earnings", "macro", "unlocks", "protocol", "news", "ipo"]


@api.get("/calendar")
def calendar_view(
    request: Request,
    session: DB,
    page: Paging,
    dates: DateParams,
    types: Annotated[list[CalendarType] | None, Query()] = None,
    watchlist_only: bool = False,
    important: bool = False,
    watchlist_item_id: Annotated[int | None, Query(ge=1)] = None,
):
    zone = request.app.state.zone
    today = now_utc().astimezone(zone).date()
    start, end = dates.checked()
    if start is None:
        start = end - timedelta(days=min(30, end.toordinal() - 1)) if end else today
    if end is None:
        end = start + timedelta(
            days=min(30, date.max.toordinal() - start.toordinal() - 1)
        )
    if (end - start).days > 366:
        raise HTTPException(422, "Calendar range cannot exceed 366 days")
    if important or "ipo" in (types or ()):
        selected = set(types or ("earnings", "macro", "ipo", "unlocks", "protocol")) - {
            "news"
        }
        restrict_earnings = watchlist_only or watchlist_item_id is not None
        if watchlist_item_id is not None:
            selected -= {"macro", "ipo"}
        rows = calendar(
            session,
            start,
            end,
            zone,
            selected,
            watchlist_only,
            500,
            0,
            watchlist_item_id=watchlist_item_id,
        )
        with httpx.Client(timeout=4.5) as client:
            published, delayed = request.app.state.upcoming_calendar.read(
                client,
                start,
                end,
                today,
                selected,
                restrict_earnings,
                zone,
            )
        decisions = {
            row["date"] for row in published if row.get("event_code") == "FOMC_DECISION"
        }
        original_earnings = {
            (row["ticker"], row["date"]): row
            for row in rows
            if row["type"] == "earnings"
        }
        rows = [
            row
            for row in rows
            if row["status"] != "cancelled"
            and (row["type"] != "earnings" or restrict_earnings)
            and not (
                row.get("event_code") == "FOMC"
                and (row.get("end_date") or row["date"]) in decisions
            )
        ]
        for row in published:
            match = original_earnings.get((row.get("ticker"), row["date"]))
            rows.append(
                {
                    **row,
                    "source_url": match["source_url"],
                    "source_name": match["source_name"],
                }
                if match
                else row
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
        return page.envelope(
            rows[page.offset : page.offset + page.limit + 1],
            timezone=str(zone),
            delayed=delayed,
        )
    selected_types = types or (
        ["earnings", "unlocks", "protocol", "news"]
        if watchlist_only
        else [
            "earnings",
            "macro",
            "unlocks",
            "protocol",
            "news",
        ]
    )
    return page.envelope(
        calendar(
            session,
            start,
            end,
            zone,
            selected_types,
            watchlist_only,
            page.limit,
            page.offset,
            watchlist_item_id=watchlist_item_id,
        ),
        timezone=str(zone),
    )


@api.get("/overview")
def overview(request: Request, session: DB):
    zone = request.app.state.zone
    today = now_utc().astimezone(zone).date()
    start = today - timedelta(days=today.weekday())
    count = session.execute(
        select(WatchlistItem.asset_type, func.count())
        .where(WatchlistItem.active.is_(True))
        .group_by(WatchlistItem.asset_type)
    ).all()
    source_states = statuses(request, session)
    return {
        "week_start": start,
        "timezone": str(zone),
        "events": calendar(
            session,
            start,
            start + timedelta(days=6),
            zone,
            ["earnings", "macro", "unlocks", "protocol"],
            True,
            100,
            0,
        )[:100],
        "watchlist_counts": {"stock": 0, "crypto": 0, **dict(count)},
        "sources": source_states,
        "news": {
            "items": [
                fields(row)
                for row in session.scalars(news_query((None, None), zone).limit(5))
            ],
            "coverage": coverage(source_states, "news", "filings"),
        },
        "alerts": {
            "items": [
                fields(row)
                for row in session.scalars(
                    alerts_query((None, None), zone, "new").limit(5)
                )
            ],
            "coverage": coverage(source_states, "alerts"),
        },
    }


ChartSymbol = Annotated[
    str, Query(pattern=r"^[A-Z0-9_]+:[A-Z0-9][A-Z0-9._!/-]*$", max_length=100)
]


@api.get("/charts/history")
def chart_history(request: Request, symbol: ChartSymbol):
    settings = request.app.state.settings
    sessions = sessionmaker(request.app.state.engine)

    def reserve():
        reserve_alpha_request(sessions, settings.alpha_vantage_daily_budget)

    try:
        with httpx.Client(timeout=5) as client:
            return request.app.state.chart_history.read(
                client,
                symbol,
                settings.alpha_vantage_api_key.get_secret_value(),
                reserve,
            )
    except (
        httpx.HTTPError,
        SourceError,
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
    ):
        raise HTTPException(
            503, "Daily chart data is temporarily unavailable"
        ) from None


@api.get("/charts/quote")
def chart_quote(request: Request, symbol: ChartSymbol):
    try:
        with httpx.Client(timeout=4) as client:
            return watch_quote(client, request.app.state.chart_history, symbol)
    except (
        httpx.HTTPError,
        SourceError,
        KeyError,
        TypeError,
        ValueError,
        OverflowError,
    ):
        raise HTTPException(503, "Daily quote is temporarily unavailable") from None


@api.get("/charts/layout")
def chart_layout(symbol: ChartSymbol, session: DB):
    layout = session.get(ChartLayout, symbol)
    return layout.layout if layout else None


@api.patch("/charts/layout", dependencies=[Depends(local_write)])
def save_chart_layout(symbol: ChartSymbol, layout: SavedChartLayout, session: DB):
    lock_mutation(session)
    row = session.get(ChartLayout, symbol)
    body = layout.model_dump(mode="json")
    if row is None:
        session.add(ChartLayout(symbol=symbol, layout=body))
    else:
        row.layout = body
    session.commit()
    return body


@api.get("/crypto/rankings")
def crypto_rankings(
    request: Request, page: Annotated[int, Query(ge=1, le=100_000)] = 1
):
    try:
        with httpx.Client(timeout=4) as client:
            return request.app.state.crypto_rankings.read(client, page)
    except SourceError:
        raise HTTPException(503, "CoinMarketCap rankings are unavailable") from None


@api.get("/crypto/networks")
def crypto_networks(request: Request):
    try:
        with httpx.Client(timeout=4) as client:
            return request.app.state.crypto_metrics.read(client)
    except SourceError:
        raise HTTPException(503, "DefiLlama TVL data is unavailable") from None


@api.get("/crypto/fear-greed")
def crypto_fear_greed(request: Request):
    try:
        with httpx.Client(timeout=4) as client:
            data = request.app.state.crypto_sentiment.read(client)
    except SourceError:
        raise HTTPException(503, "Fear & Greed is unavailable") from None
    return {**data, "stale": data["stale"] or sentiment_is_old(data["observed_at"])}


@api.get("/crypto/networks/current")
def current_crypto_networks(request: Request):
    try:
        with httpx.Client(timeout=4) as client:
            return request.app.state.current_crypto_metrics.read(client)
    except SourceError:
        raise HTTPException(503, "Current DefiLlama TVL is unavailable") from None


@api.get("/crypto/releases")
def crypto_releases(request: Request):
    try:
        with httpx.Client(timeout=4, follow_redirects=True) as client:
            return request.app.state.crypto_releases.read(client)
    except SourceError:
        raise HTTPException(503, "Network release feeds are unavailable") from None


@api.get("/etf")
def etf(
    request: Request,
    category: Literal["all", "btc", "eth", "sol", "xrp", "hype"] = "all",
    period: Literal["30d", "1y", "all"] = "30d",
    include_funds: bool = True,
):
    try:
        with httpx.Client(timeout=4) as client:
            return request.app.state.etfs.read(client, category, period, include_funds)
    except SourceError:
        raise HTTPException(503, "CoinMarketCap ETF data is unavailable") from None


@api.get("/etf/flow-history")
def etf_flow_history(
    request: Request,
    category: Literal["all", "btc", "eth", "sol", "xrp", "hype"] = "all",
    by_asset: bool = False,
):
    try:
        with httpx.Client(timeout=4) as client:
            etfs = request.app.state.etfs
            if by_asset and category == "all":
                return etfs.flow_by_asset(client)
            return etfs.flow_history[category].read(client)
    except SourceError:
        raise HTTPException(503, "ETF flow history is unavailable") from None


@api.get("/heatmap/crypto")
def crypto_heatmap(request: Request):
    try:
        with httpx.Client(timeout=4) as client:
            return request.app.state.crypto_heatmap.read(client)
    except SourceError:
        raise HTTPException(503, "The CoinMarketCap feed is unavailable") from None


@api.get("/crypto/liquidations")
def crypto_liquidations(request: Request):
    key = request.app.state.settings.coinalyze_api_key.get_secret_value().strip()
    with httpx.Client(timeout=4) as client:
        return request.app.state.liquidations.read(client, key)


@api.get("/heatmap/taiwan")
def taiwan_heatmap(request: Request):
    try:
        with httpx.Client(timeout=4) as client:
            return request.app.state.taiwan_heatmap.read(client)
    except SourceError:
        raise HTTPException(
            503, "The Taiwan Stock Exchange feed is unavailable"
        ) from None


@api.get("/assets/search")
def search_assets(
    request: Request,
    q: Annotated[str, Query(min_length=2, max_length=80)],
    kind: Literal["all", "stock", "crypto"] = "all",
):
    query = q.strip()
    if len(query) < 2:
        raise HTTPException(422, "Enter a symbol or name")
    rows = []
    coverage = {}
    with httpx.Client(timeout=2.5) as client:
        if kind != "crypto":
            stocks, complete = request.app.state.asset_directory.stocks(client)
            rows.extend(stocks)
            coverage["stock"] = (
                "exchange_directory" if complete else "partial_directory"
            )
        if kind != "stock":
            pairs, exchanges = request.app.state.asset_directory.pairs(client)
            rows.extend(pairs)
            coins, complete = crypto(
                client, query, request.app.state.coingecko_key.get_secret_value()
            )
            rows.extend(coins)
            coverage["crypto"] = "coingecko" if complete else "popular_assets"
            coverage["exchanges"] = exchanges
    return {"items": asset_results(rows, query, 30), "coverage": coverage}


@api.get("/watchlist")
def watchlist(session: DB, page: Paging, active: bool | None = True):
    stmt = select(WatchlistItem)
    if active is not None:
        stmt = stmt.where(WatchlistItem.active.is_(active))
    result = page.read(
        session, stmt.order_by(WatchlistItem.asset_type, WatchlistItem.canonical_id)
    )
    for row in result["items"]:
        row["tradingview_symbol"] = chart_symbol(
            row["asset_type"],
            row["canonical_id"],
            row["symbol"],
            row["name"],
            row["tradingview_symbol"],
        )
    return result


def lock_mutation(session):
    if session.get_bind().dialect.name == "sqlite":
        session.execute(text("BEGIN IMMEDIATE"))


def save_asset(item: WatchItem, session: Session):
    row = session.scalar(
        select(WatchlistItem).filter_by(
            asset_type=item.asset_type, canonical_id=item.canonical_id
        )
    )
    if row is None:
        row = WatchlistItem(
            **item.model_dump(exclude={"aliases"}), aliases_json=item.aliases
        )
        session.add(row)
    if row.tradingview_symbol is None and item.tradingview_symbol is not None:
        row.tradingview_symbol = item.tradingview_symbol
    if item.asset_type == "crypto" and item.exchange and item.tradingview_symbol:
        row.exchange = item.exchange
        row.tradingview_symbol = item.tradingview_symbol
    row.active = True
    return row


@api.post("/watchlist", dependencies=[Depends(local_write)])
def add_watchlist(item: WatchItem, session: DB):
    lock_mutation(session)
    row = save_asset(item, session)
    session.flush()
    output = fields(row)
    session.commit()
    return output


class TradingViewImport(BaseModel, extra="forbid"):
    symbols: list[Annotated[str, Field(max_length=100)]] = Field(
        min_length=1, max_length=100
    )


@api.post("/watchlist/tradingview-import", dependencies=[Depends(local_write)])
def import_tradingview(item: TradingViewImport, request: Request, session: DB):
    symbols = list(
        dict.fromkeys(
            symbol.strip().upper() for symbol in item.symbols if symbol.strip()
        )
    )
    with httpx.Client(timeout=2.5) as client:
        stocks, _ = request.app.state.asset_directory.stocks(client)
    known = tradingview_entries(stocks)
    lock_mutation(session)
    added, unresolved = [], []
    for symbol in symbols:
        if symbol not in known:
            unresolved.append(symbol)
            continue
        save_asset(WatchItem.model_validate(known[symbol]), session)
        added.append(symbol)
    session.commit()
    return {"imported": added, "unresolved": unresolved}


@api.delete(
    "/watchlist/{item_id}", status_code=204, dependencies=[Depends(local_write)]
)
def remove_watchlist(item_id: int, session: DB):
    row = session.get(WatchlistItem, item_id)
    if row is None:
        raise HTTPException(404, "Watchlist item not found")
    row.active = False
    session.commit()


class MarketSelection(BaseModel, extra="forbid"):
    gamma_market_id: MarketId
    notes: str | None = Field(default=None, max_length=500)


def selection(row, market):
    end = market.end_at_utc if market else None
    return {
        **fields(row),
        "status": market.status if market else "pending_metadata",
        "question": market.question if market else None,
        "end_at_utc": end.replace(tzinfo=UTC) if end and end.tzinfo is None else end,
    }


@api.get("/polymarket/watchlist")
def market_watchlist(session: DB, page: Paging, active: bool = True):
    stmt = (
        select(FollowedMarket, Market)
        .outerjoin(Market, Market.gamma_market_id == FollowedMarket.gamma_market_id)
        .where(FollowedMarket.active.is_(active))
        .order_by(FollowedMarket.added_at_utc, FollowedMarket.gamma_market_id)
    )
    return page.envelope(
        [
            selection(row, market)
            for row, market in session.execute(
                stmt.offset(page.offset).limit(page.limit + 1)
            )
        ]
    )


@api.post("/polymarket/watchlist", dependencies=[Depends(local_write)])
def add_market(item: MarketSelection, session: DB):
    lock_mutation(session)
    row = session.get(FollowedMarket, item.gamma_market_id)
    if row is None or not row.active:
        count = session.scalar(
            select(func.count())
            .select_from(FollowedMarket)
            .where(FollowedMarket.active.is_(True))
        )
        if count >= 20:
            raise HTTPException(
                409, "The Polymarket watchlist is limited to 20 active markets"
            )
    if row is None:
        row = FollowedMarket(gamma_market_id=item.gamma_market_id)
        session.add(row)
    row.active = True
    if "notes" in item.model_fields_set:
        row.notes = item.notes
    market = session.scalar(
        select(Market).filter_by(gamma_market_id=item.gamma_market_id)
    )
    output = selection(row, market)
    session.commit()
    return output


@api.delete(
    "/polymarket/watchlist/{gamma_market_id}",
    status_code=204,
    dependencies=[Depends(local_write)],
)
def remove_market(gamma_market_id: MarketId, session: DB):
    row = session.get(FollowedMarket, gamma_market_id)
    if row is None:
        raise HTTPException(404, "Market not in watchlist")
    row.active = False
    session.commit()


@api.get("/polymarket/discover")
def discover_polymarket():
    try:
        with httpx.Client(timeout=4) as client:
            return discover_markets(client)
    except (SourceError, KeyError, ValueError, TypeError):
        raise HTTPException(503, "Polymarket discovery is unavailable") from None


@api.get("/polymarket/search")
def search_polymarket(
    q: Annotated[str, Query(min_length=3, max_length=100)],
    page: Annotated[int, Query(ge=1, le=20)] = 1,
):
    query = q.strip()
    if len(query) < 3:
        raise HTTPException(422, "Enter at least three characters")
    try:
        with httpx.Client(timeout=5) as client:
            return search_markets(client, query, page)
    except SourceError as error:
        if error.code == "rate_limited":
            wait = max(1, int((error.retry_at - now_utc()).total_seconds()))
            raise HTTPException(
                429,
                "Polymarket search is rate limited",
                headers={"Retry-After": str(wait)},
            ) from None
        raise HTTPException(
            503, "Polymarket search is temporarily unavailable"
        ) from None
    except (ValueError, AttributeError, TypeError):
        raise HTTPException(
            502, "Polymarket returned an invalid search response"
        ) from None


@api.get("/polymarket/events")
def polymarket_events(category: Literal["rates", "earnings", "inflation"] = "rates"):
    try:
        with httpx.Client(timeout=5) as client:
            return finance_events(client, category)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(
            503, "Polymarket events are temporarily unavailable"
        ) from None


@api.get("/polymarket/preview/{market_id}")
def preview_polymarket(market_id: MarketId):
    try:
        with httpx.Client(timeout=5) as client:
            return market_preview(client, market_id)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
        raise HTTPException(
            503, "Polymarket preview is temporarily unavailable"
        ) from None


ClobAsset = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,78}$")]


@api.get("/polymarket/chart")
def polymarket_prices(
    assets: Annotated[list[ClobAsset], Query(min_length=1, max_length=15)],
    interval: Literal["1h", "1d", "1w", "1m", "all"] = "1w",
):
    try:
        with httpx.Client(timeout=6) as client:
            return price_history(client, list(dict.fromkeys(assets)), interval)
    except (
        SourceError,
        httpx.HTTPError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ):
        raise HTTPException(
            503, "Polymarket price history is temporarily unavailable"
        ) from None


@api.get("/polymarket/markets")
def markets(
    request: Request,
    session: DB,
    page: Paging,
    dates: DateParams,
    q: Annotated[str | None, Query(max_length=100)] = None,
    category: str | None = None,
    watchlist_only: bool = True,
    status: Literal["open", "closed", "resolved", "suspended"] | None = None,
):
    stmt = select(Market, FollowedMarket.active).outerjoin(
        FollowedMarket, FollowedMarket.gamma_market_id == Market.gamma_market_id
    )
    if watchlist_only:
        stmt = stmt.where(FollowedMarket.active.is_(True))
    if q:
        stmt = stmt.where(Market.question.icontains(q, autoescape=True))
    if category:
        stmt = stmt.where(func.lower(Market.category) == category.lower())
    if status:
        stmt = stmt.where(Market.status == status)
    start, end = dates.checked()
    floor, ceiling = utc_window(start, end, request.app.state.zone)
    if floor:
        stmt = stmt.where(Market.end_at_utc >= floor)
    if ceiling:
        stmt = stmt.where(Market.end_at_utc < ceiling)
    rows = list(
        session.execute(
            stmt.order_by(Market.id).offset(page.offset).limit(page.limit + 1)
        )
    )
    now = now_utc()
    seconds = request.app.state.sources.polymarket_sample_seconds
    return page.envelope(
        [
            {
                **fields(row),
                "watched": bool(active),
                "metadata_freshness": (
                    "fresh"
                    if now - row.last_metadata_at_utc
                    <= timedelta(
                        minutes=2
                        * request.app.state.sources.polymarket_metadata_minutes
                    )
                    else "stale"
                ),
                "outcomes": market_outcomes(session, row, now, seconds)
                if index < page.limit
                else [],
            }
            for index, (row, active) in enumerate(rows)
        ]
    )


@api.get("/polymarket/markets/{gamma_market_id}/history")
def history(
    gamma_market_id: MarketId,
    session: DB,
    page: Paging,
    range_: Annotated[Literal["24h", "7d", "30d", "90d"], Query(alias="range")] = "7d",
    outcome_id: int | None = None,
    chart_points: Annotated[int | None, Query(ge=2, le=500)] = None,
):
    market = session.scalar(select(Market).filter_by(gamma_market_id=gamma_market_id))
    if market is None:
        raise HTTPException(404, "Market metadata not found")
    durations = {"24h": 1, "7d": 7, "30d": 30, "90d": 90}
    stmt = (
        select(Snapshot)
        .join(Outcome)
        .where(
            Outcome.market_id == market.id,
            Snapshot.sampled_at_utc >= now_utc() - timedelta(days=durations[range_]),
        )
    )
    if outcome_id is not None:
        stmt = stmt.where(Outcome.id == outcome_id)
    if chart_points is not None:
        if outcome_id is None or range_ not in {"24h", "7d"}:
            raise HTTPException(
                422, "Chart sampling requires an outcome and a 24h or 7d range"
            )
        samples = session.scalars(
            stmt.order_by(Snapshot.sampled_at_utc, Snapshot.id)
        ).all()
        if len(samples) > chart_points:
            samples = [
                samples[index * (len(samples) - 1) // (chart_points - 1)]
                for index in range(chart_points)
            ]
        return {"items": [fields(sample) for sample in samples], "next_offset": None}
    return {
        **page.read(
            session, stmt.order_by(Snapshot.sampled_at_utc.desc(), Snapshot.id.desc())
        ),
        "gamma_market_id": gamma_market_id,
        "outcomes": [
            fields(row)
            for row in session.scalars(
                select(Outcome)
                .where(Outcome.market_id == market.id)
                .order_by(Outcome.sort_order, Outcome.id)
            )
        ],
    }


def coverage(sources, *names):
    values = {row["freshness"] for row in sources if row["job"] in names}
    if "fresh" in values:
        return "fresh" if values == {"fresh"} else "partial"
    if "stale" in values:
        return "stale"
    return "unavailable" if "unavailable" in values else "not_collected"


@api.get("/news")
def news(
    request: Request,
    session: DB,
    page: Paging,
    dates: DateParams,
    category: Literal["stock", "crypto", "etf", "macro", "regulation", "other"]
    | None = None,
    source: Annotated[str | None, Query(max_length=64)] = None,
):
    stmt = news_query(dates.checked(), request.app.state.zone, category)
    names = sorted(
        session.scalars(
            stmt.with_only_columns(NewsItem.source_name).order_by(None).distinct()
        )
    )
    return {
        **page.read(
            session, stmt.where(NewsItem.source_name == source) if source else stmt
        ),
        "available_sources": names,
        "coverage": coverage(statuses(request, session), "news", "filings"),
    }


@api.get("/security-incidents")
def security(
    request: Request,
    session: DB,
    page: Paging,
    dates: DateParams,
    status: Literal["reported", "confirmed", "resolved", "retracted"] | None = None,
):
    stmt = security_query(dates.checked(), request.app.state.zone, status)
    return {
        **page.read(session, stmt),
        "coverage": coverage(statuses(request, session), "curated_events"),
    }


@api.get("/protocol-events")
def protocol_events(
    request: Request,
    session: DB,
    page: Paging,
    dates: DateParams,
    event_type: Literal["upgrade", "governance_vote"] | None = None,
):
    stamp = func.coalesce(ProtocolEvent.ends_at_utc, ProtocolEvent.starts_at_utc)
    stmt = (
        select(ProtocolEvent).join(WatchlistItem).where(WatchlistItem.active.is_(True))
    )
    if event_type is not None:
        stmt = stmt.where(ProtocolEvent.type == event_type)
    stmt = when_between(stmt, stamp, dates.checked(), request.app.state.zone).order_by(
        stamp.desc().nulls_last(), ProtocolEvent.id.desc()
    )
    jobs = (
        ("curated_events",)
        if event_type == "upgrade"
        else ("governance",)
        if event_type == "governance_vote"
        else ("curated_events", "governance")
    )
    return {
        **page.read(session, stmt),
        "coverage": coverage(statuses(request, session), *jobs),
    }


@api.get("/alerts")
def alerts(
    request: Request,
    session: DB,
    page: Paging,
    dates: DateParams,
    status: Literal["new", "read", "dismissed"] | None = None,
):
    stmt = alerts_query(dates.checked(), request.app.state.zone, status)
    return {
        **page.read(session, stmt),
        "coverage": coverage(statuses(request, session), "alerts"),
    }


class AlertUpdate(BaseModel, extra="forbid"):
    status: Literal["new", "read", "dismissed"]


@api.patch("/alerts/{alert_id}", dependencies=[Depends(local_write)])
def update_alert(alert_id: int, item: AlertUpdate, session: DB):
    row = session.get(Alert, alert_id)
    if row is None:
        raise HTTPException(404, "Alert not found")
    row.status = item.status
    result = fields(row)
    session.commit()
    return result


app = create_app()
