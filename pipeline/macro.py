"""Step 5: US yields, interest rate expectations, inflation and jobs, and futures positioning.

All sources are free and need no key: the US Treasury (yields), the Atlanta Fed's Market Probability
Tracker (rate expectations, from CME options), the Cleveland Fed (inflation as reported and as its model
expected it), and the CFTC (positions). Each one is read on its own, so a failure leaves the last stored
figures in place. Unemployment comes from the store that releases.py keeps. Everything is kept in data/macro.json.
"""
import io
import json
import xml.etree.ElementTree as ET
import zipfile
from datetime import date, datetime, timedelta, timezone

import requests

from .common import ROOT, SITE_DATA, SITE_HISTORY, USER_AGENT, read_json, write_json
from .prices import last_complete_day

STORE = ROOT / "data" / "macro.json"
RELEASES = ROOT / "data" / "releases.json"
TREASURY = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
ATLANTA = ("https://www.atlantafed.org/-/media/Project/Atlanta/FRBA/Documents/research-and-data/data/"
           "market-probability-tracker/mpt_histdata.xlsx")
CLEVELAND = "https://www.clevelandfed.org/-/media/files/webcharts/inflationnowcasting/nowcast_{}.json?sc_lang=en"
CFTC = "https://publicreporting.cftc.gov/resource/{}.json"
FIRST_YIELDS, FIRST_REAL = 1990, 2003
BACK = [("1W", 7), ("2W", 14), ("3W", 21), ("4W", 28)]
WINDOWS = 6  # quarters of rate expectations shown
WINDOWS_KEPT = 10
CHART_DAYS = 253
# table id and columns: long and short of the speculative side, then of the group on the other side of many of its trades
TABLES = {
    "financial": ("gpe5-46if", ["lev_money_positions_long", "lev_money_positions_short", "asset_mgr_positions_long", "asset_mgr_positions_short"],
                  ("Leveraged funds", "Asset managers")),
    "commodity": ("72hh-3qpy", ["m_money_positions_long_all", "m_money_positions_short_all", "prod_merc_positions_long", "prod_merc_positions_short"],
                  ("Managed money", "Producers and merchants")),
}
RANK_WEEKS = 156  # three years
CHART_WEEKS = 157
CROWDED = 90  # percentile, and 10 on the short side
SMALL_CHANGE = 0.5  # percent of open interest


def get(url: str, **options) -> requests.Response:
    response = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=90, **options)
    response.raise_for_status()
    return response


# ---- Yields

def parse_treasury(xml: bytes, fields: list[str]) -> dict[str, list[float | None]]:
    """{day: [yield for each field]}"""
    name = lambda node: node.tag.rsplit("}", 1)[-1]
    out = {}
    for entry in ET.fromstring(xml).iter():
        if name(entry) != "properties":
            continue
        row = {name(child): child.text for child in entry}
        values = [float(row[field]) if row.get(field) else None for field in fields]
        if any(value is not None for value in values):
            out[row["NEW_DATE"][:10]] = values
    return out


def read_yields(store: dict, config: dict, today: date) -> None:
    fields = [field for _, field in config["tenors"]]
    for key, kind, columns, first in (("yields", "daily_treasury_yield_curve", fields, FIRST_YIELDS),
                                      ("real", "daily_treasury_real_yield_curve", ["TC_10YEAR"], FIRST_REAL)):
        kept = store.setdefault(key, {})
        start = int(max(kept)[:4]) if kept else first
        # Early January needs the end of the old year too, in case its last days were missed.
        for year in range(start, today.year + 1):
            kept |= parse_treasury(get(TREASURY, params={"data": kind, "field_tdr_date_value": year}).content, columns)


# ---- Rate expectations

def sheet_rows(book: bytes):
    """The rows of the data sheet, which is the biggest one in the workbook."""
    main = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(io.BytesIO(book)) as files:
        words = ["".join(item.itertext()) for item in ET.parse(files.open("xl/sharedStrings.xml")).getroot()]
        biggest = max((f for f in files.infolist() if f.filename.startswith("xl/worksheets/sheet")), key=lambda f: f.file_size)
        for _, node in ET.iterparse(files.open(biggest)):
            if node.tag == main + "row":
                yield [words[int(cell[0].text)] if cell.get("t") == "s" else cell[0].text for cell in node if len(cell)]
                node.clear()


