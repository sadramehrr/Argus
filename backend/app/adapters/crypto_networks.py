from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from math import isfinite
from threading import Lock
from time import monotonic
from urllib.parse import quote

import httpx

from backend.app.adapters.http import SourceError

LLAMA = "https://api.llama.fi/v2"
DAY = 86_400
REPOSITORIES = {
    "Bitcoin": "bitcoin/bitcoin",
    "Ethereum": "ethereum/go-ethereum",
    "Solana": "anza-xyz/agave",
    "BNB Chain": "bnb-chain/bsc",
    "Arbitrum": "OffchainLabs/nitro",
    "OP Stack": "ethereum-optimism/optimism",
    "Avalanche": "ava-labs/avalanchego",
}


class CachedFeed:
    def __init__(self, fetch, ttl):
        self.fetch = fetch
        self.ttl = ttl
        self.value = None
        self.stale = False
        self.refresh_after = 0
        self.lock = Lock()

    def read(self, client):
        with self.lock:
            if monotonic() >= self.refresh_after:
                try:
                    self.value = self.fetch(client)
                    self.stale = False
                except (httpx.HTTPError, SourceError, KeyError, TypeError, ValueError):
                    self.stale = True
                self.refresh_after = monotonic() + (120 if self.stale else self.ttl)
            if self.value is None:
                raise SourceError("crypto_feed_unavailable")
            return {**self.value, "stale": self.stale}


def json_data(client, url):
    response = client.get(url, headers={"Accept": "application/json"})
    response.raise_for_status()
    return response.json()


def value_present(value):
    return isinstance(value, (float, int)) and isfinite(value) and value >= 0


def summarize_history(payload):
    daily = {
        row["date"] // DAY: row["tvl"]
        for row in sorted(payload, key=lambda row: row["date"])
        if value_present(row["tvl"]) and isinstance(row["date"], int)
    }
    if not daily:
        raise ValueError("No reported TVL snapshots")
    latest = max(daily)

    def change(days):
        previous = daily.get(latest - days)
        return (daily[latest] / previous - 1) * 100 if previous else None

    return {
        "date": datetime.fromtimestamp(latest * DAY, UTC).date().isoformat(),
        "tvl": daily[latest],
        "change_1d": change(1),
        "change_7d": change(7),
        "series": [
            {"day": day, "tvl": value}
            for day, value in daily.items()
        ],
    }


def current_network_metrics(client):
    ranked = sorted(
        (
            row
            for row in json_data(client, f"{LLAMA}/chains")
            if value_present(row["tvl"])
        ),
        key=lambda row: row["tvl"],
        reverse=True,
    )
    if not ranked:
        raise SourceError("defillama_unavailable")
    return {
        "items": [{"name": row["name"], "tvl": row["tvl"]} for row in ranked[:10]],
        "checked_at": datetime.now(UTC),
    }


def network_metrics(client):
    ranked = current_network_metrics(client)["items"]

    def history(name):
        suffix = f"/{quote(name, safe='')}" if name else ""
        try:
            return summarize_history(
                json_data(client, f"{LLAMA}/historicalChainTvl{suffix}")
            )
        except (httpx.HTTPError, KeyError, TypeError, ValueError, OverflowError):
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        total, *snapshots = pool.map(history, [None, *(row["name"] for row in ranked)])
    if not ranked and total is None:
        raise SourceError("defillama_unavailable")
    return {
        "total": total,
        "items": [
            {"name": row["name"], "tvl": row["tvl"], "history": snapshot}
            for row, snapshot in zip(ranked, snapshots, strict=True)
        ],
    }


def network_releases(client):
    def latest(item):
        network, repo = item
        try:
            release = json_data(
                client, f"https://api.github.com/repos/{repo}/releases/latest"
            )
            published = datetime.fromisoformat(release["published_at"])
            return {
                "network": network,
                "version": release["tag_name"],
                "title": release.get("name") or release["tag_name"],
                "published_at": published.isoformat(),
                "url": release["html_url"],
            }
        except (httpx.HTTPError, KeyError, TypeError, ValueError):
            return None

    with ThreadPoolExecutor(max_workers=7) as pool:
        items = [item for item in pool.map(latest, REPOSITORIES.items()) if item]
    if not items:
        raise SourceError("releases_unavailable")
    return {
        "items": sorted(items, key=lambda item: item["published_at"], reverse=True),
        "partial": len(items) < len(REPOSITORIES),
    }
