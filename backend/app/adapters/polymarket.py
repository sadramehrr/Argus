import json
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation

from backend.app.adapters.http import SourceError, get, request

GAMMA = "https://gamma-api.polymarket.com"
MIDPOINTS = "https://clob.polymarket.com/midpoints"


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
    for event in data.get("events") or []:
        for market in event.get("markets") or []:
            market_id = str(market.get("id", ""))
            if not market_id.isascii() or not market_id.isdecimal():
                continue
            if (
                market.get("closed")
                or market.get("active") is False
                or market.get("acceptingOrders") is False
                or not market.get("question")
            ):
                continue
            items.setdefault(
                market_id,
                {
                    "gamma_market_id": market_id,
                    "question": market["question"],
                    "event_title": event.get("title"),
                    "end_at_utc": market.get("endDate") or event.get("endDate"),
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
    for row in rows:
        market_id = str(row.get("id", ""))
        if not (market_id.isascii() and market_id.isdecimal() and row.get("question")):
            continue
        if (
            row.get("closed")
            or row.get("active") is False
            or row.get("acceptingOrders") is False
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
    markets = [market for row in rows if (market := preview_market(row)) is not None]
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
    preview = preview_event({**row, **event, "title": row["question"]}, [row])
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
    hours, fidelity = {
        "1h": (1, 1),
        "1d": (24, 5),
        "1w": (168, 30),
        "1m": (None, 120),
        "all": (None, 1440),
    }[interval]
    body = {"markets": assets, "fidelity": fidelity}
    if hours is not None:
        body.update(start_ts=end - hours * 3600, end_ts=end)
    else:
        body["interval"] = "1m" if interval == "1m" else "max"
    response = client.post(
        "https://clob.polymarket.com/batch-prices-history", json=body
    )
    response.raise_for_status()
    history = response.json()["history"]
    series = {}
    for asset in assets:
        points = {}
        for row in history.get(asset, []):
            value = row.get("p")
            stamp = row.get("t")
            if (
                isinstance(stamp, int)
                and 0 < stamp <= end
                and isinstance(value, (float, int))
                and 0 <= value <= 1
            ):
                points[stamp] = value
        series[asset] = [{"t": stamp, "p": points[stamp]} for stamp in sorted(points)]
    return {"series": series}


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