def parse_path(rows) -> dict[str, dict]:
    """{day: {"target": [low, high], "windows": {start: [mean rate, chance of lower, chance of higher]}}}, in percent."""
    wanted = {"Rate: mean": 0, "Prob: cut": 1, "Prob: hike": 2}
    rows = iter(rows)
    if next(rows) != ["date", "reference_start", "target_range", "field", "value"]:
        raise ValueError("columns changed")
    out = {}
    for day, start, target, field, value in rows:
        if field not in wanted:
            continue
        begins = (date(1899, 12, 30) + timedelta(days=int(start))).isoformat()
        entry = out.setdefault(day, {"target": [int(part.strip().removesuffix("bps")) / 100 for part in target.split("-")], "windows": {}})
        entry["windows"].setdefault(begins, [None] * 3)[wanted[field]] = round(float(value) / (100 if field == "Rate: mean" else 1), 3)
    for entry in out.values():
        entry["windows"] = dict(sorted(entry["windows"].items())[:WINDOWS_KEPT])
    return out


def read_path(store: dict, *_) -> None:
    head = requests.head(ATLANTA, headers={"User-Agent": USER_AGENT}, timeout=60)
    tag = head.headers.get("etag")
    if tag and tag == store.get("path_tag"):
        return
    store["path"] = parse_path(sheet_rows(get(ATLANTA).content))
    store["path_tag"] = tag


# ---- Inflation

def parse_nowcast(charts: list[dict]) -> dict[str, dict]:
    """{month: {series: {"path": [[day, estimate]], "actual": figure or None}}}"""
    out = {}
    for item in charts:
        year, month = map(int, item["chart"]["subcaption"].split("-"))
        labels = [c["label"] for c in item["categories"][0]["category"] if "vline" not in c]
        days = [date(year + (int(label[:2]) < month), int(label[:2]), int(label[3:5])).isoformat() for label in labels]
        series = {}
        for line in item["dataset"]:
            points = [[day, round(float(cell["value"]), 3)] for day, cell in zip(days, line["data"]) if cell.get("value")]
            name = line["seriesname"]
            if name.startswith("Actual "):
                series.setdefault(name.removeprefix("Actual "), {})["actual"] = points[-1][1] if points else None
            else:
                series.setdefault(name, {})["path"] = points
        out[f"{year}-{month:02d}-01"] = series
    return out


def read_nowcast(store: dict, _, today: date) -> None:
    kept = store.get("nowcast", {})
    newest = max((path[-1][0] for how in kept.values() for month in how.values() for s in month.values() if (path := s.get("path"))), default="")
    if newest >= last_complete_day(datetime.now(timezone.utc)).isoformat():
        return
    fresh = {}
    for how, name in (("yy", "year"), ("mm", "month")):
        fresh[how] = parse_nowcast(get(CLEVELAND.format(name)).json())
        for month in sorted(fresh[how])[:-4]:  # older months need only the last estimate before the release
            for series in fresh[how][month].values():
                series["path"] = series.get("path", [])[-1:]
    store["nowcast"] = fresh


# ---- Futures positioning

def read_positions(store: dict, config: dict, _) -> None:
    kept = store.setdefault("positions", {})
    for table, (dataset, columns, _) in TABLES.items():
        codes = [c[0] for g in config["futures"] if g["table"] == table for c in g["contracts"]]
        # From the oldest newest report, so that a contract added to the list gets its whole history.
        since = min((max(kept[code]) if kept.get(code) else "2006-01-01") for code in codes)
        listed = ",".join(f"'{code}'" for code in codes)
        rows = get(CFTC.format(dataset), params={
            "$select": ",".join(["report_date_as_yyyy_mm_dd", "cftc_contract_market_code", "open_interest_all", *columns]),
            "$where": f"cftc_contract_market_code in({listed}) and report_date_as_yyyy_mm_dd >= '{since}'",
            "$order": "report_date_as_yyyy_mm_dd", "$limit": 50000}).json()
        for row in rows:
            figures = [int(float(row[c])) if row.get(c) else 0 for c in ("open_interest_all", *columns)]
            if figures[0] > 0:
                kept.setdefault(row["cftc_contract_market_code"], {})[row["report_date_as_yyyy_mm_dd"][:10]] = figures


READERS = {"yields": read_yields, "rate expectations": read_path, "inflation": read_nowcast, "positions": read_positions}


# ---- The page's files

def on_or_before(days: list[str], wanted: date) -> str | None:
    """The last day with data by then, unless that is more than a week older."""
    text, floor = wanted.isoformat(), (wanted - timedelta(days=7)).isoformat()
    return next((day for day in reversed(days) if day <= text), None) if days and any(floor <= day <= text for day in days) else None


