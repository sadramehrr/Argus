import csv
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from io import StringIO

from backend.app.adapters.http import SourceError, get

URL = "https://www.alphavantage.co/query"
SOURCE_URL = "https://www.alphavantage.co/documentation/#earnings"


def optional_number(value: str | None) -> Decimal | None:
    if value is None or value.strip().lower() in {"", "none", "null", "n/a", "nan"}:
        return None
    result = Decimal(value.strip())
    if not result.is_finite():
        raise ValueError("Number must be finite")
    return result


@dataclass(frozen=True)
class Earnings:
    ticker: str
    fiscal_period_end: date
    report_date: date
    eps_estimate: Decimal | None
    eps_actual: Decimal | None = None


class AlphaVantage:
    def __init__(self, client, api_key, reserve):
        self.client = client
        self.api_key = api_key
        self.reserve = reserve

    def fetch(self, function, **params):
        if not self.api_key:
            raise SourceError("missing_alpha_vantage_key")
        response = get(
            self.client,
            URL,
            params={"function": function, "apikey": self.api_key, **params},
            reserve=self.reserve,
        )
        if response.text.lstrip().startswith("{"):
            payload = response.json()
            if "Note" in payload or "Information" in payload:
                message = str(payload.get("Note") or payload.get("Information")).lower()
                if any(
                    marker in message
                    for marker in ("rate limit", "frequency", "per day")
                ):
                    raise SourceError("alpha_vantage_quota")
                raise SourceError("alpha_vantage_unavailable")
            if "Error Message" in payload:
                raise SourceError("alpha_vantage_rejected")
        return response

    def calendar(self, tickers: set[str]) -> list[Earnings]:
        response = self.fetch("EARNINGS_CALENDAR", horizon="3month")
        reader = csv.DictReader(StringIO(response.text.lstrip("\ufeff")))
        required = {"symbol", "reportDate", "fiscalDateEnding", "estimate"}
        if not required.issubset(reader.fieldnames or ()):
            raise ValueError("Unexpected earnings calendar columns")
        return [
            Earnings(
                row["symbol"].strip(),
                date.fromisoformat(row["fiscalDateEnding"]),
                date.fromisoformat(row["reportDate"]),
                optional_number(row["estimate"]),
            )
            for row in reader
            if row["symbol"] and row["symbol"].strip() in tickers
        ]

    def results(self, ticker: str) -> list[Earnings]:
        payload = self.fetch("EARNINGS", symbol=ticker).json()
        if payload.get("symbol") != ticker or not isinstance(
            payload.get("quarterlyEarnings"), list
        ):
            raise ValueError("Unexpected earnings history shape")
        return [
            Earnings(
                ticker,
                date.fromisoformat(row["fiscalDateEnding"]),
                date.fromisoformat(row["reportedDate"]),
                optional_number(row.get("estimatedEPS")),
                optional_number(row.get("reportedEPS")),
            )
            for row in payload["quarterlyEarnings"]
        ]
