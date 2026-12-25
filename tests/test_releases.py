import json
from datetime import datetime, timedelta, timezone

import pytest

from pipeline import releases
from pipeline.common import ROOT

CONFIG = json.loads((ROOT / "config" / "releases.json").read_text())
NOW = datetime(2027, 1, 11, 1, tzinfo=timezone.utc)
CPI = next(r for r in CONFIG["releases"] if r["id"] == "us-cpi-mm")


def row(title="CPI m/m", when="2027-01-13T08:30:00-05:00", forecast="0.2%", previous="0.3%", country="USD", impact="High"):
    return {"title": title, "country": country, "date": when, "impact": impact, "forecast": forecast, "previous": previous}


def run(events, rows, now):
    return releases.update_events(events, releases.feed_events(rows, CONFIG), now)


@pytest.mark.parametrize("text, expected", [
    ("2026M11", "2026-11-01"), ("2026-11", "2026-11-01"), ("2026Q3", "2026-07-01"), ("2026-Q3", "2026-07-01"), ("2026 3Q", "2026-07-01"),
    ("2026 Q3", "2026-07-01"), ("2026 NOV", "2026-11-01"), ("Nov-2026", "2026-11-01"), ("2026-12-23", "2026-12-23")])
def test_periods_from_every_source(text, expected):
    assert releases.period(text) == expected


def test_quoted_figures_leave_gaps_where_the_source_has_gaps():
    levels = [("2026-01-01", 100.0), ("2026-02-01", 101.0), ("2026-04-01", 102.0), ("2027-01-01", 103.0)]
    base = {"decimals": 1}
    assert releases.quoted(base | {"how": "change%"}, levels) == [["2026-02-01", 1.0]]
    assert releases.quoted(base | {"how": "change"}, levels) == [["2026-02-01", 1.0]]
    assert releases.quoted(base | {"how": "year%"}, levels) == [["2027-01-01", 3.0]]
    assert releases.quoted(base | {"how": "level", "scale": 0.01}, levels)[0] == ["2026-01-01", 1.0]


@pytest.mark.parametrize("text, expected", [("-0.9M", (-0.9, "M")), ("4.3%", (4.3, "%")), ("101.6", (101.6, "")), ("0-2-7", None), ("", None), (None, None)])
def test_split_figure(text, expected):
    assert releases.split_figure(text) == expected


def test_feed_keeps_only_entries_with_figures():
    rows = [row(), row("Bank Holiday", impact="Holiday"), row("BOJ Gov Ueda Speaks", country="JPY", forecast="", previous="")]
    assert [e["base"] for e in releases.feed_events(rows, CONFIG)] == ["us-cpi-mm"]


def test_forecasts_are_kept_day_by_day_and_stop_at_the_release():
    events = run([], [row()], NOW)
    events = run(events, [row(forecast="0.3%")], NOW + timedelta(hours=3))  # a second run on the same day replaces the first
    events = run(events, [row(forecast="0.4%")], NOW + timedelta(days=1))
    events = run(events, [row(forecast="0.9%")], NOW + timedelta(days=4))
    assert len(events) == 1
    assert events[0]["forecasts"] == [["2027-01-11", "0.3%"], ["2027-01-12", "0.4%"]]


def test_a_moved_release_keeps_its_forecasts_and_a_removed_one_goes():
    late = row("PPI m/m", "2027-01-15T08:30:00-05:00")
    events = run([], [row(), late], NOW)
    events = run(events, [row(when="2027-01-14T08:30:00-05:00", forecast="0.4%"), late], NOW + timedelta(days=1))
    cpi = next(e for e in events if e["id"] == "us-cpi-mm")
    assert len(events) == 2 and cpi["at"].startswith("2027-01-14") and len(cpi["forecasts"]) == 2
    assert [e["id"] for e in run(events, [late], NOW + timedelta(days=1))] == ["us-ppi-mm"]
    assert len(run(events, [], NOW + timedelta(days=1))) == 2  # a failed download removes nothing


