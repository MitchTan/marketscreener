"""Step 2: put every asset on one calendar and compute the moves.

Everything is measured on US trading days, up to one shared as-of date. An
asset with no price on that date carries its last one and is marked stale.
"""
import shutil
import statistics
from datetime import date, datetime, timezone

from .common import SITE_DATA, SITE_HISTORY, assets, legs, load_config, series_symbols, write_json
from .correlation import MEASURES, correlations, sampled
from .prices import read_series
from .spread import cyclicals, dispersion

HORIZONS = {"1d": 1, "1w": 5, "1m": 21}  # in US trading days
SD_WINDOW = 504  # two years of trading days
MIN_SAMPLE = 252
CHART_DAYS = 253  # one year of changes
RSI_DAYS = 14
COVERAGE = 0.9
MAX_CARRY = 5


def combine(asset: dict, series: dict[str, dict[date, float]]) -> dict[date, float]:
    """Multiply an asset's legs together, on days when all of them have a price."""
    parts = [(series[leg["symbol"]], leg.get("invert", False)) for leg in legs(asset)]
    days = set.intersection(*(set(values) for values, _ in parts))
    out = {}
    for day in days:
        value = float(asset.get("unit", 1))
        for values, invert in parts:
            value = value / values[day] if invert else value * values[day]
        out[day] = value
    return out


def pick_as_of(calendar: list[date], combined: list[dict[date, float]]) -> date:
    """The latest US trading day on which nearly every asset has a price."""
    for day in reversed(calendar[-10:]):
        if sum(day in values for values in combined) >= COVERAGE * len(combined):
            return day
    raise SystemExit("No recent day has prices for enough assets.")


def align(values: dict[date, float], calendar: list[date]) -> tuple[list[float | None], int]:
    """Closes on the calendar, and how many days old the last one is."""
    out, last, age = [], None, 0
    for day in calendar:
        if day in values:
            last, age = values[day], 0
        else:
            age += 1
        out.append(last if age <= MAX_CARRY else None)
    return out, age


def moves(closes: list[float | None]) -> dict:
    """Percent change and size in standard deviations for each horizon.

    The standard deviation is that of all moves over the same horizon that
    ended in the last two years, so a weekly move is compared with weekly moves.
    """
    out = {}
    for name, step in HORIZONS.items():
        changes = [
            now / before - 1 if now and before else None
            for before, now in zip(closes, closes[step:])
        ]
        latest = changes[-1] if changes else None
        sample = [change for change in changes[-SD_WINDOW:] if change is not None]
        sd = statistics.stdev(sample) if len(sample) >= MIN_SAMPLE else None
        out[name] = {
            "pct": None if latest is None else round(latest * 100, 3),
            "sd": None if latest is None or not sd else round(latest / sd, 2),
            "normal": None if not sd else round(sd * 100, 3),
        }
    return out


def rsi(closes: list[float | None], days: int = RSI_DAYS) -> float | None:
    """Relative strength index with Wilder's smoothing, the usual definition."""
    known = [close for close in closes if close is not None]
    changes = [now - before for before, now in zip(known, known[1:])]
    if len(changes) < days:
        return None
    up = sum(max(change, 0) for change in changes[:days]) / days
    down = sum(max(-change, 0) for change in changes[:days]) / days
    for change in changes[days:]:
        up = (up * (days - 1) + max(change, 0)) / days
        down = (down * (days - 1) + max(-change, 0)) / days
    if up + down == 0:
        return None
    return round(100 * up / (up + down), 1)


def from_high(closes: list[float | None], calendar: list[date], daily_sd: float | None) -> dict:
    """Distance below the highest close, in percent and in daily standard deviations."""
    high, day = max((close, day) for close, day in zip(closes, calendar) if close is not None)
    pct = (closes[-1] / high - 1) * 100
    return {
        "pct": round(pct, 2) + 0.0,
        "sd": None if not daily_sd else round(pct / daily_sd, 1) + 0.0,
        "date": day.isoformat(),
    }


