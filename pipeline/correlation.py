"""Rolling correlations for the Insights page.

A group's figure is the average correlation over every pair of its members. A
pair's figure is the plain correlation between its two series.
"""
import math
import statistics

# Weekly moves are 5-day changes taken every day, so a two-month window has 42
# overlapping observations rather than 8 or 9 separate weeks.
MEASURES = {
    "daily": {"step": 1, "window": 21},
    "weekly": {"step": 5, "window": 42},
}
SHOWN = 2521  # ten years, for the small charts
STATS = 504  # two years, for the mean and standard deviation


def sampled(values: list) -> list:
    """The last ten years, one point a week counted back from the latest. The small charts can show no more."""
    return values[-SHOWN:][::-1][::5][::-1]


def changes(closes: list[float | None], step: int) -> list[float | None]:
    return [now / before - 1 if now and before else None for before, now in zip(closes, closes[step:])]


def average_correlation(windows: list[list[float | None]]) -> float | None:
    """Mean pairwise correlation of several series over one window.

    Scaling each series to mean 0 and length 1 makes a correlation a dot
    product, so all pairs together come from the length of the summed series.
    """
    scaled = []
    for values in windows:
        if None in values:
            continue
        mean = sum(values) / len(values)
        centred = [value - mean for value in values]
        length = math.sqrt(sum(value * value for value in centred))
        if length > 1e-12:
            scaled.append([value / length for value in centred])
    count = len(scaled)
    if count < 2:
        return None
    total = sum(sum(column) ** 2 for column in zip(*scaled))
    return (total - count) / (count * (count - 1))


def rolling(members: list[list[float | None]], step: int, window: int) -> list[float | None]:
    """The figure on every day that has a full window behind it, ending today."""
    moves = [changes(closes, step) for closes in members]
    size = min(map(len, moves))
    return [average_correlation([m[end - window:end] for m in moves]) for end in range(window, size + 1)]


def measure(members: list[list[float | None]], step: int, window: int) -> dict:
    history = rolling(members, step, window)
    known = [value for value in history[-STATS:] if value is not None]
    mean = statistics.fmean(known) if known else None
    sd = statistics.stdev(known) if len(known) > 1 else None
    latest = history[-1] if history else None
    return {
        "latest": None if latest is None else round(latest, 3),
        "mean": None if mean is None else round(mean, 3),
        "sd": None if sd is None else round(sd, 3),
        "z": None if latest is None or not sd else round((latest - mean) / sd, 2),
        "chart": sampled([None if value is None else round(value, 3) for value in history]),
        "history": [None if value is None else round(value, 3) for value in history],
    }


def correlations(config: dict, aligned: dict[str, list[float | None]]) -> list[dict]:
    items = [
        {"id": g["id"], "name": g["name"], "label": g["short"], "members": [a["symbol"] for a in g["assets"]],
         "note": f"Average over every pair of the {len(g['assets'])} assets"}
        for g in config["groups"] if len(g["assets"]) > 1
    ]
    items += [
        {"id": p["id"], "name": p["name"], "label": p.get("label", p["name"]), "members": p["symbols"], "note": p["note"]}
        for p in config.get("correlation_pairs", [])
    ]
    return [
        {k: item[k] for k in ("id", "name", "label", "note")}
        | {name: measure([aligned[s] for s in item["members"]], **spec) for name, spec in MEASURES.items()}
        for item in items
    ]
