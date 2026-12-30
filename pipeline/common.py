"""Paths, config and small helpers shared by every step."""
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRICES = ROOT / "data" / "prices"
HISTORY = ROOT / "data" / "history.json"
EARLY = ROOT / "data" / "early.json"
RELEASES = ROOT / "data" / "releases.json"
HELD = ROOT / "data" / "portfolio" / "assets.json"  # {symbol: its entry in assets.json}, for every asset a portfolio has held
SUMMARIES = ROOT / "data" / "summaries"
SITE_DATA = ROOT / "site" / "data"
SITE_HISTORY = SITE_DATA / "history"

USER_AGENT = "market-screener/1.0"


def load_config() -> dict:
    return json.loads((ROOT / "config" / "assets.json").read_text())


def assets(config: dict):
    """Yield (group, asset) for every asset in display order."""
    for group in config["groups"]:
        for asset in group["assets"]:
            yield group, asset


def legs(asset: dict) -> list[dict]:
    """The price series an asset is built from. ETFs are their own single leg."""
    return asset.get("legs") or [{"symbol": asset["symbol"], "invert": False}]


def series_symbols(config: dict) -> list[str]:
    """Every price series the job needs, each one once."""
    wanted = [config["calendar_symbol"]]
    wanted += [leg["symbol"] for _, asset in assets(config) for leg in legs(asset)]
    wanted += [symbol for pair in config.get("correlation_pairs", []) for symbol in pair["symbols"]]
    return list(dict.fromkeys(wanted))


def held_series() -> list[str]:
    """The price series behind every asset a portfolio has ever held, so that its record survives a change of config/assets.json."""
    return list(dict.fromkeys(leg["symbol"] for asset in read_json(HELD, {}).values() for leg in legs(asset)))


def price_file(symbol: str) -> Path:
    return PRICES / (re.sub(r"[^A-Za-z0-9.-]", "_", symbol) + ".csv")


def read_json(path: Path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def write_json(path: Path, value) -> None:
    """Write through a temp file so a crash never leaves half a file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")
    os.replace(tmp, path)
