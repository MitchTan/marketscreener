import json
import math
import random
import statistics
from datetime import date, datetime, timedelta, timezone

import pytest

from pipeline import carry, ideas, portfolio
from pipeline.common import ROOT, load_config, assets
from pipeline.days import weekdays

CALENDAR = weekdays(date(2025, 6, 2), date(2026, 12, 31))
NAMES = {"A": "Aland", "B": "Bland", "C": "Cland", "D": "Dland", "XSGD": "X dollar"}


def walk(seed, sd=0.01, n=len(CALENDAR)):
    rng, out = random.Random(seed), [100.0]
    while len(out) < n:
        out.append(out[-1] * math.exp(rng.gauss(0, sd)))
    return out


CLOSES = {"A": walk(1), "B": walk(2, 0.02), "C": walk(3, 0.005), "D": walk(4), "XSGD": walk(5, 0.0001)}
WEEKLY = {symbol: portfolio.weekly_returns(values) for symbol, values in CLOSES.items()}


class Carry:
    """No downloads in tests."""
    update, income, missing = staticmethod(lambda *_: {}), staticmethod(lambda *_: None), staticmethod(lambda *_: [])


def view(idea, long="", short="", **more):
    return {"idea": idea, "long": long, "short": short, "name": f"view {idea}", "opened": "2026-12-01", "status": "kept", "reason": "r", "commentary": "c",
            "wrong_if": "w", "conviction": 4, "change": "", "sources": []} | more


def record(day, *views, **more):
    views = [dict(v) for v in views]
    sizes = portfolio.size(views, WEEKLY, 0.1, 100_000, 99)
    return {"date": day, "data_date": "2026-12-01", "generated_at": f"{day}T00:00:00+00:00", "by": "claude", "commentary": "text", "views": views, "removed": []} | sizes | more


def test_volatility_is_that_of_one_year_of_weekly_returns():
    closes = CLOSES["A"]
    expected = [closes[i] / closes[i - 5] - 1 for i in range(len(closes) - 261, len(closes))]
    assert portfolio.annual_vol(WEEKLY["A"]) == pytest.approx(statistics.stdev(expected) * math.sqrt(52))
    assert portfolio.weekly_returns(closes[:100]) is None


def test_long_leg_is_scaled_to_the_volatility_of_the_short_leg():
    m = portfolio.measure({"long": "A", "short": "B"}, WEEKLY)
    assert m["multiplier"] == pytest.approx(m["short_vol"] / m["long_vol"]) and m["multiplier"] > 1.5
    scaled = [m["multiplier"] * value for value in WEEKLY["A"]]
    assert portfolio.annual_vol(scaled) == pytest.approx(m["short_vol"])
    assert m["vol"] == pytest.approx(portfolio.annual_vol([a - b for a, b in zip(scaled, WEEKLY["B"])]))
    short = portfolio.measure({"long": "", "short": "A"}, WEEKLY)
    assert short["vol"] == pytest.approx(portfolio.annual_vol(WEEKLY["A"])) and short["returns"][0] == -WEEKLY["A"][0]


def test_every_view_adds_the_same_risk_and_legs_keep_their_ratio():
    views = [view(1, "A", "B"), view(2, "C"), view(3, "", "A"), view(4, "D", "C")]
    out = portfolio.size(views, WEEKLY, 0.1, 100_000, 99)
    assert [v["risk"] for v in views] == pytest.approx([0.25] * 4, abs=1e-3)
    assert sum(v["erc_weight"] for v in views) == pytest.approx(1, abs=1e-5)
    assert views[0]["long_weight"] / -views[0]["short_weight"] == pytest.approx(views[0]["multiplier"], rel=1e-3)
    assert out["weights"]["A"] == pytest.approx(views[0]["long_weight"] + views[2]["short_weight"], abs=1e-5)
    returns = [sum(w * WEEKLY[s][i] for s, w in out["weights"].items()) for i in range(len(WEEKLY["A"]))]
    assert portfolio.annual_vol(returns) == pytest.approx(0.1, rel=1e-3)  # the target
    assert out["amounts"]["A"] == pytest.approx(out["weights"]["A"] * 100_000, abs=0.2)
    assert portfolio.size([], WEEKLY, 0.1, 100_000, 99)["weights"] == {}


