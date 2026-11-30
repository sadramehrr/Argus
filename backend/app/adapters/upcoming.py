import re
from calendar import month_name
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from functools import lru_cache
from zlib import crc32

from bs4 import BeautifulSoup

from backend.app.adapters.crypto_networks import CachedFeed
from backend.app.adapters.http import SourceError, get
from backend.app.adapters.macro import eastern_utc

NASDAQ = "https://api.nasdaq.com/api"
NASDAQ_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Referer": "https://www.nasdaq.com/",
    "Accept": "application/json",
}
EARNINGS_URL = "https://www.nasdaq.com/market-activity/earnings"
IPO_URL = "https://www.nasdaq.com/market-activity/ipos"
LARGE_COMPANY = 50_000_000_000
LARGE_OFFERING = 500_000_000


def usd_amount(value):
    if not isinstance(value, str):
        return None
    value = value.replace("$", "").replace(",", "").strip()
    return int(value) if value.isascii() and value.isdigit() else None


def event(kind, day, title, source, url, *, status="scheduled", at=None, **metadata):
    return {
        "id": -1 - crc32(f"{kind}:{day}:{title}".encode()),
        "type": kind,
        "date": day,
        "at_utc": at,
        "title": title,
        "source_name": source,
        "source_url": url,
        "status": status,
        **metadata,
    }


def nasdaq(client, path, day):
    response = client.get(NASDAQ + path, params={"date": day}, headers=NASDAQ_HEADERS)
    response.raise_for_status()
    payload = response.json()
    if payload["status"]["rCode"] != 200:
        raise ValueError("Unexpected Nasdaq calendar status")
    return payload["data"]


def earnings_day(client, day):
    data = nasdaq(client, "/calendar/earnings", day.isoformat()) or {}
    rows = []
    for company in data.get("rows") or ():
        cap = usd_amount(company.get("marketCap"))
        if cap is None or cap < LARGE_COMPANY or not company.get("symbol"):
            continue
        ticker = company["symbol"]
        timing = {
            "time-pre-market": "Before market open",
            "time-after-hours": "After market close",
        }.get(company.get("time"))
        rows.append(
            event(
                "earnings",
                day,
                f"{company.get('name') or ticker} earnings",
                "Nasdaq",
                f"{EARNINGS_URL}?date={day.isoformat()}",
                status="tentative",
                ticker=ticker,
                market_cap_usd=cap,
                session_label=timing,
            )
        )
    return {"items": rows}


def ipo_month(client, month):
    data = nasdaq(client, "/ipo/calendar", month.isoformat()[:7]) or {}
    table = (data.get("upcoming") or {}).get("upcomingTable") or {}
    rows = []
    for company in table.get("rows") or ():
        amount = usd_amount(company.get("dollarValueOfSharesOffered"))
        raw_day = company.get("expectedPriceDate")
        if (
            amount is None
            or amount < LARGE_OFFERING
            or not raw_day
            or not company.get("companyName")
        ):
            continue
        try:
            day = datetime.strptime(raw_day, "%m/%d/%Y").date()
        except ValueError:
            continue
        rows.append(
            event(
                "ipo",
                day,
                f"{company['companyName']} IPO pricing",
                "Nasdaq",
                IPO_URL,
                status="tentative",
                ticker=company.get("proposedTickerSymbol"),
                offer_amount_usd=amount,
            )
        )
    return {"items": rows}


def fed_month(client, month):
    source = f"https://www.federalreserve.gov/newsevents/{month.year}-{month_name[month.month].lower()}.htm"
    soup = BeautifulSoup(get(client, source).content, "html.parser")
    rows = []
    for cell in soup.select("#article .panel-body .row > .col-xs-7"):
        label = cell.find("p")
        timing = cell.find_previous_sibling(class_="col-xs-2")
        day_cell = cell.find_next_sibling(class_="col-xs-3")
        if not label or not day_cell:
            continue
        title = label.get_text(" ", strip=True)
        if title == "FOMC Meeting":
            code, title = "FOMC_DECISION", "Fed interest rate decision"
        elif title == "FOMC Minutes":
            code = "FOMC_MINUTES"
        elif title == "FOMC Press Conference":
            code = "FOMC_PRESS"
        elif title.startswith(("Speech -", "Testimony -")):
            code = "FED_SPEECH" if title.startswith("Speech") else "FED_TESTIMONY"
            topic = cell.select_one(".calendar__title")
            if topic:
                title += f" · {topic.get_text(' ', strip=True)}"
        else:
            continue
        number = re.fullmatch(r"\d{1,2}", day_cell.get_text(" ", strip=True))
        if not number:
            continue
        day = month.replace(day=int(number[0]))
        stamp = None
        if timing:
            clock = timing.get_text(" ", strip=True).lower().replace(".", "")
            if re.fullmatch(r"\d{1,2}:\d{2} [ap]m", clock):
                stamp = eastern_utc(
                    datetime.combine(day, datetime.strptime(clock, "%I:%M %p").time())
                )
        rows.append(
            event(
                "macro",
                day,
                title,
                "Federal Reserve",
                source,
                at=stamp,
                event_code=code,
            )
        )
    return {"items": rows}


class UpcomingCalendar:
    def __init__(self):
        self.cache = lru_cache(maxsize=100)(
            lambda fetch, day: CachedFeed(lambda client: fetch(client, day), 1800)
        )

    def read(self, client, start, end, today, types, restrict_earnings, zone):
        first_month = start.year * 12 + start.month - 1
        last_month = end.year * 12 + end.month - 1
        months = [
            date(index // 12, index % 12 + 1, 1)
            for index in range(first_month, last_month + 1)
        ]
        jobs = []
        if "macro" in types:
            jobs.extend((fed_month, month) for month in months)
        if "ipo" in types:
            jobs.extend((ipo_month, month) for month in months)
        if "earnings" in types and not restrict_earnings:
            first = max(start, today)
            last = min(end, today + timedelta(days=30))
            jobs.extend(
                (earnings_day, day)
                for i in range((last - first).days + 1)
                if (day := first + timedelta(days=i)).weekday() < 5
            )

        def read_job(job):
            try:
                feed = self.cache(*job).read(client)
                return feed["items"], feed["stale"]
            except SourceError:
                return [], True

        rows = []
        delayed = set()
        with ThreadPoolExecutor(max_workers=8) as pool:
            for (fetch, _), (items, stale) in zip(
                jobs, pool.map(read_job, jobs), strict=True
            ):
                if stale:
                    delayed.add(
                        {
                            fed_month: "Federal Reserve",
                            ipo_month: "IPO",
                            earnings_day: "Earnings",
                        }[fetch]
                    )
                for row in items:
                    if row["at_utc"] is not None:
                        row = {**row, "date": row["at_utc"].astimezone(zone).date()}
                    if start <= row["date"] <= end:
                        rows.append(row)
        earnings = sorted(
            (row for row in rows if row["type"] == "earnings"),
            key=lambda row: -row["market_cap_usd"],
        )[:10]
        return [row for row in rows if row["type"] != "earnings"] + earnings, sorted(
            delayed
        )
