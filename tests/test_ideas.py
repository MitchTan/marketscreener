import json
import math
import random
import statistics
from datetime import date, datetime, timedelta, timezone

import pytest

from pipeline import archive, carry, common, ideas, portfolio, styles, vault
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
    ("2026-12-27T12:00", "2026-12-28"), ("2026-12-28T19:59", "2026-12-28"), ("2026-12-28T20:00", "2026-12-29"), ("2026-07-08T18:59", "2026-07-08"),
    ("2026-11-27T17:59", "2026-11-27"), ("2026-11-27T18:00", "2026-11-30"), ("2026-12-24T18:00", "2026-12-25"), ("2026-12-28T21:30", "2026-12-29")])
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
    base = {"reason": "why", "commentary": "long text", "wrong_if": "x", "conviction": 3, "expected_move": 2.04, "horizon_days": 900, "source_ids": [0, 0, 9]}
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


SETTINGS = {"start": "s", "notional": 100_000, "target_vol": 0.1, "max_leverage": 2, "correlation_shrink": 0.25, "drawdown_sd": 2,
            "all_weather": [{"name": "One", "why": "w", "assets": ["A", "B"]}, {"name": "Two", "why": "w", "assets": ["C", "GONE"]}]}
STYLE = {style.id: style for style in styles.STYLES}


@pytest.fixture
def run(tmp_path, monkeypatch):
    """Runs the step on a given day. answers holds what Claude returns for each style, and an absent style fails."""
    config = {"calendar_symbol": "A", "groups": [{"id": "g", "name": "G", "short": "G", "note": "", "assets": [{"symbol": s, "name": s} for s in "ABCD"]}]}
    for name, value in {"SITE_DATA": tmp_path, "SITE_HISTORY": tmp_path / "h", "FOLDER": tmp_path / "p", "SUMMARIES": tmp_path / "s", "ROOT": tmp_path,
                        "load_config": lambda: config, "carry": Carry, "read_series": lambda s: dict(zip(CALENDAR, CLOSES[s])), "theme_headlines": lambda now: [],
                        "market_context": lambda *a: "THE DATA", "pattern_lines": lambda *a: []}.items():
        monkeypatch.setattr(ideas, name, value)
    ideas.write_json(tmp_path / "config/ideas.json", SETTINGS)
    seen = []

    def go(day, as_of, **answers):
        def ask(prompt, system="", schema=None):
            text = prompt if isinstance(prompt, str) else "\n".join(block["text"] for block in prompt)
            style = next((s.id for s in styles.STYLES if s.brief and s.brief in text), "macro")
            seen.append((style, prompt))
            if style not in answers:
                raise RuntimeError("no answer")
            return answers[style], "m"

        monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
        monkeypatch.setattr(ideas, "ask_claude", ask)
        monkeypatch.setattr(ideas, "trade_day", lambda now: date.fromisoformat(day))
        ideas.write_json(tmp_path / "screener.json", {"as_of": as_of, "groups": [{"id": "g", "name": "G", "note": "", "assets": []}]})
        seen.clear()
        ideas.main()
        page = json.loads((tmp_path / "ideas.json").read_text())
        return {p["id"]: p for p in page["portfolios"]}, page["comparison"], list(seen)

    go.folder = tmp_path
    return go


def test_a_failed_call_keeps_the_views_and_updates_their_sizes(run):
    pages, _, _ = run("2026-12-30", "2026-12-29")
    assert list(pages) == ["weather"]  # the only one that needs no answer
    ideas.write_json(run.folder / "p/days.json", {"next_id": 3, "start": "s", "days": [record("2026-12-30", view(1, "A", "B"), view(2, "C"))]})
    page = run("2027-01-01", "2026-12-31")[0]["macro"]
    assert page["by"] == "carried" and page["date"] == "2027-01-01" and len(page["views"]) == 2 and len(page["timeline"]["dates"]) == 2
    pages, _, seen = run("2027-01-01", "2026-12-31", macro=answer([{"idea": 1}, {"idea": 2, "holds": False}], [{"long": "D"}]))  # the retry replaces the carried day
    page = pages["macro"]
    assert seen[0][0] == "macro" and "Idea 1: view 1" in seen[0][1] and page["by"] == "claude"
    assert [v["idea"] for v in page["views"]] == [1, 3] and len(page["timeline"]["dates"]) == 2