def curve_page(store: dict, config: dict, files: dict) -> dict | None:
    kept, real = store.get("yields"), store.get("real", {})
    if not kept:
        return None
    days, names = sorted(kept), [name for name, _ in config["tenors"]]
    latest = days[-1]
    past = [(label, on_or_before(days, date.fromisoformat(latest) - timedelta(days=back))) for label, back in BACK]
    at = lambda name: {day: kept[day][names.index(name)] for day in days if kept[day][names.index(name)] is not None}
    ten, two, short = at("10Y"), at("2Y"), at("3M")
    lines = [(name, name, "%", at(name)) for name in names]
    lines += [
        ("2s10s", "10Y less 2Y", "bp", {day: round((ten[day] - two[day]) * 100, 1) for day in ten if day in two}),
        ("3m10s", "10Y less 3M", "bp", {day: round((ten[day] - short[day]) * 100, 1) for day in ten if day in short}),
        ("real10", "10Y real yield", "%", {day: values[0] for day, values in real.items()}),
        ("breakeven", "10Y expected inflation", "%", {day: round(ten[day] - values[0], 2) for day, values in real.items() if day in ten}),
    ]
    rows = []
    for key, name, unit, values in lines:
        if latest not in values:
            continue
        ordered = sorted(values)
        scale = 100 if unit == "%" else 1
        files[f"yield-{key}"] = {"dates": ordered, "values": [values[day] for day in ordered]}
        rows.append({"id": key, "name": name, "unit": unit, "now": values[latest],
                     "changes": [round((values[latest] - values[day]) * scale, 1) + 0.0 if day in values else None for _, day in past],
                     "dates": ordered[-CHART_DAYS:], "values": [values[day] for day in ordered[-CHART_DAYS:]]})
    curves = [{"label": "Now", "date": latest, "values": kept[latest]}]
    curves += [{"label": label, "date": day, "values": kept[day]} for label, day in past if day]
    return {"date": latest, "tenors": names, "curves": curves, "rows": rows}


def path_page(store: dict, files: dict) -> dict | None:
    kept = store.get("path")
    if not kept:
        return None
    days = sorted(kept)
    now, month_ago = kept[days[-1]], on_or_before(days, date.fromisoformat(days[-1]) - timedelta(days=28))
    low, high = now["target"]
    windows = []
    for start, (mean, cut, hike) in list(now["windows"].items())[:WINDOWS]:
        was = kept[month_ago]["windows"].get(start) if month_ago else None
        dates = [day for day in days if start in kept[day]["windows"]]
        files[f"path-{start}"] = {"dates": dates, "values": [kept[day]["windows"][start][0] for day in dates]}
        windows.append({"start": start, "mean": mean, "cut": cut, "hike": hike, "hold": round(max(100 - cut - hike, 0), 2),
                        "moves": round((mean - (low + high) / 2) / 0.25, 1) + 0.0, "was": was,
                        "dates": dates[-CHART_DAYS:], "values": files[f"path-{start}"]["values"][-CHART_DAYS:]})
    return {"date": days[-1], "before": month_ago, "target": [low, high], "windows": windows}


def next_release(events: list[dict], release: str, now: datetime) -> dict | None:
    ahead = [e for e in events if e["id"] == release and e["at"] > now.isoformat()]
    return min(ahead, key=lambda e: e["at"]) if ahead else None


def data_page(store: dict, releases: dict, config: dict, now: datetime, files: dict) -> list[dict]:
    """Inflation and unemployment: what came out, what was expected, and what is expected next."""
    out = []
    for item in config["indicators"]:
        months = {month: series[item["series"]] for month, series in store.get("nowcast", {}).get(item["how"], {}).items() if item["series"] in series}
        reported = [month for month in sorted(months) if months[month].get("actual") is not None]
        if not reported:
            continue
        expected = lambda month: months[month]["path"][-1][1] if months.get(month, {}).get("path") else None
        latest = reported[-1]
        coming = [month for month in sorted(months) if month > latest and expected(month) is not None]
        event = next_release(releases["events"], item["release"], now)
        files[f"macro-{item['id']}"] = {"dates": reported, "values": [months[m]["actual"] for m in reported], "expected": [expected(m) for m in reported]}
        out.append({
            "id": item["id"], "name": item["name"], "how": item["how"], "month": latest, "actual": months[latest]["actual"], "expected": expected(latest),
            "surprise": None if expected(latest) is None else round(months[latest]["actual"] - expected(latest), 2) + 0.0,
            "next": {"month": coming[0], "expected": expected(coming[0]), "path": months[coming[0]]["path"]} if coming else None,
            "at": event and event["at"], "consensus": event["forecasts"][-1][1] if event and event["forecasts"] and not item.get("date_only") else "",
            "source": "model",
        })
    jobs = releases["series"].get("us-unemployment")
    if jobs:
        event, points = next_release(releases["events"], "us-unemployment", now), jobs["points"]
        past = {e["period"]: e for e in releases["events"] if e["id"] == "us-unemployment" and e.get("period") and e["forecasts"]}
        guess = lambda month: float(past[month]["forecasts"][-1][1].strip("%")) if month in past else None
        latest, value = points[-1]
        files["macro-unemployment"] = {"dates": [m for m, _ in points], "values": [v for _, v in points], "expected": [guess(m) for m, _ in points]}
        out.append({"id": "unemployment", "name": "Unemployment", "how": "level", "month": latest, "actual": value, "expected": guess(latest),
                    "surprise": None if guess(latest) is None else round(value - guess(latest), 1) + 0.0, "next": None,
                    "before": points[-2][1] if len(points) > 1 else None,
                    "at": event and event["at"], "consensus": event["forecasts"][-1][1] if event and event["forecasts"] else "", "source": "economists"})
    return out


