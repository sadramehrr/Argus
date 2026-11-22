import json
from dataclasses import dataclass
from datetime import datetime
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
                or not market.get("question")
            ):
                continue
            items.setdefault(
                market_id,
                {
                    "gamma_market_id": market_id,
                    "question": market["question"],
                    "event_title": event.get("title"),
                    "end_at_utc": market.get("endDate"),
                },
            )
    return {
        "items": list(items.values())[:100],
        "has_more": bool((data.get("pagination") or {}).get("hasMore")) and page < 20,
    }


def number(value) -> Decimal | None:
    if value is None or value == "":
        return None
    parsed = Decimal(str(value))
    if not parsed.is_finite():
        raise ValueError("Expected a finite value")
    return parsed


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
