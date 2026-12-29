import json
from datetime import date, datetime, timedelta, timezone

import pytest

from pipeline import context, indices, screen, stories, summary

UTC = timezone.utc


def chart(closes, live_price, live_time, kind="INDEX", zone="Asia/Tokyo", previous=None):
    """closes is [(local time as a UTC stamp, close)]."""
    return {"meta": {"exchangeTimezoneName": zone, "instrumentType": kind, "regularMarketPrice": live_price,
                     "regularMarketTime": int(live_time.timestamp()), "chartPreviousClose": previous},
            "timestamp": [int(when.timestamp()) for when, _ in closes], "indicators": {"quote": [{"close": [c for _, c in closes]}]}}


class FakeClient(indices.Client):
    def __init__(self, main, today=None):
        self.main, self.today = main, today

    def chart(self, symbol, period):
        return self.today if period == "1d" else self.main


OPENS = [datetime(2026, 12, d, tzinfo=UTC) for d in (24, 25, 28, 29)]  # 9am in Tokyo


def test_a_blank_close_comes_from_the_next_sessions_previous_close():
    live = datetime(2026, 12, 29, 2, tzinfo=UTC)
    client = FakeClient(chart([*zip(OPENS, [10, 11, None, 13])], 13, live), chart([], 13, live, previous=12))
    assert client.closes("^N225", "3mo", date(2026, 12, 28)) == {date(2026, 12, 24): 10, date(2026, 12, 25): 11, date(2026, 12, 28): 12}


def test_a_blank_close_comes_from_the_quote_until_the_next_session():
    client = FakeClient(chart([*zip(OPENS[:3], [10, 11, None])], 12, datetime(2026, 12, 28, 6, tzinfo=UTC)))
    assert client.closes("^N225", "3mo", date(2026, 12, 28))[date(2026, 12, 28)] == 12


def test_a_future_ignores_the_evening_session_of_the_next_day():
    day, evening = datetime(2026, 12, 28, 5, tzinfo=UTC), datetime(2026, 12, 29, 2, tzinfo=UTC)
    found, blank = indices.parse(chart([(evening, 9)], 9, evening, "FUTURE", "America/New_York"), date(2026, 12, 28))
    assert (found, blank) == ({}, None)
    assert indices.parse(chart([(day, 8), (evening, 9)], 9, evening, "FUTURE", "America/New_York"), date(2026, 12, 28))[0] == {date(2026, 12, 28): 8}


def test_tenfold_steps_are_mended_and_ordinary_falls_are_not():
    days = [date(2026, 3, d) for d in (2, 3, 4, 5, 6)]
    assert indices.mend(dict(zip(days, [1000, 101, 10.2, 103, 70]))) == pytest.approx(dict(zip(days, [100, 101, 102, 103, 70])))


def test_the_other_view_has_indices_and_dollar_rates_apart_from_the_assets():
    days = [date(2026, 12, 23) - timedelta(days=i) for i in range(40)]
    days = sorted(d for d in days if d.weekday() < 5)
    flat = lambda value: {day: value for day in days}
    config = {"calendar_symbol": "SPY", "groups": [
        {"id": "countries", "name": "C", "short": "C", "note": "", "other": {"names": ["Instrument", "Index"], "note": "n"}, "assets": [
            {"symbol": "SPY", "name": "US", "index": {"symbol": "^GSPC", "name": "S&P 500", "quote": "USD"}},
            {"symbol": "EPHE", "name": "Philippines"}]},
        {"id": "fx", "name": "FX", "short": "FX", "note": "", "other": {"names": ["vs SGD", "vs USD"], "note": "n"}, "assets": [
            {"symbol": "USDSGD", "name": "US dollar", "legs": [{"symbol": "USD/SGD", "invert": False}]},
            {"symbol": "JPYSGD", "name": "Yen", "unit": 100, "legs": [{"symbol": "USD/JPY", "invert": True}, {"symbol": "USD/SGD", "invert": False}]}]}]}
    series = {"SPY": flat(700), "EPHE": flat(30), "USD/SGD": flat(1.25), "USD/JPY": flat(160), "idx-^GSPC": flat(7400)}
    built = screen.build(config, series)
    shares, fx = built["groups"]
    assert [a["symbol"] for a in shares["assets"]] == ["SPY", "EPHE"]
    assert [(a["symbol"], a["code"], a["last"], a["base"]) for a in shares["other"]["assets"]] == [("idx-SPY", "S&P 500", 7400, "SPY")]
    assert [(a["symbol"], a["last"], a["quote"]) for a in fx["other"]["assets"]] == [("SGDUSD", 0.8, "USD per 1 SGD"), ("JPYUSD", 0.625, "USD per 100 JPY")]
    assert {"idx-SPY", "JPYUSD", "SPY"} <= screen.split_history(built).keys()


