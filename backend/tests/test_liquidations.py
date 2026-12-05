from datetime import UTC, datetime

import httpx

from backend.app.adapters.liquidations import Liquidations, select_contracts, summarize


def test_liquidations_without_key_skip_the_provider():
    def handle(_request):
        raise AssertionError("Unexpected provider request")

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert Liquidations().read(client, "") == {"configured": False}


def test_contract_selection_uses_one_perpetual_per_exchange_and_coin():
    exchanges = [{"name": "Binance", "code": "BN"}, {"name": "OKX", "code": "OK"}]
    markets = [
        {
            "symbol": symbol,
            "exchange": exchange,
            "base_asset": "BTC",
            "quote_asset": quote,
            "is_perpetual": perpetual,
        }
        for symbol, exchange, quote, perpetual in (
            ("dated", "BN", "USDT", False),
            ("usd", "BN", "USD", True),
            ("usdt", "BN", "USDT", True),
            ("other", "OK", "USDC", True),
        )
    ]
    assert select_contracts(exchanges, markets) == {
        "usdt": ("Binance", "BTC"),
        "other": ("OKX", "BTC"),
    }


def test_reported_totals_use_closed_minutes_and_label_partial_coverage():
    end = 1_800_000_000
    contracts = {
        "one": ("Binance", "BTC"),
        "two": ("OKX", "BTC"),
        "missing": ("OKX", "ETH"),
    }
    data = summarize(
        [
            {
                "symbol": "one",
                "history": [{"t": end - i * 60, "l": 2, "s": 0} for i in range(1, 61)],
            },
            {
                "symbol": "two",
                "history": [
                    {"t": end - 60, "l": 1, "s": 8},
                    {"t": end, "l": 100, "s": 100},
                ],
            },
            {"symbol": "missing", "history": [{"t": end - 60, "l": 7}]},
        ],
        contracts,
        datetime.fromtimestamp(end, UTC),
    )
    recent = data["windows"]["1h"]
    assert recent["total"] == {
        "name": "Tracked markets",
        "total": 129,
        "long": 121,
        "short": 8,
    }
    assert recent["coins"] == [{"name": "BTC", "total": 129, "long": 121, "short": 8}]
    assert recent["reported_markets"] == 2 and recent["complete_markets"] == 1
    assert data["markets"] == 3 and data["as_of"].timestamp() == end


def test_api_requests_dollars_and_retains_snapshot_after_failure():
    good = True

    def handle(request):
        assert request.headers["api_key"] == "fixture"
        endpoint = request.url.path.rsplit("/", 1)[-1]
        if endpoint == "exchanges":
            return httpx.Response(200, json=[{"name": "Binance", "code": "BN"}])
        if endpoint == "future-markets":
            return httpx.Response(
                200,
                json=[
                    {
                        "symbol": "fixture",
                        "exchange": "BN",
                        "base_asset": "BTC",
                        "quote_asset": "USDT",
                        "is_perpetual": True,
                    }
                ],
            )
        assert request.url.params["convert_to_usd"] == "true"
        assert request.url.params["symbols"] == "fixture"
        if not good:
            return httpx.Response(429, headers={"Retry-After": "120"})
        return httpx.Response(
            200,
            json=[
                {
                    "symbol": "fixture",
                    "history": [{"t": int(request.url.params["to"]), "l": 0, "s": 0}],
                }
            ],
        )

    feed = Liquidations()
    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        first = feed.read(client, "fixture")
        assert not first["stale"] and first["windows"]["1h"]["total"]["total"] == 0
        good = False
        feed.refresh_after = 0
        assert feed.read(client, "fixture") == {**first, "stale": True}