def style_answer(reviews=(), new=()):
    base = {"reason": "why", "commentary": "long text", "signs": "sign", "wrong_if": "x", "conviction": 3, "expected_move": 2.04, "horizon_days": 900, "source_ids": [0]}
    return styles.StyleAnswer.model_validate({"positioning": "text", "reviews": [base | {"change": "since", "challenge": "", "holds": True, "fresh_news": False} | r for r in reviews],
                                              "new_ideas": [base | {"title": "", "long": [], "short": []} | n for n in new]})


def test_every_style_keeps_its_own_record_and_schedule(run):
    first = {"macro": answer(new=[{"long": "A"}]), "sentiment": style_answer(new=[{"long": ["B"]}]), "horizon": style_answer(new=[{"long": ["C"], "short": ["D"]}]),
             "thematic": style_answer(new=[{"title": "Big theme", "long": ["A", "B"], "short": ["C"]}]), "contrarian": style_answer()}
    pages, compared, seen = run("2026-12-30", "2026-12-29", **first)
    assert list(pages) == [style.id for style in styles.STYLES] and [who for who, _ in seen] == ["macro", "sentiment", "horizon", "thematic", "contrarian"]
    shared = {prompt[0]["text"] for who, prompt in seen if who != "macro"}
    assert len(shared) == 1 and all(prompt[0]["cache_control"] and "view" not in prompt[0]["text"] for who, prompt in seen if who != "macro")
    assert pages["thematic"]["views"][0]["name"] == "Big theme" and pages["contrarian"]["views"] == [] and pages["sentiment"]["days_left"] == {"1": 10}
    pages, compared, seen = run("2026-12-31", "2026-12-30", **first)
    assert "horizon" not in [who for who, _ in seen] and pages["horizon"]["by"] == "held" and pages["horizon"]["reviewed"] == "2026-12-30"
    assert compared["today"]["macro"]["macro"] == 1 and compared["today"]["macro"]["contrarian"] is None
    assert compared["realised"] is None and compared["stats"]["macro"]["sharpe"] is None
    assert sorted(p.name for p in (run.folder / "p").glob("*days.json")) == ["contrarian-days.json", "days.json", "horizon-days.json", "sentiment-days.json", "thematic-days.json", "weather-days.json"]


def test_one_failing_style_does_not_stop_the_others(run, monkeypatch):
    real = ideas.new_record
    monkeypatch.setattr(ideas, "new_record", lambda style, *a: 1 / 0 if style.id == "sentiment" else real(style, *a))
    with pytest.raises(SystemExit, match="Sentiment"):
        run("2026-12-30", "2026-12-29", macro=answer(new=[{"long": "A"}]))
    assert [p["id"] for p in json.loads((run.folder / "ideas.json").read_text())["portfolios"]] == ["macro", "weather"]


def test_the_long_horizon_review_is_weekly_and_retried(monkeypatch):
    now = datetime(2026, 12, 29, 4, tzinfo=timezone.utc)
    done = lambda day, by, data: {"date": day, "by": by, "data_date": data, "views": [], "generated_at": f"{day}T00:00:00+00:00"}

    def step(records, day, as_of):
        monkeypatch.setattr(ideas, "trade_day", lambda _: date.fromisoformat(day))
        return ideas.next_step(STYLE["horizon"], records, as_of, now)

    wednesday = [done("2026-12-30", "claude", "2026-12-29")]
    assert step([], "2026-12-30", "2026-12-29") == "review"
    assert step(wednesday, "2026-12-30", "2026-12-29") is None
    assert step(wednesday, "2026-12-31", "2026-12-29") is None  # the new close is not in yet
    assert step(wednesday, "2026-12-31", "2026-12-30") == "hold"
    assert step(wednesday, "2027-01-04", "2027-01-01") == "review"  # Saturday morning in Singapore, for Monday
    failed = wednesday + [done("2027-01-04", "carried", "2027-01-01")]
    assert step(failed, "2027-01-04", "2027-01-01") == "review" and step(failed, "2027-01-05", "2027-01-04") == "review"


