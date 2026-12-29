"""World and market news from publishers' public feeds. Each story comes with the publisher's own short summary,
which gives the briefing more to work with than a headline does."""
import html
import re
import sys
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import requests

FEEDS = [
    ("CNBC", "https://www.cnbc.com/id/100003114/device/rss/rss.html"),
    ("Wall Street Journal", "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain"),
    ("Financial Times", "https://www.ft.com/markets?format=rss"),
    ("New York Times", "https://rss.nytimes.com/services/xml/rss/nyt/World.xml"),
    ("New York Times", "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml"),
    ("BBC", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("BBC", "https://feeds.bbci.co.uk/news/business/rss.xml"),
    ("CNA", "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=6311"),
    ("CNA", "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=6936"),
    ("Straits Times", "https://www.straitstimes.com/news/business/rss.xml"),
    ("South China Morning Post", "https://www.scmp.com/rss/5/feed"),
    ("CNBC Asia", "https://www.cnbc.com/id/19832390/device/rss/rss.html"),
    ("MarketWatch", "https://feeds.content.dowjones.io/public/rss/mw_topstories"),
    ("OilPrice.com", "https://oilprice.com/rss/main"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
    ("Federal Reserve", "https://www.federalreserve.gov/feeds/press_all.xml"),
]
PER_FEED = 25
MAX_AGE_DAYS = 4  # a weekend and the Friday before it
SUMMARY_LENGTH = 320


def plain(text: str | None) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(text or ""))).strip()


def parse_stories(xml: bytes, source: str, now: datetime) -> list[dict]:
    out = []
    for node in ET.fromstring(xml).iter("item"):
        title, link = plain(node.findtext("title")), (node.findtext("link") or "").strip()
        try:
            when = parsedate_to_datetime(node.findtext("pubDate") or "")
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        if not title or not link.startswith("https://") or not timedelta(hours=-1) <= now - when <= timedelta(days=MAX_AGE_DAYS):
            continue
        summary = plain(node.findtext("description"))
        if len(summary) > SUMMARY_LENGTH:
            summary = summary[:SUMMARY_LENGTH].rsplit(" ", 1)[0] + "\u2026"
        out.append({"title": title, "link": link, "source": source, "summary": "" if summary == title else summary,
                    "time": when.astimezone(timezone.utc).isoformat(timespec="seconds")})
    return out[:PER_FEED]


def top_stories(session: requests.Session, now: datetime, previous: list[dict]) -> list[dict]:
    """The feeds dealt out in turn, so that the first few stories come from different publishers."""
    feeds, read, seen, out = [], 0, set(), []
    for source, url in FEEDS:
        try:
            response = session.get(url, timeout=20)
            response.raise_for_status()
            feeds.append(parse_stories(response.content, source, now))
            read += 1
        except (requests.RequestException, ET.ParseError, ValueError) as exc:
            print(f"{source}: {type(exc).__name__}", file=sys.stderr)
    for place in range(PER_FEED):
        for feed in feeds:
            if place < len(feed) and (key := feed[place]["title"].lower()) not in seen:
                seen.add(key)
                out.append(feed[place])
    print(f"Stories: {len(out)} from {read} of {len(FEEDS)} feeds")
    return out or previous
