from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import BaseModel, Field, SecretStr, StringConstraints, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
MarketId = Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{0,19}$")]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "sqlite:///data/market_hub.db"
    app_timezone: str = "Europe/Berlin"
    watchlist_path: Path = Path("watchlist.yaml")
    sources_path: Path = Path("config/sources.yaml")
    unlocks_path: Path = Path("data/curated_unlocks.csv")
    alpha_vantage_api_key: SecretStr = SecretStr("")
    alpha_vantage_daily_budget: int = Field(default=25, ge=1, le=25)
    frontend_origin: str = "http://localhost:3000"

    @field_validator("app_timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        ZoneInfo(value)
        return value


class Sources(BaseModel, extra="forbid"):
    earnings_calendar_hours: int = Field(default=24, ge=24)
    earnings_eps_hours: int = Field(default=24, ge=24)
    bls_hours: int = Field(default=24, ge=1)
    fed_hours: int = Field(default=24, ge=1)
    unlocks_hours: int = Field(default=24, ge=1)
    polymarket_ids: set[MarketId] = Field(default_factory=set, max_length=20)
    polymarket_metadata_minutes: int = Field(default=15, ge=10)
    polymarket_sample_seconds: Literal[30, 60] = 60
    polymarket_retention_days: int = Field(default=90, ge=8)


def load_sources(settings: Settings) -> Sources:
    if settings.sources_path.is_file():
        return Sources.model_validate(load_yaml(settings.sources_path))
    return Sources()


class WatchItem(BaseModel, extra="forbid"):
    asset_type: Literal["stock", "crypto"]
    symbol: NonEmpty
    canonical_id: NonEmpty
    name: NonEmpty
    exchange: NonEmpty | None = None
    tradingview_symbol: NonEmpty | None = None
    aliases: list[NonEmpty] = Field(default_factory=list)


class Watchlist(BaseModel, extra="forbid"):
    items: list[WatchItem]


def load_yaml(path: Path) -> dict:
    with path.open(encoding="utf-8") as stream:
        return yaml.safe_load(stream)
