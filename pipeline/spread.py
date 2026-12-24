"""Dispersion and cyclicals against defensives, for the Insights page.

Both start from one-day returns, are smoothed over two weeks, and are then shown
in standard deviations of their own previous two years. Each day is judged only
against the past, so a chart never changes after the fact.
"""
import math

from .correlation import STATS, changes, sampled

SMOOTH = 10  # two weeks
MIN_MEMBERS = 3
MIN_STATS = 252


def cross_section(returns: list[list[float | None]]) -> list[float | None]:
    """Each day's standard deviation of members' returns around their average."""
    out = []
    for day in zip(*returns):
        known = [value for value in day if value is not None]
        if len(known) < MIN_MEMBERS:
            out.append(None)
            continue
        mean = sum(known) / len(known)
        out.append(math.sqrt(sum((value - mean) ** 2 for value in known) / (len(known) - 1)))
    return out


def gap(first: list[list[float | None]], second: list[list[float | None]]) -> list[float | None]:
    """Each day's average return of one group less that of the other."""
    out = []
    for a, b in zip(zip(*first), zip(*second)):
        out.append(None if None in a or None in b else sum(a) / len(a) - sum(b) / len(b))
    return out


def smooth(values: list[float | None], days: int = SMOOTH) -> list[float | None]:
    windows = (values[max(0, i - days + 1):i + 1] for i in range(len(values)))
    return [None if len(w) < days or None in w else sum(w) / days for w in windows]


def standardise(values: list[float | None], centred: bool) -> tuple[list[float | None], float | None, float | None]:
    """Every value in SDs of the two years that end with it, and the latest mean and SD.

    centred measures distance from the two-year mean. Otherwise zero stays zero.
    """
    out, window, total, squares = [], [], 0.0, 0.0
    mean = sd = None
    for value in values:
        if value is None:
            out.append(None)
            continue
        window.append(value)
        total += value
        squares += value * value
        if len(window) > STATS:
            old = window.pop(0)
            total -= old
            squares -= old * old
        count = len(window)
        mean = total / count
        sd = math.sqrt(max(squares - count * mean * mean, 0) / (count - 1)) if count > 1 else 0
        out.append((value - (mean if centred else 0)) / sd if count >= MIN_STATS and sd else None)
    return out, mean, sd


def figure(raw: list[float | None], centred: bool, scale: float) -> dict:
    """The numbers for one row. scale turns the smoothed raw value into percent."""
    values = smooth(raw)
    z, mean, sd = standardise(values, centred)
    z = [None if v is None else round(v, 2) for v in z]
    percent = lambda v: None if v is None else round(v * scale, 3)
    return {
        "latest": percent(values[-1]), "mean": percent(mean), "sd": percent(sd), "z": z[-1],
        "chart": sampled(z), "history": z,
    }


def dispersion(config: dict, aligned: dict[str, list[float | None]]) -> list[dict]:
    return [
        {"id": g["id"], "name": g["name"], "label": g["short"],
         "note": f"How far apart the one-day returns of the {len(g['assets'])} assets are"}
        | figure(cross_section([changes(aligned[a["symbol"]], 1) for a in g["assets"]]), True, 100)
        for g in config["groups"] if len(g["assets"]) >= MIN_MEMBERS
    ]


def cyclicals(config: dict, aligned: dict[str, list[float | None]]) -> list[dict]:
    """The latest value is the gap added up over the two weeks, which is easier to picture than its daily average."""
    out = []
    for pair in config.get("cyclical_pairs", []):
        first, second = ([changes(aligned[s], 1) for s in pair[side]] for side in ("cyclical", "defensive"))
        note = f"{', '.join(pair['cyclical'])} less {', '.join(pair['defensive'])}, average one-day returns"
        out.append({"id": pair["id"], "name": pair["name"], "label": pair["label"], "note": note}
                   | figure(gap(first, second), False, 100 * SMOOTH))
    return out
