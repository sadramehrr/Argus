import re
from calendar import month_abbr
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from icalendar import Calendar

EASTERN = ZoneInfo("America/New_York")
BLS_URL = "https://www.bls.gov/schedule/news_release/bls.ics"
FED_URL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
MONTHS = {month.lower(): index for index, month in enumerate(month_abbr) if month}
YEAR_HEADING = re.compile(r"^(\d{4}) FOMC Meetings$")


@dataclass(frozen=True)
class Macro:
    source_name: str
    source_url: str
    source_record_id: str
    event_code: str
    title: str
    time_precision: str
    status: str
    reference_period: str | None = None
    start_at_utc: datetime | None = None
    end_at_utc: datetime | None = None
    date_only: date | None = None
    end_date: date | None = None
    source_timezone: str | None = None


def eastern_utc(value: datetime) -> datetime:
    if value.utcoffset() is None:
        value = value.replace(tzinfo=EASTERN)
    return value.astimezone(UTC)


def parse_bls(content: bytes) -> list[Macro]:
    records = []
    for entry in Calendar.from_ical(content).walk("VEVENT"):
        title = str(entry.get("SUMMARY", ""))
        match = re.match(
            r"^(Consumer Price Index|Employment Situation)\b", title, re.IGNORECASE
        )
        if match is None:
            continue
        code = "CPI" if match[1].lower() == "consumer price index" else "NFP"
        uid = str(entry.get("UID", "")).strip()
        if not uid:
            raise ValueError("BLS event is missing UID")
        start = entry.decoded("DTSTART")
        end = entry.decoded("DTEND", None)
        if isinstance(start, datetime):
            timing = {
                "time_precision": "instant",
                "start_at_utc": eastern_utc(start),
                "end_at_utc": eastern_utc(end) if isinstance(end, datetime) else None,
                "source_timezone": entry["DTSTART"].params.get("TZID")
                or ("America/New_York" if start.tzinfo is None else str(start.tzinfo)),
            }
        else:
            timing = {
                "time_precision": "date",
                "date_only": start,
                "end_date": end - timedelta(days=1) if end is not None else None,
            }
        status = {"TENTATIVE": "tentative", "CANCELLED": "cancelled"}.get(
            str(entry.get("STATUS", "")).upper(), "scheduled"
        )
        records.append(
            Macro(
                "bls",
                BLS_URL,
                uid,
                code,
                title,
                status=status,
                reference_period=title[match.end() :].strip(" :-") or None,
                **timing,
            )
        )
    if not records:
        raise ValueError("BLS feed contains no recognized events")
    return records


def parse_fed(content: bytes, today: date) -> list[Macro]:
    records = []
    soup = BeautifulSoup(content, "html.parser")
    for heading in soup.select(".panel-heading h4"):
        match = YEAR_HEADING.fullmatch(heading.get_text(strip=True))
        if match is None:
            continue
        year = int(match[1])
        if year < today.year - 1:
            continue
        panel = heading.find_parent(class_="panel")
        if panel is None:
            raise ValueError("FOMC year has no panel")
        rows = panel.select(".fomc-meeting")
        if not rows:
            raise ValueError("FOMC year has no meeting rows")
        occurrence = 0
        for row in rows:
            month_cell = row.select_one(".fomc-meeting__month")
            date_cell = row.select_one(".fomc-meeting__date")
            if month_cell is None or date_cell is None:
                raise ValueError("Incomplete FOMC meeting")
            raw_date = date_cell.get_text(" ", strip=True)
            if "(notation vote)" in raw_date.lower():
                continue
            span = re.fullmatch(r"(\d{1,2})(?:\s*[-–]\s*(\d{1,2}))?\*?", raw_date)
            if span is None:
                raise ValueError("Unexpected FOMC date")
            labels = month_cell.get_text(strip=True).split("/")
            months = [MONTHS[label.strip()[:3].lower()] for label in labels]
            start = date(year, months[0], int(span[1]))
            end = date(
                year + (months[-1] < months[0]), months[-1], int(span[2] or span[1])
            )
            if end < start:
                raise ValueError("Invalid FOMC meeting range")
            occurrence += 1
            status = "tentative" if start > today else "scheduled"
            records.append(
                Macro(
                    "federal_reserve",
                    FED_URL,
                    f"{year}:{occurrence}",
                    "FOMC",
                    "FOMC meeting",
                    "date",
                    status,
                    str(year),
                    date_only=start,
                    end_date=end,
                )
            )
    if not records:
        raise ValueError("No recognized FOMC meetings")
    return records
