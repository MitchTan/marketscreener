"""Step 1: keep a daily price history, pulling only what is missing.

Prices come from Twelve Data. Each series has one CSV in data/prices. The first
run downloads about three years. Later runs download the last month and merge
it in. Closes are adjusted for splits, not dividends, to match quote screens.
"""
import csv
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

from .common import USER_AGENT, assets, legs, load_config, price_file

URL = "https://api.twelvedata.com/time_series"
# The free plan allows 8 symbols a minute and 800 a day.
BATCH = 8
PAUSE = 61
FULL_DAYS = 3 * 365 + 30
RECENT_DAYS = 31
# A stored close and a fresh close for the same day should agree. A bigger gap
# means the history was restated, usually for a split.
RESTATED = 0.02


def last_complete_day(now: datetime) -> date:
    """Yesterday in London. By then the US session and the FX day are both over."""
    return now.astimezone(ZoneInfo("Europe/London")).date() - timedelta(days=1)


def parse(symbols: list[str], payload: dict) -> tuple[dict, dict]:
    """Split a response into {symbol: {date: close}} and {symbol: error}."""
    if payload.get("status") == "error" and len(symbols) > 1:
        raise RuntimeError(payload.get("message", "request failed"))
    results = {symbols[0]: payload} if len(symbols) == 1 else payload
    good, errors = {}, {}
    for symbol in symbols:
        result = results.get(symbol) or {}
        series = {}
        for row in result.get("values") or []:
            day = date.fromisoformat(row["datetime"][:10])
            if day.weekday() < 5 and float(row["close"]) > 0:
                series[day] = float(row["close"])
        if series:
            good[symbol] = series
        else:
            errors[symbol] = result.get("message", "no prices returned")
    return good, errors


class Client:
    def __init__(self, key: str):
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"apikey {key}", "User-Agent": USER_AGENT})
        self.used = False

    def fetch(self, symbols: list[str], days: int) -> tuple[dict, dict]:
        """Download up to BATCH symbols, waiting out the per-minute limit first."""
        now = datetime.now(timezone.utc)
        cutoff = last_complete_day(now)
        for attempt in range(2):
            if self.used:
                time.sleep(PAUSE)
            self.used = True
            try:
                response = self.session.get(URL, timeout=60, params={
                    "symbol": ",".join(symbols), "interval": "1day", "adjust": "splits",
                    "start_date": (now.date() - timedelta(days=days)).isoformat(), "outputsize": 5000,
                })
                good, errors = parse(symbols, response.json())
                return {s: {d: c for d, c in v.items() if d <= cutoff} for s, v in good.items()}, errors
            except (requests.RequestException, ValueError, KeyError, RuntimeError) as exc:
                error = exc
        return {}, {symbol: str(error) for symbol in symbols}


def read_series(symbol: str) -> dict[date, float]:
    path = price_file(symbol)
    if not path.exists():
        return {}
    with path.open(newline="") as handle:
        return {date.fromisoformat(r["date"]): float(r["close"]) for r in csv.DictReader(handle)}


def write_series(symbol: str, series: dict[date, float]) -> None:
    path = price_file(symbol)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["date", "close"])
        writer.writerows((day.isoformat(), f"{series[day]:.6g}") for day in sorted(series))


def restated(old: dict[date, float], new: dict[date, float]) -> bool:
    """True when the last stored days no longer match, ignoring the newest one."""
    shared = sorted(old.keys() & new.keys())[:-1]
    return not shared or any(abs(new[d] / old[d] - 1) > RESTATED for d in shared)


def batches(items: list[str]):
    return (items[i:i + BATCH] for i in range(0, len(items), BATCH))


def update(client: Client, symbols: list[str]) -> dict[str, str]:
    """Bring every symbol up to date. Returns the ones that failed, with the reason."""
    failed = {}
    full = [symbol for symbol in symbols if not read_series(symbol)]
    for batch in batches([symbol for symbol in symbols if symbol not in full]):
        good, errors = client.fetch(batch, RECENT_DAYS)
        failed |= errors
        for symbol, recent in good.items():
            old = read_series(symbol)
            if restated(old, recent):
                print(f"{symbol}: history gap or restatement, downloading it again")
                full.append(symbol)
            else:
                write_series(symbol, {**old, **recent})
    for batch in batches(full):
        good, errors = client.fetch(batch, FULL_DAYS)
        failed |= errors
        for symbol, series in good.items():
            write_series(symbol, series)
    return failed


def main() -> None:
    config = load_config()
    wanted = {config["calendar_symbol"]: None}
    for _, asset in assets(config):
        wanted.update((leg["symbol"], None) for leg in legs(asset))
    target = last_complete_day(datetime.now(timezone.utc))
    symbols = [s for s in wanted if max(read_series(s), default=date.min) < target]

    failed = update(Client(os.environ["TWELVE_DATA_API_KEY"]), symbols)
    for symbol, reason in failed.items():
        print(f"{symbol}: {reason}", file=sys.stderr)
    print(f"Prices: {len(symbols) - len(failed)} updated, {len(failed)} failed, {len(wanted) - len(symbols)} already current")
    if len(failed) > len(wanted) * 0.2:
        sys.exit("Too many price downloads failed. The published page is unchanged.")


if __name__ == "__main__":
    main()
