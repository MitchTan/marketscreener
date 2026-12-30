"""The arithmetic behind the AI portfolio: volatility, risk weights and performance.

A view is a long leg, a short leg, or both. In a long-short view the long leg is multiplied by
vol(short) / vol(long), so that both legs are equally volatile, and the view's return is
multiplier x long return - short return. An equal risk contribution (ERC) portfolio then sizes the views,
and the whole portfolio is scaled to a target volatility on a notional that is the same every day.

A view can also be a basket: {symbol: 1 for long, -1 for short}. Its instruments get an equal risk contribution inside it,
and it then counts as one view, sized by its longs plus shorts.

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


def symbols(view: dict) -> set[str]:
    """Every asset the view holds."""
    return {view["long"], view["short"], *view.get("basket", {})} - {""}


def positions(view: dict) -> dict[str, float]:
    """{asset: weight} of a view that has been sized."""
    if "basket" in view:
        return {leg["symbol"]: leg["weight"] for leg in view["legs"]}
    return {view[leg]: view[f"{leg}_weight"] for leg in ("long", "short") if view[leg]}


def units(view: dict) -> dict[str, float]:
    """What the view holds on its own, whatever its weight: 1 long and 1 short, or a basket whose longs and shorts add up to 1."""
    if "basket" not in view:
        return {view[leg]: sign for leg, sign in (("long", 1.0), ("short", -1.0)) if view[leg]}
    held = positions(view)
    total = sum(map(abs, held.values()))
    return {symbol: weight / total for symbol, weight in held.items()}


def measure(view: dict, weekly: dict[str, list[float]], shrink: float = 0.0) -> dict:
    """The view's sizes and its weekly returns. multiplier scales the long leg, and units is what one unit of the view holds."""
    if basket := view.get("basket"):
        signed = [[side * value for value in weekly[symbol]] for symbol, side in basket.items()]
        shares = erc(covariance(signed, shrink))
        returns = [sum(share * value for share, value in zip(shares, week)) for week in zip(*signed, strict=True)]
        return {"long_vol": None, "short_vol": None, "multiplier": 1.0, "vol": annual_vol(returns), "returns": returns,
                "units": {symbol: share * side for share, (symbol, side) in zip(shares, basket.items())}}
    long, short = (weekly[view[leg]] if view[leg] else None for leg in ("long", "short"))
    long_vol, short_vol = (annual_vol(leg) if leg else None for leg in (long, short))
    if long and short:
        multiplier = short_vol / long_vol
        returns = [multiplier * a - b for a, b in zip(long, short, strict=True)]
    else:
        multiplier, returns = 1.0, long or [-value for value in short]
    return {"long_vol": long_vol, "short_vol": short_vol, "multiplier": multiplier, "vol": annual_vol(returns), "returns": returns,
            "units": {symbol: unit for symbol, unit in ((view["long"], multiplier), (view["short"], -1.0)) if symbol}}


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
    measured = [measure(view, weekly, shrink) for view in views]
    cov = covariance([m["returns"] for m in measured], shrink)
    shares = erc(cov)
    total = math.sqrt(sum(a * b * cov[i][j] for i, a in enumerate(shares) for j, b in enumerate(shares)))
    exposure: dict[str, float] = {}
    for view, m, share in zip(views, measured, shares):
        for symbol, unit in m["units"].items():
            exposure[symbol] = exposure.get(symbol, 0.0) + share * unit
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
        if "basket" in view:
            view["legs"] = [{"symbol": symbol, "weight": round(scale * share * unit, 6), "vol": round(annual_vol(weekly[symbol]), 6)} for symbol, unit in m["units"].items()]
        for symbol, weight in positions(view).items():
            weights[symbol] = weights.get(symbol, 0.0) + weight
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


