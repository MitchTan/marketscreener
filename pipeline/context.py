"""The market data as compact text for a model to read.

Kept apart from the daily summary so that a later question-and-answer feature
can send Claude exactly the same context.
"""
from datetime import datetime, timedelta

TOP_STORIES = 180


def number_headlines(screen: dict, news: dict, per_asset: int = 3, since: str = "") -> list[dict]:
    """Top stories published after since, then headlines for each asset: one flat, de-duplicated list of headlines. A headline's id is its index."""
    out = [item for item in news.get("top", []) if item["time"] > since][:TOP_STORIES]
    seen = {item["link"] for item in out}
    for group in screen["groups"]:
        for asset in group["assets"]:
            for item in news["assets"].get(asset["symbol"], [])[:per_asset]:
                if item["link"] not in seen:
                    seen.add(item["link"])
                    out.append(item | {"symbol": asset["symbol"]})
    return out


def _cell(move: dict) -> str:
    pct = "n/a" if move["pct"] is None else f"{move['pct']:+.2f}%"
    return pct if move["sd"] is None else f"{pct} ({move['sd']:+.1f}sd)"


VOLUME_WORDS = {"backed": "heavy volume", "thin": "light volume", "busy": "heavy volume, little price move"}


def macro_lines(macro: dict | None) -> list[str]:
    """Yields, rate expectations and stretched futures positions, in a few lines."""
    lines, macro = [], macro or {}
    if curve := macro.get("curve"):
        lines += ["", f"## US yields on {curve['date']}: level, then change in bp over 1W and 4W"]
        for row in curve["rows"]:
            if row["id"] in ("2Y", "10Y", "30Y", "2s10s", "real10", "breakeven"):
                week, month = (("n/a" if c is None else f"{c:+.0f}bp") for c in (row["changes"][0], row["changes"][-1]))
                lines.append(f"{row['name']} | {row['now']}{row['unit']} | {week} | {month}")
    if path := macro.get("path"):
        first = path["windows"][0]
        lines += ["", f"Fed target range {path['target'][0]:.2f}-{path['target'][1]:.2f}%. For the three months from {first['start']}, options imply an "
                  f"average rate of {first['mean']:.2f}%, with a {first['hike']:.0f}% chance of being above today's range and {first['cut']:.0f}% below it."]
    if positions := macro.get("positions"):
        rows = [f"{c['name']}: {c['extreme'].lower()}" for g in positions["groups"] for c in g["contracts"] if c["extreme"]]
        if rows:
            lines += ["", f"Futures positions of hedge funds on {positions['date']}, extremes against three years: {'; '.join(rows)}"]
    return lines


def calendar_lines(releases: dict | None, now: datetime, days: int = 5) -> list[str]:
    """The main economic releases of the next few days."""
    until = (now + timedelta(days=days)).isoformat()
    ahead = [e for e in (releases or {}).get("events", []) if now.isoformat() < e["at"] < until and (e["id"] or e["impact"] == "High")]
    if not ahead:
        return []
    lines = ["", "## Economic releases ahead: time in UTC | country | release | economists' forecast | previous"]
    return lines + [f"{e['at'][:16]} | {e['country']} | {e['title']} | {e['forecasts'][-1][1] if e['forecasts'] else 'none yet'} | {e['previous'] or 'n/a'}"
                    for e in sorted(ahead, key=lambda e: e["at"])]


def market_context(screen: dict, headlines: list[dict], macro: dict | None = None, releases: dict | None = None, now: datetime | None = None) -> str:
    lines = [f"As of the close of {screen['as_of']}", "", "symbol | name | 1D | 1W | 1M"]
    rows = [asset for group in screen["groups"] for asset in group["assets"]]
    if sum("stale_from" in asset for asset in rows) > len(rows) / 2:
        lines.insert(1, "Most of these assets had no trading that day, for example because of a US holiday.")
    for group in screen["groups"]:
        lines.append(f"## {group['name']} [{group['id']}]: {group['note']}")
        for asset in group["assets"]:
            cells = " | ".join(_cell(asset["moves"][h]) for h in ("1d", "1w", "1m"))
            stale = " | stale price" if asset.get("stale_from") else ""
            words = "" if stale else VOLUME_WORDS.get(asset.get("volume", {}).get("signal"), "")
            lines.append(f"{asset['symbol']} | {asset['name']} | {cells}{stale}{words and ' | ' + words}")
    lines += macro_lines(macro)
    if now:
        lines += calendar_lines(releases, now)
        lines += ["", f"It is now {now:%A %Y-%m-%d %H:%M} UTC."]
    lines += ["", "<headlines>"]
    lines += [
        f"[{i}] ({', '.join(filter(None, [h.get('symbol'), h['source'], h['time'][:16]]))}) {h['title']}{' | ' + h['summary'] if h.get('summary') else ''}"
        for i, h in enumerate(headlines)
    ]
    lines.append("</headlines>")
    return "\n".join(lines)