def test_stories_keep_the_publishers_summary_and_skip_old_ones():
    item = lambda title, when, text: f"<item><title>{title}</title><link>https://e.com/{title}</link><pubDate>{when}</pubDate><description>{text}</description></item>"
    xml = "<rss><channel>" + item("New", "Mon, 28 Dec 2026 09:00:00 +0800", "&lt;p&gt;Rates &amp;amp; oil&lt;/p&gt;") + item("Old", "Mon, 21 Dec 2026 09:00:00 GMT", "x") + "</channel></rss>"
    found = stories.parse_stories(xml.encode(), "S", datetime(2026, 12, 29, tzinfo=UTC))
    assert [(s["title"], s["summary"], s["time"]) for s in found] == [("New", "Rates & oil", "2026-12-28T01:00:00+00:00")]


@pytest.mark.parametrize("as_of, now, weekend", [
    ("2026-12-25", "2026-12-26T01:00", False), ("2026-12-25", "2026-12-27T21:59", False), ("2026-12-25", "2026-12-27T22:00", True),
    ("2026-12-25", "2026-12-28T14:00", True), ("2026-12-28", "2026-12-29T02:00", False), ("2026-12-31", "2027-01-01T23:00", False)])
def test_the_weekend_edition_starts_on_monday_morning_in_singapore(as_of, now, weekend):
    assert summary.is_weekend_edition(date.fromisoformat(as_of), datetime.fromisoformat(now).replace(tzinfo=UTC)) is weekend


def run_briefing(tmp_path, monkeypatch, now, stored, answer):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return now
    calls = []
    def ask(*args):
        calls.append(args)
        if answer is None:
            raise RuntimeError("down")
        return answer
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    for name, value in (("SITE_DATA", tmp_path), ("SUMMARIES", tmp_path / "s"), ("RELEASES", tmp_path / "none"), ("ask_claude", ask), ("datetime", Clock)):
        monkeypatch.setattr(summary, name, value)
    (tmp_path / "s").mkdir(exist_ok=True)
    (tmp_path / "screener.json").write_text(json.dumps({"as_of": "2026-12-25", "groups": []}))
    if stored:
        (tmp_path / "s" / "2026-12-25.json").write_text(json.dumps(stored))
    summary.main()
    return calls, json.loads((tmp_path / "summary.json").read_text())


FRIDAY = {"by": "claude", "version": summary.VERSION, "as_of": "2026-12-25", "headline": "Friday", "overview": "o", "groups": {}, "movers": []}
MONDAY = datetime(2026, 12, 27, 22, 30, tzinfo=UTC)


def test_the_weekend_edition_is_written_once_and_keeps_fridays(tmp_path, monkeypatch):
    fresh = FRIDAY | {"headline": "Weekend"}
    calls, shown = run_briefing(tmp_path, monkeypatch, MONDAY, FRIDAY, fresh)
    assert (len(calls), shown["headline"], shown["edition"]) == (1, "Weekend", "weekend")
    assert json.loads((tmp_path / "s" / "2026-12-25.json").read_text())["headline"] == "Friday"
    calls, _ = run_briefing(tmp_path, monkeypatch, MONDAY, None, fresh)
    assert not calls


def test_fridays_briefing_stays_when_the_weekend_one_fails(tmp_path, monkeypatch):
    calls, shown = run_briefing(tmp_path, monkeypatch, MONDAY, FRIDAY, None)
    assert (len(calls), shown["headline"]) == (1, "Friday")
    assert not (tmp_path / "s" / "2026-12-25-weekend.json").exists()  # so the next run tries again


def test_the_model_sees_when_each_item_was_published_and_what_is_ahead():
    screen_ = {"as_of": "2026-12-28", "groups": []}
    news = {"assets": {}, "top": [{"title": "T", "link": "a", "source": "S", "summary": "More", "time": "2026-12-28T10:00:00+00:00"},
                                  {"title": "Earlier", "link": "b", "source": "S", "summary": "", "time": "2026-12-26T10:00:00+00:00"}]}
    heads = context.number_headlines(screen_, news, since="2026-12-27")
    event = {"at": "2026-12-30T13:30:00+00:00", "id": "x", "impact": "High", "country": "US", "title": "Jobs", "forecasts": [["2026-12-28", "4.5%"]], "previous": "4.6%"}
    text = context.market_context(screen_, heads, None, {"events": [event]}, datetime(2026, 12, 29, tzinfo=UTC))
    assert "[0] (S, 2026-12-28T10:00) T | More" in text and "Earlier" not in text
    assert "2026-12-30T13:30 | US | Jobs | 4.5% | 4.6%" in text
