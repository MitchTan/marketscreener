"""Temporary: does Google News answer from this machine, and if not, what does it say? One line for each machine."""
import json, re, time, requests
UA = {"User-Agent": "market-screener/1.0"}  # the same as the daily run
def ask(query, days=4):
    began = time.time()
    try:
        r = requests.get("https://news.google.com/rss/search", timeout=30, headers=UA, params={"q": f"{query} when:{days}d", "hl": "en-US", "gl": "US", "ceid": "US:en"})
        return r, round(time.time() - began, 1)
    except requests.RequestException as error:
        return type(error).__name__, round(time.time() - began, 1)
def code(answer): return answer if isinstance(answer, str) else answer.status_code
try: ip = requests.get("https://api.ipify.org", timeout=15).text
except requests.RequestException: ip = "?"
out = {"net": ".".join(ip.split(".")[:2]), "asked": []}
for query in ("S&P 500 stocks", "gold price", "US dollar Fed"):
    r, took = ask(query); out["asked"].append([code(r), took])
    if code(r) != 200 and "says" not in out and not isinstance(r, str):
        out["says"] = re.sub(r"\s+", " ", re.sub(r"<(script|style).*?</\1>|<[^>]+>", " ", r.text, flags=re.S))[:400]
        out["headers"] = {k: v for k, v in r.headers.items() if k.lower() in ("server", "retry-after", "content-type", "location", "via")}
if any(a[0] != 200 for a in out["asked"]):
    try: out["google.com"] = requests.get("https://www.google.com/", timeout=20, headers=UA).status_code
    except requests.RequestException as error: out["google.com"] = type(error).__name__
    out["later"] = []
    for wait in (30, 60, 120):
        time.sleep(wait); r, took = ask("gold price"); out["later"].append([code(r), took])
print("RESULT", json.dumps(out))
