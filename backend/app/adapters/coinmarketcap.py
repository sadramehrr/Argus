from datetime import UTC, datetime, timedelta
from functools import lru_cache, partial
from math import isfinite
from threading import Lock
from time import monotonic

from backend.app.adapters.crypto_networks import CachedFeed
from backend.app.adapters.http import SourceError, get

QUOTE_REFRESH_SECONDS = 20
HEATMAP_MAX_QUOTE_AGE = timedelta(minutes=5)
RANKINGS = "https://api.coinmarketcap.com/data-api/v3/cryptocurrency/listing"
RANKING_PAGE_SIZE = 10
HEATMAP_SIZE = 20


def optional_amount(quote, field):
    value = quote.get(field)
    return (
        value
        if isinstance(value, (int, float)) and isfinite(value) and value >= 0
        else None
    )


def listing_data(client, start, limit):
    payload = get(
        client,
        RANKINGS,
        params={
            "start": start,
            "limit": limit,
            "sortBy": "market_cap",
            "sortType": "desc",
            "convert": "USD",
            "cryptoType": "all",
            "tagType": "all",
        },
    ).json()
    if str(payload["status"]["error_code"]) != "0":
        raise SourceError("coinmarketcap_rankings_unavailable")
    return payload["data"]


def usd_quote(row):
    return next(
        (quote for quote in row.get("quotes", []) if quote["name"] == "USD"), {}
    )


def quote_timestamp(quote):
    value = quote.get("lastUpdated")
    if not isinstance(value, str):
        return None
    try:
        at = datetime.fromisoformat(value)
    except ValueError:
        return None
    return at if at.tzinfo is not None else None


def heatmap_records(rows):
    items = []
    for row in rows:
        try:
            usd = usd_quote(row)
            cap, change = optional_amount(usd, "marketCap"), usd.get("percentChange24h")
            if not cap or type(change) not in (int, float) or not isfinite(change):
                continue
            items.append(
                {
                    "id": row["id"],
                    "symbol": row["symbol"],
                    "name": row["name"],
                    "market_cap": cap,
                    "change_pct": change,
                    "price": optional_amount(usd, "price"),
                    "volume_24h": optional_amount(usd, "volume24h"),
                    "updated_at": quote_timestamp(usd),
                }
            )
        except (AttributeError, KeyError, TypeError):
            continue
    if not items:
        raise ValueError("No CoinMarketCap listings with daily changes")
    timestamps = [
        item["updated_at"] for item in items if item["updated_at"] is not None
    ]
    return {
        "items": sorted(items, key=lambda item: item["market_cap"], reverse=True),
        "updated_at": min(timestamps) if len(timestamps) == len(items) else None,
    }


class CryptoHeatmap:
    def __init__(self):
        self.cache = None
        self.refresh_after = 0.0
        self.stale = False
        self.lock = Lock()

    def read(self, client):
        with self.lock:
            if monotonic() >= self.refresh_after:
                try:
                    data = listing_data(client, 1, HEATMAP_SIZE)
                    snapshot = heatmap_records(data["cryptoCurrencyList"])
                    cached_at = self.cache["updated_at"] if self.cache else None
                    updated_at = snapshot["updated_at"]
                    if cached_at and (updated_at is None or updated_at < cached_at):
                        raise SourceError("coinmarketcap_heatmap_older_quotes")
                    self.cache = snapshot
                    self.stale = False
                    self.refresh_after = monotonic() + QUOTE_REFRESH_SECONDS
                except (SourceError, KeyError, ValueError, TypeError) as error:
                    self.stale = True
                    retry_at = (
                        error.retry_at if isinstance(error, SourceError) else None
                    )
                    delay = (
                        (retry_at - datetime.now(UTC)).total_seconds()
                        if retry_at
                        else 0
                    )
                    self.refresh_after = monotonic() + max(QUOTE_REFRESH_SECONDS, delay)
            if self.cache is None:
                raise SourceError("coinmarketcap_unavailable")
            updated_at = self.cache["updated_at"]
            delayed = (
                updated_at is None
                or datetime.now(UTC) - updated_at > HEATMAP_MAX_QUOTE_AGE
            )
            return {**self.cache, "stale": self.stale or delayed}


def ranking_page(client, page):
    start = (page - 1) * RANKING_PAGE_SIZE + 1
    data = listing_data(client, start, RANKING_PAGE_SIZE)
    items = []
    for rank, row in enumerate(data["cryptoCurrencyList"], start):
        usd = usd_quote(row)
        changes = {key: usd.get("percentChange" + key) for key in ("1h", "24h", "7d")}
        items.append(
            {
                "rank": rank,
                "id": row["id"],
                "name": row["name"],
                "symbol": row["symbol"],
                "price": optional_amount(usd, "price"),
                "market_cap": optional_amount(usd, "marketCap"),
                "volume_24h": optional_amount(usd, "volume24h"),
                "circulating_supply": optional_amount(row, "circulatingSupply"),
                "changes": {
                    key: value
                    if type(value) in (int, float) and isfinite(value)
                    else None
                    for key, value in changes.items()
                },
            }
        )
    return {"items": items, "total": int(data["totalCount"]), "page": page}


class CryptoRankings:
    def __init__(self):
        self.page = lru_cache(maxsize=24)(
            lambda page: CachedFeed(partial(ranking_page, page=page), 12)
        )

    def read(self, client, page):
        return self.page(page).read(client)
