import csv
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from threading import Lock
from time import monotonic

import httpx

from backend.app.adapters.http import SourceError, get

DIRECTORY = "https://www.nasdaqtrader.com/dynamic/SymDir"
COINS = "https://api.coingecko.com/api/v3/search"
EXCHANGES = {"N": "NYSE", "A": "AMEX", "P": "AMEX", "Z": "CBOE"}
POPULAR_STOCKS = (
    ("NASDAQ", "AAPL", "Apple"),
    ("NASDAQ", "MSFT", "Microsoft"),
    ("NASDAQ", "NVDA", "NVIDIA"),
    ("NASDAQ", "TSLA", "Tesla"),
    ("NASDAQ", "AMZN", "Amazon"),
    ("NASDAQ", "META", "Meta Platforms"),
    ("NASDAQ", "GOOGL", "Alphabet"),
    ("NASDAQ", "AMD", "Advanced Micro Devices"),
    ("NASDAQ", "COIN", "Coinbase"),
    ("NASDAQ", "QQQ", "Invesco QQQ"),
    ("NYSE", "JPM", "JPMorgan Chase"),
    ("NYSE", "XOM", "Exxon Mobil"),
    ("AMEX", "SPY", "SPDR S&P 500 ETF"),
    ("AMEX", "GLD", "SPDR Gold Shares"),
)
POPULAR_COINS = {
    "bitcoin": ("BTC", "Bitcoin", "BITSTAMP:BTCUSD"),
    "ethereum": ("ETH", "Ethereum", "BITSTAMP:ETHUSD"),
    "solana": ("SOL", "Solana", "COINBASE:SOLUSD"),
    "ripple": ("XRP", "XRP", "BITSTAMP:XRPUSD"),
    "dogecoin": ("DOGE", "Dogecoin", "COINBASE:DOGEUSD"),
    "cardano": ("ADA", "Cardano", "COINBASE:ADAUSD"),
    "chainlink": ("LINK", "Chainlink", "COINBASE:LINKUSD"),
    "avalanche-2": ("AVAX", "Avalanche", "COINBASE:AVAXUSD"),
    "litecoin": ("LTC", "Litecoin", "BITSTAMP:LTCUSD"),
    "binancecoin": ("BNB", "BNB", "BINANCE:BNBUSDT"),
    "sui": ("SUI", "Sui", "COINBASE:SUIUSD"),
    "polkadot": ("DOT", "Polkadot", "COINBASE:DOTUSD"),
}
COINS_BY_SYMBOL = {
    symbol: (coin_id, name) for coin_id, (symbol, name, _) in POPULAR_COINS.items()
}
SPOT_CATALOGS = {
    "BINANCE": "https://data-api.binance.vision/api/v3/exchangeInfo?showPermissionSets=false",
    "COINBASE": "https://api.exchange.coinbase.com/products",
    "KRAKEN": "https://api.kraken.com/0/public/AssetPairs",
    "BITSTAMP": "https://www.bitstamp.net/api/v2/markets/",
}
PREFERRED_QUOTES = {"USD": 0, "USDT": 0, "USDC": 1, "EUR": 2}


def stock(exchange, symbol, name):
    qualified = f"{exchange}:{symbol}"
    return {
        "asset_type": "stock",
        "symbol": symbol,
        "canonical_id": qualified,
        "name": name,
        "exchange": exchange,
        "tradingview_symbol": qualified,
    }


def coin(coin_id, symbol, name):
    known = POPULAR_COINS.get(coin_id)
    return {
        "asset_type": "crypto",
        "symbol": symbol.upper(),
        "canonical_id": coin_id,
        "name": name,
        "exchange": None,
        "tradingview_symbol": known[2] if known else None,
    }


class AssetDirectory:
    def __init__(self):
        self.listings = [stock(*entry) for entry in POPULAR_STOCKS]
        self.refresh_after = 0.0
        self.complete = False
        self.lock = Lock()
        self.pair_listings = {}
        self.pair_refresh_after = 0.0
        self.pair_coverage = []
        self.pair_lock = Lock()

    def stocks(self, client):
        with self.lock:
            if monotonic() < self.refresh_after:
                return self.listings, self.complete
            entries = {row["canonical_id"]: row for row in self.listings}
            complete = True
            for filename, field in (
                ("nasdaqlisted.txt", "Symbol"),
                ("otherlisted.txt", "ACT Symbol"),
            ):
                try:
                    raw = get(client, f"{DIRECTORY}/{filename}").text
                    reader = csv.DictReader(StringIO(raw), delimiter="|")
                    if field not in (reader.fieldnames or ()):
                        raise ValueError("Unrecognized Nasdaq directory")
                    for row in reader:
                        symbol = row.get(field)
                        exchange = (
                            "NASDAQ"
                            if field == "Symbol"
                            else EXCHANGES.get(row.get("Exchange"))
                        )
                        if (
                            not exchange
                            or not symbol
                            or row.get("Test Issue") != "N"
                            or not row.get("Security Name")
                        ):
                            continue
                        entry = stock(exchange, symbol, row["Security Name"])
                        entry["tradingview_symbol"] = (
                            f"{exchange}:{symbol.replace('.', '_')}"
                        )
                        entries.setdefault(entry["canonical_id"], entry)
                except (SourceError, ValueError):
                    complete = False
            self.listings = list(entries.values())
            self.complete = complete
            self.refresh_after = monotonic() + (86_400 if complete else 300)
            return self.listings, complete

    def pairs(self, client):
        with self.pair_lock:
            if monotonic() >= self.pair_refresh_after:
                with ThreadPoolExecutor(max_workers=len(SPOT_CATALOGS)) as pool:
                    results = list(
                        pool.map(
                            lambda exchange: spot_listings(client, exchange),
                            SPOT_CATALOGS,
                        )
                    )
                self.pair_coverage = []
                for exchange, listings in zip(SPOT_CATALOGS, results, strict=True):
                    if listings:
                        self.pair_listings[exchange] = listings
                        self.pair_coverage.append(exchange)
                delay = 1800 if len(self.pair_coverage) == len(SPOT_CATALOGS) else 300
                self.pair_refresh_after = monotonic() + delay
            return [
                pair for rows in self.pair_listings.values() for pair in rows
            ], self.pair_coverage


