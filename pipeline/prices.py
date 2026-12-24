"""Step 1: keep a local daily price history, pulling only what is missing.

Each Yahoo series has one CSV in data/prices. The first run downloads about
three years. Later runs download the last month and merge it in. Closes are
adjusted for splits, not dividends, so they match what Yahoo and most quote
screens show.
"""
import csv
import sys
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import requests

from .common import USER_AGENT, assets, legs, load_config, price_file

HOSTS = ("query1.finance.yahoo.com", "query2.finance.yahoo.com")
FULL_DAYS = 3 * 365 + 30
RECENT_DAYS = 31
# A stored close and a fresh close for the same day should agree. A bigger gap
# means Yahoo restated the history, usually for a split.
RESTATED = 0.02
# Stop early when Yahoo is refusing everything, rather than retrying every ticker.
GIVE_UP_AFTER = 3


def parse_chart(payload: dict) -> dict[date, float]:
    """Turn Yahoo's chart response into {local trading date: close}."""
    result = payload["chart"]["result"][0]
    tz = ZoneInfo(result["meta"]["exchangeTimezoneName"])
    closes = result["indicators"]["quote"][0].get("close") or []
    series = {}
    for stamp, close in zip(result.get("timestamp") or [], closes):
        if close is not None and close > 0:
            day = datetime.fromtimestamp(stamp, tz).date()
            if day.weekday() < 5:
                series[day] = float(close)
    return series


def last_complete_day(now: datetime) -> date:
    """Yesterday in London.

    Yahoo's FX day runs midnight to midnight in London, which is the last of
    our markets to finish. Once a date is over there, its US session is too.
    """
    return now.astimezone(ZoneInfo("Europe/London")).date() - timedelta(days=1)


def fetch(session: requests.Session, symbol: str, days: int) -> dict[date, float]:
    now = datetime.now(timezone.utc)
    params = {
        "period1": int((now - timedelta(days=days)).timestamp()),
        "period2": int(now.timestamp()),
        "interval": "1d",
    }
    error = None
    for attempt in range(4):
        host = HOSTS[attempt % len(HOSTS)]
        try:
            response = session.get(
                f"https://{host}/v8/finance/chart/{symbol}", params=params, timeout=20
            )
            response.raise_for_status()
            series = parse_chart(response.json())
            cutoff = last_complete_day(now)
            return {day: close for day, close in series.items() if day <= cutoff}
        except (requests.RequestException, ValueError, KeyError, IndexError, TypeError) as exc:
            error = exc
            time.sleep(2 ** attempt)
    raise RuntimeError(f"{symbol}: {error}")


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


def update(session: requests.Session, symbol: str) -> None:
    old = read_series(symbol)
    if old:
        recent = fetch(session, symbol, RECENT_DAYS)
        if not restated(old, recent):
            write_series(symbol, {**old, **recent})
            return
        print(f"{symbol}: history gap or restatement, downloading it again")
    write_series(symbol, fetch(session, symbol, FULL_DAYS))


def main() -> None:
    config = load_config()
    symbols = {config["calendar_symbol"]: None}
    for _, asset in assets(config):
        symbols.update((leg["symbol"], None) for leg in legs(asset))

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    failed, in_a_row = [], 0
    for symbol in symbols:
        try:
            update(session, symbol)
            in_a_row = 0
        except RuntimeError as exc:
            failed.append(symbol)
            in_a_row += 1
            print(exc, file=sys.stderr)
            if in_a_row == GIVE_UP_AFTER:
                sys.exit("Yahoo is refusing requests. The published page is unchanged.")
        time.sleep(0.25)
    print(f"Prices: {len(symbols) - len(failed)} of {len(symbols)} updated")
    if len(failed) > len(symbols) * 0.2:
        sys.exit("Too many price downloads failed. The published page is unchanged.")


if __name__ == "__main__":
    main()