def test_leverage_is_capped_and_the_risk_split_stays_equal():
    views = [view(1, "C", "D"), view(2, "", "C"), view(3, "A")]
    free = portfolio.size([dict(v) for v in views], WEEKLY, 0.1, 100_000, 99)
    capped = portfolio.size(views, WEEKLY, 0.1, 100_000, free["gross"] / 2)
    assert not free["capped"] and free["vol"] == pytest.approx(0.1)
    assert capped["capped"] and capped["gross"] == pytest.approx(free["gross"] / 2, abs=1e-5) and capped["vol"] == pytest.approx(0.05, abs=1e-5)
    assert [v["risk"] for v in views] == pytest.approx([1 / 3] * 3, abs=1e-3)


def test_uncorrelated_views_are_weighted_by_inverse_volatility():
    assert portfolio.erc([[0.04, 0], [0, 0.01]]) == pytest.approx([1 / 3, 2 / 3])


def test_weights_earn_from_the_day_after_they_are_traded():
    first, second = record("2026-12-29", view(1, "A")), record("2026-12-30", view(2, "", "B"))
    rows = portfolio.performance([first, second], CLOSES, CALENDAR)["rows"]
    move = lambda symbol, day: (c := CLOSES[symbol])[(i := CALENDAR.index(day))] / c[i - 1] - 1
    assert [row["date"] for row in rows] == ["2026-12-29", "2026-12-30", "2026-12-31"]
    assert rows[0]["return"] == 0 and rows[1]["return"] == pytest.approx(first["weights"]["A"] * move("A", date(2026, 12, 30)))
    assert rows[2]["return"] == pytest.approx(second["weights"]["B"] * move("B", date(2026, 12, 31)))
    assert rows[2]["total_profit"] == pytest.approx(100_000 * (rows[1]["return"] + rows[2]["return"]))  # added up, not compounded
    assert len(portfolio.performance([first], CLOSES, weekdays(date(2026, 12, 1), date(2026, 12, 28)))["rows"]) == 0


def test_weights_wait_for_new_york_to_open_after_a_holiday():
    records = [record(day, view(1, "A")) for day in ("2026-12-24", "2026-12-25", "2026-12-28")]
    trades = portfolio.traded_on(records, CALENDAR)
    assert {day.isoformat(): r["date"] for day, r in trades.items()} == {"2026-12-24": "2026-12-24", "2026-12-28": "2026-12-28"}


@pytest.mark.parametrize("now, day", [
    ("2026-12-29T02:00", "2026-12-29"), ("2026-12-28T22:30", "2026-12-29"), ("2026-12-25T23:00", "2026-12-28"),
    ("2026-12-27T12:00", "2026-12-28"), ("2026-12-28T20:30", "2026-12-28"), ("2026-12-28T21:30", "2026-12-29")])
def test_weights_are_for_the_next_close_still_ahead(now, day):
    assert ideas.trade_day(datetime.fromisoformat(now + "+00:00")).isoformat() == day


def test_a_day_is_reviewed_once_and_a_monday_twice():
    at = lambda text: datetime.fromisoformat(text + "+00:00")
    last = {"date": "2026-12-28", "data_date": "2026-12-25", "by": "claude", "views": [], "generated_at": "2026-12-25T23:00:00+00:00"}  # Saturday in Singapore
    assert not ideas.review_due(last, "2026-12-25", at("2026-12-26T23:00"))
    assert not ideas.review_due(last, "2026-12-25", at("2026-12-27T18:23"))  # the weekend briefing is not written yet
    assert ideas.review_due(last, "2026-12-25", at("2026-12-27T22:30"))  # Monday morning
    assert not ideas.review_due(last | {"generated_at": "2026-12-27T22:30:00+00:00"}, "2026-12-25", at("2026-12-28T06:00"))
    assert not ideas.review_due(last, "2026-12-25", at("2026-12-28T21:30"))  # Monday's close is not in yet
    assert ideas.review_due(last, "2026-12-28", at("2026-12-28T22:30"))
    assert ideas.review_due(last | {"by": "carried"}, "2026-12-25", at("2026-12-26T23:00"))
    assert ideas.review_due(None, "2026-12-25", at("2026-12-26T23:00"))