def test_sentiment_views_need_fresh_news_and_stop_at_a_loss():
    style, held = STYLE["sentiment"], {"signs": "s", "refreshed": "2026-12-15", "refreshed_at": "2026-12-15T00:00:00+00:00"}
    last = {"date": "2026-12-28", "removed": [], "views": [view(i, symbol) | held for i, symbol in enumerate("ABCD", 1)]}
    headlines = [{"title": t, "link": "https://x", "source": "S", "time": f"2026-12-{d}T00:00:00+00:00"} for t, d in (("old", 14), ("new", 28))]
    reviews = [{"idea": 1, "fresh_news": True, "source_ids": [1]}, {"idea": 2, "fresh_news": True, "source_ids": [0]}, {"idea": 3, "fresh_news": True, "source_ids": [1], "holds": False},
               {"idea": 4, "holds": False}]
    run_on = lambda day: ideas.apply(style_answer(reviews), last, headlines, WEEKLY, NAMES, 5, day, style=style, now=f"{day}T01:00:00+00:00")
    views, removed, _ = run_on("2026-12-28")  # nine business days in
    assert [(v["idea"], v["refreshed"]) for v in views] == [(1, "2026-12-28"), (2, "2026-12-15"), (4, "2026-12-15")]  # 4 cannot be dropped without news
    assert views[1]["conviction"] == 4 and [item["idea"] for item in removed] == [3]
    views, removed, _ = run_on("2026-12-29")  # the tenth
    assert [v["idea"] for v in views] == [1] and {item["idea"]: item["change"] for item in removed}[2] == "Closed by rule: 10 business days without fresh news."
    rest, out = ideas.stopped(last, {"drawdowns": {1: 1.6, 2: 1.4}}, style)
    assert [v["idea"] for v in rest["views"]] == [2, 3, 4] and out[0]["stopped"] == ["A"] and "1.6 SD" in out[0]["change"]
    views, _, _ = ideas.apply(style_answer(new=[{"long": ["A"]}, {"short": ["B"]}]), None, [], WEEKLY, NAMES, 5, "2026-12-28", style=style, now="x", blocked=[{"A"}])
    assert [v["short"] for v in views] == ["B"]
    assert ideas.stopped(last, {"drawdowns": {1: 9}}, STYLE["horizon"]) == (last, [])


def test_baskets_need_three_to_five_assets_and_never_short_a_currency():
    weekly, names = WEEKLY | {"YSGD": WEEKLY["A"]}, NAMES | {"YSGD": "Y"}
    make = lambda *new, **kw: ideas.apply(style_answer(new=[{"title": "T"} | n for n in new]), None, [], weekly, names, 1, "2026-12-29", style=STYLE["thematic"])[0]
    good = {"long": ["A", "YSGD"], "short": ["C"]}
    assert [v["basket"] for v in make(good, good)] == [{"A": 1, "YSGD": 1, "C": -1}]
    bad = [{"long": ["A", "B"]}, {"long": ["A", "B"], "short": ["YSGD"]}, {"long": ["A", "B"], "short": ["A"]}, {"long": ["A", "B", "XSGD"]}, {"long": ["A", "B", "ZZZ"]}, good | {"title": ""}]
    assert make(*bad) == []
    single = ideas.apply(style_answer(new=[{"long": ["A", "B"]}, {"long": ["A"], "short": ["B"]}]), None, [], weekly, names, 1, "2026-12-29", style=STYLE["contrarian"])[0]
    assert [(v["long"], v["short"], v["signs"]) for v in single] == [("A", "B", "sign")]