def test_scheduled_dates_give_way_to_the_feed():
    config = {"releases": [CPI], "calendars": CONFIG["calendars"]}
    events = releases.add_scheduled([], config, {}, NOW, print)
    assert [e["at"][:16] for e in events] == ["2027-01-13T13:30", "2027-02-11T13:30"]
    events = releases.add_scheduled(run(events, [row()], NOW), config, {}, NOW, print)
    assert sorted((e["at"][:10], e["feed"]) for e in events) == [("2027-01-13", True), ("2027-02-11", False)]


def test_actual_waits_for_the_new_period_and_is_then_fixed():
    config, series = {"releases": [CPI]}, {"us-cpi-mm": {"points": [["2026-10-01", 0.1], ["2026-11-01", 0.3]], "updated": None}}
    events = run([], [row()], NOW)
    releases.fill_actuals(events, config, series, NOW)
    after = NOW + timedelta(days=3)
    releases.fill_actuals(events, config, series, after)
    assert "actual" not in events[0]
    series["us-cpi-mm"]["points"].append(["2026-12-01", 0.5])
    releases.fill_actuals(events, config, series, after)
    assert (events[0]["actual"], events[0]["by"], releases.surprise(events[0])) == ("0.5%", "official", 0.3)
    series["us-cpi-mm"]["points"][-1][1] = 0.4  # a later revision
    releases.fill_actuals(events, config, series, after)
    assert events[0]["actual"] == "0.5%"


def test_a_source_with_a_date_must_be_updated_after_the_release():
    release = {"settles": 1}
    event = {"at": "2027-01-27T19:00:00+00:00"}
    stored = lambda day: {"points": [["2027-01-01", 4.0]], "updated": day}
    assert not releases.is_out(release, event, stored("2027-01-27"))
    assert releases.is_out(release, event, stored("2027-01-28"))


def test_other_figures_come_from_the_next_report():
    first = row("ISM Services PMI", "2027-01-06T10:00:00-05:00", "52.0", "51.0")
    events = run([], [first], NOW)
    releases.fill_actuals(events, CONFIG, {}, NOW)
    assert "actual" not in events[0]
    events = run(events, [row("ISM Services PMI", "2027-02-03T10:00:00-05:00", "53.0", "52.5")], NOW + timedelta(days=21))
    releases.fill_actuals(events, CONFIG, {}, NOW + timedelta(days=21))
    assert (events[0]["actual"], events[0]["by"]) == ("52.5", "next report")
    page, files = releases.for_page(CONFIG, {"events": events, "series": {}}, NOW + timedelta(days=21))
    assert page["events"][0]["surprise"] == 0.5 and page["events"][0]["topic"] == "Growth" and files == {}


def test_config_is_consistent():
    ids = [r["id"] for r in CONFIG["releases"]]
    assert len(ids) == len(set(ids))
    for release in CONFIG["releases"]:
        assert releases.publisher(release)
        assert release.get("calendar") is None or release["calendar"] in CONFIG["calendars"]
        assert release["source"]["from"] != "bls" or "lag" in release


def test_the_switches_hide_the_page_and_stop_the_paid_lookup(monkeypatch, tmp_path):
    asked = []
    monkeypatch.setattr(releases, "STORE", tmp_path / "store.json")
    monkeypatch.setattr(releases, "SITE_DATA", tmp_path / "site")
    monkeypatch.setattr(releases, "SITE_HISTORY", tmp_path / "site" / "history")
    monkeypatch.setattr(releases, "ROOT", tmp_path)
    monkeypatch.setattr(releases, "refresh", lambda *args: None)
    monkeypatch.setattr(releases.lookup, "fill", lambda *args: asked.append(1))
    monkeypatch.setattr(releases, "download", lambda url: type("Feed", (), {"json": lambda self: [row()]})())
    for on in (False, True):
        (tmp_path / "config").mkdir(exist_ok=True)
        (tmp_path / "config" / "releases.json").write_text(json.dumps({"show_page": on, "web_lookup": on, "releases": [], "calendars": {}}))
        releases.main()
        assert json.loads((tmp_path / "store.json").read_text())["events"]  # collected either way
        assert (tmp_path / "site" / "releases.json").exists() == on and len(asked) == on
