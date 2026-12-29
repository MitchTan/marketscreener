"""Step 1b: local share indices and commodity futures, for the other view of the Markets tab.

The assets themselves are US-listed funds. This adds the index or future behind each one, listed under
"index" in config/assets.json, from Yahoo Finance's chart service. That needs no key, but it is unofficial
and for personal use. If it fails, the stored prices stay and the rest of the job is not affected.
"""
import math
import sys
import time
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

import requests

from .common import assets, load_config
from .prices import last_complete_day, read_series, restated, write_series

URL = "https://query1.finance.yahoo.com/v8/finance/chart/"
FULL, RECENT = "20y", "3mo"


def series_name(symbol: str) -> str:
    """Its name in data/prices, kept apart from the funds."""
    return "idx-" + symbol


def local(stamp: int, meta: dict) -> datetime:
    return datetime.fromtimestamp(stamp, ZoneInfo(meta["exchangeTimezoneName"]))


def parse(chart: dict, cutoff: date) -> tuple[dict[date, float], date | None]:
    """Closes up to the cutoff, and the last session if its close is still blank.

    The newest bar can repeat a day with the price so far in the next session, so a day's first bar counts.
    """
    meta, out, blank = chart["meta"], {}, None
    for stamp, close in zip(chart.get("timestamp") or [], chart["indicators"]["quote"][0].get("close") or []):
        when = local(stamp, meta)
        day = when.date()
        if day > cutoff or day.weekday() > 4 or day in out:
            continue
        if meta.get("instrumentType") == "FUTURE" and when.hour >= 18:
            continue  # already the next trading day
        if close and close > 0:
            out[day], blank = close, None
        else:
            blank = day
    return out, blank


def mend(closes: dict[date, float]) -> dict[date, float]:
    """Undo tenfold steps, which are splits of a local fund that the source has not adjusted for."""
    out, factor, later = {}, 1.0, None
    for day in sorted(closes, reverse=True):
        if later and not 0.2 < later / closes[day] < 5:
            factor *= 10 ** round(math.log10(later / closes[day]))
        out[day] = closes[day] * factor
        later = closes[day]
    return dict(sorted(out.items()))


class Client:
    def __init__(self):
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "Mozilla/5.0"  # it refuses unknown programs

    def chart(self, symbol: str, period: str, **options) -> dict:
        for wait in (3, 10, None):
            response = self.session.get(URL + requests.utils.quote(symbol), params={"range": period, "interval": "1d", **options}, timeout=40)
            if response.status_code != 429 or wait is None:
                break
            time.sleep(wait)
        response.raise_for_status()
        time.sleep(0.3)
        return response.json()["chart"]["result"][0]

    def closes(self, symbol: str, period: str, cutoff: date) -> dict[date, float]:
        chart = self.chart(symbol, period)
        out, blank = parse(chart, cutoff)
        if blank:  # the close of a finished session can take a day to appear, but the quote already has it
            meta = chart["meta"]
            latest = local(meta["regularMarketTime"], meta).date()
            value = meta.get("regularMarketPrice") if latest == blank else self.chart(symbol, "1d")["meta"].get("chartPreviousClose") if latest > blank else None
            if value:
                out[blank] = value
        return out


def main() -> None:
    cutoff = last_complete_day(datetime.now(timezone.utc))
    symbols = [asset["index"]["symbol"] for _, asset in assets(load_config()) if "index" in asset]
    client, failed = Client(), 0
    for symbol in symbols:
        name = series_name(symbol)
        old = read_series(name)
        try:
            new = client.closes(symbol, RECENT if old else FULL, cutoff)
            if old and (not new or restated(old, new)):
                old, new = {}, client.closes(symbol, FULL, cutoff)
            if not new:
                raise ValueError("no prices returned")
            write_series(name, mend({**old, **new}))
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            failed += 1
            print(f"{symbol}: {type(exc).__name__}", file=sys.stderr)
    newest = sum(max(read_series(series_name(s)), default=None) == cutoff for s in symbols)
    print(f"Indices: {len(symbols) - failed} of {len(symbols)} updated, {newest} with a close on {cutoff}")


if __name__ == "__main__":
    main()