def trading(records: list[dict], closes: dict[str, list[float | None]], calendar: list[date]) -> list[dict]:
    """What is traded at each close from the first one on, as shares of the notional.

    turnover is two-way: buys plus sells, from positions that have moved with prices since the last trade. It is split into
    from_ideas, for views opened or closed, and from_sizing, for everything else, including the room that other views make
    for a new one. Where both touch an asset, its trade is shared out by the size of each part."""
    trades, rows, held, views = traded_on(records, calendar), [], None, {}
    for i, day in enumerate(calendar):
        if held is not None:
            for symbol in held:
                now, before = (closes[symbol][i], closes[symbol][i - 1]) if closes.get(symbol) else (None, None)
                if now and before:
                    held[symbol] *= now / before
                    for legs in views.values():
                        if symbol in legs:
                            legs[symbol] *= now / before
        row = {"turnover": 0.0, "from_ideas": 0.0, "from_sizing": 0.0, "opened": 0, "closed": 0}
        if day in trades:
            new = {view["idea"]: positions(view) for view in trades[day]["views"]}
            weights = dict(trades[day]["weights"])
            opened, closed = new.keys() - views.keys(), views.keys() - new.keys()
            by_ideas: dict[str, float] = {}
            for sign, legs in [(1, new[idea]) for idea in opened] + [(-1, views[idea]) for idea in closed]:
                for symbol, weight in legs.items():
                    by_ideas[symbol] = by_ideas.get(symbol, 0.0) + sign * weight
            for symbol in weights.keys() | (held or {}).keys():
                trade = weights.get(symbol, 0.0) - (held or {}).get(symbol, 0.0)
                ideas = by_ideas.get(symbol, 0.0)
                sizing = trade - ideas
                parts = abs(ideas) + abs(sizing)
                row["turnover"] += abs(trade)
                if parts:
                    row["from_ideas"] += abs(trade) * abs(ideas) / parts
                    row["from_sizing"] += abs(trade) * abs(sizing) / parts
            row |= {"opened": len(opened), "closed": len(closed)}
            held, views = weights, new
        if held is not None:
            rows.append(row | {"views_held": len(views)})
    return rows


def turnover(rows: list[dict]) -> dict:
    """Totals after the first of these days, so building the portfolio does not count.

    ideas ignores size: views opened plus views closed, over the average number held. Like portfolio turnover it is two-way,
    so replacing every view once makes 200%. A theme is one view."""
    rows, first = rows[1:], rows[:1]
    average = statistics.mean(row["views_held"] for row in first + rows) if first else 0
    changes = sum(row["opened"] + row["closed"] for row in rows)
    return {"days": len(rows), "opened": sum(row["opened"] for row in rows), "closed": sum(row["closed"] for row in rows), "average_views": round(average, 2),
            "ideas": round(changes / average, 6) if average else None} | {
            name: round(sum(row[key] for row in rows), 6) for name, key in (("portfolio", "turnover"), ("from_ideas", "from_ideas"), ("from_sizing", "from_sizing"))}


def performance(records: list[dict], closes: dict[str, list[float | None]], calendar: list[date], income=None) -> dict:
    """Daily profit of the published weights on the fixed notional, so days are added up and not compounded.

    income(asset, i) gives the dividends and net interest of a long position on day i. Trading costs are left out.
    ideas holds each view's profit since it opened, and drawdowns how far each is below its best point so far, in SDs
    of its one-month return. standalone is the return of holding each view on its own: the long leg's total return
    less the short leg's, at equal size on the day it opened, whatever its weight. A basket's is per dollar of longs plus shorts."""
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
                weights = positions(view)
                made = {symbol: sum(parts.get(symbol) or earned(symbol, i)) for symbol in weights}
                gain = sum(weights[symbol] * value for symbol, value in made.items())
                legs = growth.setdefault(idea, {symbol: [unit, 1.0] for symbol, unit in units(view).items()})
                for symbol in legs:
                    legs[symbol][1] *= 1 + made.get(symbol, 0.0)
                ideas[idea] = ideas.get(idea, 0.0) + gain * held["notional"]
                now, best = paths.get(idea, (0.0, 0.0))
                now += gain / view["weight"]
                paths[idea] = now, max(best, now)
                drawdowns[idea] = (paths[idea][1] - now) / (view["vol"] * math.sqrt(MONTH / YEAR))
        elif day in trades:
            rows.append(row(day, dict.fromkeys(totals, 0.0)))
        held = trades.get(day, held)
    for made, traded in zip(rows, trading(records, closes, calendar), strict=True):
        made.update(traded)
    standalone = {idea: sum(unit * (grown - 1) for unit, grown in legs.values()) for idea, legs in growth.items()}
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
        legs = [(unit, weekly_returns(closes[symbol][:until]) if closes.get(symbol) else None) for symbol, unit in units(view).items()]
        if any(returns is None for _, returns in legs):
            continue
        made = standalone[view["idea"]]
        vol = annual_vol([sum(unit * value for (unit, _), value in zip(legs, week)) for week in zip(*(returns for _, returns in legs), strict=True)])
        out[str(view["idea"])] = {"days": days, "return": round(made, 6), "sharpe": round(made * YEAR / days / vol, 2)}
    return out


