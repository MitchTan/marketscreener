"""Step 4: economic releases. Dates, forecasts, the figures that came out, and their history.

Forecasts come from Forex Factory's public feed, which covers the current week. Every run notes
each forecast, so changes before a release are kept. Actual figures come from the statistics office
or central bank that publishes them. Where no official source is free to read, the figure is filled
in by a web search (lookup.py) or from the "previous" value of the next report. Everything is kept in data/releases.json.
"""
import csv
import functools
import io
import json
import re
import zipfile
from datetime import date, datetime, timedelta, timezone
from html import unescape
from zoneinfo import ZoneInfo

import requests

from . import lookup
from .common import ROOT, SITE_DATA, SITE_HISTORY, USER_AGENT, read_json, write_json

STORE = ROOT / "data" / "releases.json"
FEED = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
COUNTRIES = {"USD": "US", "EUR": "EU", "GBP": "UK", "JPY": "JP", "CNY": "CN", "AUD": "AU", "CAD": "CA", "NZD": "NZ", "CHF": "CH"}
PUBLISHERS = {
    "bls": "US Bureau of Labor Statistics", "bea": "US Bureau of Economic Analysis", "census": "US Census Bureau", "eurostat": "Eurostat",
    "ons": "UK Office for National Statistics", "singstat": "Singapore Department of Statistics", "nyfed": "New York Fed", "boe": "Bank of England",
    "ECB": "European Central Bank, through DBnomics", "STATJP": "Statistics Bureau of Japan, through DBnomics",
}
TOPICS = [  # for feed entries that are not in config/releases.json; the first match counts
    ("Inflation", r"CPI|PPI|Price|Inflation|RPI"), ("Jobs", r"Employ|Claim|Payroll|Job|Wage|Earnings|Labor"),
    ("Housing", r"Hous|Home|Building|Mortgage|NHPI|HPI"), ("Central banks", r"Rate\b|Rate Votes"),
    ("Trade", r"Trade|Export|Import|Current Account"), ("Consumer", r"Consumer|Retail|Sentiment|Spending|Sales|Credit"),
    ("Growth", r"GDP|PMI|Industrial|Manufactur|Production|Orders|Investment|Index|ISM|Economic"),
]
SAME_RELEASE_DAYS = 6  # a release that moves by less than this is the same one
WAIT_DAYS = 12  # keep asking the official source for this long
REFRESH_DAYS = 7  # otherwise refresh a series this often, for revisions
SHOW_PAST, SHOW_AHEAD = 60, 45
REPORTS = 12
CHART_POINTS = 125  # in the page's first download; the rest is a separate file


# ---- Reading the sources. Each returns ([(period, value)], date last updated or None, next release or None).

@functools.lru_cache(maxsize=None)
def download(url: str) -> requests.Response:
    response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=90)
    response.raise_for_status()
    return response


MONTHS = {name: i for i, name in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split(), 1)}


def period(text: str) -> str:
    """The first day of a month or quarter, from any of the sources' ways of writing it."""
    text = str(text).strip()
    if match := re.fullmatch(r"(\d{4})[ -]?(?:Q(\d)|(\d)Q)", text):
        return f"{match[1]}-{int(match[2] or match[3]) * 3 - 2:02d}-01"
    if match := re.fullmatch(r"(\d{4})(?:-?M?)(\d\d)", text):
        return f"{match[1]}-{match[2]}-01"
    if match := re.fullmatch(r"(\d{4}) ([A-Za-z]{3})", text):
        return f"{match[1]}-{MONTHS[match[2].lower()]:02d}-01"
    if match := re.fullmatch(r"([A-Za-z]{3})-(\d{4})", text):
        return f"{match[2]}-{MONTHS[match[1].lower()]:02d}-01"
    return date.fromisoformat(text).isoformat()


def number(text) -> float | None:
    try:
        return float(str(text).replace(",", ""))
    except ValueError:
        return None


def points(pairs) -> list[tuple[str, float]]:
    return sorted((period(when), value) for when, value in ((w, number(v)) for w, v in pairs) if value is not None)


