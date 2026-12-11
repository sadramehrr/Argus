import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

import httpx

from backend.app.adapters.http import SourceError, get, request

GAMMA = "https://gamma-api.polymarket.com"
MIDPOINTS = "https://clob.polymarket.com/midpoints"
PRICE_HISTORY = "https://data-api.polymarket.com/v2/prices-history"


@dataclass(frozen=True)
class MarketMetadata:
    fields: dict
    outcomes: list[tuple[str, str, str]]


def array(value) -> list:
    if isinstance(value, str):
        value = json.loads(value)
    if not isinstance(value, list):
        raise TypeError("Expected a Gamma array")
    return value


def deadline_passed(value, now):
    if not isinstance(value, str):
        return False
    try:
        end = datetime.fromisoformat(value)
    except ValueError:
        return False
    if end.tzinfo is None:
        end = end.replace(tzinfo=UTC)
        if len(value) == 10:
            end += timedelta(days=1)
    return end <= now


def search_markets(client, query: str, page: int):
    data = get(
        client,
        f"{GAMMA}/public-search",
        params={
            "q": query,
            "page": page,
            "limit_per_type": 10,
            "events_status": "active",
            "keep_closed_markets": 0,
            "search_tags": "false",
            "search_profiles": "false",
        },
    ).json()
    items = {}
    now = datetime.now(UTC)
    for event in data.get("events") or []:
        for market in event.get("markets") or []:
            end = market.get("endDate") or event.get("endDate")
            market_id = str(market.get("id", ""))
            if not market_id.isascii() or not market_id.isdecimal():
                continue
            if (
                market.get("closed")
                or market.get("active") is False
                or market.get("acceptingOrders") is False
                or not market.get("question")
                or deadline_passed(end, now)
            ):
                continue
            items.setdefault(
                market_id,
                {
                    "gamma_market_id": market_id,
                    "question": market["question"],
                    "event_title": event.get("title"),
                    "end_at_utc": end,
                },
            )
    return {
        "items": list(items.values()),
        "has_more": bool((data.get("pagination") or {}).get("hasMore")) and page < 20,
    }


def discover_markets(client):
    rows = get(
        client,
        f"{GAMMA}/markets",
        params={
            "closed": "false",
            "order": "volume24hr",
            "ascending": "false",
            "limit": 35,
        },
    ).json()
    if not isinstance(rows, list):
        raise TypeError("Expected a Polymarket market list")
    items = []
    now = datetime.now(UTC)
    for row in rows:
        market_id = str(row.get("id", ""))
        if not (market_id.isascii() and market_id.isdecimal() and row.get("question")):
            continue
        if (
            row.get("closed")
            or row.get("active") is False
            or row.get("acceptingOrders") is False
            or deadline_passed(row.get("endDate"), now)
        ):
            continue
        items.append(
            {
                "gamma_market_id": market_id,
                "question": row["question"],
                "end_at_utc": row.get("endDate"),
                "volume_24h": row.get("volume24hr"),
            }
        )
    return {"items": items}


def number(value) -> Decimal | None:
    if value is None or value == "":
        return None
    parsed = Decimal(str(value))
    if not parsed.is_finite():
        raise ValueError("Expected a finite value")
    return parsed


def preview_market(row):
    market_id = str(row.get("id", ""))
    if not market_id.isascii() or not market_id.isdecimal() or not row.get("question"):
        return None
    if (
        row.get("closed")
        or row.get("active") is False
        or row.get("acceptingOrders") is False
    ):
        return None
    tokens = (
        row.get("positionIds")
        if row.get("version") == "v2"
        else row.get("clobTokenIds")
    )
    labels = array(row["outcomes"]) if row.get("outcomes") else []
    ids = array(tokens) if tokens else []
    prices = array(row["outcomePrices"]) if row.get("outcomePrices") else []
    outcomes = []
    for index, (label, asset_id) in enumerate(zip(labels, ids)):
        if (
            not isinstance(label, str)
            or not isinstance(asset_id, str)
            or not asset_id.isascii()
            or not asset_id.isdecimal()
        ):
            continue
        try:
            price = number(prices[index]) if index < len(prices) else None
        except (InvalidOperation, ValueError):
            price = None
        outcomes.append(
            {
                "id": asset_id,
                "label": label,
                "price": float(price)
                if price is not None and 0 <= price <= 1
                else None,
            }
        )
    return {
        "id": market_id,
        "question": row["question"],
        "label": row.get("groupItemTitle"),
        "outcomes": outcomes,
    }


def preview_event(event, rows):
    now = datetime.now(UTC)
    markets = [
        market
        for row in rows
        if not deadline_passed(row.get("endDate") or event.get("endDate"), now)
        and (market := preview_market(row)) is not None
    ]
    if not markets:
        return None
    return {
        "id": str(event.get("id") or markets[0]["id"]),
        "title": event.get("title") or markets[0]["question"],
        "url": f"https://polymarket.com/event/{event['slug']}"
        if event.get("slug")
        else None,
        "end": event.get("endDate"),
        "volume": event.get("volume"),
        "markets": markets,
    }


def finance_events(client, category):
    tags = {"rates": "fed-rates", "earnings": "earnings", "inflation": "inflation"}
    response = client.get(
        f"{GAMMA}/events",
        params={
            "tag_slug": tags[category],
            "active": "true",
            "closed": "false",
            "order": "volume24hr",
            "ascending": "false",
            "end_date_min": datetime.now(UTC).isoformat(),
            "limit": 14,
        },
    )
    response.raise_for_status()
    items = []
    for event in response.json():
        item = preview_event(event, event.get("markets") or [])
        if item:
            items.append(item)
    return {"items": items}


