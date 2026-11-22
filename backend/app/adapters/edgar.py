from hashlib import sha256
from time import monotonic, sleep
from urllib.parse import quote

from backend.app.adapters.feeds import Headline, parse_timestamp
from backend.app.adapters.http import get

TICKERS = "https://www.sec.gov/files/company_tickers_exchange.json"
SUBMISSIONS = "https://data.sec.gov/submissions"
FORMS = {"8-K", "10-K", "10-Q", "6-K", "20-F", "40-F"}


class Edgar:
    def __init__(self, user_agent):
        self.headers = {"User-Agent": user_agent}
        self.lookup = {}
        self.refresh_after = 0.0

    def company_ids(self, client):
        if monotonic() < self.refresh_after:
            return self.lookup
        listing = get(client, TICKERS, headers=self.headers).json()
        fields = listing["fields"]
        cik, ticker = fields.index("cik"), fields.index("ticker")
        by_symbol = {}
        for row in listing["data"]:
            by_symbol.setdefault(row[ticker].upper(), set()).add(int(row[cik]))
        self.lookup = {
            symbol: ids.pop() for symbol, ids in by_symbol.items() if len(ids) == 1
        }
        self.refresh_after = monotonic() + 86_400
        return self.lookup

    def news(self, client, cik, asset, floor):
        sleep(0.15)
        data = get(
            client, f"{SUBMISSIONS}/CIK{cik:010d}.json", headers=self.headers
        ).json()
        recent = data["filings"]["recent"]
        records = []
        for form, accepted, accession, document in zip(
            recent["form"],
            recent["acceptanceDateTime"],
            recent["accessionNumber"],
            recent["primaryDocument"],
            strict=True,
        ):
            if form not in FORMS or not document:
                continue
            published = parse_timestamp(accepted)
            if published is None or published < floor:
                continue
            url = f"https://www.sec.gov/Archives/edgar/data/{cik}/{accession.replace('-', '')}/{quote(document, safe='')}"
            records.append(
                Headline(
                    f"{asset.symbol} filed Form {form}",
                    url,
                    sha256(url.encode()).hexdigest(),
                    accession,
                    None,
                    published,
                )
            )
            if len(records) == 12:
                break
        return records