def answer(reviews=(), new=()):
    base = {"reason": "why", "commentary": "long text", "wrong_if": "x", "conviction": 3, "source_ids": [0, 0, 9]}
    return ideas.Recommendation.model_validate({"positioning": "text", "reviews": [base | {"change": "since", "challenge": "against", "holds": True} | r for r in reviews],
                                                "new_ideas": [base | {"long": "", "short": ""} | n for n in new]})


def test_views_are_kept_updated_removed_and_added():
    last = {"views": [view(1, "A"), view(2, "B"), view(3, "C", "D"), view(4, "GONE")]}
    headlines = [{"title": "T", "link": "https://x", "source": "S", "time": "2026-12-28T00:00:00+00:00", "symbol": "A"}]
    views, removed, following = ideas.apply(
        answer([{"idea": 1}, {"idea": 2, "holds": False, "change": "over"}],
               [{"long": "A", "short": "B"}, {"long": "D", "short": "C"}, {"long": "A"}, {"long": "ZZZ"}, {"long": "A", "short": "A"}, {}, {"long": "XSGD"}]),
        last, headlines, WEEKLY, NAMES, 5, "2026-12-29")
    assert [(v["idea"], v["status"], v["conviction"]) for v in views] == [(1, "changed", 3), (3, "kept", 4), (5, "new", 3)]
    assert views[0]["opened"] == "2026-12-01" and len(views[0]["sources"]) == 1
    assert views[-1]["name"] == "Long Aland, short Bland" and following == 6
    assert [(item["idea"], item["change"]) for item in removed] == [(2, "over"), (4, "Its prices are no longer available.")]


def test_names_say_what_a_currency_is_against():
    names = {"EURSGD": "Euro", "USDSGD": "US dollar"}
    assert ideas.view_name("EURSGD", "", names) == "Long Euro vs SGD"
    assert ideas.view_name("EURSGD", "USDSGD", names) == "Long Euro, short US dollar"


def test_the_stored_tables_have_one_row_per_view_and_day():
    records = [record("2026-12-29", view(1, "A", "B"), view(2, "C")), record("2026-12-30", view(1, "A", "B"))]
    results = portfolio.performance(records, CLOSES, CALENDAR)
    texts = ideas.tables(records, results)
    rows = [line.split(",") for line in texts["views"].splitlines()]
    assert rows[0][:6] == ["date", "idea", "opened", "status", "long_asset", "short_asset"] and rows[1][:2] == ["2026-12-29", "1"] and rows[1][4:6] == ["A", "B"]
    assert len(rows) == 4 and len(texts["weights"].splitlines()) == 6
    page = ideas.for_page(records, results)
    assert page["timeline"]["amounts"]["C"][1] == 0 and len(page["performance"]["profit"]) == 3
    json.dumps(page)


def test_briefing_text_is_read_whatever_its_sections_are_called(tmp_path):
    (tmp_path / "2026-12-24.json").write_text(json.dumps({"headline": "Older.", "overview": "Then.", "generated_at": "2026-12-25T00"}))
    (tmp_path / "2026-12-28.json").write_text(json.dumps({"headline": "Same", "overview": "one.", "generated_at": "2026-12-29T00"}))
    today = {"as_of": "2026-12-28", "generated_at": "2026-12-29T00", "by": "claude", "headline": "Now.", "overview": "Today.", "extra": [{"title": "Big", "text": "Story", "sources": [{"title": "no"}]}]}
    text = "\n".join(ideas.briefing_lines(today, tmp_path))
    assert "Story" in text and "2026-12-24: Older. Then." in text and "Same one." not in text and "no" not in text.split()


