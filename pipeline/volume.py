"""Trading volume: is a price move backed by unusual activity? Funds only, since currencies have no volume.

Volume on its own means little, so each day is compared with the fund's own median over the previous three
months. On a day when most funds are quiet, such as an early close, it is compared with the others as well.
"""
import csv
import re
import statistics
from datetime import date

from .common import ROOT

VOLUMES = ROOT / "data" / "volumes"
USUAL_DAYS = 63
BACKFILL_DAYS = 400  # calendar days, for a fund whose volumes are not stored yet
CHART_DAYS = 63
WEEK, MONTH = 5, 21
HEAVY, LIGHT = 1.5, 0.7
BIG_MOVE, SMALL_MOVE = 1.0, 0.5  # in SDs of the fund's daily move


def volume_file(symbol: str):
    return VOLUMES / (re.sub(r"[^A-Za-z0-9.-]", "_", symbol) + ".csv")


def read_volumes(symbol: str) -> dict[date, int]:
    path = volume_file(symbol)
    if not path.exists():
        return {}
    with path.open(newline="") as handle:
        return {date.fromisoformat(row["date"]): int(row["volume"]) for row in csv.DictReader(handle)}


def write_volumes(symbol: str, volumes: dict[date, int]) -> None:
    path = volume_file(symbol)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["date", "volume"])
        writer.writerows((day.isoformat(), volumes[day]) for day in sorted(volumes))


def measure(volumes: dict[date, int], closes: dict[date, float], until: date, normal: float | None) -> dict | None:
    """The latest session against the usual one. normal is one SD of the daily move, in percent."""
    days = [day for day in sorted(volumes) if day <= until and volumes[day] > 0 and day in closes]
    if len(days) <= USUAL_DAYS:
        return None
    usual = statistics.median(volumes[day] for day in days[-USUAL_DAYS - 1:-1])
    moves = {b: closes[b] / closes[a] - 1 for a, b in zip(days, days[1:])}
    month = days[-MONTH:]
    up = sum(volumes[day] for day in month if moves[day] > 0)
    down = sum(volumes[day] for day in month if moves[day] < 0)
    shown = days[-CHART_DAYS:]
    return {
        "date": days[-1].isoformat(),
        "times": round(volumes[days[-1]] / usual, 2),
        "week": round(statistics.fmean(volumes[day] for day in days[-WEEK:]) / usual, 2),
        "up_share": round(100 * up / (up + down)) if up + down else None,
        "move": round(moves[days[-1]] * 100, 2) + 0.0,
        "sd": round(moves[days[-1]] * 100 / normal, 2) + 0.0 if normal else None,
        "dates": [day.isoformat() for day in shown],
        "chart": [round(volumes[day] / usual, 2) for day in shown],
        "rose": [moves[day] >= 0 for day in shown],
    }


def signal(sd: float | None, times: float) -> str:
    """What the volume says about the day's move, if anything."""
    size = abs(sd or 0)
    if size >= BIG_MOVE and times >= HEAVY:
        return "backed"
    if size >= BIG_MOVE and times <= LIGHT:
        return "thin"
    if size < SMALL_MOVE and times >= HEAVY:
        return "busy"
    return ""


def add_volume(screen: dict, series: dict[str, dict[date, float]]) -> None:
    """Put each fund's volume into its row, and the whole market's into the screen."""
    until, rows = date.fromisoformat(screen["as_of"]), []
    for asset in (asset for group in screen["groups"] for asset in group["assets"]):
        if asset["symbol"] in series and (volumes := read_volumes(asset["symbol"])):
            found = measure(volumes, series[asset["symbol"]], until, asset["moves"]["1d"]["normal"])
            if found:
                asset["volume"] = found
                rows.append(found)
    if not rows:
        return
    latest = max(row["date"] for row in rows)
    market = round(statistics.median(row["times"] for row in rows if row["date"] == latest), 2)
    for row in rows:
        row["against_market"] = round(row["times"] / min(market, 1), 2) if market else row["times"]
        row["signal"] = signal(row["sd"], row["against_market"]) if row["date"] == latest else ""
    screen["volume"] = {"date": latest, "market": market}