def http_date(text: str) -> str:
    return datetime.strptime(text[5:16], "%d %b %Y").date().isoformat()


def read_bea(source):
    response = download(f"https://apps.bea.gov/national/Release/TXT/NipaData{source['freq']}.txt")
    rows = csv.reader(line for line in response.text.splitlines() if line.startswith(source["series"] + ","))
    return points((when, value) for _, when, value in rows), http_date(response.headers["last-modified"]), None


def read_census(source):
    files = zipfile.ZipFile(io.BytesIO(download(f"https://www.census.gov/econ_getzippedfile/?programCode={source['program']}").content))
    text = files.read(next(name for name in files.namelist() if name.endswith(".csv"))).decode("utf-8", "replace")
    tables, name = {}, None
    for line in text.splitlines():
        if re.fullmatch(r"[A-Z ]+", line.strip()):
            name = line.strip()
            tables[name] = []
        elif line.strip() and name:
            tables[name].append(line)
    index = lambda table, code: next(row[0] for row in csv.reader(tables[table]) if row[1] == code)
    category, kind = index("CATEGORIES", source["category"]), index("DATA TYPES", source["type"])
    us, when = index("GEO LEVELS", "US"), {row[0]: row[1] for row in csv.reader(tables["TIME PERIODS"][1:])}
    rows = [row for row in csv.DictReader(tables["DATA"])
            if (row["cat_idx"], row["dt_idx"], row["geo_idx"], row["is_adj"]) == (category, kind, us, "1")]
    stamp = re.search(r"(\d\d)-(\w{3})-(\d\d)", tables["DATA UPDATED ON"][0])
    return points((when[row["per_idx"]], row["val"]) for row in rows), f"20{stamp[3]}-{MONTHS[stamp[2].lower()]:02d}-{stamp[1]}", None


def read_eurostat(source):
    query = "&".join(f"{key}={value}" for key, value in source["query"].items())
    body = download(f"https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data/{source['dataset']}?format=JSON&{query}").json()
    when = {str(i): name for name, i in body["dimension"]["time"]["category"]["index"].items()}
    return points((when[i], value) for i, value in body["value"].items()), body["updated"][:10], None


def read_ons(source):
    body = download(f"https://www.ons.gov.uk/{source['path']}/data").json()
    about = body["description"]
    try:
        ahead = datetime.strptime(about.get("nextRelease", ""), "%d %B %Y").date().isoformat()
    except ValueError:
        ahead = None
    # Quarterly series carry quarters only. Monthly ones also carry quarters, which are not wanted.
    return points((row["date"], row["value"]) for row in body["months"] or body["quarters"]), about["releaseDate"][:10], ahead


def read_singstat(source):
    body = download(f"https://tablebuilder.singstat.gov.sg/api/table/tabledata/{source['table']}?seriesNoORrowNo=1&limit=3000").json()["Data"]
    updated = datetime.strptime(body["dataLastUpdated"], "%d/%m/%Y").date().isoformat()
    return points((cell["key"], cell["value"]) for cell in body["row"][0]["columns"]), updated, None


def month_ends(days: list[tuple[str, float]]) -> list[tuple[str, float]]:
    """A daily policy rate as one point a month, the last one being the latest day."""
    return sorted({day[:7]: (day, value) for day, value in sorted(days)}.values())


def read_dbnomics(source):
    series = download(f"https://api.db.nomics.world/v22/series/{source['series']}?observations=1").json()["series"]["docs"][0]
    values = points(zip(series["period"], series["value"]))
    if series["@frequency"] == "daily":
        return month_ends(values), values[-1][0], None
    return values, series["indexed_at"][:10], None


def read_nyfed(_):
    url = f"https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json?startDate=2008-12-16&endDate={date.today()}&type=rate"
    days = points((row["effectiveDate"], row.get("targetRateTo", row.get("targetRateFrom"))) for row in download(url).json()["refRates"])
    return month_ends(days), days[-1][0], None


def read_boe(_):
    url = ("https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom=01/Jan/1990"
           "&Dateto=now&SeriesCodes=IUDBEDR&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N")
    rows = list(csv.reader(download(url).text.splitlines()))[1:]
    days = [(datetime.strptime(when, "%d %b %Y").date().isoformat(), float(value)) for when, value in rows]
    return month_ends(days), days[-1][0], None


