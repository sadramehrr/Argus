import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from hashlib import sha256
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

from bs4 import BeautifulSoup
from defusedxml.ElementTree import fromstring


@dataclass(frozen=True)
class Headline:
    headline: str
    url: str
    url_key: str
    record_id: str
    excerpt: str | None
    published_at: datetime | None
    categories: tuple[str, ...] = ()


CRYPTO_TOPIC = re.compile(
    r"\b(?:crypto(?:currenc(?:y|ies))?|blockchains?|bitcoin|ethereum|solana|"
    r"dogecoin|xrp|binance|coinbase|polymarket|defi|nfts?|web3|stablecoins?|"
    r"on[- ]chain|tokeniz(?:ed|ation)|mainnets?|testnets?|smart contracts?)\b",
    re.IGNORECASE,
)


def decrypt_crypto(record: Headline) -> bool:
    return bool(
        {"coins", "defi", "nfts"}.intersection(
            label.casefold() for label in record.categories
        )
        or CRYPTO_TOPIC.search(f"{record.headline} {record.excerpt or ''}")
    )


def plain_text(value: str, limit: int) -> str:
    return " ".join(
        BeautifulSoup(value, "html.parser").get_text(" ", strip=True).split()
    )[:limit]


def web_url(value: str) -> str | None:
    parts = urlsplit(value)
    if (
        parts.scheme not in {"https", "http"}
        or not parts.hostname
        or parts.username is not None
    ):
        return None
    query = [
        (key, val)
        for key, val in parse_qsl(parts.query, keep_blank_values=True)
        if not key.lower().startswith("utm_") and key.lower() not in {"fbclid", "gclid"}
    ]
    return urlunsplit(
        (parts.scheme, parts.netloc.lower(), parts.path or "/", urlencode(query), "")
    )


def parse_timestamp(value: str) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        try:
            parsed = parsedate_to_datetime(value)
        except (ValueError, TypeError, OverflowError):
            return None
    return parsed.astimezone(UTC) if parsed.utcoffset() is not None else None


def parse_feed(content: bytes, feed_url: str) -> list[Headline]:
    if len(content) > 5_000_000:
        raise ValueError("RSS/Atom response is too large")
    root = fromstring(content, forbid_dtd=True)
    namespace = "{http://www.w3.org/2005/Atom}"
    atom = root.tag == namespace + "feed"
    if not atom and (root.tag != "rss" or root.find("channel") is None):
        raise ValueError("Response is not an RSS 2.0 or Atom feed")
    nodes = root.findall(f"{namespace}entry" if atom else "channel/item")
    records = []
    for node in nodes[:250]:
        if atom:
            title = node.findtext(f"{namespace}title", "")
            summary = node.findtext(f"{namespace}summary", "")
            published = node.findtext(f"{namespace}published", "")
            identifier = node.findtext(f"{namespace}id", "")
            categories = tuple(
                element.get("term", "")
                for element in node.findall(f"{namespace}category")
            )
            link = next(
                (
                    element.get("href", "")
                    for element in node.findall(f"{namespace}link")
                    if element.get("rel", "alternate") == "alternate"
                ),
                "",
            )
        else:
            title = node.findtext("title", "")
            summary = node.findtext("description", "")
            published = node.findtext("pubDate", "")
            identifier = node.findtext("guid", "")
            link = node.findtext("link", "")
            categories = tuple(
                element.text.strip()
                for element in node.findall("category")
                if element.text
            )
        title = plain_text(title, 300)
        url = web_url(urljoin(feed_url, link.strip())) if link.strip() else None
        if not title or not url:
            continue
        key = sha256(url.encode()).hexdigest()
        records.append(
            Headline(
                title,
                url,
                key,
                identifier.strip()[:255] or key,
                plain_text(summary, 220) or None,
                parse_timestamp(published),
                categories,
            )
        )
    return records
