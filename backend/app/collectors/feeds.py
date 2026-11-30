import re
from datetime import timedelta
from xml.etree.ElementTree import ParseError

from defusedxml.common import DefusedXmlException
from sqlalchemy import func, select

from backend.app.adapters.assets import known_coin_id
from backend.app.adapters.curated_events import read_curated_events
from backend.app.adapters.edgar import Edgar
from backend.app.adapters.feeds import decrypt_crypto, parse_feed
from backend.app.adapters.http import SourceError, get
from backend.app.adapters.snapshot import proposal_fields, proposal_pages
from backend.app.collectors.jobs import DATA_ERRORS, upsert
from backend.app.db import WatchlistItem, now_utc
from backend.app.feed_models import (
    Alert,
    NewsItem,
    NewsLink,
    ProtocolEvent,
    SecurityIncident,
)


def contains(text, term, *, flags=0):
    return re.search(rf"(?<!\w){re.escape(term)}(?!\w)", text, flags) is not None


def matched_assets(record, assets, fixed_keys):
    if fixed_keys:
        return {assets[key].id: "exact" for key in fixed_keys if key in assets}
    text = f"{record.headline} {record.excerpt or ''}"
    matches = {}
    for asset in assets.values():
        if (
            contains(text, "$" + asset.symbol, flags=re.IGNORECASE)
            or (len(asset.symbol) >= 3 and contains(text, asset.symbol.upper()))
            or (
                len(asset.name) >= 4 and contains(text, asset.name, flags=re.IGNORECASE)
            )
        ):
            matches[asset.id] = "exact"
        elif any(
            len(alias) >= 3 and contains(text, alias, flags=re.IGNORECASE)
            for alias in asset.aliases_json
        ):
            matches[asset.id] = "alias"
    return matches


def active_asset_key(asset):
    canonical = asset.canonical_id
    if asset.asset_type == "crypto":
        canonical = known_coin_id(canonical, asset.symbol, asset.name) or canonical
    return f"{asset.asset_type}:{canonical}"


