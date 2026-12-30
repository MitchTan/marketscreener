"""What each review read and answered, kept for research. Nothing here is ever changed after it is written.

data/portfolio holds one record a day for each portfolio, which is enough for returns. But headlines get replaced on every run, the
instructions change, and a Monday review replaces Saturday's. So every run that reviews or sizes a portfolio also writes one file with
the full text Claude got, its full answer, the ideas the rules turned down, and the records as they were stored.
scripts/archive.sh adds it, encrypted, to the archive branch, where files are only ever added.
"""
from datetime import date, datetime
from pathlib import Path

from .common import write_json

DAYS = 10  # closes kept, to show which prices were known when. Older ones are in the price history
SHARED = "{market_text}"  # stands for the text that every portfolio got, which is stored once


class Log:
    def __init__(self, now: datetime, day: str, as_of: str):
        self.now, self.about = now, {"date": day, "data_date": as_of, "generated_at": now.isoformat(timespec="seconds")}
        self.market_text, self.headlines, self.reviews, self.records = "", [], {}, {}

    def ask(self, style: str, prompt: str | list[dict], system: str, market_text: str, headlines: list[dict]) -> dict:
        """Call it before Claude is asked, so that a failed request is on record too."""
        self.market_text, self.headlines = market_text, headlines
        texts = [prompt] if isinstance(prompt, str) else [block["text"] for block in prompt]
        self.reviews[style] = {"instructions": system, "prompt": [text.replace(market_text, SHARED) if market_text else text for text in texts], "rejected": []}
        return self.reviews[style]

    def failed(self, style: str, error: Exception) -> None:
        if style in self.reviews:
            self.reviews[style]["error"] = f"{type(error).__name__}: {str(error)[:300]}"

    def write(self, folder: Path, about: dict, closes: dict[str, list], calendar: list[date]) -> Path | None:
        if not self.reviews and not self.records:
            return None
        path = folder / f"{self.now:%Y-%m-%dT%H%M%SZ}.json"
        write_json(path, self.about | about | {"market_text": self.market_text, "headlines": self.headlines, "reviews": self.reviews, "records": self.records,
                                               "closes": {"dates": [day.isoformat() for day in calendar[-DAYS:]], "values": {symbol: values[-DAYS:] for symbol, values in closes.items()}}})
        return path