def market_preview(client, market_id):
    response = client.get(f"{GAMMA}/markets", params={"id": market_id})
    response.raise_for_status()
    rows = response.json()
    if not rows or str(rows[0].get("id")) != market_id:
        return None
    row = rows[0]
    event = (row.get("events") or [{}])[0]
    preview = preview_event(
        {
            **row,
            **event,
            "title": row["question"],
            "endDate": row.get("endDate") or event.get("endDate"),
        },
        [row],
    )
    if (
        preview
        and event.get("slug")
        and event["slug"] != row.get("slug")
        and row.get("slug")
    ):
        preview["url"] += f"/{row['slug']}"
    return preview


def price_history(client, assets, interval):
    end = int(datetime.now(UTC).timestamp())
    bucket = {"1h": 60, "1d": 300, "1w": 1800, "1m": 1800, "all": None}[interval]

    def read(asset):
        params = {
            "token_id": asset,
            "interval": "max" if interval == "all" else interval,
        }
        if bucket is not None:
            params["bucket_seconds"] = bucket
        points = {}
        try:
            for _ in range(3):
                response = client.get(PRICE_HISTORY, params=params)
                response.raise_for_status()
                payload = response.json()
                for row in payload["data"]:
                    value, stamp = row.get("price"), row.get("timestamp")
                    if (
                        type(stamp) is int
                        and 0 < stamp <= end
                        and type(value) in (float, int)
                        and 0 <= value <= 1
                    ):
                        points[stamp] = value
                cursor = payload["pagination"].get("next_cursor")
                if not cursor:
                    return [
                        {"t": stamp, "p": points[stamp]} for stamp in sorted(points)
                    ]
                params["cursor"] = cursor
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            return None
        return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        values = list(pool.map(read, assets))
    partial = any(value is None for value in values)
    if partial and not any(values):
        raise SourceError("polymarket_price_history_unavailable")
    return {
        "series": dict(zip(assets, (value or [] for value in values), strict=True)),
        "partial": partial,
    }


def market_metadata(client, market_id: str) -> MarketMetadata:
    url = f"{GAMMA}/markets/{market_id}"
    rows = get(client, f"{GAMMA}/markets", params={"id": market_id}).json(
        parse_float=Decimal
    )
    if not rows:
        raise SourceError("http_404")
    if not isinstance(rows, list) or len(rows) != 1:
        raise ValueError("Unexpected Gamma market results")
    data = rows[0]
    if str(data["id"]) != market_id or not data["slug"] or not data["question"]:
        raise ValueError("Incomplete Gamma identity")
    version = data.get("version") or ("v2" if data.get("positionIds") else "v1")
    if version not in {"v1", "v2"}:
        raise ValueError("Unknown Polymarket protocol")
    id_field, id_type = (
        ("positionIds", "position_id")
        if version == "v2"
        else ("clobTokenIds", "clob_token_id")
    )
    if data.get("umaResolutionStatus") == "resolved":
        status = "resolved"
    elif data.get("closed") is True:
        status = "closed"
    elif data.get("active") is True and data.get("acceptingOrders") is not False:
        status = "open"
    else:
        status = "suspended"

    outcomes = []
    if data.get(id_field):
        labels, ids = array(data["outcomes"]), array(data[id_field])
        if (
            len(labels) != len(ids)
            or not 2 <= len(ids) <= 10
            or len(set(ids)) != len(ids)
        ):
            raise ValueError("Mismatched outcome IDs")
        for label, asset in zip(labels, ids, strict=True):
            if (
                not isinstance(label, str)
                or not isinstance(asset, str)
                or not asset.isdecimal()
            ):
                raise ValueError("Invalid outcome label or ID")
            outcomes.append((label, asset, id_type))
    elif status == "open":
        raise ValueError("Open market has no outcomes")

    event = (data.get("events") or [{}])[0]
    end = datetime.fromisoformat(data["endDate"]) if data.get("endDate") else None
    if end is not None and end.utcoffset() is None:
        raise ValueError("Gamma endDate has no timezone")
    return MarketMetadata(
        {
            "gamma_event_id": str(event["id"]) if event.get("id") is not None else None,
            "condition_id": data.get("conditionId"),
            "protocol_version": version,
            "slug": data["slug"],
            "question": data["question"],
            "category": data.get("category")
            or event.get("category")
            or "uncategorized",
            "end_at_utc": end,
            "status": status,
            "volume_24h": number(data.get("volume24hr")),
            "volume_total": number(data.get("volumeNum", data.get("volume"))),
            "source_url": (
                f"https://polymarket.com/event/{event['slug']}/{data['slug']}"
                if event.get("slug") and event["slug"] != data["slug"]
                else f"https://polymarket.com/event/{event['slug']}"
                if event.get("slug")
                else url
            ),
        },
        outcomes,
    )


def midpoints(client, asset_ids: set[str]) -> dict[str, int]:
    response = request(
        client,
        "POST",
        MIDPOINTS,
        json=[{"token_id": asset} for asset in sorted(asset_ids)],
    ).json(parse_float=Decimal)
    if not isinstance(response, dict):
        raise TypeError("Expected a CLOB midpoint map")
    prices = {}
    for asset in asset_ids:
        try:
            value = number(response.get(asset))
        except (InvalidOperation, ValueError):
            continue
        if value is not None and 0 <= value <= 1:
            prices[asset] = round(value * 1_000_000)
    return prices
