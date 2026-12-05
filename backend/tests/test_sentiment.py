from datetime import UTC, datetime, timedelta

import httpx

from backend.app.adapters.sentiment import fear_and_greed


def test_fear_and_greed_uses_reported_scores_and_ignores_invalid_readings():
    current = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=1)

    def row(at, value):
        return {
            "timestamp": str(int(at.timestamp())),
            "value": value,
            "value_classification": "Extreme Fear",
        }

    def handle(request):
        assert request.url.params["limit"] == "2"
        return httpx.Response(
            200,
            json={
                "data": [
                    row(current - timedelta(days=1), "6"),
                    row(current + timedelta(days=1), "11"),
                    row(current, "9"),
                    row(current, "110"),
                ]
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handle)) as client:
        assert fear_and_greed(client) == {
            "score": 9,
            "classification": "Extreme Fear",
            "observed_at": current,
            "change": 3,
        }