def driver(longs: int, shorts: int, interest: int) -> str:
    """What moved the net position most over the week."""
    net = longs - shorts
    if abs(net) / interest * 100 < SMALL_CHANGE:
        return "Little change"
    if net > 0:
        return "New longs" if longs >= -shorts else "Shorts covered"
    return "New shorts" if shorts >= -longs else "Longs cut"


def rank(values: list[float]) -> int:
    """Where the last value stands among all of them, from 0 (lowest) to 100 (highest)."""
    below = sum(value < values[-1] for value in values)
    return round(100 * below / (len(values) - 1))


def extreme(net: float, place: int) -> str:
    """A high rank is only a crowded long when the position is long at all."""
    if place >= CROWDED:
        return "Crowded long" if net > 0 else "Least short in 3Y"
    if place <= 100 - CROWDED:
        return "Crowded short" if net < 0 else "Least long in 3Y"
    return ""


def positions_page(store: dict, config: dict, files: dict) -> dict | None:
    kept = store.get("positions", {})
    groups, newest = [], max((max(weeks) for weeks in kept.values() if weeks), default=None)
    if not newest:
        return None
    for group in config["futures"]:
        rows = []
        for code, name, asset in group["contracts"]:
            weeks = sorted(kept.get(code, {}))
            if len(weeks) < 52 or weeks[-1] < (date.fromisoformat(newest) - timedelta(days=21)).isoformat():
                continue
            net = [round((kept[code][w][1] - kept[code][w][2]) / kept[code][w][0] * 100, 2) for w in weeks]
            (interest, long, short, other_long, other_short), before = kept[code][weeks[-1]], kept[code][weeks[-2]]
            place = rank(net[-RANK_WEEKS:])
            files[f"cot-{code}"] = {"dates": weeks, "values": net, "longs": [kept[code][w][1] for w in weeks], "shorts": [kept[code][w][2] for w in weeks]}
            rows.append({
                "id": code, "name": name, "asset": asset, "interest": interest, "long": long, "short": short, "net": net[-1],
                "change": round(((long - short) - (before[1] - before[2])) / interest * 100, 2) + 0.0, "long_change": long - before[1], "short_change": short - before[2],
                "driver": driver(long - before[1], short - before[2], interest), "rank": place,
                "extreme": extreme(net[-1], place),
                "other": round((other_long - other_short) / interest * 100, 2), "date": weeks[-1],
                "dates": weeks[-CHART_WEEKS:], "values": net[-CHART_WEEKS:],
            })
        groups.append({"name": group["group"], "traders": TABLES[group["table"]][2], "contracts": rows})
    return {"date": newest, "groups": groups}


def for_page(store: dict, releases: dict, config: dict, now: datetime) -> tuple[dict, dict[str, dict]]:
    files = {}
    page = {"curve": curve_page(store, config, files), "path": path_page(store, files),
            "data": data_page(store, releases, config, now, files), "positions": positions_page(store, config, files)}
    return page, files


def main() -> None:
    now = datetime.now(timezone.utc)
    config = json.loads((ROOT / "config" / "macro.json").read_text())
    store = read_json(STORE, {})
    for name, reader in READERS.items():
        try:
            reader(store, config, now.date())
        except Exception as error:  # the stored figures still show
            print(f"Macro: {name} not read, {type(error).__name__}")
    write_json(STORE, store)
    page, files = for_page(store, read_json(RELEASES, {"events": [], "series": {}}), config, now)
    write_json(SITE_DATA / "macro.json", page)
    for name, body in files.items():
        write_json(SITE_HISTORY / f"{name}.json", body)
    dates = {key: page[key] and page[key]["date"] for key in ("curve", "path", "positions")}
    count = sum(len(group["contracts"]) for group in page["positions"]["groups"]) if page["positions"] else 0
    print(f"Macro: yields to {dates['curve']}, rate expectations to {dates['path']}, {len(page['data'])} indicators, {count} futures to {dates['positions']}")


if __name__ == "__main__":
    main()