def build(config: dict, series: dict[str, dict[date, float]]) -> dict:
    combined = {asset["symbol"]: combine(asset, series) for _, asset in assets(config)}
    calendar = sorted(series[config["calendar_symbol"]])
    as_of = pick_as_of(calendar, list(combined.values()))
    calendar = [day for day in calendar if day <= as_of]

    groups, aligned = [], {}
    for group in config["groups"]:
        rows = []
        for asset in group["assets"]:
            closes, age = align(combined[asset["symbol"]], calendar)
            aligned[asset["symbol"]] = closes
            if closes[-1] is None:
                print(f"{asset['symbol']}: no recent price, left out")
                continue
            move = moves(closes)
            daily_sd = move["1d"]["normal"]
            row = {
                "symbol": asset["symbol"],
                "name": asset["name"],
                "last": float(f"{closes[-1]:.6g}"),
                "moves": move,
                "peak": from_high(closes, calendar, daily_sd),
                "year_high": from_high(closes[-CHART_DAYS:], calendar[-CHART_DAYS:], daily_sd),
                "rsi": rsi(closes),
                "chart": [c and float(f"{c:.5g}") for c in closes[-CHART_DAYS:]],
            }
            for key in ("unit", "label"):
                if key in asset:
                    row[key] = asset[key]
            row["history"] = [c and float(f"{c:.5g}") for c in closes]
            if age:
                row["stale_from"] = calendar[-1 - age].isoformat()
            rows.append(row)
        groups.append({k: group[k] for k in ("id", "name", "short", "note")} | {"assets": rows})
    for pair in config.get("correlation_pairs", []):
        for symbol in pair["symbols"]:
            if symbol not in aligned:
                aligned[symbol] = align(series[symbol], calendar)[0]
    return {
        "as_of": as_of.isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "dates": [day.isoformat() for day in calendar[-CHART_DAYS:]],
        "groups": groups,
        "insights": {
            "dates": sampled([day.isoformat() for day in calendar]),
            "correlations": correlations(config, aligned),
            "dispersion": dispersion(config, aligned),
            "cyclicals": cyclicals(config, aligned),
        },
        "calendar": [day.isoformat() for day in calendar],
    }


def dated(values: list[float | None], calendar: list[str]) -> dict:
    """A long series with its own dates, starting at its first value."""
    first = next((i for i, value in enumerate(values) if value is not None), len(values))
    return {"dates": calendar[len(calendar) - len(values) + first:], "values": values[first:]}


def split_history(screen: dict) -> dict[str, dict]:
    """Move the long series out of the screen, one file each, so the page opens fast."""
    calendar, files = screen.pop("calendar"), {}
    for group in screen["groups"]:
        for asset in group["assets"]:
            files[asset["symbol"]] = dated(asset.pop("history"), calendar)
    insights = screen["insights"]
    for item in insights["correlations"]:
        files[f"corr-{item['id']}"] = {m: dated(item[m].pop("history"), calendar) for m in MEASURES}
    for kind in ("dispersion", "cyclicals"):
        for item in insights[kind]:
            files[f"{kind}-{item['id']}"] = {"z": dated(item.pop("history"), calendar)}
    return files


def report(series: dict[str, dict[date, float]], screen: dict) -> None:
    """Log data-quality checks. The log is public, so it never shows prices."""
    calendar = [day for day in sorted(series[load_config()["calendar_symbol"]]) if day.isoformat() <= screen["as_of"]][-SD_WINDOW:]
    for symbol, values in sorted(series.items()):
        missing = [day.isoformat() for day in calendar if day not in values]
        if missing:
            print(f"{symbol}: {len(missing)} missing days, latest {missing[-1]}")
        limit = 0.04 if "/" in symbol else 0.15
        days = sorted(values)
        jumps = [b.isoformat() for a, b in zip(days, days[1:]) if abs(values[b] / values[a] - 1) > limit]
        if jumps:
            print(f"{symbol}: large one-day moves on {', '.join(jumps[-5:])}")
    rows = [asset for group in screen["groups"] for asset in group["assets"]]
    print(f"{len(rows)} assets, {sum('stale_from' in a for a in rows)} stale, "
          f"{sum(a['moves']['1m']['sd'] is None for a in rows)} without two-year statistics")


def main() -> None:
    config = load_config()
    series = {symbol: read_series(symbol) for symbol in series_symbols(config)}
    screen = build(config, series)
    insights = screen["insights"]
    figures = [item[m] for item in insights["correlations"] for m in MEASURES]
    figures += insights["dispersion"] + insights["cyclicals"]
    print(f"Insights: {sum(f['z'] is not None for f in figures)} of {len(figures)} available")
    shutil.rmtree(SITE_HISTORY, ignore_errors=True)
    for name, content in split_history(screen).items():
        write_json(SITE_HISTORY / f"{name}.json", content)
    write_json(SITE_DATA / "screener.json", screen)
    report(series, screen)
    print(f"Screener: as of {screen['as_of']}")


if __name__ == "__main__":
    main()
