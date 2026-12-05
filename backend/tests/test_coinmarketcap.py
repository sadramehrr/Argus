from datetime import UTC, datetime, timedelta

import httpx

from backend.app.adapters.coinmarketcap import CryptoHeatmap


def listing(timestamp, change):
    return {
        "id": 1,
        "symbol": "BTC",
        "name": "Bitcoin",
        "quotes": [
            {
                "name": "USD",
                "price": 50_000,
                "marketCap": 1_000_000_000,
                "volume24h": 250_000,
                "percentChange24h": change,
                "lastUpdated": timestamp,
            }
        ],
    }


def test_heatmap_refresh_preserves_quote_timestamps_and_rejects_older_updates():
    now = datetime.now(UTC)
    yesterday = now - timedelta(days=1)
    responses = iter(
        [
            listing(yesterday.isoformat(), -6),
            listing(now.isoformat(), 2),
            listing(yesterday.isoformat(), -6),
            listing(None, 3),
        ]
    )

    def handle(request):
        assert request.url.host == "api.coinmarketcap.com"
        assert request.url.params["limit"] == "20"
        return httpx.Response(
            200,
            json={
                "status": {"error_code": "0", "timestamp": now.isoformat()},
                "data": {"cryptoCurrencyList": [next(responses)]},
            },
        )

    feed = CryptoHeatmap()
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        old = feed.read(client)
        assert old["updated_at"] == yesterday and old["stale"]

        feed.refresh_after = 0
        current = feed.read(client)
        assert current["updated_at"] == now and not current["stale"]
        assert current["items"][0]["change_pct"] == 2
        assert current["items"][0]["volume_24h"] == 250_000

        for _ in range(2):
            feed.refresh_after = 0
            fallback = feed.read(client)
            assert fallback == {**current, "stale": True}
