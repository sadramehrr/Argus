from datetime import date
from decimal import Decimal, InvalidOperation
from threading import Lock
from time import monotonic

from backend.app.adapters.http import SourceError, get

TWSE = "https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL"


def heatmap_records(records):
    results = []
    for row in records:
        try:
            symbol = row["Code"]
            if len(symbol) != 4 or not symbol.isdecimal() or symbol.startswith("00"):
                continue
            closing = Decimal(row["ClosingPrice"])
            change = Decimal(row["Change"])
            if not closing.is_finite() or not change.is_finite():
                continue
            previous = closing - change
            traded = int(row["TradeValue"])
            stamp = row["Date"]
            session = date(int(stamp[:-4]) + 1911, int(stamp[-4:-2]), int(stamp[-2:]))
            if previous <= 0 or closing <= 0 or traded <= 0:
                continue
        except (KeyError, TypeError, ValueError, InvalidOperation):
            continue
        results.append(
            (
                session,
                traded,
                {
                    "symbol": symbol,
                    "name": row.get("Name") or symbol,
                    "close": float(closing),
                    "change_pct": float(round(change * 100 / previous, 2)),
                },
            )
        )
    if not results:
        raise ValueError("No TWSE daily stock records")
    latest = max(row[0] for row in results)
    top = sorted(
        (row for row in results if row[0] == latest),
        key=lambda row: (-row[1], row[2]["symbol"]),
    )[:60]
    return {"date": latest.isoformat(), "items": [row[2] for row in top]}


class TaiwanHeatmap:
    def __init__(self):
        self.cache = None
        self.refresh_after = 0.0
        self.stale = False
        self.lock = Lock()

    def read(self, client):
        with self.lock:
            if monotonic() >= self.refresh_after:
                try:
                    self.cache = heatmap_records(get(client, TWSE).json())
                    self.stale = False
                    self.refresh_after = monotonic() + 900
                except (SourceError, ValueError, TypeError, AttributeError):
                    self.stale = True
                    self.refresh_after = monotonic() + 60
            if self.cache is None:
                raise SourceError("twse_unavailable")
            return {**self.cache, "stale": self.stale}
