from datetime import datetime, timedelta, timezone

from pipeline import lookup
from pipeline.releases import fill_actuals, split_figure

NOW = datetime(2027, 1, 7, 22, 30, tzinfo=timezone.utc)


def event(title="ISM Services PMI", hours=8, impact="High", previous="52.6", forecast="52.0", **more):
    at = (NOW - timedelta(hours=hours)).isoformat()
    return {"base": f"US {title}", "id": None, "country": "US", "title": title, "impact": impact, "at": at, "previous": previous,
            "forecasts": [["2027-01-06", forecast]] if forecast else [], "feed": True, "usual": False} | more


def names(events, now=NOW):
    return [e["title"] for e in lookup.wanted(events, now, split_figure)]


def test_only_recent_missing_figures_are_searched_for():
    events = [event("low", impact="Low"), event("high"), event("known", actual="1"), event("ahead", hours=-3), event("old", hours=300),
              event("votes", previous="0-2-7", forecast="0-1-8"), event("official", id="us-x"), event("official late", hours=40, id="us-x"),
              event("tried", tried=["2027-01-07"]), event("given up", tried=["2027-01-04", "2027-01-05", "2027-01-06"])]
    assert names(events) == ["high", "official late", "low"]
    assert len(names([event(str(i)) for i in range(30)])) == lookup.PER_DAY


def test_answers_are_checked_before_use(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    events = [event("a"), event("b", hours=9), event("c", hours=10), event("d", hours=11)]
    page = "https://example.com/ism"
    answers = [{"id": 0, "actual": "53.1", "url": page}, {"id": 1, "actual": "53.1%", "url": page},
               {"id": 2, "actual": "53.1", "url": "https://elsewhere.com"}, {"id": 9, "actual": "1", "url": page}]
    monkeypatch.setattr(lookup, "ask", lambda asked, log: (answers, {page}))
    lookup.fill(events, NOW, split_figure)
    assert [e.get("actual") for e in events] == ["53.1", None, None, None]
    assert (events[0]["by"], events[0]["link"]) == ("web", page)
    assert names(events) == [] and names(events, NOW + timedelta(days=1)) == ["b", "c", "d"]


def test_a_failed_lookup_changes_no_figures(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    def fail(asked, log):
        raise RuntimeError("no usable answer")
    monkeypatch.setattr(lookup, "ask", fail)
    events = [event()]
    lookup.fill(events, NOW, split_figure)
    assert "actual" not in events[0]


def test_only_an_official_figure_replaces_one_from_the_web():
    release = {"id": "us-x", "decimals": 1, "unit": "%", "lag": 1}
    found = {"actual": "0.4%", "by": "web", "link": "https://example.com"}
    web, later = event(hours=40, id="us-x", previous="0.1%", **found), event(hours=-600, id="us-x", previous="0.9%")
    fill_actuals([web, later], {"releases": [release]}, {}, NOW)
    assert web["actual"] == "0.4%"
    fill_actuals([web, later], {"releases": [release]}, {"us-x": {"points": [["2026-12-01", 0.5]], "updated": "2027-01-06"}}, NOW)
    assert (web["actual"], web["by"]) == ("0.5%", "official") and "link" not in web
