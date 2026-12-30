"""Dividends and interest for the AI portfolio's performance.

A position is treated as fully funded. A long fund pays the US dollar overnight rate and receives its dividends, and a
short fund is the reverse. A long currency earns that currency's rate and pays the Singapore dollar rate. Borrowing
fees and the spread over these rates are not included.

Dividends come from Yahoo Finance's chart service, US rates from the New York Fed (SOFR), Singapore rates from SingStat
(3-month compounded SORA, monthly) and the other policy rates from the Bank for International Settlements. config/carry.json holds
dated rates for currencies without a source, and for the others until the source gives a later one. If a source
fails, the stored figures stay.
"""
import csv
import io
import json
import sys
from datetime import date, datetime, timedelta

import requests

from .common import ROOT, USER_AGENT, read_json, write_json
from .indices import Client, local

FOLDER = ROOT / "data" / "portfolio"
STORE = FOLDER / "carry.json"
YEAR = 365


def get(url: str) -> requests.Response:
    response = requests.get(url, timeout=40, headers={"User-Agent": USER_AGENT})
    response.raise_for_status()
    return response


def parse_dividends(chart: dict) -> dict[str, float]:
    """{ex-dividend date: amount a share}."""
    paid = (chart.get("events") or {}).get("dividends") or {}
    return {local(item["date"], chart["meta"]).date().isoformat(): item["amount"] for item in paid.values()}


def parse_sofr(body: dict) -> dict[str, float]:
    return {row["effectiveDate"]: float(row["percentRate"]) for row in body["refRates"] if row.get("percentRate")}


def parse_singstat(body: dict, name: str) -> dict[str, float]:
    """A month's figure is known only after it ends, so it counts from the first day of the next month."""
    row = next(row for row in body["Data"]["row"] if row["rowText"].strip() == name)
    out = {}
    for cell in row["columns"]:
        month = datetime.strptime(cell["key"], "%Y %b").date()
        out[(month + timedelta(days=32)).replace(day=1).isoformat()] = float(cell["value"])
    return dict(sorted(out.items())[-24:])


def parse_bis(text: str, areas: dict[str, str]) -> dict[str, dict[str, float]]:
    names, out = {area: currency for currency, area in areas.items()}, {}
    for row in csv.DictReader(io.StringIO(text)):
        if row["REF_AREA"] in names and row["OBS_VALUE"] not in ("", "NaN"):
            out.setdefault(names[row["REF_AREA"]], {})[row["TIME_PERIOD"]] = float(row["OBS_VALUE"])
    return out


def update(symbols: list[str], today: date) -> dict:
    """Refresh what the held assets need, and return the store: {"dividends": {fund: {day: amount}}, "rates": {currency: {day: percent}}}."""
    config, store = read_json(ROOT / "config" / "carry.json"), read_json(STORE, {"dividends": {}, "rates": {}})
    rates, client = store["rates"], Client()
    since = (today - timedelta(days=40)).isoformat()

    def us():
        rates.setdefault("USD", {}).update(parse_sofr(get("https://markets.newyorkfed.org/api/rates/secured/sofr/last/30.json").json()))

    def singapore():
        spec = config["singstat"]
        body = get(f"https://tablebuilder.singstat.gov.sg/api/table/tabledata/{spec['table']}?limit=3000").json()
        rates.setdefault("SGD", {}).update(parse_singstat(body, spec["row"]))

    def others():
        areas = "+".join(config["bis"].values())
        found = parse_bis(get(f"https://stats.bis.org/api/v1/data/WS_CBPOL/D.{areas}?startPeriod={since}&format=csv").text, config["bis"])
        for currency, days in found.items():
            rates.setdefault(currency, {}).update(days)
        missing = config["bis"].keys() - rates.keys()
        if missing:
            print(f"Carry: no rate for {', '.join(sorted(missing))}")

    def dividends():
        for symbol in symbols:
            if not symbol.endswith(config["home"]):
                store["dividends"].setdefault(symbol, {}).update(parse_dividends(client.chart(symbol, "3mo", events="div")))

    for reader in (us, singapore, others, dividends):
        try:
            reader()
        except Exception as error:  # the stored figures are still used
            print(f"Carry: {reader.__name__} not read, {type(error).__name__}: {str(error)[:120]}", file=sys.stderr)
    for currency, item in config["fixed"].items():
        rates.setdefault(currency, {})[item["from"]] = item["rate"]
    write_json(STORE, store)
    return store


def rate_on(days: dict[str, float], day: str) -> float:
    """The latest rate known by that day, or the first one stored if all are later."""
    known = [when for when in days if when <= day]
    return days[max(known)] if known else days[min(days)]


def missing(store: dict, symbols: list[str]) -> list[str]:
    """Currencies whose interest is not counted yet, because no rate has been read. Once one is, past days are filled in."""
    home, cash = "SGD", "USD"
    needed = {currency for symbol in symbols for currency in ((symbol[:-3], home) if symbol.endswith(home) else (cash,))}
    return sorted(needed - store["rates"].keys())


def income(store: dict, closes: dict[str, list[float | None]], calendar: list[date]):
    """A function (asset, i) giving what a long position earns from the close of day i-1 to that of day i, as shares of
    its value: dividends, and interest received less interest paid."""
    config = json.loads((ROOT / "config" / "carry.json").read_text())
    home, cash = config["home"], config["cash"]

    def earned(symbol: str, i: int) -> tuple[float, float]:
        before, day = calendar[i - 1].isoformat(), calendar[i].isoformat()
        length = (calendar[i] - calendar[i - 1]).days / YEAR
        if symbol.endswith(home):
            own, paid = store["rates"].get(symbol[:-len(home)]), store["rates"].get(home)
            return 0.0, (rate_on(own, before) - rate_on(paid, before)) / 100 * length if own and paid else 0.0
        amount, close = store["dividends"].get(symbol, {}).get(day, 0.0), closes[symbol][i - 1]
        paid = store["rates"].get(cash)
        return amount / close if close else 0.0, -rate_on(paid, before) / 100 * length if paid else 0.0

    return earned
