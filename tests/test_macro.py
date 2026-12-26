import json
from datetime import date, datetime, timedelta, timezone

import pytest

from pipeline import macro, volume
from pipeline.common import ROOT, assets, load_config
from pipeline.context import macro_lines
from pipeline.prices import parse_volumes

CONFIG = json.loads((ROOT / "config" / "macro.json").read_text())
NOW = datetime(2026, 12, 26, tzinfo=timezone.utc)
NO_RELEASES = {"events": [], "series": {}}


def test_treasury_feed_is_read_whatever_its_namespace():
    xml = b"""<feed xmlns:m="urn:m" xmlns:d="urn:d"><entry><m:properties>
      <d:NEW_DATE>2026-12-24T00:00:00</d:NEW_DATE><d:BC_2YEAR>4.85</d:BC_2YEAR><d:BC_10YEAR/></m:properties></entry></feed>"""
    assert macro.parse_treasury(xml, ["BC_2YEAR", "BC_10YEAR"]) == {"2026-12-24": [4.85, None]}


def test_curve_changes_are_in_basis_points_and_gaps_use_both_yields():
    names = [name for name, _ in CONFIG["tenors"]]
    row = lambda two, ten: [{"2Y": two, "10Y": ten, "3M": 4.0}.get(name, 5.0) for name in names]
    store = {"yields": {"2026-12-17": row(4.80, 5.00), "2026-12-24": row(4.85, 5.10)}, "real": {}}
    files = {}
    page = macro.curve_page(store, CONFIG, files)
    rows = {r["id"]: r for r in page["rows"]}
    assert rows["10Y"]["changes"] == [10.0, None, None, None]
    assert (rows["2s10s"]["now"], rows["2s10s"]["changes"][0]) == (25.0, 5.0)
    assert [c["label"] for c in page["curves"]] == ["Now", "1W"]
    assert files["yield-2s10s"]["values"] == [20.0, 25.0]


def test_earlier_curve_uses_the_last_day_before_a_holiday_but_not_an_old_one():
    days = ["2026-11-02", "2026-11-25"]
    assert macro.on_or_before(days, date(2026, 11, 26)) == "2026-11-25"
    assert macro.on_or_before(days, date(2026, 11, 20)) is None


def test_rate_expectations_are_in_percent_and_counted_in_quarter_points():
    header = ["date", "reference_start", "target_range", "field", "value"]
    start = str((date(2027, 3, 17) - date(1899, 12, 30)).days)
    rows = [header] + [["2026-12-23", start, "400bps - 425bps", field, value] for field, value in
                       (("Rate: mean", "462.5"), ("Prob: cut", "3"), ("Prob: hike", "94"), ("Rate: mode", "1"))]
    store = {"path": macro.parse_path(rows)}
    page = macro.path_page(store, {})
    window = page["windows"][0]
    assert page["target"] == [4.0, 4.25]
    assert (window["start"], window["mean"], window["hold"], window["moves"], window["was"]) == ("2027-03-17", 4.625, 3, 2.0, None)
    with pytest.raises(ValueError):
        macro.parse_path([["other"]])


def test_inflation_compares_the_figure_with_the_last_estimate_before_it():
    line = lambda name, *values: {"seriesname": name, "data": [{"value": v} for v in values]}
    chart = lambda month, days, *lines: {"chart": {"subcaption": month}, "categories": [{"category": [{"label": d} for d in days]}], "dataset": list(lines)}
    charts = [chart("2026-12", ["12/30", "01/05"], line("CPI Inflation", "3.4", "3.5"), line("Actual CPI Inflation", "", "")),
              chart("2026-11", ["12/01", "12/09"], line("CPI Inflation", "3.7", "3.73"), line("Actual CPI Inflation", "", "3.68"))]
    parsed = macro.parse_nowcast(charts)
    assert parsed["2026-12-01"]["CPI Inflation"]["path"][-1] == ["2027-01-05", 3.5]  # into the next year
    releases = {"series": {}, "events": [{"id": "us-cpi-yy", "at": "2027-01-13T13:30:00+00:00", "forecasts": [["2027-01-10", "3.5%"]]}]}
    cpi = macro.data_page({"nowcast": {"yy": parsed}}, releases, CONFIG, NOW, {})[0]
    assert (cpi["actual"], cpi["expected"], cpi["surprise"]) == (3.68, 3.73, -0.05)
    assert (cpi["next"]["expected"], cpi["consensus"]) == (3.5, "3.5%")


