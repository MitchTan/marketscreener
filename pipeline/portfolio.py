"""The arithmetic behind the AI portfolio: volatility, risk weights and performance.

A view is a long leg, a short leg, or both. In a long-short view the long leg is multiplied by
vol(short) / vol(long), so that both legs are equally volatile, and the view's return is
multiplier x long return - short return. An equal risk contribution (ERC) portfolio then sizes the views,
and the whole portfolio is scaled to a target volatility on a notional that is the same every day.

Timing: weights dated D are made from the close before D and traded at the close of D, so the
first return they earn is that of the next day.
"""
import math
import statistics
from datetime import date

from .days import us_open, weekdays

WEEK = 5  # weekdays
YEAR = 261  # weekdays
MONTH = 22  # weekdays
MIN_SAMPLE = 200
ANNUAL = 52


def weekly_returns(closes: list[float | None]) -> list[float] | None:
    """The 5-day return ending on each weekday of the last year. None if the history is too short."""
    recent = closes[-(YEAR + WEEK):]
    if len(recent) < MIN_SAMPLE + WEEK or None in recent:
        return None
    return [now / before - 1 for before, now in zip(recent, recent[WEEK:])]


def annual_vol(returns: list[float]) -> float:
    return statistics.stdev(returns) * math.sqrt(ANNUAL)


def measure(view: dict, weekly: dict[str, list[float]]) -> dict:
    """The view's sizes and its weekly returns. multiplier scales the long leg."""
    long, short = (weekly[view[leg]] if view[leg] else None for leg in ("long", "short"))
    long_vol, short_vol = (annual_vol(leg) if leg else None for leg in (long, short))
    if long and short:
        multiplier = short_vol / long_vol
        returns = [multiplier * a - b for a, b in zip(long, short, strict=True)]
    else:
        multiplier, returns = 1.0, long or [-value for value in short]
    return {"long_vol": long_vol, "short_vol": short_vol, "multiplier": multiplier, "vol": annual_vol(returns), "returns": returns}


def covariance(series: list[list[float]], shrink: float = 0.0) -> list[list[float]]:
    """Annualised. shrink pulls every correlation that far towards zero, because a year of data overstates how
    reliably views offset each other."""
    return [[statistics.covariance(a, b) * ANNUAL * (1 if i == j else 1 - shrink) for j, b in enumerate(series)] for i, a in enumerate(series)]


def erc(cov: list[list[float]]) -> list[float]:
    """Positive weights that sum to 1 and give every view the same share of portfolio risk.

    Solves min x'Cx/2 - sum(log x)/n one weight at a time, then rescales.
    """
    n = len(cov)
    x = [1 / math.sqrt(cov[i][i] * n) for i in range(n)]
    for _ in range(5000):
        change = 0.0
        for i in range(n):
            others = sum(cov[i][j] * x[j] for j in range(n) if j != i)
            new = (-others + math.sqrt(others ** 2 + 4 * cov[i][i] / n)) / (2 * cov[i][i])
            change, x[i] = max(change, abs(new / x[i] - 1)), new
        if change < 1e-10:
            break
    total = sum(x)
    return [value / total for value in x]


def size(views: list[dict], weekly: dict[str, list[float]], target_vol: float, notional: float, max_leverage: float, shrink: float = 0.0) -> dict:
    """Fill in each view's risk figures and weights. Returns the asset weights and portfolio figures.

    Weights are shares of the notional. scale is what the ERC weights are multiplied by to reach the target,
    or less if longs plus shorts, after netting each asset across views, would exceed max_leverage times the notional.
    """
    figures = {"notional": notional, "target_vol": target_vol, "max_leverage": max_leverage, "correlation_shrink": shrink}
    if not views:
        return figures | {"weights": {}, "amounts": {}, "vol": 0.0, "scale": 0.0, "capped": False, "gross": 0.0, "net": 0.0}
    measured = [measure(view, weekly) for view in views]
    cov = covariance([m["returns"] for m in measured], shrink)
    shares = erc(cov)
    total = math.sqrt(sum(a * b * cov[i][j] for i, a in enumerate(shares) for j, b in enumerate(shares)))
    exposure: dict[str, float] = {}
    for view, m, share in zip(views, measured, shares):
        for symbol, part in ((view["long"], share * m["multiplier"]), (view["short"], -share)):
            if symbol:
                exposure[symbol] = exposure.get(symbol, 0.0) + part
    gross = sum(map(abs, exposure.values()))
    wanted, allowed = target_vol / total, max_leverage / gross if gross else math.inf
    scale = min(wanted, allowed)
    weights: dict[str, float] = {}
    for i, (view, m, share) in enumerate(zip(views, measured, shares)):
        view.update({key: None if m[key] is None else round(m[key], 6) for key in ("long_vol", "short_vol", "multiplier", "vol")})
        view["erc_weight"], view["weight"] = round(share, 6), round(scale * share, 6)
        view["risk"] = round(share * sum(cov[i][j] * shares[j] for j in range(len(shares))) / total ** 2, 4)
        view["long_weight"] = round(scale * share * m["multiplier"], 6) if view["long"] else None
        view["short_weight"] = round(-scale * share, 6) if view["short"] else None
        for leg in ("long", "short"):
            if view[leg]:
                weights[view[leg]] = weights.get(view[leg], 0.0) + view[f"{leg}_weight"]
    weights = {symbol: round(weight, 6) for symbol, weight in sorted(weights.items(), key=lambda item: -item[1])}
    amounts = {symbol: round(weight * notional, 2) for symbol, weight in weights.items()}
    return figures | {"weights": weights, "amounts": amounts, "vol": round(scale * total, 6), "scale": round(scale, 6), "capped": allowed < wanted, "gross": round(sum(map(abs, weights.values())), 6), "net": round(sum(weights.values()), 6)}