class FeedJobs:
    def __init__(self, sessions, client, settings, sources):
        self.sessions = sessions
        self.client = client
        self.settings = settings
        self.sources = sources
        self.validators = {}
        self.feed_cooldowns = {}
        self.edgar_source = Edgar(settings.feed_user_agent)
        self.edgar_offset = 0

    def active_assets(self):
        with self.sessions() as session:
            rows = list(
                session.scalars(
                    select(WatchlistItem)
                    .where(WatchlistItem.active.is_(True))
                    .order_by(WatchlistItem.id)
                )
            )
            return {active_asset_key(asset): asset for asset in rows}

    @staticmethod
    def store_headline(
        session, record, matches, source_name, category, general_market, fetched
    ):
        item = session.scalar(select(NewsItem).filter_by(url_key=record.url_key))
        confidence = (
            "exact" if "exact" in matches.values() else "alias" if matches else "review"
        )
        if item is None:
            item = NewsItem(url_key=record.url_key, source_name=source_name)
            session.add(item)
        if item.source_name == source_name:
            item.headline = record.headline
            item.source_record_id = record.record_id
            item.source_url = item.canonical_url = record.url
            item.summary_excerpt = record.excerpt
            item.published_at_utc = item.source_published_at_utc = record.published_at
            item.category = category
            item.fetched_at_utc = fetched
            item.general_market = general_market
        elif general_market:
            item.general_market = True
        if item.match_confidence not in {"exact", "alias"} or confidence == "exact":
            item.match_confidence = confidence
        session.flush()
        for asset_id in matches:
            if session.get(NewsLink, (item.id, asset_id)) is None:
                session.add(NewsLink(news_id=item.id, watchlist_item_id=asset_id))

    def fetch_feed(self, feed, assets, signature):
        headers = {"User-Agent": self.settings.feed_user_agent}
        key = (feed.id, signature)
        headers.update(self.validators.get(key, {}))
        response = get(self.client, str(feed.url), headers=headers)
        if response.status_code == 304:
            if key not in self.validators:
                raise ValueError("Unexpected not-modified response")
            return 0, 0
        records = parse_feed(response.content, str(feed.url))
        fetched = now_utc()
        count = 0
        with self.sessions.begin() as session:
            for record in records:
                if feed.id == "decrypt" and not decrypt_crypto(record):
                    continue
                matches = matched_assets(record, assets, feed.asset_keys)
                if matches or feed.general_market:
                    self.store_headline(
                        session,
                        record,
                        matches,
                        feed.id,
                        feed.category,
                        feed.general_market,
                        fetched,
                    )
                    count += 1
        validators = {
            target: response.headers[name]
            for name, target in (
                ("ETag", "If-None-Match"),
                ("Last-Modified", "If-Modified-Since"),
            )
            if name in response.headers
        }
        self.validators = {
            existing: value
            for existing, value in self.validators.items()
            if existing[0] != feed.id
        }
        if validators:
            self.validators[key] = validators
        return len(records), count

    def news(self):
        if not self.sources.feeds:
            raise SourceError("no_approved_feeds")
        assets = self.active_assets()
        if not assets and not any(feed.general_market for feed in self.sources.feeds):
            raise SourceError("no_active_feed_assets")
        signature = tuple(
            sorted(
                (asset.id, asset.symbol, asset.name, tuple(asset.aliases_json))
                for asset in assets.values()
            )
        )
        fetched = written = healthy = attempted = 0
        issue = None
        for feed in self.sources.feeds:
            if feed.asset_keys and not set(feed.asset_keys).intersection(assets):
                continue
            attempted += 1
            retry_at = self.feed_cooldowns.get(feed.id)
            if retry_at and retry_at > now_utc():
                issue = SourceError("rate_limited", retry_at)
                continue
            try:
                read, saved = self.fetch_feed(feed, assets, signature)
            except SourceError as error:
                issue = error
                if error.retry_at:
                    self.feed_cooldowns[feed.id] = error.retry_at
                continue
            except (*DATA_ERRORS, ParseError, DefusedXmlException):
                issue = SourceError("invalid_feed")
                continue
            fetched += read
            written += saved
            healthy += 1
        if not attempted:
            raise SourceError("no_active_feed_assets")
        if not healthy and issue:
            raise issue
        return fetched, written, issue

    def filings(self, selected_ids=None):
        if not self.sources.sec_filings:
            raise SourceError("no_sec_filings_enabled")
        assets = sorted(
            (
                asset
                for asset in self.active_assets().values()
                if asset.asset_type == "stock"
                and (selected_ids is None or asset.id in selected_ids)
            ),
            key=lambda asset: asset.id,
        )
        if not assets:
            raise SourceError("no_active_edgar_assets")
        fetched = now_utc()
        company_ids = self.edgar_source.company_ids(self.client)
        if selected_ids is None:
            start = self.edgar_offset % len(assets)
            assets = (assets[start:] + assets[:start])[:20]
            self.edgar_offset = start + len(assets)
        records = []
        healthy = 0
        issue = None
        for asset in assets[:20]:
            cik = company_ids.get(asset.symbol.upper())
            if cik is None:
                continue
            try:
                rows = self.edgar_source.news(
                    self.client, cik, asset, fetched - timedelta(days=45)
                )
            except SourceError as error:
                issue = error
                if error.retry_at or error.code == "http_403":
                    break
                continue
            except DATA_ERRORS:
                issue = SourceError("invalid_edgar_filing")
                continue
            healthy += 1
            records.extend((row, asset.id) for row in rows)
        if not healthy:
            raise issue or SourceError("no_mapped_edgar_assets")
        with self.sessions.begin() as session:
            for row, asset_id in records:
                self.store_headline(
                    session,
                    row,
                    {asset_id: "exact"},
                    "sec_edgar",
                    "stock",
                    False,
                    fetched,
                )
        return len(records), len(records), issue

    def curated(self):
        try:
            data = read_curated_events(self.settings.curated_events_path)
        except FileNotFoundError:
            raise SourceError("missing_curated_events") from None
        assets = self.active_assets()
        fetched = now_utc()
        count = 0
        with self.sessions.begin() as session:
            for model, records, source in (
                (SecurityIncident, data.incidents, "curated_incidents"),
                (ProtocolEvent, data.upgrades, "curated_upgrades"),
            ):
                for record in records:
                    asset = assets.get(record.asset_key)
                    if asset is None:
                        continue
                    if model is SecurityIncident:
                        links = [
                            str(record.source_url),
                            *map(str, record.evidence_urls),
                        ]
                        if record.primary_confirmation_url:
                            links.append(str(record.primary_confirmation_url))
                        values = {
                            "incident_status": record.status,
                            "occurred_at_utc": record.occurred_at,
                            "discovered_at_utc": record.discovered_at,
                            "chain": record.chain,
                            "description_excerpt": record.excerpt,
                            "loss_usd_decimal_text": str(record.loss_usd)
                            if record.loss_usd is not None
                            else None,
                            "evidence_urls_json": list(dict.fromkeys(links)),
                        }
                    else:
                        values = {
                            "type": "upgrade",
                            "status": record.status,
                            "starts_at_utc": record.starts_at,
                            "ends_at_utc": record.ends_at,
                        }
                    upsert(
                        session,
                        model,
                        {"source_name": source, "source_record_id": record.id},
                        {
                            **values,
                            "watchlist_item_id": asset.id,
                            "title": record.title,
                            "source_url": str(record.source_url),
                            "source_published_at_utc": record.published_at,
                            "fetched_at_utc": fetched,
                        },
                    )
                    count += 1
        return len(data.incidents) + len(data.upgrades), count, None

    def governance(self):
        assets = self.active_assets()
        spaces = {
            space: assets[key].id
            for space, key in self.sources.snapshot_spaces.items()
            if key in assets
        }
        if not spaces:
            raise SourceError("no_active_snapshot_spaces")
        rows = {}
        fetched = now_utc()
        issue = None
        records = []
        for records in proposal_pages(
            self.client, spaces, fetched - timedelta(days=30)
        ):
            for record in records:
                try:
                    space = record["space"]["id"]
                    if space in spaces:
                        values = proposal_fields(record, space)
                        rows[record["id"]] = {
                            **values,
                            "watchlist_item_id": spaces[space],
                        }
                except (*DATA_ERRORS, OverflowError, OSError):
                    issue = SourceError("invalid_snapshot_proposal")
        if len(records) >= 100:
            issue = SourceError("snapshot_page_cap")
        if issue and not rows:
            raise issue
        with self.sessions.begin() as session:
            for record_id, values in rows.items():
                upsert(
                    session,
                    ProtocolEvent,
                    {
                        "source_name": "snapshot",
                        "source_record_id": record_id,
                    },
                    {**values, "fetched_at_utc": fetched},
                )
        return len(rows), len(rows), issue

    def alerts(self):
        now = now_utc()
        window = timedelta(hours=self.sources.alert_window_hours)
        count = 0
        with self.sessions.begin() as session:
            previous_protocol_alert = (
                select(Alert.id)
                .where(
                    Alert.subject_type == "protocol_event",
                    Alert.subject_id == ProtocolEvent.id,
                )
                .exists()
            )
            protocols = session.scalars(
                select(ProtocolEvent)
                .join(WatchlistItem)
                .where(
                    WatchlistItem.active.is_(True),
                    (
                        (ProtocolEvent.type == "upgrade")
                        & (ProtocolEvent.status == "scheduled")
                        & ProtocolEvent.starts_at_utc.between(now, now + window)
                    )
                    | (
                        (ProtocolEvent.type == "governance_vote")
                        & (ProtocolEvent.status == "active")
                        & ProtocolEvent.ends_at_utc.between(now, now + window)
                    )
                    | previous_protocol_alert,
                )
            )
            for row in protocols:
                event_type, at, label = (
                    ("upgrade", row.starts_at_utc, "Upgrade")
                    if row.type == "upgrade"
                    else ("vote_deadline", row.ends_at_utc, "Vote deadline")
                )
                if row.status == "cancelled":
                    label = "Cancelled upgrade"
                alert = self.save_alert(
                    session, row, event_type, "protocol_event", label, at, "info"
                )
                if row.status == "cancelled" and alert.status == "new":
                    alert.status = "dismissed"
                count += 1
            previous_security_alert = (
                select(Alert.id)
                .where(
                    Alert.subject_type == "security_incident",
                    Alert.subject_id == SecurityIncident.id,
                )
                .exists()
            )
            incidents = session.scalars(
                select(SecurityIncident)
                .join(WatchlistItem)
                .where(
                    WatchlistItem.active.is_(True),
                    func.coalesce(
                        SecurityIncident.source_published_at_utc,
                        SecurityIncident.discovered_at_utc,
                        SecurityIncident.occurred_at_utc,
                        SecurityIncident.created_at_utc,
                    ).between(now - window, now)
                    | previous_security_alert,
                )
            )
            for row in incidents:
                stage = row.incident_status
                label = f"{stage.capitalize()} incident"
                at = row.occurred_at_utc or row.discovered_at_utc
                self.save_alert(
                    session,
                    row,
                    "security",
                    "security_incident",
                    label,
                    at,
                    "warning" if stage in {"confirmed", "reported"} else "info",
                )
                count += 1
        return count, count, None

    @staticmethod
    def save_alert(session, row, kind, subject_type, label, at, severity):
        return upsert(
            session,
            Alert,
            {"dedupe_key": f"{kind}:{row.id}"},
            {
                "alert_type": kind,
                "subject_type": subject_type,
                "subject_id": row.id,
                "watchlist_item_id": row.watchlist_item_id,
                "title": f"{label}: {row.title}",
                "event_at_utc": at,
                "severity": severity,
                "source_name": row.source_name,
                "source_url": row.source_url,
            },
        )