def test_unemployment_is_compared_with_the_forecast_for_its_month():
    releases = {"series": {"us-unemployment": {"points": [["2026-10-01", 4.4], ["2026-11-01", 4.6]]}},
                "events": [{"id": "us-unemployment", "at": "2026-12-04T13:30:00+00:00", "period": "2026-11-01", "forecasts": [["2026-12-01", "4.5%"]]},
                           {"id": "us-unemployment", "at": "2027-01-08T13:30:00+00:00", "forecasts": []}]}
    item = macro.data_page({}, releases, CONFIG, NOW, {})[0]
    assert (item["actual"], item["expected"], item["surprise"], item["consensus"]) == (4.6, 4.5, 0.1, "")
    assert item["at"].startswith("2027-01-08")


@pytest.mark.parametrize("longs, shorts, words", [
    (900, -100, "New longs"), (100, -900, "Shorts covered"), (100, 900, "New shorts"), (-900, 100, "Longs cut"), (500, 490, "Little change")])
def test_driver_names_the_larger_side(longs, shorts, words):
    assert macro.driver(longs, shorts, 10_000) == words


def test_an_extreme_is_only_crowded_when_the_position_is_on_that_side():
    assert macro.rank([1, 2, 3, 4, 5]) == 100
    assert [macro.extreme(*x) for x in ((5, 95), (-5, 95), (-5, 5), (5, 5), (5, 50))] == [
        "Crowded long", "Least short in 3Y", "Crowded short", "Least long in 3Y", ""]


def test_positions_are_a_share_of_open_contracts():
    weeks = [(date(2026, 12, 22) - timedelta(weeks=i)).isoformat() for i in range(60)][::-1]
    kept = {week: [1000, 300 + i, 100, 50, 250] for i, week in enumerate(weeks)}
    page = macro.positions_page({"positions": {"088691": kept}}, CONFIG, {})
    gold = page["groups"][-1]["contracts"][0]
    assert (gold["net"], gold["change"], gold["other"], gold["rank"], gold["extreme"]) == (25.9, 0.1, -20.0, 100, "Crowded long")
    assert "Gold: crowded long" in "\n".join(macro_lines({"positions": page}))


def test_an_empty_store_still_gives_a_page():
    assert macro.for_page({}, NO_RELEASES, CONFIG, NOW) == ({"curve": None, "path": None, "data": [], "positions": None}, {})
    assert macro_lines(None) == []


def test_a_source_that_fails_leaves_the_stored_figures(tmp_path, monkeypatch, capsys):
    def broken(*_):
        raise RuntimeError("down")
    monkeypatch.setattr(macro, "READERS", {"yields": broken})
    for name, path in (("STORE", "macro.json"), ("RELEASES", "none.json"), ("SITE_DATA", ""), ("SITE_HISTORY", "history")):
        monkeypatch.setattr(macro, name, tmp_path / "site" / path if name.startswith("SITE") else tmp_path / path)
    (tmp_path / "macro.json").write_text('{"yields": {"2026-12-24": [4, 4, 4, 4, 4, 4, 4, 4, 4, 4, 4]}}')
    macro.main()
    assert json.loads((tmp_path / "site" / "macro.json").read_text())["curve"]["date"] == "2026-12-24"
    assert "yields not read" in capsys.readouterr().out


def test_futures_link_to_assets_on_the_page():
    known = {asset["symbol"] for _, asset in assets(load_config())}
    assert {asset for group in CONFIG["futures"] for _, _, asset in group["contracts"] if asset} <= known


def test_volume_is_compared_with_the_usual_day():
    days = [date(2026, 9, 1) + timedelta(days=i) for i in range(70)]
    volumes, closes = {day: 100 for day in days}, {day: 100 + i % 2 for i, day in enumerate(days)}
    volumes[days[-1]] = 300
    found = volume.measure(volumes, closes, days[-1], 0.5)
    assert (found["times"], found["week"], found["date"]) == (3.0, 1.4, days[-1].isoformat())
    assert found["up_share"] == round(100 * 1300 / 2300)  # 11 of 21 days rose, the last one on triple volume
    assert volume.measure(dict(list(volumes.items())[:30]), closes, days[-1], 0.5) is None


@pytest.mark.parametrize("sd, times, words", [(-1.2, 1.6, "backed"), (1.2, 0.6, "thin"), (0.2, 2, "busy"), (0.7, 2, ""), (2, 1, ""), (None, 2, "busy")])
def test_volume_signals(sd, times, words):
    assert volume.signal(sd, times) == words


def test_volumes_are_read_from_the_price_response():
    row = {"datetime": "2026-12-24", "close": "1"}
    assert parse_volumes(["SPY"], {"values": [{**row, "volume": "120"}]}) == {"SPY": {date(2026, 12, 24): 120}}
    assert not parse_volumes(["USD/SGD"], {"values": [row]}).get("USD/SGD")