def test_a_basket_counts_as_one_view_with_equal_risk_inside():
    views = [view(1, basket={"A": 1, "B": 1, "C": -1}), view(2, "D")]
    out = portfolio.size(views, WEEKLY, 0.1, 100_000, 99)
    assert [v["risk"] for v in views] == pytest.approx([0.5, 0.5], abs=1e-3)
    held = portfolio.positions(views[0])
    assert held["C"] < 0 < held["A"] and sum(map(abs, held.values())) == pytest.approx(views[0]["weight"], abs=1e-5)
    returns = [sum(w * WEEKLY[s][i] for s, w in held.items()) for i in range(len(WEEKLY["A"]))]
    parts = [statistics.covariance([held[s] * r for r in WEEKLY[s]], returns) for s in held]
    assert parts == pytest.approx([sum(parts) / 3] * 3, rel=1e-3)
    results = portfolio.performance([record("2026-12-29", *views)], CLOSES, CALENDAR)
    grown = {s: CLOSES[s][-1] / CLOSES[s][CALENDAR.index(date(2026, 12, 29))] - 1 for s in "ABC"}
    first = record("2026-12-29", *views)["views"][0]
    assert results["standalone"][1] == pytest.approx(sum(u * grown[s] for s, u in portfolio.units(first).items()))
    assert results["ideas"][1] + results["ideas"][2] == pytest.approx(results["rows"][-1]["total_profit"], abs=0.5)
    assert "1" in portfolio.track_record(views, results["standalone"], CLOSES, CALENDAR) or views[0]["opened"] > "2026-12-31"
    rows = [line.split(",") for line in ideas.tables([record("2026-12-29", *views)], results)["views"].splitlines()]
    assert [row[4:6] for row in rows[1:]] == [["A", ""], ["B", ""], ["", "C"], ["D", ""]]


def test_all_weather_rebalances_monthly_and_when_its_groups_change(run):
    weights = lambda pages: pages["weather"]["weights"]
    first = run("2026-12-30", "2026-12-29")[0]
    assert [v["name"] for v in first["weather"]["views"]] == ["One", "Two"] and all(w > 0 for w in weights(first).values()) and "GONE" not in weights(first)
    second = run("2026-12-31", "2026-12-30")[0]
    assert weights(second) == weights(first) and second["weather"]["reviewed"] == "2026-12-30" and second["weather"]["date"] == "2026-12-31"
    third = run("2027-01-01", "2026-12-31")[0]
    assert weights(third) != weights(first) and third["weather"]["reviewed"] == "2027-01-01" and third["weather"]["views"][0]["opened"] == "2026-12-30"
    last = {"date": "2026-12-30", "views": first["weather"]["views"]}
    assert not styles.rebalance_due(last, "2026-12-31", SETTINGS["all_weather"], WEEKLY)
    assert styles.rebalance_due(last, "2026-12-31", [{"name": s, "why": "", "assets": [s]} for s in "ABC"], WEEKLY)


def test_portfolios_are_compared_from_the_day_all_have_started():
    idle = {"turnover": 0, "from_ideas": 0, "from_sizing": 0, "opened": 0, "closed": 0, "views_held": 1}
    rows = lambda *returns, start=0: [idle | {"date": day.isoformat(), "return": r} for day, r in zip(CALENDAR[start:], returns)]
    out = portfolio.compare({"x": {"rows": rows(0, .5, .02, -.03, .01), "weights": {"A": 1.0}}, "y": {"rows": rows(0, .01, .01, -.01, start=1), "weights": {"A": -2.0}},
                             "z": {"rows": [], "weights": {}}}, WEEKLY)
    assert out["days"] == 3 and out["stats"]["x"]["return"] == pytest.approx(0) and out["stats"]["x"]["drawdown"] == pytest.approx(.03)
    assert out["today"]["x"]["y"] == -1 and out["today"]["x"]["z"] is None and "z" not in out["stats"]
    long = [.01, -.02, .015, .005] * 6
    out = portfolio.compare({"x": {"rows": rows(0, *long), "weights": {}}, "y": {"rows": rows(0, *(-v for v in long)), "weights": {}}}, WEEKLY)
    assert out["realised"]["x"]["y"] == -1 and out["stats"]["x"]["sharpe"] == pytest.approx(statistics.mean(long) / statistics.stdev(long) * math.sqrt(261), abs=0.01)


