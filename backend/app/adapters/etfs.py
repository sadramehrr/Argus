from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from functools import partial
from math import isfinite

from backend.app.adapters.crypto_networks import CachedFeed
from backend.app.adapters.http import SourceError, get

BASE = "https://api.coinmarketcap.com/data-api/v3/etf"
CATEGORIES = ("all", "btc", "eth", "sol", "xrp", "hype")
FLOW_ASSETS = ("btc", "eth", "sol", "hype")
RANGES = ("30d", "1y", "all")


def numeric(value):
    return value if type(value) in (int, float) and isfinite(value) else None


def day(timestamp):
    try:
        value = int(timestamp)
        if value <= 0:
            return None
        return (
            datetime.fromtimestamp(
                value / (1000 if value >= 100_000_000_000 else 1), UTC
            )
            .date()
            .isoformat()
        )
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def request_data(client, path, category, **params):
    payload = get(
        client, f"{BASE}/{path}", params={"category": category, **params}
    ).json()
    if str(payload["status"]["error_code"]) != "0":
        raise SourceError("coinmarketcap_etfs_unavailable")
    return payload["data"]


def metrics(client, category):
    payload = request_data(client, "netflow/metrics", category, convertId=2781)
    return {
        key: {"date": day(row.get("timestamp")), "value": numeric(row.get("value"))}
        for key, row in payload.items()
        if isinstance(row, dict)
    }


def chart(client, category, period, path):
    payload = request_data(client, path, category, range=period, convertId=2781)
    ratio = path == "aum/market-cap/ratio"
    index = next(
        (
            i
            for i, item in enumerate(payload.get("configs", []))
            if item["type"] == category
        ),
        None,
    )
    rows = {}
    for row in payload["points"]:
        date = day(row.get("timestamp"))
        value = numeric(row.get("value"))
        if ratio:
            values = row.get("points", [])
            value = (
                numeric(values[index])
                if index is not None and index < len(values)
                else None
            )
        if date and value is not None:
            rows[date] = {
                "date": date,
                "value": value,
                "btc": numeric(row.get("btcValue")),
                "eth": numeric(row.get("ethValue")),
            }
    return {
        "points": [rows[date] for date in sorted(rows)],
        "aggregation": payload.get("aggregation"),
    }


def funds(client, category):
    payload = request_data(client, "list", category, start=1, size=50)
    return {
        "items": [
            {
                "id": row["tickerId"],
                "ticker": row["ticker"],
                "name": row["name"],
                "type": row.get("type"),
                "category": row.get("etfCategory"),
                "price": numeric(row.get("price")),
                "volume": numeric(row.get("volume")),
                "aum": numeric(row.get("aum")),
                "market_cap": numeric(row.get("marketcap")),
                "premium": numeric(row.get("premiumDiscount")),
                "fee": numeric(row.get("netFee")),
                "country": row.get("country"),
            }
            for row in payload
        ]
    }


def fund_flows(client, category):
    payload = request_data(client, "detail/netflow/list", category, page=1, size=30)
    rows = sorted(
        payload["points"], key=lambda row: day(row.get("date")) or "", reverse=True
    )
    latest = next(
        (
            row
            for row in rows
            if day(row.get("date"))
            and any(
                isinstance(value, dict) and numeric(value.get("usd")) is not None
                for value in row.values()
            )
        ),
        {},
    )
    totals = next((row for row in rows if row.get("date") == "0"), {})
    tickers = (latest.keys() | totals.keys()) - {"date", "total"}
    return {
        "date": day(latest.get("date")),
        "items": [
            {
                "ticker": ticker,
                "flow": numeric(latest.get(ticker, {}).get("usd")),
                "cumulative": numeric(totals.get(ticker, {}).get("usd")),
            }
            for ticker in sorted(tickers)
        ],
    }


def flow_history(client, category):
    size = 100
    read = partial(request_data, client, "detail/netflow/list", category, size=size)
    first = read(page=1)
    pages = (int(first["totalCount"]) + size - 1) // size
    rows = list(first["points"])
    if pages > 1:
        with ThreadPoolExecutor(max_workers=4) as pool:
            for part in pool.map(lambda number: read(page=number), range(2, pages + 1)):
                rows.extend(part["points"])

    history = {}
    tickers = set()
    for row in rows:
        date = day(row.get("date"))
        if not date:
            continue
        flows = {
            ticker: amount
            for ticker, quote in row.items()
            if ticker not in {"date", "total"}
            and isinstance(quote, dict)
            and (amount := numeric(quote.get("usd"))) is not None
        }
        provider_total = row.get("total")
        total = (
            numeric(provider_total.get("usd"))
            if isinstance(provider_total, dict)
            else None
        )
        if total is not None or flows:
            history[date] = {"date": date, "total": total, "funds": flows}
            tickers.update(flows)
    return {
        "points": [history[date] for date in sorted(history)],
        "tickers": sorted(tickers),
    }


class EtfFeed:
    def __init__(self):
        self.overview = {
            (category, key): CachedFeed(partial(fetch, category=category), 120)
            for category in CATEGORIES
            for key, fetch in (
                ("summary", metrics),
                ("funds", funds),
                ("fund_flows", fund_flows),
            )
        }
        self.charts = {
            (category, period, key): CachedFeed(
                partial(chart, category=category, period=period, path=path), 120
            )
            for category in CATEGORIES
            for period in RANGES
            for key, path in (
                ("flow", "overview/netflow/chart"),
                ("aum", "overview/aum/chart"),
                ("ratio", "aum/market-cap/ratio"),
            )
        }
        self.flow_history = {
            category: CachedFeed(partial(flow_history, category=category), 600)
            for category in CATEGORIES
        }

    def flow_by_asset(self, client):
        def read_asset(asset):
            try:
                return self.flow_history[asset].read(client)
            except SourceError:
                return None

        rows = {}
        tickers = []
        stale = False
        with ThreadPoolExecutor(max_workers=len(FLOW_ASSETS)) as pool:
            for asset, data in zip(
                FLOW_ASSETS, pool.map(read_asset, FLOW_ASSETS), strict=True
            ):
                points = (
                    [point for point in data["points"] if point["total"] is not None]
                    if data
                    else []
                )
                if not points:
                    continue
                stale |= data["stale"]
                tickers.append(asset)
                for point in points:
                    rows.setdefault(point["date"], {})[asset] = point["total"]
        if not rows:
            raise SourceError("coinmarketcap_etfs_unavailable")
        return {
            "points": [
                {"date": date, "total": sum(values.values()), "funds": values}
                for date, values in sorted(rows.items())
            ],
            "tickers": tickers,
            "stale": stale,
        }

    def read(self, client, category, period, include_funds=True):
        overview_keys = (
            ("summary", "funds", "fund_flows") if include_funds else ("summary",)
        )
        sections = {
            **{key: self.overview[category, key] for key in overview_keys},
            **{
                key: self.charts[category, period, key]
                for key in ("flow", "aum", "ratio")
            },
        }

        def read(feed):
            try:
                return feed.read(client)
            except SourceError:
                return None

        with ThreadPoolExecutor(max_workers=len(sections)) as pool:
            result = dict(zip(sections, pool.map(read, sections.values()), strict=True))
        if not any(result.values()):
            raise SourceError("coinmarketcap_etfs_unavailable")
        return result
