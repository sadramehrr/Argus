import csv
from io import StringIO
from threading import Lock
from time import monotonic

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
        if query in symbol or query in name or query in identity:
            rank = (
                0
                if query in {symbol, identity}
                else 1
                if symbol.startswith(query)
                else 2
                if name.startswith(query)
                else 3
            )
            matches.append((rank, len(symbol), symbol, item["canonical_id"], item))
    return [item for *_, item in sorted(matches, key=lambda match: match[:4])[:limit]]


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