def read_bls(codes: list[str], today: date) -> dict[str, list[tuple[str, float]]]:
    """All BLS series in one request, because requests without a key are limited to a few a day."""
    body = requests.post("https://api.bls.gov/publicAPI/v1/timeseries/data/", timeout=60, headers={"User-Agent": USER_AGENT}, json={
        "seriesid": codes, "startyear": str(today.year - 9), "endyear": str(today.year)}).json()
    if body["status"] != "REQUEST_SUCCEEDED":
        raise RuntimeError(" ".join(body["message"])[:120])
    return {series["seriesID"]: points((f"{row['year']}{row['period']}", row["value"]) for row in series["data"] if row["period"] <= "M12")
            for series in body["Results"]["series"]}


READERS = {"bea": read_bea, "census": read_census, "eurostat": read_eurostat, "ons": read_ons, "singstat": read_singstat,
           "dbnomics": read_dbnomics, "nyfed": read_nyfed, "boe": read_boe}


# ---- Turning a published level into the figure that gets quoted.

def months_before(when: str, months: int) -> str:
    year, month = divmod(int(when[:4]) * 12 + int(when[5:7]) - 1 - months, 12)
    return f"{year}-{month + 1:02d}-01"


def quoted(release: dict, levels: list) -> list[list]:
    """[[period, figure]]. A change needs the month before it, so a gap in the source stays a gap."""
    by_period, out = dict(levels), []
    back = {"level": 0, "change": 1, "change%": 1, "year%": 12}[release["how"]]
    for when, value in levels:
        if back:
            base = by_period.get(months_before(when, back))
            if not base:
                continue
            value = value - base if release["how"] == "change" else (value / base - 1) * 100
        out.append([when, round(value * release.get("scale", 1) + 0.0, release["decimals"])])
    return out


def written(value: float, release: dict) -> str:
    return f"{value:.{release['decimals']}f}{release['unit']}"


def split_figure(text: str) -> tuple[float, str] | None:
    """'-0.9M' as (-0.9, 'M'). None for anything that is not one plain number."""
    match = re.fullmatch(r"[<>]?(-?[\d.,]+)\s*([%KMBT]?)", (text or "").strip())
    value = number(match[1]) if match else None
    return None if value is None else (value, match[2])


# ---- Events

def instant(day: str, clock: str, zone: str) -> str:
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=ZoneInfo(zone)).astimezone(timezone.utc).isoformat()


def feed_events(rows: list[dict], config: dict) -> list[dict]:
    """The feed's figures, without speeches, holidays and other entries that carry no number."""
    known = {(r["country"], title): r for r in config["releases"] for title in r["feed"]}
    out = []
    for row in rows:
        country = COUNTRIES.get(row["country"])
        if not country or row["impact"] == "Holiday" or not (row["forecast"] or row["previous"]):
            continue
        release = known.get((country, row["title"]))
        out.append({
            "base": release["id"] if release else f"{country} {row['title']}", "id": release["id"] if release else None,
            "country": country, "title": row["title"], "impact": row["impact"],
            "at": datetime.fromisoformat(row["date"]).astimezone(timezone.utc).isoformat(),
            "forecast": row["forecast"], "previous": row["previous"],
        })
    return out


