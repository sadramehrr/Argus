from decimal import Decimal
from pathlib import Path
from typing import Literal

import yaml
from pydantic import AwareDatetime, BaseModel, Field, HttpUrl, model_validator

from backend.app.config import NonEmpty


class CuratedRecord(BaseModel, extra="forbid"):
    id: NonEmpty = Field(max_length=255)
    asset_key: NonEmpty
    title: NonEmpty = Field(max_length=300)
    source_url: HttpUrl
    published_at: AwareDatetime | None = None


class IncidentRecord(CuratedRecord):
    status: Literal["reported", "confirmed", "resolved", "retracted"] = "reported"
    occurred_at: AwareDatetime | None = None
    discovered_at: AwareDatetime | None = None
    chain: NonEmpty | None = None
    loss_usd: Decimal | None = Field(default=None, ge=0)
    excerpt: str | None = Field(default=None, max_length=220)
    evidence_urls: list[HttpUrl] = Field(default_factory=list, max_length=10)
    primary_confirmation_url: HttpUrl | None = None

    @model_validator(mode="after")
    def require_primary_source(self):
        if self.status != "reported" and self.primary_confirmation_url is None:
            raise ValueError(
                "Reviewed incidents require a primary confirmation or correction URL"
            )
        return self


class UpgradeRecord(CuratedRecord):
    status: Literal["tentative", "scheduled", "completed", "cancelled"]
    starts_at: AwareDatetime | None = None
    ends_at: AwareDatetime | None = None

    @model_validator(mode="after")
    def check_times(self):
        if self.starts_at and self.ends_at and self.starts_at > self.ends_at:
            raise ValueError("Upgrade starts after it ends")
        return self


class CuratedEvents(BaseModel, extra="forbid"):
    incidents: list[IncidentRecord] = Field(default_factory=list, max_length=1000)
    upgrades: list[UpgradeRecord] = Field(default_factory=list, max_length=1000)

    @model_validator(mode="after")
    def unique_ids(self):
        for records in (self.incidents, self.upgrades):
            if len({record.id for record in records}) != len(records):
                raise ValueError(
                    "Curated record IDs must be unique within each collection"
                )
        return self


def read_curated_events(path: Path) -> CuratedEvents:
    with path.open(encoding="utf-8") as stream:
        return CuratedEvents.model_validate(yaml.safe_load(stream))
