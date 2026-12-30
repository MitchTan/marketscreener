"""Step 1: keep a daily price history, pulling only what is missing.

Prices come from Twelve Data. Each series has one CSV in data/prices. The first
download of a series takes everything one request can return, about 20 years.
data/history.json records which series have it. Later runs download only the
last month and merge it in. Closes are adjusted for splits, not dividends, to match quote screens.
"""
import csv
import os
import sys
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

from .common import EARLY, HISTORY, USER_AGENT, held_series, load_config, price_file, read_json, series_symbols, write_json
from .days import last_us_session
from .volume import BACKFILL_DAYS, read_volumes, write_volumes

URL = "https://api.twelvedata.com/time_series"
# The free plan allows 8 symbols a minute and 800 a day.
BATCH = 8
PAUSE = 61
MAX_ROWS = 5000
RECENT_DAYS = 31
# A stored close and a fresh close for the same day should agree. A bigger gap
# means the history was restated, usually for a split.
RESTATED = 0.02


def last_complete_day(now: datetime) -> date:
    """The latest weekday that has ended, counted from an hour after the usual 4pm New York close."""
    local = now.astimezone(ZoneInfo("America/New_York"))
    day = local.date() if local.hour >= 17 else local.date() - timedelta(days=1)
    return day - timedelta(days=max(day.weekday() - 4, 0))


def is_final(day: date, now: datetime) -> bool:
    """Whether that day has also ended in London, where currencies trade on after the New York close."""
    return now.astimezone(ZoneInfo("Europe/London")).date() > day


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


def parse_volumes(symbols: list[str], payload: dict) -> dict[str, dict[date, int]]:
    """{symbol: {date: volume}} from the same response. Currencies have none."""
    results = {symbols[0]: payload} if len(symbols) == 1 else payload
    out = {}
    for symbol in symbols:
        rows = (results.get(symbol) or {}).get("values") or []
        found = {date.fromisoformat(row["datetime"][:10]): int(float(row["volume"])) for row in rows if row.get("volume")}
        if any(found.values()):
            out[symbol] = found
    return out


class Client:
    def __init__(self, key: str):
        self.session = requests.Session()
        self.session.headers.update({"Authorization": f"apikey {key}", "User-Agent": USER_AGENT})
        self.used = False
        self.volumes = {}  # {symbol: {date: volume}}, filled by every download

    def fetch(self, symbols: list[str], days: int | None = None) -> tuple[dict, dict]:
        """Download the last `days`, or all history, for up to BATCH symbols.

        Waits out the per-minute limit first.
        """
        now = datetime.now(timezone.utc)
        cutoff = last_complete_day(now)
        params = {"symbol": ",".join(symbols), "interval": "1day", "adjust": "splits", "outputsize": MAX_ROWS}
        if days:
            params["start_date"] = (now.date() - timedelta(days=days)).isoformat()
        for _ in range(4):
            if self.used:
                time.sleep(PAUSE)
            self.used = True
            try:
                response = self.session.get(URL, timeout=120, params=params)
                payload = response.json()
                good, errors = parse(symbols, payload)
                for symbol, found in parse_volumes(symbols, payload).items():
                    self.volumes[symbol] = {day: volume for day, volume in found.items() if day <= cutoff}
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


def update(client: Client, symbols: list[str], days: int = RECENT_DAYS) -> dict[str, str]:
    """Bring every symbol up to date. Returns the ones that failed, with the reason."""
    failed = {}
    history = read_json(HISTORY, {})  # {symbol: first date of its full download}
    full = [symbol for symbol in symbols if symbol not in history or not read_series(symbol)]
    for batch in batches([symbol for symbol in symbols if symbol not in full]):
        good, errors = client.fetch(batch, days)
        failed |= errors
        for symbol, recent in good.items():
            old = read_series(symbol)
            if restated(old, recent):
                print(f"{symbol}: history gap or restatement, downloading it again")
                full.append(symbol)
            else:
                write_series(symbol, {**old, **recent})
    for batch in batches(full):
        good, errors = client.fetch(batch)
        failed |= errors
        for symbol, series in good.items():
            write_series(symbol, series)
            history[symbol] = min(series).isoformat()
        write_json(HISTORY, history)
    return failed


def main() -> None:
    wanted = list(dict.fromkeys([*series_symbols(load_config()), *held_series()]))
    now = datetime.now(timezone.utc)
    target = last_complete_day(now)
    history = read_json(HISTORY, {})
    # {symbol: day} for closes read soon after New York closed. They are read once more when the day is final.
    early = read_json(EARLY, {})
    newest = {s: max(read_series(s), default=date.min) for s in wanted}
    due = {s: target if "/" in s else last_us_session(target) for s in wanted}  # currencies trade on US holidays
    recheck = {s for s, day in early.items() if is_final(date.fromisoformat(day), now)}
    no_volume = {s for s in wanted if "/" not in s and not read_volumes(s)}
    symbols = [s for s in wanted if s not in history or newest[s] < due[s] or s in recheck or s in no_volume]

    client = Client(os.environ["TWELVE_DATA_API_KEY"])
    failed = update(client, symbols, BACKFILL_DAYS if no_volume else RECENT_DAYS)
    first = date.today() - timedelta(days=BACKFILL_DAYS)
    for symbol, found in client.volumes.items():
        kept = {day: volume for day, volume in {**read_volumes(symbol), **found}.items() if day >= first}
        if kept:
            write_volumes(symbol, kept)
    for symbol, reason in failed.items():
        print(f"{symbol}: {reason}", file=sys.stderr)
    for symbol in set(symbols) - set(failed):
        early.pop(symbol, None)
        if not is_final(target, now) and max(read_series(symbol)) == target:
            early[symbol] = target.isoformat()
    write_json(EARLY, early)
    print(f"Prices: {len(symbols) - len(failed)} updated, {len(failed)} failed, {len(wanted) - len(symbols)} already current")
    print(f"Volume: {sum(bool(read_volumes(s)) for s in wanted)} of {sum('/' not in s for s in wanted)} funds stored")
    started = sorted(read_json(HISTORY, {}).values())
    if started:
        print(f"History: {len(started)} series, half of them start by {started[len(started) // 2]}, the shortest {started[-1]}")
    if len(failed) > len(wanted) * 0.2:
        sys.exit("Too many price downloads failed. The published page is unchanged.")


if __name__ == "__main__":
    main()