def calendar_times(calendar: dict, today: date) -> list[tuple[str, bool]]:
    """[(instant, whether the date is only the usual one)]"""
    if "dates" in calendar:
        return [(instant(day, calendar["time"], calendar["zone"]), False) for day in calendar["dates"]]
    if "bea" in calendar:
        dates = download("https://apps.bea.gov/API/signup/release_dates.json").json()[calendar["bea"]]["release_dates"]
        return [(datetime.fromisoformat(when).astimezone(timezone.utc).isoformat(), False) for when in dates]
    if "census" in calendar:
        page = download("https://www.census.gov/economic-indicators/calendar-listview.html").text
        out = []
        for row in re.findall(r"(?s)<tr.*?</tr>", page):
            cells = [" ".join(unescape(re.sub("<[^>]+>", " ", cell)).split()) for cell in re.findall(r"(?s)<td.*?</td>", row)]
            if len(cells) >= 3 and cells[0].startswith(calendar["census"]):
                when = datetime.strptime(f"{cells[1]} {cells[2]}", "%B %d, %Y %I:%M %p")
                out.append((instant(when.date().isoformat(), when.strftime("%H:%M"), "America/New_York"), False))
        return out
    out = []
    for back in (1, 0, -1, -2):  # last month to two months ahead
        day = date.fromisoformat(months_before(today.isoformat(), back)).replace(day=calendar["usual_day"])
        day += timedelta(days={5: 2, 6: 1}.get(day.weekday(), 0))
        out.append((instant(day.isoformat(), calendar["time"], calendar["zone"]), True))
    return out


def days_apart(a: str, b: str) -> float:
    return abs((datetime.fromisoformat(a) - datetime.fromisoformat(b)).total_seconds()) / 86400


def update_events(events: list[dict], feed: list[dict], now: datetime) -> list[dict]:
    """Add this week's feed to the stored events and note today's forecasts."""
    stamp, today = now.isoformat(), now.date().isoformat()
    for row in feed:
        same = [e for e in events if e["base"] == row["base"] and days_apart(e["at"], row["at"]) <= SAME_RELEASE_DAYS]
        event = min(same, key=lambda e: days_apart(e["at"], row["at"])) if same else {"forecasts": []}
        if not same:
            events.append(event)
        out_already = event.get("at", row["at"]) <= stamp and row["at"] <= stamp
        event.update({key: row[key] for key in ("base", "id", "country", "title", "impact", "at", "previous")}, feed=True, usual=False)
        if row["forecast"] and not (out_already and event["forecasts"]):
            noted = min(today, row["at"][:10])
            event["forecasts"] = [f for f in event["forecasts"] if f[0] != noted] + [[noted, row["forecast"]]]
    if feed:  # drop anything the feed has taken off the week it covers
        listed, last = {(r["base"], r["at"]) for r in feed}, max(r["at"] for r in feed)
        events = [e for e in events if not e.get("feed") or not stamp < e["at"] <= last or (e["base"], e["at"]) in listed]
    return events


def add_scheduled(events: list[dict], config: dict, series: dict, now: datetime, log) -> list[dict]:
    """Dates from official calendars, for releases the feed does not reach yet."""
    stamp = now.isoformat()
    events = [e for e in events if e.get("feed") or e["at"] <= stamp]
    for release in config["releases"]:
        times = []
        try:
            if "calendar" in release:
                times = calendar_times(config["calendars"][release["calendar"]], now.date())
            elif series.get(release["id"], {}).get("next"):
                times = [(instant(series[release["id"]]["next"], "07:00", "Europe/London"), False)]
        except Exception as error:  # one calendar must not stop the rest
            log(f"{release['id']}: no dates, {type(error).__name__}")
        for when, usual in times:
            if not now - timedelta(days=WAIT_DAYS) <= datetime.fromisoformat(when) <= now + timedelta(days=SHOW_AHEAD):
                continue
            if any(e["base"] == release["id"] and days_apart(e["at"], when) <= SAME_RELEASE_DAYS for e in events):
                continue
            events.append({"base": release["id"], "id": release["id"], "country": release["country"], "title": release["name"],
                           "impact": "Medium", "at": when, "previous": "", "forecasts": [], "feed": False, "usual": usual})
    return events


def is_out(release: dict, event: dict, stored: dict) -> bool:
    """Whether the official series already holds the figure from this release."""
    day, latest = event["at"][:10], stored["points"][-1][0]
    if stored["updated"]:
        settled = (date.fromisoformat(day) + timedelta(days=release.get("settles", 0))).isoformat()
        return stored["updated"] >= settled
    if event.get("before"):
        return latest > event["before"]
    return latest >= months_before(day, release["lag"])