def test_a_failed_call_keeps_the_views_and_updates_their_sizes(tmp_path, monkeypatch):
    config = {"calendar_symbol": "A", "groups": [{"id": "g", "name": "G", "short": "G", "note": "", "assets": [{"symbol": s, "name": s} for s in "ABCD"]}]}
    for name, value in {"SITE_DATA": tmp_path, "SITE_HISTORY": tmp_path / "h", "FOLDER": tmp_path / "p", "STORE": tmp_path / "p/days.json", "SUMMARIES": tmp_path / "s",
                        "load_config": lambda: config, "carry": Carry, "read_series": lambda s: dict(zip(CALENDAR, CLOSES[s])), "theme_headlines": lambda now: []}.items():
        monkeypatch.setattr(ideas, name, value)
    now = datetime.now(timezone.utc)
    ideas.write_json(tmp_path / "screener.json", {"as_of": "2026-12-31", "groups": [{"id": "g", "name": "G", "note": "", "assets": []}]})
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(ideas, "trade_day", lambda now: date(2027, 1, 1))
    ideas.main()
    assert not (tmp_path / "ideas.json").exists()
    ideas.write_json(tmp_path / "p/days.json", {"next_id": 3, "days": [record("2026-12-30", view(1, "A", "B"), view(2, "C"))]})
    ideas.main()
    page = json.loads((tmp_path / "ideas.json").read_text())
    assert page["by"] == "carried" and page["date"] == "2027-01-01" and len(page["views"]) == 2 and len(page["timeline"]["dates"]) == 2
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setattr(ideas, "market_context", lambda *a: "")
    monkeypatch.setattr(ideas, "pattern_lines", lambda *a: [])
    seen = []
    monkeypatch.setattr(ideas, "ask_claude", lambda prompt: seen.append(prompt) or (answer([{"idea": 1}, {"idea": 2, "holds": False}], [{"long": "D"}]), "m"))
    ideas.main()  # the retry replaces the carried day
    page = json.loads((tmp_path / "ideas.json").read_text())
    assert "Idea 1: view 1" in seen[0] and page["by"] == "claude" and [v["idea"] for v in page["views"]] == [1, 3] and len(page["timeline"]["dates"]) == 2


def test_themes_are_configured():
    themes = json.loads((ROOT / "config/ideas.json").read_text())["themes"]
    assert len({t["name"] for t in themes}) == len(themes) and all(t["news"] for t in themes)


def test_currencies_are_long_only_against_sgd():
    weekly, names = WEEKLY | {"YSGD": WEEKLY["A"], "ZSGD": WEEKLY["B"]}, NAMES | {"YSGD": "Y", "ZSGD": "Z"}
    last = {"views": [view(1, "YSGD", "ZSGD"), view(2, "", "YSGD"), view(3, "A", "B")]}
    new = [{"long": "ZSGD", "short": "YSGD"}, {"short": "ZSGD"}, {"long": "ZSGD", "short": "A"}, {"long": "A", "short": "ZSGD"}, {"long": "ZSGD"}]
    views, removed, _ = ideas.apply(answer([{"idea": 1}], new), last, [], weekly, names, 4, "2026-12-29")
    assert [(v["long"], v["short"]) for v in views] == [("A", "B"), ("ZSGD", "")]
    assert [item["idea"] for item in removed] == [1, 2] and removed[0]["change"] == ideas.CURRENCY_RULE
    kept, gone = ideas.carried(last, weekly)
    assert [v["idea"] for v in kept] == [3] and [item["idea"] for item in gone] == [1, 2]
    day = {"date": "2026-12-29", "data_date": "2026-12-28", "by": "claude", "generated_at": "2026-12-29T02:00:00+00:00"}
    now = datetime(2026, 12, 29, 4, tzinfo=timezone.utc)
    assert ideas.review_due(day | last, "2026-12-28", now) and not ideas.review_due(day | {"views": views}, "2026-12-28", now)