def active_pairs(exchange, payload):
    if exchange == "BINANCE":
        return [
            (row["baseAsset"], row["quoteAsset"])
            for row in payload["symbols"]
            if row["status"] == "TRADING" and row.get("isSpotTradingAllowed")
        ]
    if exchange == "COINBASE":
        return [
            (row["base_currency"], row["quote_currency"])
            for row in payload
            if row["status"] == "online" and not row["trading_disabled"]
        ]
    if exchange == "KRAKEN":
        return [
            tuple(row["wsname"].split("/"))
            for row in payload["result"].values()
            if row.get("status") == "online" and row.get("wsname", "").count("/") == 1
        ]
    return [
        (row["base_currency"], row["counter_currency"])
        for row in payload
        if row["trading"] == "Enabled" and row["market_type"] == "SPOT"
    ]


def spot_listings(client, exchange):
    try:
        response = client.get(SPOT_CATALOGS[exchange])
        response.raise_for_status()
        pairs = active_pairs(exchange, response.json())
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return []
    rows = {}
    for base, quote_currency in pairs:
        base = "BTC" if base == "XBT" else base.upper()
        quote_currency = "BTC" if quote_currency == "XBT" else quote_currency.upper()
        if base in {
            "USD",
            "USDT",
            "USDC",
            "EUR",
            "GBP",
            "AUD",
            "CAD",
            "CHF",
            "JPY",
        } or not (
            base.isascii()
            and quote_currency.isascii()
            and base.isalnum()
            and quote_currency.isalnum()
        ):
            continue
        qualified = f"{exchange}:{base}{quote_currency}"
        coin_id, name = COINS_BY_SYMBOL.get(base, (qualified, base))
        rows[qualified] = {
            "asset_type": "crypto",
            "symbol": base,
            "canonical_id": coin_id,
            "name": name,
            "exchange": exchange,
            "tradingview_symbol": qualified,
            "pair": f"{base}/{quote_currency}",
        }
    return list(rows.values())


def crypto(client, query, key):
    fallback = [
        coin(coin_id, symbol, name)
        for coin_id, (symbol, name, _) in POPULAR_COINS.items()
    ]
    if not key:
        return fallback, False
    try:
        response = get(
            client, COINS, params={"query": query}, headers={"x-cg-demo-api-key": key}
        )
        records = response.json()["coins"]
        return [
            coin(item["id"], item["symbol"], item["name"]) for item in records[:100]
        ], True
    except (SourceError, KeyError, ValueError, TypeError):
        return fallback, False


def asset_results(entries, query, limit):
    query = query.casefold()
    matches = []
    for item in entries:
        symbol, name, identity = (
            item[key].casefold() for key in ("symbol", "name", "canonical_id")
        )
        qualified = (item.get("tradingview_symbol") or "").casefold()
        pair = item.get("pair", "")
        ticker = qualified.partition(":")[2]
        if any(
            query in value
            for value in (symbol, name, identity, qualified, pair.casefold())
        ):
            rank = (
                0
                if query in {qualified, ticker, pair.casefold()}
                else 1
                if query in {symbol, identity}
                else 2
                if any(
                    value.startswith(query)
                    for value in (symbol, name, ticker, qualified)
                )
                else 3
            )
            priority = PREFERRED_QUOTES.get(pair.partition("/")[2], 3) if pair else 0
            matches.append(
                (rank, priority, len(symbol), symbol, qualified or identity, item)
            )
    ordered = sorted(matches, key=lambda match: match[:-1])
    unique = {}
    for *_, identity, item in ordered:
        unique.setdefault(
            identity, {key: value for key, value in item.items() if key != "pair"}
        )
    return list(unique.values())[:limit]


def known_coin_id(canonical_id, symbol, name):
    if canonical_id in POPULAR_COINS:
        return canonical_id
    for coin_id, (ticker, label, _) in POPULAR_COINS.items():
        if symbol.upper() == ticker and name.casefold() == label.casefold():
            return coin_id
    return None


def chart_symbol(asset_type, canonical_id, symbol, name, existing):
    if existing:
        return existing
    if asset_type == "crypto" and (
        coin_id := known_coin_id(canonical_id, symbol, name)
    ):
        return POPULAR_COINS[coin_id][2]
    return None


def tradingview_entries(stocks):
    rows = list(stocks)
    rows.extend(
        coin(coin_id, symbol, name)
        for coin_id, (symbol, name, _) in POPULAR_COINS.items()
    )
    return {row["tradingview_symbol"]: row for row in rows if row["tradingview_symbol"]}
