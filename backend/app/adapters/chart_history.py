import csv
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from io import StringIO
from math import isfinite
from threading import Lock
from time import monotonic

from backend.app.adapters.crypto_networks import CachedFeed
from backend.app.adapters.upcoming import NASDAQ, NASDAQ_HEADERS

FRED_SERIES = {
    "FOREXCOM:SPXUSD": "SP500",
    "FOREXCOM:NSXUSD": "NASDAQ100",
    "FOREXCOM:DJI": "DJIA",
    "TVC:USOIL": "DCOILWTICO",
}
CRYPTO_EXCHANGES = {"BINANCE", "BITSTAMP", "COINBASE", "KRAKEN"}
COINBASE_QUOTES = (
    "USDT",
    "USDC",
    "EURC",
    "PYUSD",
    "USD",
    "EUR",
    "GBP",
    "BTC",
    "ETH",
    "DAI",
)
ALPHA_EXCHANGES = {"NASDAQ", "NYSE", "AMEX"}


def item(timestamp, opening, high, low, close):
    day = datetime.fromtimestamp(int(timestamp), UTC).date().isoformat()
    opening, high, low, close = map(float, (opening, high, low, close))
    if not all(map(isfinite, (opening, high, low, close))):
        raise ValueError("Invalid candle")
    if not low <= min(opening, close) <= max(opening, close) <= high:
        raise ValueError("Inconsistent candle")
    return {"time": day, "open": opening, "high": high, "low": low, "close": close}


def payload(client, url, params):
    response = client.get(url, params=params)
    response.raise_for_status()
    return response.json()


def spot_history(client, exchange, symbol):
    if exchange == "BINANCE":
        rows = payload(
            client,
            "https://data-api.binance.vision/api/v3/klines",
            {"symbol": symbol, "interval": "1d", "limit": 370},
        )
        return [item(int(row[0]) // 1000, *row[1:5]) for row in rows]
    if exchange == "BITSTAMP":
        rows = payload(
            client,
            f"https://www.bitstamp.net/api/v2/ohlc/{symbol.lower()}/",
            {"step": 86400, "limit": 370},
        )["data"]["ohlc"]
        return [
            item(row["timestamp"], row["open"], row["high"], row["low"], row["close"])
            for row in rows
        ]
    if exchange == "KRAKEN":
        rows = payload(
            client,
            "https://api.kraken.com/0/public/OHLC",
            {"pair": symbol, "interval": 1440},
        )["result"]
        return [
            item(row[0], *row[1:5])
            for key, values in rows.items()
            if key != "last"
            for row in values
        ]
    quote = next(
        (
            suffix
            for suffix in COINBASE_QUOTES
            if symbol.endswith(suffix) and len(symbol) > len(suffix)
        ),
        None,
    )
    if not quote:
        raise ValueError("Unsupported Coinbase quote currency")
    product = f"{symbol[: -len(quote)]}-{quote}"
    rows = payload(
        client,
        f"https://api.exchange.coinbase.com/products/{product}/candles",
        {"granularity": 86400},
    )
    return [item(row[0], row[3], row[2], row[1], row[4]) for row in rows]


def fred_history(client, series):
    start = datetime.now(UTC).date() - timedelta(days=550)
    response = client.get(
        "https://fred.stlouisfed.org/graph/fredgraph.csv",
        params={"id": series, "cosd": start},
    )
    response.raise_for_status()
    rows = []
    for row in csv.DictReader(StringIO(response.text)):
        value = row[series]
        if value in ("", "."):
            continue
        price = float(value)
        if isfinite(price):
            rows.append(
                {
                    "time": date.fromisoformat(row["observation_date"]).isoformat(),
                    "close": price,
                }
            )
    return rows


def alpha_history(client, ticker, key, reserve):
    reserve()
    data = payload(
        client,
        "https://www.alphavantage.co/query",
        {"function": "TIME_SERIES_DAILY", "symbol": ticker, "apikey": key},
    )
    rows = []
    for day, row in data["Time Series (Daily)"].items():
        stamp = int(
            datetime.combine(
                date.fromisoformat(day), datetime.min.time(), UTC
            ).timestamp()
        )
        rows.append(
            item(stamp, row["1. open"], row["2. high"], row["3. low"], row["4. close"])
        )
    return rows


def nasdaq_closes(client, ticker):
    today = datetime.now(UTC).date()
    params = {"fromdate": today - timedelta(days=40), "todate": today, "limit": 18}
    for asset_class in ("stocks", "etf"):
        response = client.get(
            f"{NASDAQ}/quote/{ticker}/historical",
            params={**params, "assetclass": asset_class},
            headers=NASDAQ_HEADERS,
        )
        response.raise_for_status()
        data = response.json().get("data") or {}
        records = (data.get("tradesTable") or {}).get("rows") or []
        if records:
            return {
                "bars": [
                    {
                        "time": datetime.strptime(row["date"], "%m/%d/%Y")
                        .date()
                        .isoformat(),
                        "close": float(row["close"].replace("$", "").replace(",", "")),
                    }
                    for row in records
                    if row.get("close") not in (None, "", "N/A", "--")
                ]
            }
    return {"bars": []}


@lru_cache(maxsize=500)
def nasdaq_quote_feed(ticker):
    return CachedFeed(lambda client: nasdaq_closes(client, ticker), 120)


def watch_quote(client, history, symbol):
    exchange, code = symbol.split(":", 1)
    if exchange in ALPHA_EXCHANGES and code.replace(".", "").replace("-", "").isalnum():
        feed = nasdaq_quote_feed(code).read(client)
        bars, source = feed["bars"], "Nasdaq"
    else:
        feed = history.read(client, symbol, "", None)
        if feed is None:
            return None
        bars, source = feed["bars"], feed["source"]
    ordered = sorted(
        {
            bar["time"]: bar["close"]
            for bar in bars
            if isfinite(bar["close"]) and bar["close"] > 0
        }.items()
    )[-18:]
    if not ordered:
        return None
    day, price = ordered[-1]
    return {
        "price": price,
        "change_pct": (price / ordered[-2][1] - 1) * 100 if len(ordered) > 1 else None,
        "closes": [close for _, close in ordered],
        "date": day,
        "source": source,
        "stale": feed.get("stale", False),
    }


class ChartHistory:
    def __init__(self):
        self.cache = {}
        self.lock = Lock()

    def read(self, client, qualified, key, reserve):
        exchange, code = qualified.split(":", 1)
        series = FRED_SERIES.get(qualified)
        with self.lock:
            cached = self.cache.get(qualified)
            if cached and cached[0] > monotonic():
                return cached[1]
        if series:
            source, candles, period = "FRED · daily reference close", False, 3600
            bars = fred_history(client, series)
        elif exchange in CRYPTO_EXCHANGES and code.isalnum():
            source, candles, period = exchange, True, 120
            bars = spot_history(client, exchange, code)
        elif exchange in ALPHA_EXCHANGES and key:
            source, candles, period = "Alpha Vantage · daily", True, 3600
            bars = alpha_history(client, code.replace("_", "."), key, reserve)
        else:
            return None
        ordered = sorted(
            {row["time"]: row for row in bars}.values(), key=lambda row: row["time"]
        )[-370:]
        if len(ordered) < 2:
            raise ValueError("Insufficient chart data")
        result = {"source": source, "candles": candles, "bars": ordered}
        with self.lock:
            if len(self.cache) >= 100:
                self.cache.pop(next(iter(self.cache)))
            self.cache[qualified] = (monotonic() + period, result)
        return result
