from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.config import Settings, Watchlist, load_yaml
from backend.app.db import SeedState, WatchlistItem


def seed_watchlist(session: Session, settings: Settings) -> int:
    if session.get(SeedState, "watchlist") or not settings.watchlist_path.is_file():
        return 0
    watchlist = Watchlist.model_validate(load_yaml(settings.watchlist_path))
    existing = set(
        session.execute(select(WatchlistItem.asset_type, WatchlistItem.canonical_id))
    )
    count = 0
    for item in watchlist.items:
        identity = (item.asset_type, item.canonical_id)
        if identity in existing:
            continue
        session.add(
            WatchlistItem(
                **item.model_dump(exclude={"aliases"}), aliases_json=item.aliases
            )
        )
        existing.add(identity)
        count += 1
    session.add(SeedState(name="watchlist"))
    return count