def fill_actuals(events: list[dict], config: dict, series: dict, now: datetime) -> None:
    releases, stamp = {r["id"]: r for r in config["releases"]}, now.isoformat()
    for event in sorted(events, key=lambda e: e["at"]):
        release, stored = releases.get(event["id"]), series.get(event["id"])
        if event.get("actual") and event.get("by") != "web":
            continue
        if event["at"] > stamp:
            if stored:
                event["before"] = stored["points"][-1][0]
                event["previous"] = event["previous"] or written(stored["points"][-1][1], release)
            continue
        if stored and event.get("usual") and days_apart(event["at"][:10] + "T00:00", stored["updated"] + "T00:00") <= SAME_RELEASE_DAYS:
            event.update(at=stored["updated"] + event["at"][10:], usual=False)
        recent = days_apart(event["at"], stamp) <= WAIT_DAYS
        if stored and recent and not event.get("usual") and is_out(release, event, stored):
            event.update(actual=written(stored["points"][-1][1], release), by="official", period=stored["points"][-1][0])
            event.pop("link", None)
            if not event["previous"] and len(stored["points"]) > 1:
                event["previous"] = written(stored["points"][-2][1], release)
            continue
        if event.get("actual"):  # found on the web; only an official figure replaces it
            continue
        after = [e for e in events if e["base"] == event["base"] and e.get("feed") and event["at"] < e["at"] and days_apart(e["at"], event["at"]) < 110]
        if after and (value := min(after, key=lambda e: e["at"])["previous"]):
            event.update(actual=value, by="next report")


# ---- Series

def refresh(config: dict, series: dict, events: list[dict], now: datetime, log) -> None:
    """Read each official series that has a figure due, or has not been read for a week."""
    today, stamp = now.date().isoformat(), now.isoformat()
    due_ids = {e["id"] for e in events if e["id"] and (not e.get("actual") or e["by"] == "web") and e["at"] <= stamp and days_apart(e["at"], stamp) <= WAIT_DAYS}
    stale = lambda i: i not in series or (now.date() - date.fromisoformat(series[i]["read"])).days >= REFRESH_DAYS
    due = [r for r in config["releases"] if r["id"] in due_ids or stale(r["id"])]
    bls, failed = {}, 0
    if any(r["source"]["from"] == "bls" for r in due):
        due += [r for r in config["releases"] if r["source"]["from"] == "bls" and r not in due]
        try:
            bls = read_bls([r["source"]["series"] for r in due if r["source"]["from"] == "bls"], now.date())
        except Exception as error:
            log(f"BLS: not read this time, {error if isinstance(error, RuntimeError) else type(error).__name__}")
    for release in due:
        source = release["source"]
        try:
            if source["from"] == "bls":
                levels, updated, ahead = bls[source["series"]], None, None
            else:
                levels, updated, ahead = READERS[source["from"]](source)
            figures = quoted(release, levels)
            if not figures:
                raise ValueError("empty")
            series[release["id"]] = {"points": figures, "updated": updated, "next": ahead, "read": today}
        except Exception as error:
            failed += 1
            if source["from"] != "bls":
                log(f"{release['id']}: not read, {type(error).__name__}")
    log(f"Releases: {len(due)} official series due, {failed} not read, {len(series)} of {len(config['releases'])} stored")


# ---- The page's files

def publisher(release: dict) -> str:
    source = release["source"]
    return PUBLISHERS[source["series"].split("/")[0] if source["from"] == "dbnomics" else source["from"]]


def topic(title: str) -> str:
    return next((name for name, words in TOPICS if re.search(words, title)), "Other")


def surprise(event: dict) -> float | None:
    """Actual less forecast, when both are in the same unit."""
    actual = split_figure(event.get("actual"))
    expected = split_figure(event["forecasts"][-1][1]) if event["forecasts"] else None
    return round(actual[0] - expected[0], 4) if actual and expected and actual[1] == expected[1] else None


