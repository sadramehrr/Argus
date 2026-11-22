import csv
from collections.abc import Iterable
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal, Protocol

from pydantic import AwareDatetime, BaseModel, Field, HttpUrl, model_validator

from backend.app.adapters.earnings import optional_number
from backend.app.config import NonEmpty


class Unlock(BaseModel):
    source_name: NonEmpty
    source_record_id: NonEmpty
    source_url: HttpUrl
    source_published_at_utc: AwareDatetime | None = None
    token_canonical_id: NonEmpty
    tranche_key: NonEmpty | None = None
    unlock_date: date
    unlocks_at: AwareDatetime | None = None
    amount: Decimal | None = Field(default=None, ge=0)
    amount_unit: NonEmpty | None = None
    pct_total_supply: Decimal | None = Field(default=None, ge=0, le=100)
    pct_circulating_supply: Decimal | None = Field(default=None, ge=0)
    supply_basis_asof: AwareDatetime | None = None
    status: Literal["tentative", "scheduled", "completed", "cancelled"]
    coverage: Literal["curated", "provider"]

    @model_validator(mode="after")
    def validate_units_and_date(self):
        if (self.amount is None) != (self.amount_unit is None):
            raise ValueError("Amount and unit must be supplied together")
        if self.unlocks_at is not None and self.unlocks_at.date() != self.unlock_date:
            raise ValueError("Local timestamp date must match unlock_date")
        return self


class UnlockProvider(Protocol):
    def records(self) -> Iterable[Unlock]: ...


class CuratedUnlocks:
    def __init__(self, path: Path):
        self.path = path

    def records(self) -> Iterable[Unlock]:
        mandatory = {
            "source_record_id",
            "source_url",
            "token_canonical_id",
            "unlock_date",
            "status",
        }
        seen = set()
        with self.path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream)
            if not mandatory.issubset(reader.fieldnames or ()):
                raise ValueError("Missing required unlock columns")
            for row in reader:
                if None in row or any(value is None for value in row.values()):
                    raise ValueError("Unexpected unlock row width")
                values = {key: value.strip() or None for key, value in row.items()}
                for field in ("amount", "pct_total_supply", "pct_circulating_supply"):
                    values[field] = optional_number(values.get(field))
                record = Unlock(
                    **values, source_name="curated_unlocks", coverage="curated"
                )
                if record.source_record_id in seen:
                    raise ValueError("Duplicate unlock source_record_id")
                seen.add(record.source_record_id)
                yield record


def to_utc(value: datetime | None) -> datetime | None:
    return value.astimezone(UTC) if value is not None else None
