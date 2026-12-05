from collections import defaultdict
from datetime import UTC, datetime
from math import isfinite
from threading import Lock
from time import monotonic

import httpx

from backend.app.adapters.http import SourceError, get

RANGES = {"1h": 60, "4h": 240, "12h": 720, "24h": 1440}
URL = "https://api.coinalyze.net/v1"
REFRESH_SECONDS = 60
ASSETS = ("BTC", "ETH", "SOL", "XRP")
EXCHANGES = ("Binance", "Bybit", "OKX", "Hyperliquid")
QUOTES = ("USDT", "USDC", "USD")


def get_rows(client, route, key, *, params=None):
    payload = get(
        client, f"{URL}/{route}", params=params, headers={"api_key": key}
    ).json()
    if not isinstance(payload, list):
        raise SourceError("coinalyze_invalid_response")
    return [row for row in payload if isinstance(row, dict)]


def select_contracts(exchanges, markets):
    known = {
        (row.get("name") or "").casefold(): row.get("code")
        for row in exchanges
        if isinstance(row.get("name"), str)
    }
    candidates = {}
    for market in markets:
        symbol = market.get("symbol")
        base, quote = market.get("base_asset"), market.get("quote_asset")
        exchange = market.get("exchange")
        if (
            market.get("is_perpetual") is True
            and isinstance(symbol, str)
            and symbol
            and isinstance(exchange, str)
            and base in ASSETS
            and quote in QUOTES
        ):
            key = (exchange, base)
            candidate = (QUOTES.index(quote), symbol)
            if key not in candidates or candidate < candidates[key]:
                candidates[key] = candidate
    contracts = {}
    for name in EXCHANGES:
        code = known.get(name.casefold())
        if not isinstance(code, str):
            continue
        for asset in ASSETS:
            if candidate := candidates.get((code, asset)):
                contracts[candidate[1]] = (name, asset)
    if not contracts:
        raise SourceError("coinalyze_markets_unavailable")
    return contracts


def minute_rows(payload, current_minute):
    candles = defaultdict(dict)
    for series in payload:
        symbol, history = series.get("symbol"), series.get("history")
        if not isinstance(symbol, str) or not isinstance(history, list):
            continue
        for row in history:
            if not isinstance(row, dict):
                continue
            timestamp, long, short = row.get("t"), row.get("l"), row.get("s")
            if (
                type(timestamp) is int
                and timestamp % 60 == 0
                and current_minute - (1440 + 5) * 60 <= timestamp < current_minute
                and all(
                    type(value) in (int, float) and isfinite(value) and value >= 0
                    for value in (long, short)
                )
            ):
                candles[symbol][timestamp] = (long, short)
    return candles


def amounts(name, pairs):
    long = sum(pair[0] for pair in pairs)
    short = sum(pair[1] for pair in pairs)
    return {"name": name, "total": long + short, "long": long, "short": short}


def summarize(payload, contracts, now):
    current_minute = int(now.timestamp()) // 60 * 60
    series = minute_rows(payload, current_minute)
    candles = {symbol: series[symbol] for symbol in contracts if series.get(symbol)}
    if not candles:
        raise SourceError("coinalyze_liquidations_unavailable")
    end = max(max(rows) for rows in candles.values()) + 60
    windows = {}
    for period, minutes in RANGES.items():
        floor = end - 60 * minutes
        by_exchange, by_coin = defaultdict(list), defaultdict(list)
        reported = complete = 0
        for symbol, rows in candles.items():
            pairs = [
                value for timestamp, value in rows.items() if floor <= timestamp < end
            ]
            if not pairs:
                continue
            exchange, coin = contracts[symbol]
            total = amounts(symbol, pairs)
            by_exchange[exchange].append((total["long"], total["short"]))
            by_coin[coin].append((total["long"], total["short"]))
            reported += 1
            complete += len(pairs) == minutes
        windows[period] = (
            {
                "total": amounts(
                    "Tracked markets",
                    [value for pairs in by_exchange.values() for value in pairs],
                ),
                "items": [amounts(name, pairs) for name, pairs in by_exchange.items()],
                "coins": [amounts(name, pairs) for name, pairs in by_coin.items()],
                "reported_markets": reported,
                "complete_markets": complete,
            }
            if reported
            else None
        )
    return {
        "windows": windows,
        "markets": len(contracts),
        "as_of": datetime.fromtimestamp(end, UTC),
    }


class Liquidations:
    def __init__(self):
        self.contracts = None
        self.catalog_expires = 0.0
        self.snapshot = None
        self.refresh_after = 0.0
        self.stale = False
        self.lock = Lock()

    def read(self, client: httpx.Client, key: str):
        if not key:
            return {"configured": False}
        with self.lock:
            if monotonic() >= self.refresh_after:
                try:
                    if monotonic() >= self.catalog_expires:
                        self.contracts = select_contracts(
                            get_rows(client, "exchanges", key),
                            get_rows(client, "future-markets", key),
                        )
                        self.catalog_expires = monotonic() + 3600
                    now = datetime.now(UTC)
                    end = int(now.timestamp()) // 60 * 60
                    rows = get_rows(
                        client,
                        "liquidation-history",
                        key,
                        params={
                            "symbols": ",".join(self.contracts),
                            "interval": "1min",
                            "from": end - (1440 + 5) * 60,
                            "to": end - 60,
                            "convert_to_usd": "true",
                        },
                    )
                    fresh = summarize(rows, self.contracts, now)
                    if self.snapshot and fresh["as_of"] < self.snapshot["as_of"]:
                        raise SourceError("coinalyze_older_quotes")
                    self.snapshot = {**fresh, "checked_at": datetime.now(UTC)}
                    self.stale = False
                    delay = REFRESH_SECONDS
                except (SourceError, ValueError, TypeError) as error:
                    self.stale = True
                    delay = 120
                    if isinstance(error, SourceError) and error.retry_at is not None:
                        delay = max(
                            delay, (error.retry_at - datetime.now(UTC)).total_seconds()
                        )
                self.refresh_after = monotonic() + delay
            if self.snapshot is None:
                return {"configured": True, "windows": {}}
            delayed = (
                datetime.now(UTC) - self.snapshot["as_of"]
            ).total_seconds() > 5 * 60
            return {"configured": True, **self.snapshot, "stale": self.stale or delayed}
