import re, time, requests, xml.etree.ElementTree as ET
S = requests.Session()
S.headers["User-Agent"] = "Mozilla/5.0"
for s in "^N225 ^GDAXI ^NSEI 1306.T GC=F 510300.SS ^STI CL=F E1VFVN30.VN TDEX.BK".split():
    r = S.get("https://query1.finance.yahoo.com/v8/finance/chart/" + s.replace("^", "%5E"), params={"range": "20y", "interval": "1d"}, timeout=30)
    print("INDEX", s, r.status_code, len(r.content))
    time.sleep(0.4)
F = {
 "BBC world": "https://feeds.bbci.co.uk/news/world/rss.xml", "BBC business": "https://feeds.bbci.co.uk/news/business/rss.xml",
 "CNBC top": "https://www.cnbc.com/id/100003114/device/rss/rss.html", "CNBC markets": "https://www.cnbc.com/id/20910258/device/rss/rss.html",
 "CNBC economy": "https://www.cnbc.com/id/20910258/device/rss/rss.html", "CNBC asia": "https://www.cnbc.com/id/19832390/device/rss/rss.html",
 "Guardian business": "https://www.theguardian.com/uk/business/rss", "Guardian world": "https://www.theguardian.com/world/rss",
 "Al Jazeera": "https://www.aljazeera.com/xml/rss/all.xml", "CNA business": "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=6936",
 "CNA world": "https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=6311", "MarketWatch": "https://feeds.content.dowjones.io/public/rss/mw_topstories",
 "WSJ markets": "https://feeds.content.dowjones.io/public/rss/RSSMarketsMain", "FT": "https://www.ft.com/markets?format=rss",
 "NYT business": "https://rss.nytimes.com/services/xml/rss/nyt/Business.xml", "NYT world": "https://rss.nytimes.com/services/xml/rss/nyt/World.xml",
 "Straits Times": "https://www.straitstimes.com/news/business/rss.xml", "Economist": "https://www.economist.com/finance-and-economics/rss.xml",
 "Oilprice": "https://oilprice.com/rss/main", "Fed": "https://www.federalreserve.gov/feeds/press_all.xml", "NPR": "https://feeds.npr.org/1006/rss.xml",
 "Yahoo": "https://finance.yahoo.com/news/rssindex", "SCMP": "https://www.scmp.com/rss/5/feed", "Investing": "https://www.investing.com/rss/news_25.rss", "DW": "https://rss.dw.com/rdf/rss-en-bus",
}
for n, u in F.items():
    try:
        r = S.get(u, timeout=20)
        items = [i for i in ET.fromstring(r.content).iter() if i.tag.split("}")[-1] == "item"]
        text = [re.sub("<[^>]+>", "", i.findtext("description") or "") for i in items]
        dates = [i.findtext("pubDate") or "" for i in items]
        print("FEED", n, r.status_code, len(items), "summary", sum(map(len, text)) // max(len(text), 1), dates[:1], dates[-1:])
        if items: print("   ", items[0].findtext("title"), "|", text[0][:260])
    except Exception as e:
        print("FEED", n, type(e).__name__, str(e)[:100])
