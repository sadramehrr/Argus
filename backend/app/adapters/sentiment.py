from datetime import UTC, datetime, timedelta

from backend.app.adapters.http import SourceError, get

URL = "https://api.alternative.me/fng/"


def fear_and_greed(client):
    payload = get(client, URL, params={"limit": 2}).json()
    if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
        raise SourceError("fear_and_greed_invalid")
    now = datetime.now(UTC)
    readings = {}
    for row in payload["data"]:
        if not isinstance(row, dict):
            continue
        value, timestamp = str(row.get("value")), str(row.get("timestamp"))
        classification = row.get("value_classification")
        if not (
            value.isascii()
            and value.isdecimal()
            and len(value) <= 3
            and timestamp.isascii()
            and timestamp.isdecimal()
            and len(timestamp) <= 10
            and isinstance(classification, str)
            and 0 < len(classification.strip()) <= 40
        ):
            continue
        score = int(value)
        at = datetime.fromtimestamp(int(timestamp), UTC)
        if 0 <= score <= 100 and at <= now:
            readings.setdefault(at, (score, classification.strip()))
    if not readings:
        raise SourceError("fear_and_greed_unavailable")
    latest, *earlier = sorted(readings, reverse=True)
    score, classification = readings[latest]
    return {
        "score": score,
        "classification": classification,
        "observed_at": latest,
        "change": score - readings[earlier[0]][0] if earlier else None,
    }


def sentiment_is_old(observed_at):
    return datetime.now(UTC) - observed_at >= timedelta(hours=36)
