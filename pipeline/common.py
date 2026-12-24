"""Paths, config and small helpers shared by every step."""
import json
import os
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PRICES = ROOT / "data" / "prices"
SUMMARIES = ROOT / "data" / "summaries"
SITE_DATA = ROOT / "site" / "data"

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0 Safari/537.36"


def load_config() -> dict:
    return json.loads((ROOT / "config" / "assets.json").read_text())


def assets(config: dict):
    """Yield (group, asset) for every asset in display order."""
    for group in config["groups"]:
        for asset in group["assets"]:
            yield group, asset


def legs(asset: dict) -> list[dict]:
    """The Yahoo series an asset is built from. ETFs are their own single leg."""
    return asset.get("legs") or [{"symbol": asset["symbol"], "invert": False}]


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