def for_page(config: dict, store: dict, now: datetime) -> tuple[dict, dict[str, dict]]:
    releases = {r["id"]: r for r in config["releases"]}
    events, charts, files = [], {}, {}
    for release in config["releases"]:
        if stored := store["series"].get(release["id"]):
            charts[release["id"]] = {"unit": release["unit"], "decimals": release["decimals"], "zero": release["how"] in ("change", "change%"),
                                     "source": publisher(release), "values": stored["points"]}
    reported = {}
    for event in sorted(store["events"], key=lambda e: e["at"]):
        figure = split_figure(event.get("actual"))
        if event["base"] not in releases and figure:
            reported.setdefault(event["base"], []).append((event["at"][:10], *figure))
    for base, rows in reported.items():
        if len(rows) >= 2:
            unit = rows[-1][2]
            charts[base] = {"unit": unit, "decimals": 1, "zero": False, "source": "", "values": [[day, value] for day, value, u in rows if u == unit]}
    for event in sorted(store["events"], key=lambda e: e["at"]):
        when = datetime.fromisoformat(event["at"])
        if not now - timedelta(days=SHOW_PAST) <= when <= now + timedelta(days=SHOW_AHEAD):
            continue
        release = releases.get(event["id"])
        forecast = event["forecasts"][-1][1] if event["forecasts"] else ""
        events.append({
            "at": event["at"], "usual": event.get("usual", False), "country": event["country"], "name": release["name"] if release else event["title"],
            "topic": release["topic"] if release else topic(event["title"]), "key": bool(release) or event["impact"] in ("High", "Medium"),
            "forecast": forecast, "previous": event["previous"], "actual": event.get("actual", ""), "by": event.get("by", ""), "link": event.get("link", ""),
            "surprise": surprise(event), "log": event["forecasts"], "base": event["base"],
        })
    reports = {}  # past forecasts against figures, which build up from the first run
    for event in sorted(store["events"], key=lambda e: e["at"], reverse=True):
        rows = reports.setdefault(event["base"], [])
        if event.get("actual") and event["forecasts"] and len(rows) < REPORTS:
            rows.append([event["at"], event["actual"], event["forecasts"][-1][1], surprise(event)])
    for i, chart in enumerate(charts.values()):
        dates, values = [list(column) for column in zip(*chart["values"])]
        chart["file"] = f"release-{i}"
        gaps = sorted((date.fromisoformat(b) - date.fromisoformat(a)).days for a, b in zip(dates[-9:], dates[-8:]))
        chart["every"] = "week" if gaps and gaps[len(gaps) // 2] < 15 else "quarter" if gaps and gaps[len(gaps) // 2] > 60 else "month"
        files[chart["file"]] = {"dates": dates, "values": values}
        chart["dates"], chart["values"] = dates[-CHART_POINTS:], values[-CHART_POINTS:]
    return {"updated": now.isoformat(timespec="seconds"), "events": events, "charts": charts, "reports": {base: rows for base, rows in reports.items() if rows}}, files


def main() -> None:
    now = datetime.now(timezone.utc)
    config = json.loads((ROOT / "config" / "releases.json").read_text())
    store = read_json(STORE, {"events": [], "series": {}})
    feed = []
    try:
        feed = feed_events(download(FEED).json(), config)
    except Exception as error:  # the stored events still show
        print(f"Releases: forecast feed not read, {type(error).__name__}")
    store["events"] = update_events(store["events"], feed, now)
    store["events"] = add_scheduled(store["events"], config, store["series"], now, print)
    refresh(config, store["series"], store["events"], now, print)
    store["events"] = add_scheduled(store["events"], config, store["series"], now, lambda _: None)  # series can bring a next date
    fill_actuals(store["events"], config, store["series"], now)
    if config["web_lookup"]:
        lookup.fill(store["events"], now, split_figure)
    write_json(STORE, store)
    if not config["show_page"]:
        print(f"Releases: page hidden, {len(store['events'])} releases and {len(store['series'])} official series kept")
        return
    page, files = for_page(config, store, now)
    write_json(SITE_DATA / "releases.json", page)
    for name, body in files.items():
        write_json(SITE_HISTORY / f"{name}.json", body)
    past = [e for e in page["events"] if e["at"] <= now.isoformat()]
    print(f"Releases: {len(feed)} in this week's feed, {len(page['events']) - len(past)} ahead, {sum(bool(e['actual']) for e in past)} of {len(past)} past ones have a figure")


if __name__ == "__main__":
    main()
