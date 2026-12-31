"""Step 3: collect recent headlines for each asset from Google News RSS, and the top stories from publishers."""
import re
import sys
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests

from .common import SITE_DATA, USER_AGENT, assets, load_config, read_json, write_json
from .stories import top_stories

PER_ASSET = 6
MAX_AGE_DAYS = 4
# Quote pages that Google lists as if they were articles.
NOT_NEWS = re.compile(r"\b(stock )?prices?, .*(news|quote|charts?|changes)\b", re.I)


def parse_feed(xml: bytes, now: datetime, days: int = MAX_AGE_DAYS, limit: int = PER_ASSET) -> list[dict]:
    items, seen = [], set()
    for node in ET.fromstring(xml).iter("item"):
        title = (node.findtext("title") or "").strip()
        link = (node.findtext("link") or "").strip()
        source = (node.findtext("source") or "").strip()
        published = node.findtext("pubDate")
        if not title or not published or not link.startswith("https://"):
            continue
        when = parsedate_to_datetime(published)
        if now - when > timedelta(days=days):
            continue
        if source and title.endswith(f" - {source}"):
            title = title[: -len(source) - 3]
        if title.lower() in seen or NOT_NEWS.search(title):
            continue
        seen.add(title.lower())
        items.append({
            "title": title, "link": link, "source": source,
            "time": when.astimezone(timezone.utc).isoformat(timespec="seconds"),
        })
        if len(items) == limit:
            break
    return items


def fetch(session: requests.Session, query: str, days: int = MAX_AGE_DAYS) -> bytes:
    """One search. Google sometimes refuses a request in a quick series, so wait and retry."""
    for wait in (5, 15, None):
        response = session.get("https://news.google.com/rss/search", timeout=20, params={
            "q": f"{query} when:{days}d", "hl": "en-US", "gl": "US", "ceid": "US:en",
        })
        if response.status_code != 429 or wait is None:
            break
        time.sleep(wait)
    response.raise_for_status()
    return response.content


def main() -> None:
    path = SITE_DATA / "news.json"
    stored = read_json(path, {"assets": {}})
    previous = stored["assets"]
    now = datetime.now(timezone.utc)
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    out, failed = {}, 0
    for _, asset in assets(load_config()):
        try:
            out[asset["symbol"]] = parse_feed(fetch(session, asset["news"]), now)
        except (requests.RequestException, ET.ParseError, ValueError, TypeError) as exc:
            failed += 1
            out[asset["symbol"]] = previous.get(asset["symbol"], [])
            print(f"{asset['symbol']}: {exc}", file=sys.stderr)
        time.sleep(0.2)
    write_json(path, {"generated_at": now.isoformat(timespec="seconds"), "assets": out, "top": top_stories(session, now, stored.get("top", [])),
                      "updated": len(out) - failed, "searched": len(out)})
    print(f"News: {len(out) - failed} of {len(out)} assets updated")


if __name__ == "__main__":
    main()
