"""Step 3: collect recent headlines for each asset from Google News RSS, and the top stories from publishers."""
import os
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


def blocked() -> bool:
    """Whether Google refuses this machine. It turns away some of the cloud machines that GitHub lends out, for as long as they run, so
    the daily update asks this first and moves to another machine. See .github/workflows/daily.yml."""
    for query in ("stock market", "US economy"):
        try:
            answer = requests.get("https://news.google.com/rss/search", timeout=20, headers={"User-Agent": USER_AGENT}, params={"q": f"{query} when:1d", "hl": "en-US", "gl": "US", "ceid": "US:en"})
            if answer.status_code == 200:
                return False
            print(f"Google News answered {answer.status_code}")
        except requests.RequestException as exc:
            print(f"Google News did not answer: {type(exc).__name__}")
        time.sleep(5)
    return True


def check() -> None:
    """Tell the workflow whether to hand over to another machine. The last one carries on with the stored headlines."""
    refused = blocked()
    last = os.environ.get("LAST_TRY") == "true"
    if refused:
        print("::warning::Google News refuses this machine, " + ("and no other is tried, so headlines may be old" if last else "so the update moves to another one"))
    else:
        print("Google News answers this machine")
    with open(os.environ["GITHUB_OUTPUT"], "a") as out:
        out.write(f"blocked={'true' if refused and not last else 'false'}\n")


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
    write_json(path, {"generated_at": now.isoformat(timespec="seconds"), "assets": out, "top": top_stories(session, now, stored.get("top", []))})
    print(f"News: {len(out) - failed} of {len(out)} assets updated")


if __name__ == "__main__":
    check() if sys.argv[1:] == ["check"] else main()
