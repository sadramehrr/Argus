from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

import yaml
from pydantic import (
    BaseModel,
    Field,
    HttpUrl,
    SecretStr,
    StringConstraints,
    field_validator,
)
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
    coingecko_demo_api_key: SecretStr = SecretStr("")
    coinalyze_api_key: SecretStr = SecretStr("")
    alpha_vantage_daily_budget: int = Field(default=25, ge=1, le=25)
    frontend_origin: str = "http://localhost:3000"
    curated_events_path: Path = Path("data/curated_events.yaml")
    feed_user_agent: str = "MarketIntelligenceHub/0.4"

    @field_validator("app_timezone")
    @classmethod
    def validate_timezone(cls, value: str) -> str:
        ZoneInfo(value)
        return value


class FeedSource(BaseModel, extra="forbid"):
    id: Annotated[str, StringConstraints(pattern=r"^[a-z0-9_-]{1,40}$")]
    url: HttpUrl
    category: Literal["stock", "crypto", "etf", "macro", "regulation", "other"]
    asset_keys: list[NonEmpty] = Field(default_factory=list, max_length=20)
    general_market: bool = False

    @field_validator("url")
    @classmethod
    def validate_url(cls, value: HttpUrl):
        if (
            value.scheme != "https"
            or value.username
            or value.password
            or value.fragment
        ):
            raise ValueError(
                "Feed URLs must use HTTPS without credentials or fragments"
            )
        return value


def default_feeds() -> list[FeedSource]:
    return [
        FeedSource.model_validate(row)
        for row in (
            {
                "id": "federal_reserve",
                "url": "https://www.federalreserve.gov/feeds/press_monetary.xml",
                "category": "macro",
                "general_market": True,
            },
            {
                "id": "sec_press",
                "url": "https://www.sec.gov/news/pressreleases.rss",
                "category": "regulation",
                "general_market": True,
            },
            {
                "id": "nvidia_newsroom",
                "url": "https://nvidianews.nvidia.com/cats/press_release.xml",
                "category": "stock",
                "asset_keys": ["stock:NASDAQ:NVDA"],
            },
            {
                "id": "ethereum_foundation",
                "url": "https://blog.ethereum.org/en/feed.xml",
                "category": "crypto",
                "asset_keys": ["crypto:ethereum"],
            },
            {
                "id": "bitcoin_optech",
                "url": "https://bitcoinops.org/feed.xml",
                "category": "crypto",
                "asset_keys": ["crypto:bitcoin"],
            },
            {
                "id": "decrypt",
                "url": "https://decrypt.co/feed",
                "category": "crypto",
                "general_market": True,
            },
        )
    ]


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
    feeds: list[FeedSource] = Field(default_factory=default_feeds, max_length=10)
    sec_filings: bool = True
    feed_minutes: int = Field(default=45, ge=15)
    snapshot_spaces: dict[
        Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9.-]{0,127}$")],
        NonEmpty,
    ] = Field(default_factory=dict, max_length=10)
    alert_window_hours: int = Field(default=24, ge=1, le=72)

    @field_validator("feeds")
    @classmethod
    def unique_feeds(cls, feeds):
        if len({feed.id for feed in feeds}) != len(feeds):
            raise ValueError("Feed IDs must be unique")
        return feeds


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