def test_correlations_are_shrunk_but_volatilities_are_not():
    series = [WEEKLY["A"], WEEKLY["B"]]
    raw, shrunk = portfolio.covariance(series), portfolio.covariance(series, 0.25)
    assert shrunk[0][0] == raw[0][0] and shrunk[0][1] == pytest.approx(0.75 * raw[0][1])


def test_dividends_and_interest_are_added_to_the_price_return():
    calendar, closes = [date(2026, 12, 24), date(2026, 12, 25), date(2026, 12, 28)], {"TLT": [100.0, 100.0, 99.0], "AUDSGD": [0.9, 0.9, 0.9]}
    store = {"dividends": {"TLT": {"2026-12-28": 1.0}}, "rates": {"USD": {"2026-12-01": 3.65}, "AUD": {"2026-12-20": 4.65, "2026-12-28": 9.0}, "SGD": {"2026-12-01": 1.0}}}
    earned = carry.income(store, closes, calendar)
    assert earned("TLT", 2) == (pytest.approx(0.01), pytest.approx(-0.0003))  # three days of interest over a weekend
    assert earned("AUDSGD", 2) == (0.0, pytest.approx(0.0365 * 3 / 365))
    record = {"date": "2026-12-24", "notional": 1000, "weights": {"TLT": -1.0}, "views": [{"idea": 1, "long": "", "short": "TLT", "short_weight": -1.0, "weight": 1.0, "vol": 0.1}]}
    out = portfolio.performance([record], closes, calendar, earned)
    last = out["rows"][-1]
    assert last["price"] == pytest.approx(10) and last["dividends"] == pytest.approx(-10) and last["interest"] == pytest.approx(0.3)
    assert last["total_profit"] == pytest.approx(0.4) and out["ideas"][1] == pytest.approx(0.4)  # one more day of interest on the 25th


def test_drawdown_is_measured_from_the_best_point_in_monthly_sds():
    calendar = weekdays(date(2026, 12, 21), date(2026, 12, 31))[:4]
    record = {"date": "2026-12-21", "notional": 1000, "weights": {"A": 0.5}, "views": [{"idea": 1, "long": "A", "short": "", "long_weight": 0.5, "weight": 0.5, "vol": 0.1}]}
    out = portfolio.performance([record], {"A": [100, 110, 99, 99]}, calendar)
    assert out["drawdowns"][1] == pytest.approx(0.1 / (0.1 * math.sqrt(22 / 261)))
    lines = ideas.view_lines(record | {"views": [view(1, "A") | {"weight": 0.5}]}, [], out, "2026-12-29", 2)
    assert any("DRAWDOWN ALERT for idea 1: it is 3.4 SD" in line for line in lines)
    assert not any("ALERT" in line for line in ideas.view_lines(record | {"views": [view(1, "A") | {"weight": 0.5}]}, [], out, "2026-12-29", 4))


def test_conviction_cannot_rise_in_a_drawdown():
    last = {"views": [view(1, "A") | {"conviction": 2}, view(2, "B") | {"conviction": 2}]}
    views, _, _ = ideas.apply(answer([{"idea": 1, "conviction": 5}, {"idea": 2, "conviction": 5}]), last, [], WEEKLY, NAMES, 3, "2026-12-29", {1})
    assert [(v["conviction"], v["challenge"]) for v in views] == [(2, "against"), (5, "")]