def test_turnover_is_two_way_and_split_into_ideas_and_sizing():
    days = weekdays(date(2026, 12, 21), date(2026, 12, 24))
    made = lambda day, **legs: {"date": day, "notional": 1000, "weights": {s: sum(w for name, (sym, w) in legs.items() if sym == s) for s in {sym for sym, _ in legs.values()}},
                                "views": [{"idea": int(name[1:]), "long": sym, "short": "", "long_weight": w, "weight": w, "vol": .1} for name, (sym, w) in legs.items()]}
    records = [made("2026-12-21", v1=("A", .5), v2=("B", .5)), made("2026-12-22", v1=("A", .5), v2=("B", .5)), made("2026-12-23", v1=("A", .4), v3=("C", .3))]
    closes = {"A": [100, 110, 110, 110], "B": [100] * 4, "C": [100] * 4}
    rows = portfolio.performance(records, closes, days)["rows"]
    assert [row["turnover"] for row in rows] == pytest.approx([1, .05, .9, 0])  # A has grown to 0.55, then A -0.1, B -0.5, C +0.3
    assert [row["from_ideas"] for row in rows] == pytest.approx([1, 0, .8, 0]) and rows[2]["from_sizing"] == pytest.approx(.1)
    assert (rows[2]["opened"], rows[2]["closed"], rows[2]["views_held"]) == (1, 1, 2)
    out = portfolio.turnover(rows)
    assert out["days"] == 3 and out["portfolio"] == pytest.approx(.95) and out["ideas"] == pytest.approx(1)  # one opened, one closed, two held
    assert portfolio.turnover(rows[:1])["days"] == 0 and portfolio.turnover([])["ideas"] is None


def test_the_benchmark_uses_known_funds_and_every_brief_reaches_claude():
    known = {asset["symbol"] for _, asset in assets(load_config())}
    groups = json.loads((ROOT / "config/ideas.json").read_text())["all_weather"]
    assert len(groups) == 4 and all(set(group["assets"]) <= known for group in groups)
    assert len({style.id for style in styles.STYLES}) == 6 and all(style.brief and style.signs for style in styles.STYLES[1:-1])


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


def test_a_feed_replaces_the_fixed_rate_once_it_has_a_later_one():
    fixed = {"2026-12-17": 2.75}
    assert carry.rate_on(fixed, "2026-12-29") == 2.75
    assert carry.rate_on(fixed | {"2026-12-28": 3.0}, "2026-12-29") == 3.0


def archived(run):
    return [json.loads(path.read_text()) for path in sorted((run.folder / "data/archive").glob("*.json"))]


def test_every_review_is_archived_with_what_claude_read(run):
    pages, _, seen = run("2026-12-30", "2026-12-29", macro=answer(new=[{"long": "A"}, {"long": "ZZZ"}]), sentiment=style_answer(new=[{"long": ["B"]}]))
    [saved] = archived(run)
    macro, sentiment = saved["reviews"]["macro"], saved["reviews"]["sentiment"]
    texts = lambda entry: [text.replace(archive.SHARED, saved["market_text"]) for text in entry["prompt"]]
    prompts = dict(seen)
    assert "THE DATA" in saved["market_text"] and "THE DATA" not in "".join(macro["prompt"] + sentiment["prompt"])
    assert texts(macro) == [prompts["macro"]] and texts(sentiment) == [block["text"] for block in prompts["sentiment"]]
    assert macro["instructions"] == ideas.SYSTEM and macro["model"] == "m" and macro["used"] and len(macro["answer"]["new_ideas"]) == 2
    assert [(item["problem"], item["long"]) for item in macro["rejected"]] == [("unknown or unpriced asset", "ZZZ")]
    assert "no answer" in saved["reviews"]["horizon"]["error"]
    assert set(saved["records"]) == {"macro", "sentiment", "weather"} and saved["records"]["macro"]["views"][0]["expected_move"] == 2.0
    assert len(saved["closes"]["values"]["A"]) == len(saved["closes"]["dates"]) == archive.DAYS
    assert archive.Log(datetime(2026, 12, 30), "", "").write(run.folder / "none", {}, {}, []) is None


def test_an_answer_that_comes_after_the_close_is_not_used(run, monkeypatch):
    real = ideas.new_record

    def late(style, *rest):
        if style.id == "macro":
            monkeypatch.setattr(ideas, "trade_day", lambda now: date(2026, 12, 30) if now == rest[2].now else date(2026, 12, 31))
        else:
            monkeypatch.setattr(ideas, "trade_day", lambda now: date(2026, 12, 30))
        return real(style, *rest)

    monkeypatch.setattr(ideas, "new_record", late)
    pages, _, _ = run("2026-12-30", "2026-12-29", macro=answer(new=[{"long": "A"}]), sentiment=style_answer(new=[{"long": ["B"]}]))
    assert set(pages) == {"sentiment", "weather"} and archived(run)[0]["reviews"]["macro"]["used"] is False


