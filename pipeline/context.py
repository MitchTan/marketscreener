"""The market data as compact text for a model to read.

Kept apart from the daily summary so that a later question-and-answer feature
can send Claude exactly the same context.
"""


def number_headlines(screen: dict, news: dict, per_asset: int = 3) -> list[dict]:
    """One flat, de-duplicated list of headlines. A headline's id is its index."""
    out, seen = [], set()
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


def market_context(screen: dict, headlines: list[dict]) -> str:
    lines = [f"As of the close of {screen['as_of']}", "", "symbol | name | 1D | 1W | 1M"]
    rows = [asset for group in screen["groups"] for asset in group["assets"]]
    if sum("stale_from" in asset for asset in rows) > len(rows) / 2:
        lines.insert(1, "Most of these assets had no trading that day, for example because of a US holiday.")
    for group in screen["groups"]:
        lines.append(f"## {group['name']} [{group['id']}]: {group['note']}")
        for asset in group["assets"]:
            cells = " | ".join(_cell(asset["moves"][h]) for h in ("1d", "1w", "1m"))
            stale = " | stale price" if asset.get("stale_from") else ""
            lines.append(f"{asset['symbol']} | {asset['name']} | {cells}{stale}")
    lines += ["", "<headlines>"]
    lines += [
        f"[{i}] ({h['symbol']}, {h['source']}, {h['time'][:10]}) {h['title']}"
        for i, h in enumerate(headlines)
    ]
    lines.append("</headlines>")
    return "\n".join(lines)