def traded_on(records: list[dict], calendar: list[date]) -> dict[date, dict]:
    """{day: record traded at that day's close}. While New York is closed, funds can't trade, so the old
    weights stay until the first open day. If several records wait for the same day, the newest is used."""
    out = {}
    for record in records:
        day = next((d for d in calendar if d.isoformat() >= record["date"] and us_open(d)), None)
        if day:
            out[day] = record
    return out


def performance(records: list[dict], closes: dict[str, list[float | None]], calendar: list[date], income=None) -> dict:
    """Daily profit of the published weights on the fixed notional, so days are added up and not compounded.

    income(asset, i) gives the dividends and net interest of a long position on day i. Trading costs are left out.
    ideas holds each view's profit since it opened, and drawdowns how far each is below its best point so far, in SDs
    of its one-month return. standalone is the return of holding each view on its own: the long leg's total return
    less the short leg's, at equal size on the day it opened, whatever its weight."""
    trades = traded_on(records, calendar)
    held, rows, ideas, drawdowns, growth = None, [], {}, {}, {}
    totals, paths = {"price": 0.0, "dividends": 0.0, "interest": 0.0}, {}

    def earned(symbol: str, i: int) -> tuple[float, float, float]:
        series = closes.get(symbol)
        now, before = (series[i], series[i - 1]) if series else (None, None)
        if not (now and before):
            return 0.0, 0.0, 0.0
        return now / before - 1, *(income(symbol, i) if income else (0.0, 0.0))

    def row(day: date, made: dict) -> dict:
        profit = {part: value * (held["notional"] if held else 0) for part, value in made.items()}
        for part, value in profit.items():
            totals[part] += value
        share = sum(made.values())
        return {"date": day.isoformat(), "weights_date": held["date"] if held else "", "return": share, "profit": sum(profit.values()), **profit,
                "total_return": share + (rows[-1]["total_return"] if rows else 0.0), "total_profit": sum(totals.values())}

    for i, day in enumerate(calendar):
        if held:
            parts = {symbol: earned(symbol, i) for symbol in held["weights"]}
            rows.append(row(day, {name: sum(weight * parts[symbol][k] for symbol, weight in held["weights"].items()) for k, name in enumerate(totals)}))
            for view in held["views"]:
                idea = view["idea"]
                made = {leg: sum(parts.get(view[leg]) or earned(view[leg], i)) for leg in ("long", "short") if view[leg]}
                gain = sum(view[f"{leg}_weight"] * value for leg, value in made.items())
                legs = growth.setdefault(idea, dict.fromkeys(made, 1.0))
                for leg, value in made.items():
                    legs[leg] *= 1 + value
                ideas[idea] = ideas.get(idea, 0.0) + gain * held["notional"]
                now, best = paths.get(idea, (0.0, 0.0))
                now += gain / view["weight"]
                paths[idea] = now, max(best, now)
                drawdowns[idea] = (paths[idea][1] - now) / (view["vol"] * math.sqrt(MONTH / YEAR))
        elif day in trades:
            rows.append(row(day, dict.fromkeys(totals, 0.0)))
        held = trades.get(day, held)
    standalone = {idea: legs.get("long", 1.0) - legs.get("short", 1.0) for idea, legs in growth.items()}
    return {"rows": rows, "ideas": ideas, "drawdowns": drawdowns, "totals": totals, "standalone": standalone}


def track_record(views: list[dict], standalone: dict[int, float], closes: dict[str, list[float | None]], calendar: list[date]) -> dict[str, dict]:
    """Days open, standalone return and Sharpe ratio of each view that has a return.

    Days are the weekdays after the opening date, up to the closing date if the view has one. The Sharpe ratio is the return at a yearly rate, over the
    volatility of the same long less short position in the year up to then, measured like every other volatility here."""
    out = {}
    for view in views:
        end = min(date.fromisoformat(view.get("closed") or calendar[-1].isoformat()), calendar[-1])
        days = len(weekdays(date.fromisoformat(view["opened"]), end)) - 1
        if view["idea"] not in standalone or days < 1:
            continue
        until = sum(day <= end for day in calendar)
        long, short = (weekly_returns(closes[view[leg]][:until]) if closes.get(view[leg]) else None for leg in ("long", "short"))
        if not (long or short) or any(view[leg] and not returns for leg, returns in (("long", long), ("short", short))):
            continue
        made, zeros = standalone[view["idea"]], [0.0] * len(long or short)
        vol = annual_vol([a - b for a, b in zip(long or zeros, short or zeros, strict=True)])
        out[str(view["idea"])] = {"days": days, "return": round(made, 6), "sharpe": round(made * YEAR / days / vol, 2)}
    return out


def closed_views(records: list[dict]) -> list[dict]:
    """Every view that is no longer held, as it last stood, with the latest closed first. A view closes on the date of
    the first weights without it, and those are traded at that day's close."""
    out = {}
    for before, after in zip(records, records[1:]):
        held, why = {view["idea"] for view in after["views"]}, {item["idea"]: item["change"] for item in after["removed"]}
        for view in before["views"]:
            if view["idea"] not in held:
                out[view["idea"]] = view | {"closed": after["date"], "change": why.get(view["idea"], ""), "status": "closed"}
    return sorted(out.values(), key=lambda view: (view["closed"], view["idea"]), reverse=True)