def test_expectations_and_versions_are_in_the_views_table(run, monkeypatch):
    monkeypatch.setenv("GITHUB_SHA", "abcdef1234567")
    pages, _, _ = run("2026-12-30", "2026-12-29", macro=answer(new=[{"long": "A"}]))
    rows = [line.split(",") for line in (run.folder / "p/views.csv").read_text().splitlines()]
    row = dict(zip(rows[0], rows[1], strict=True))
    assert (row["expected_move"], row["horizon_days"], row["by"], row["model"], row["code"]) == ("2.0", "261", "claude", "m", "abcdef1")
    assert row["instructions"] == ideas.fingerprint(ideas.SYSTEM, "") and pages["macro"]["changes"] == []
    monkeypatch.setattr(ideas, "SYSTEM", ideas.SYSTEM + " More.")
    pages, _, seen = run("2026-12-31", "2026-12-30", macro=answer([{"idea": 1}]))
    assert pages["macro"]["changes"] == [{"date": "2026-12-31", "what": ["instructions"]}] and "Expected at the last review: +2.0% over 261" in seen[0][1]


def test_the_first_reviews_get_the_version_they_were_made_with():
    records = [record("2026-12-29", view(1, "A"), model="m"), record("2026-12-30", view(1, "A"), model="m")]
    ideas.fill_versions(STYLE["macro"], records)
    assert [r["version"]["code"] for r in records] == ["e74501b", "01fe1a8"] and ideas.version_changes(records) == [{"date": "2026-12-30", "what": ["instructions"]}]


def test_a_view_without_fresh_news_still_gets_its_first_expectation():
    held = {"signs": "s", "refreshed": "2026-12-28", "refreshed_at": "2026-12-28T00:00:00+00:00"}
    last = {"date": "2026-12-28", "views": [view(1, "A") | held, view(2, "B") | held | {"expected_move": 9.0, "horizon_days": 5}]}
    views, _, _ = ideas.apply(style_answer([{"idea": 1}, {"idea": 2}]), last, [], WEEKLY, NAMES, 3, "2026-12-29", style=STYLE["sentiment"], now="x")
    assert [(v["expected_move"], v["conviction"]) for v in views] == [(2.0, 4), (9.0, 4)]


def test_an_asset_taken_off_the_list_keeps_its_past_profit(run, monkeypatch):
    first = {"macro": answer(new=[{"long": "A"}, {"long": "D"}])}
    run("2026-12-28", "2026-12-25", **first)
    before = run("2026-12-30", "2026-12-29")[0]["macro"]["performance"]
    config = {"calendar_symbol": "A", "groups": [{"id": "g", "name": "G", "short": "G", "note": "", "assets": [{"symbol": s, "name": s} for s in "ABC"]}]}
    monkeypatch.setattr(ideas, "load_config", lambda: config)
    page = run("2026-12-31", "2026-12-30")[0]["macro"]
    assert page["performance"]["profit"][:len(before["profit"])] == before["profit"]
    assert [v["long"] for v in page["views"]] == ["A"] and page["removed"][0]["change"] == ideas.NO_PRICES
    monkeypatch.setattr(common, "HELD", run.folder / "p/assets.json")
    assert set(common.held_series()) == {"A", "B", "C", "D"}


def test_archive_files_are_encrypted_one_by_one(tmp_path, monkeypatch):
    monkeypatch.setattr(vault, "ROOT", tmp_path)
    ideas.write_json(tmp_path / "data/archive/2026-12-31T000000Z.json", {"x": 1})
    monkeypatch.setenv("PAGE_PASSPHRASE", "correct horse battery")
    monkeypatch.setattr("sys.argv", ["vault", "archive", str(tmp_path / "out")])
    vault.main()
    [sealed] = (tmp_path / "out").iterdir()
    assert sealed.name == "2026-12-31T000000Z.enc"
    assert list(json.loads(vault.decrypt(sealed.read_bytes(), "correct horse battery"))) == ["data/archive/2026-12-31T000000Z.json"]
    assert tmp_path / "data/archive/2026-12-31T000000Z.json" in vault.stored_files()