def closed_views(records: list[dict]) -> list[dict]:
    """Every view that is no longer held, as it last stood, with the latest closed first. A view closes on the date of
    the first weights without it, and those are traded at that day's close. first_move and first_horizon are what was
    expected at the first review that gave an expectation, to compare with the result."""
    out, first = {}, {}
    for view in (view for record in records for view in record["views"]):
        if view.get("expected_move") is not None:
            first.setdefault(view["idea"], {"first_move": view["expected_move"], "first_horizon": view["horizon_days"]})
    for before, after in zip(records, records[1:]):
        held, why = {view["idea"] for view in after["views"]}, {item["idea"]: item["change"] for item in after["removed"]}
        for view in before["views"]:
            if view["idea"] not in held:
                out[view["idea"]] = view | first.get(view["idea"], {}) | {"closed": after["date"], "change": why.get(view["idea"], ""), "status": "closed"}
    return sorted(out.values(), key=lambda view: (view["closed"], view["idea"]), reverse=True)


MIN_DAYS = 20  # daily returns needed before a Sharpe ratio or a correlation between portfolios is shown


def matrix(series: dict[str, list[float] | None]) -> dict[str, dict[str, float | None]]:
    """Correlations between named series. None where one is missing or never moves."""
    usable = {name for name, values in series.items() if values and len(values) > 1 and max(values) > min(values)}
    return {a: {b: round(statistics.correlation(series[a], series[b]), 2) if {a, b} <= usable else None for b in series} for a in series}


def compare(portfolios: dict[str, dict], weekly: dict[str, list[float]]) -> dict:
    """Portfolios side by side, from the first day that all of those with results have one, so nobody gets a head start.

    portfolios is {name: {"rows": performance rows, "weights": the latest weights}}. today is how alike the latest weights
    would have moved over the past year, which is known from the first day. realised needs MIN_DAYS of results."""
    started = {name: item["rows"] for name, item in portfolios.items() if item["rows"]}
    start = max((rows[0]["date"] for rows in started.values()), default=None)
    kept = {name: [row for row in rows if row["date"] >= start] for name, rows in started.items()}
    daily = {name: [row["return"] for row in rows[1:]] for name, rows in kept.items()}  # nothing is earned on the first day
    stats, lines = {}, {}
    for name, returns in daily.items():
        path = [0.0]
        for value in returns:
            path.append(path[-1] + value)
        best, worst = 0.0, 0.0
        for value in path:
            best = max(best, value)
            worst = max(worst, best - value)
        enough = len(returns) >= MIN_DAYS and max(returns) > min(returns)
        sd = statistics.stdev(returns) if enough else None
        stats[name] = {"return": round(path[-1], 6), "drawdown": round(worst, 6), "vol": round(sd * math.sqrt(YEAR), 6) if enough else None,
                       "sharpe": round(statistics.mean(returns) / sd * math.sqrt(YEAR), 2) if enough else None}
        stats[name]["turnover"] = turnover(kept[name])
        lines[name] = [round(value, 6) for value in path]
    expected = {name: [sum(weight * week for weight, week in zip(item["weights"].values(), weeks)) for weeks in zip(*(weekly[s] for s in item["weights"]))]
                if item["weights"] and item["weights"].keys() <= weekly.keys() else None for name, item in portfolios.items()}
    days = len(next(iter(daily.values()), []))
    return {"dates": [row["date"] for row in next(iter(kept.values()), [])], "days": days, "min_days": MIN_DAYS, "stats": stats, "lines": lines, "today": matrix(expected),
            "realised": matrix({name: daily.get(name) for name in portfolios}) if days >= MIN_DAYS else None}