def test_rate_sources_are_read():
    assert carry.parse_sofr({"refRates": [{"effectiveDate": "2026-12-24", "percentRate": 4.22}]}) == {"2026-12-24": 4.22}
    body = {"Data": {"row": [{"rowText": "Other", "columns": []}, {"rowText": "SORA", "columns": [{"key": "2026 Nov", "value": "1.39"}]}]}}
    assert carry.parse_singstat(body, "SORA") == {"2026-12-01": 1.39}
    text = "FREQ,REF_AREA,TIME_PERIOD,OBS_VALUE\nD,XM,2026-12-23,2.0\nD,XM,2026-12-24,NaN\nD,US,2026-12-23,4.1\n"
    assert carry.parse_bis(text, {"EUR": "XM"}) == {"EUR": {"2026-12-23": 2.0}}
    chart = {"meta": {"exchangeTimezoneName": "America/New_York"}, "events": {"dividends": {"1": {"amount": 0.326, "date": 1797604200}}}}
    assert carry.parse_dividends(chart) == {"2026-12-18": 0.326}


def test_missing_rates_are_named():
    assert carry.missing({"rates": {"SGD": {}, "TWD": {}}}, ["TLT", "TWDSGD", "AUDSGD"]) == ["AUD", "USD"]


def test_every_currency_has_a_rate_source():
    config = json.loads((ROOT / "config/carry.json").read_text())
    listed = {a["symbol"][:3] for _, a in assets(load_config()) if a["symbol"].endswith("SGD")}
    assert listed == {"USD", *config["bis"], *config["fixed"]}


def test_track_record_ignores_weights_and_the_volatility_ratio():
    year, history = weekdays(date(2025, 1, 1), date(2026, 12, 24)), {}
    for i, symbol in enumerate("AB"):
        history[symbol] = [100 + 10 * math.sin(k * (0.7 + i)) for k in range(len(year))]
    calendar = year[-4:]
    pair = view(1, "A", "B", opened="2026-12-21") | {"long_weight": 0.3, "short_weight": -0.9, "weight": 0.9, "vol": 0.1}
    short = view(2, "", "B", opened="2026-12-21") | {"short_weight": -0.2, "weight": 0.2, "vol": 0.1}
    new = view(3, "A", opened="2026-12-24")
    record = {"date": "2026-12-21", "notional": 1000, "weights": {"A": 0.3, "B": -1.1}, "views": [pair, short]}
    out = portfolio.performance([record], {"A": [100, 110, 99, 105], "B": [50, 50, 51, 52]}, calendar)
    track = portfolio.track_record([pair, short, new], out["standalone"], history, year)
    assert set(track) == {"1", "2"} and track["1"]["days"] == 3  # the third opened today and has no return yet
    assert track["1"]["return"] == pytest.approx(0.05 - 0.04) and track["2"]["return"] == pytest.approx(-0.04)
    weekly = [portfolio.weekly_returns(history[symbol]) for symbol in "AB"]
    vol = portfolio.annual_vol([a - b for a, b in zip(*weekly)])
    assert track["1"]["sharpe"] == pytest.approx(0.01 * 261 / 3 / vol, abs=0.005)
    closed = portfolio.track_record([short | {"closed": "2026-12-23"}], out["standalone"], history, year)["2"]
    vol = portfolio.annual_vol(portfolio.weekly_returns(history["B"][:-1]))
    assert closed["days"] == 2 and closed["sharpe"] == pytest.approx(-0.04 * 261 / 2 / vol, abs=0.005)


def test_closed_views_are_listed_latest_first_and_stop_earning():
    days = [record("2026-12-21", view(1, "A"), view(2, "B")), record("2026-12-22", view(2, "B"), view(3, "C")), record("2026-12-24", view(3, "C"))]
    days[1]["removed"] = [{"idea": 1, "name": "view 1", "opened": "2026-12-01", "change": "faded"}]
    closed = portfolio.closed_views(days)
    assert [(v["idea"], v["closed"], v["change"]) for v in closed] == [(2, "2026-12-24", ""), (1, "2026-12-22", "faded")]
    calendar = weekdays(date(2026, 12, 21), date(2026, 12, 24))
    out = portfolio.performance(days, {"A": [100, 110, 200, 300], "B": [50, 50, 50, 55], "C": [10, 10, 10, 10]}, calendar)
    assert out["standalone"][1] == pytest.approx(0.1) and out["standalone"][2] == pytest.approx(0.1)  # the closing day still counts