def test_a_new_start_date_begins_an_empty_record_and_keeps_the_old_one(run):
    first = {"macro": answer(new=[{"long": "A"}, {"long": "B"}]), "horizon": style_answer(new=[{"long": ["C"]}])}
    run("2026-12-30", "2026-12-29", **first)
    old = json.loads((run.folder / "p/days.json").read_text())
    ideas.write_json(run.folder / "config/ideas.json", SETTINGS | {"start": "2026-12-30"})
    pages, _, seen = run("2026-12-30", "2026-12-29", macro=answer(new=[{"long": "D"}]))  # Long Horizon fails this time
    assert "The portfolio is empty" in dict(seen)["macro"] and [(v["idea"], v["long"]) for v in pages["macro"]["views"]] == [(1, "D")]
    assert "horizon" not in pages and pages["weather"]["date"] == "2026-12-30"
    pages, _, seen = run("2026-12-30", "2026-12-29", **first)
    assert [who for who, _ in seen] == ["sentiment", "horizon", "thematic", "contrarian"] and len(pages["horizon"]["views"]) == 1 and len(pages["macro"]["views"]) == 1
    assert json.loads((run.folder / "p/before-2026-12-30-days.json").read_text()) == old


def test_a_closed_view_shows_what_was_expected_first():
    said = lambda idea, move, days: view(idea, "A") | {"expected_move": move, "horizon_days": days}
    days = [record("2026-12-21", view(1, "A"), view(2, "B")), record("2026-12-22", said(1, 4.0, 60), view(2, "B")), record("2026-12-23", said(1, 1.0, 20), view(2, "B")), record("2026-12-24")]
    two, one = portfolio.closed_views(days)
    assert (one["first_move"], one["first_horizon"], one["expected_move"]) == (4.0, 60, 1.0) and "first_move" not in two


def test_a_review_without_news_is_done_again_once_from_the_day_before(run):
    news = lambda updated: ideas.write_json(run.folder / "news.json", {"assets": {}, "updated": updated, "searched": 10})
    news(10)
    run("2026-12-30", "2026-12-29", macro=answer(new=[{"long": "A"}]))
    news(0)
    first = run("2026-12-31", "2026-12-30", macro=answer([{"idea": 1, "holds": False}], [{"long": "B"}]))[0]["macro"]
    assert first["news_ok"] is False and [v["idea"] for v in first["views"]] == [2]
    assert "macro" not in [who for who, _ in run("2026-12-31", "2026-12-30", macro=answer())[2]]  # still down
    news(10)
    pages, _, seen = run("2026-12-31", "2026-12-30")  # Claude fails, so the first one stays
    assert "macro" in [who for who, _ in seen] and pages["macro"]["by"] == "claude" and [v["idea"] for v in pages["macro"]["views"]] == [2]
    pages, _, seen = run("2026-12-31", "2026-12-30", macro=answer([{"idea": 1}], [{"long": "C"}]))
    macro = pages["macro"]
    assert "Idea 1:" in dict(seen)["macro"] and "Idea 2:" not in dict(seen)["macro"]
    assert [(v["idea"], v["long"], v["opened"]) for v in macro["views"]] == [(1, "A", "2026-12-30"), (3, "C", "2026-12-31")]
    assert macro["removed"] == [] and macro["closed"] == [] and macro["news_ok"] and len(macro["timeline"]["dates"]) == 2
    assert "macro" not in [who for who, _ in run("2026-12-31", "2026-12-30", macro=answer())[2]]


def test_only_a_marked_review_of_the_same_day_is_done_again():
    last = {"date": "2026-12-31", "data_date": "2026-12-30", "by": "claude", "generated_at": "2026-12-31T00:10:20+00:00"}
    due = lambda hour, back=True, **more: ideas.redo_due(last | more, "2026-12-30", datetime(2026, 12, 31, hour, tzinfo=timezone.utc), back)
    assert due(1) and due(19) and not due(20) and not due(1, back=False)  # 3pm in New York is 20:00 UTC
    assert not due(1, generated_at="2026-12-31T00:10:21+00:00") and due(1, news_ok=False) and not due(1, redone=True) and not due(1, by="held")
