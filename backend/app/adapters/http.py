from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from random import uniform
from time import sleep

import httpx


class SourceError(Exception):
    def __init__(self, code: str, retry_at: datetime | None = None):
        super().__init__(code)
        self.code = code
        self.retry_at = retry_at


def get(
    client: httpx.Client, url: str, *, reserve=None, params=None, headers=None
) -> httpx.Response:
    for attempt in range(3):
        if reserve is not None:
            reserve()
        try:
            response = client.get(url, params=params, headers=headers)
        except httpx.TransportError:
            if attempt == 2:
                raise SourceError("transport_error") from None
        else:
            if response.is_success or (headers and response.status_code == 304):
                return response
            if response.status_code == 429:
                now = datetime.now(UTC)
                retry_at = now + timedelta(hours=1)
                header = response.headers.get("Retry-After", "")
                if header.isdecimal():
                    retry_at = now + timedelta(seconds=int(header))
                elif header:
                    try:
                        retry_at = parsedate_to_datetime(header).astimezone(UTC)
                    except (TypeError, ValueError, OverflowError):
                        pass
                raise SourceError("rate_limited", retry_at)
            if response.status_code < 500 or attempt == 2:
                raise SourceError(f"http_{response.status_code}")
        sleep(0.25 * 2**attempt + uniform(0, 0.15))
    raise AssertionError("Retry loop exhausted")
