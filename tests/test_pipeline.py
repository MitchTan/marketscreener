import math
import random
import statistics
from datetime import date, datetime, timedelta, timezone

import pytest

from pipeline import correlation, days, news, prices, screen, spread, summary, vault
from pipeline.common import assets, load_config, series_symbols


def weekdays(n, end=date(2026, 12, 23)):
    out, day = [], end
    while len(out) < n:
        if day.weekday() < 5:
            out.append(day)
        day -= timedelta(days=1)
    return out[::-1]


def walk(days, seed, start=100.0):
    rng, value, out = random.Random(seed), start, {}
    for day in days:
        value *= math.exp(rng.gauss(0, 0.01))
        out[day] = value
    return out


def config(*rows):
    return {"calendar_symbol": "SPY", "groups": [
        {"id": "g", "name": "G", "short": "G", "note": "", "assets": list(rows)}]}


ETF = {"symbol": "SPY", "name": "US"}
JPY = {"symbol": "JPYSGD", "name": "Yen", "unit": 100, "legs": [
    {"symbol": "USD/JPY", "invert": True}, {"symbol": "USD/SGD", "invert": False}]}


def test_fx_cross_is_built_from_usd_legs():
    day = date(2026, 12, 23)
    out = screen.combine(JPY, {"USD/JPY": {day: 150.0}, "USD/SGD": {day: 1.29}})
    assert out[day] == pytest.approx(0.86)


def test_moves_compare_like_with_like():
    closes = list(walk(weekdays(700), 1).values())
    out = screen.moves(closes, [True] * 700)
    for name, step in screen.HORIZONS.items():
        assert out[name]["pct"] == pytest.approx((closes[-1] / closes[-1 - step] - 1) * 100, abs=1e-3)
        assert out[name]["sd"] == pytest.approx(out[name]["pct"] / out[name]["normal"], abs=0.02)
    assert out["1m"]["normal"] > out["1w"]["normal"] > out["1d"]["normal"]


def test_sd_ignores_moves_older_than_two_years():
    days = weekdays(screen.SD_WINDOW + 1 + 100)
    calm = [100 * 1.001 ** (i % 2) for i in range(screen.SD_WINDOW + 1)]
    wild = [100 * 1.2 ** (i % 2) for i in range(100)]
    assert len(days) == len(wild + calm)
    assert screen.moves(wild + calm, [True] * len(days))["1d"]["normal"] < 0.2


def test_a_us_holiday_inside_the_history_keeps_its_fx_move():
    days = weekdays(700)
    us = walk(days, 1)
    del us[days[-2]]  # US holiday, FX still trades
    fx = {"USD/JPY": walk(days, 2, 150), "USD/SGD": walk(days, 3, 1.3)}
    out = screen.build(config(ETF, JPY), {"SPY": us, **fx})
    assert days[-2].isoformat() in out["dates"] and days[-2].isoformat() not in out["sessions"]
    cross = screen.combine(JPY, fx)
    expected = (cross[days[-1]] / cross[days[-2]] - 1) * 100
    assert out["groups"][0]["assets"][1]["moves"]["1d"]["pct"] == pytest.approx(expected, abs=1e-3)


def test_as_of_waits_until_most_assets_have_a_price():
    days = weekdays(700)
    late = walk(days, 2)
    del late[days[-1]]
    out = screen.build(config(ETF, {"symbol": "X", "name": "X"}), {"SPY": walk(days, 1), "X": late})
    assert out["as_of"] == days[-2].isoformat()


def test_a_single_late_asset_is_marked_stale():
    days = weekdays(700)
    rows = [{"symbol": f"A{i}", "name": "A"} for i in range(19)]
    series = {r["symbol"]: walk(days, i) for i, r in enumerate(rows)} | {"SPY": walk(days, 99)}
    del series["A3"][days[-1]]
    out = screen.build(config(ETF, *rows), series)
    by_symbol = {a["symbol"]: a for a in out["groups"][0]["assets"]}
    assert out["as_of"] == days[-1].isoformat()
    assert by_symbol["A3"]["stale_from"] == days[-2].isoformat()
    assert "stale_from" not in by_symbol["A4"]


def test_response_is_read_for_one_or_many_symbols():
    one = {"status": "ok", "values": [{"datetime": "2026-12-23", "close": "10.5"}, {"datetime": "2026-12-20", "close": "9"}]}
    bad = {"status": "error", "code": 404, "message": "not found"}
    assert prices.parse(["A"], one) == ({"A": {date(2026, 12, 23): 10.5}}, {})  # the 20th is a Sunday
    good, errors = prices.parse(["A", "B"], {"A": one, "B": bad})
    assert list(good) == ["A"] and errors == {"B": "not found"}
    with pytest.raises(RuntimeError, match="out of credits"):
        prices.parse(["A", "B"], {"status": "error", "code": 429, "message": "out of credits"})


def test_only_finished_days_are_used():
    # 06:23 in Singapore, winter and summer: New York has closed, but the day is not over in London.
    winter, summer = datetime(2026, 12, 23, 22, 23, tzinfo=timezone.utc), datetime(2026, 7, 7, 22, 23, tzinfo=timezone.utc)
    assert prices.last_complete_day(winter) == date(2026, 12, 23) and not prices.is_final(date(2026, 12, 23), winter)
    assert prices.last_complete_day(summer) == date(2026, 7, 7) and not prices.is_final(date(2026, 7, 7), summer)
    assert prices.is_final(date(2026, 12, 23), datetime(2026, 12, 24, 0, 37, tzinfo=timezone.utc))
    # A weekend has no prices of its own.
    assert prices.last_complete_day(datetime(2026, 12, 27, 22, 23, tzinfo=timezone.utc)) == date(2026, 12, 25)
    assert prices.last_complete_day(datetime(2026, 12, 24, 0, 37, tzinfo=timezone.utc)) == date(2026, 12, 23)
    # Late evening UTC: the same day is still trading.
    assert prices.last_complete_day(datetime(2026, 12, 23, 21, 0, tzinfo=timezone.utc)) == date(2026, 12, 22)


def test_split_or_gap_triggers_a_full_download():
    days = weekdays(20)
    old = walk(days, 1)
    assert not prices.restated(old, dict(old))
    assert prices.restated(old, {d: v / 2 for d, v in old.items()})
    assert prices.restated(old, {days[-1] + timedelta(days=60): 1.0})


def test_feed_drops_old_duplicate_and_unsafe_items():
    def item(title, link="https://example.com/a", when="Wed, 23 Dec 2026 10:00:00 GMT"):
        return f"<item><title>{title} - Wire</title><link>{link}</link><pubDate>{when}</pubDate><source>Wire</source></item>"
    xml = "<rss><channel>" + item("Gold up") + item("Gold up") \
        + item("Prosus (PRX.AS) stock price, news, quote and history") + item("Bad", "javascript:alert(1)") \
        + item("Old", when="Tue, 01 Dec 2026 10:00:00 GMT") + "</channel></rss>"
    out = news.parse_feed(xml.encode(), datetime(2026, 12, 24, tzinfo=timezone.utc))
    assert [i["title"] for i in out] == ["Gold up"]


def test_briefing_drops_unknown_symbols_and_sources():
    scr = {"groups": [{"id": "g", "assets": [{"symbol": "SPY"}]}]}
    heads = [{"title": "T", "link": "https://e.com", "source": "S", "symbol": "SPY", "time": "2026-12-24T01:00:00+00:00"}]
    draft = summary.Briefing(headline="h", overview="o", stories=[{"title": "t", "text": "x", "source_ids": [0, 5]}], watch=["w"], groups=[{"id": "zz", "text": "x"}], movers=[
        {"symbol": "SPY", "note": "n", "source_ids": [0, 0, 9]}, {"symbol": "FAKE", "note": "n", "source_ids": []}])
    out = summary.clean(draft, scr, heads)
    assert out["groups"] == {}
    assert [m["symbol"] for m in out["movers"]] == ["SPY"]
    assert len(out["movers"][0]["sources"]) == 1


def test_asset_list_has_no_duplicates():
    symbols = [a["symbol"] for _, a in assets(load_config())]
    assert len(symbols) == len(set(symbols))


def test_vault_round_trip_needs_the_passphrase():
    sealed = vault.encrypt(b"prices", "correct horse battery")
    assert b"prices" not in sealed
    assert vault.decrypt(sealed, "correct horse battery") == b"prices"
    with pytest.raises(vault.InvalidTag):
        vault.decrypt(sealed, "wrong passphrase")


def test_store_opens_with_the_previous_passphrase_after_a_change():
    sealed = vault.encrypt(b"history", "the old passphrase")
    assert vault.open_store(sealed, "the new passphrase", "the old passphrase") == b"history"
    assert vault.open_store(sealed, "the old passphrase", "") == b"history"
    for old in ("", "some other phrase"):
        with pytest.raises(SystemExit):
            vault.open_store(sealed, "the new passphrase", old)


def test_quality_log_flags_gaps_and_jumps_without_prices(capsys):
    days = weekdays(700)
    broken = walk(days, 2)
    del broken[days[-10]]
    broken[days[-5]] *= 2
    series = {"SPY": walk(days, 1), "X": broken}
    screen.report(series, screen.build(config(ETF, {"symbol": "X", "name": "X"}), series))
    log = capsys.readouterr().out
    assert "X: 1 missing days" in log and "X: large one-day moves" in log
    assert f"{broken[days[-1]]:.4g}" not in log


def test_rsi_matches_wilders_definition():
    assert screen.rsi([100 + i for i in range(40)]) == 100
    assert screen.rsi([100 - i for i in range(40)]) == 0
    # First 14 changes average +1 up and -0.5 down, then one more rise of 2.
    closes = [100.0]
    for change in [2, -1] * 7 + [2]:
        closes.append(closes[-1] + change)
    up, down = (1 * 13 + 2) / 14, 0.5 * 13 / 14
    assert screen.rsi(closes) == pytest.approx(100 * up / (up + down), abs=0.05)
    assert screen.rsi([100.0] * 5) is None


def test_average_correlation_equals_the_mean_over_pairs():
    rng = random.Random(4)
    common = [rng.gauss(0, 1) for _ in range(21)]
    rows = [[c + rng.gauss(0, 1) for c in common] for _ in range(5)]
    pairs = [statistics.correlation(rows[i], rows[j]) for i in range(5) for j in range(i)]
    assert correlation.average_correlation(rows) == pytest.approx(statistics.fmean(pairs))
    assert correlation.average_correlation([rows[0], [-v for v in rows[0]]]) == pytest.approx(-1)
    assert correlation.average_correlation([rows[0], [0.0] * 21]) is None


def test_rolling_correlation_ends_on_the_latest_window():
    a, b = (list(walk(weekdays(1500), seed).values()) for seed in (1, 2))
    for name, spec in correlation.MEASURES.items():
        step, window = spec["step"], spec["window"]
        out = correlation.measure([a, b], step, window)
        x, y = ([v[i] / v[i - step] - 1 for i in range(len(v) - window, len(v))] for v in (a, b))
        assert out["latest"] == pytest.approx(statistics.correlation(x, y), abs=1e-3)
        assert out["chart"][-3:] == [out["history"][-11], out["history"][-6], out["history"][-1]]
        assert out["mean"] == pytest.approx(statistics.fmean(out["history"][-correlation.STATS:]), abs=1e-3)
        assert out["z"] == pytest.approx((out["latest"] - out["mean"]) / out["sd"], abs=0.05)


class FakeClient:
    def __init__(self, series):
        self.series, self.calls = series, []

    def fetch(self, symbols, days=None):
        self.calls.append((tuple(symbols), days))
        return {s: self.series[s] for s in symbols}, {}


def test_full_history_is_downloaded_only_once(tmp_path, monkeypatch):
    monkeypatch.setattr(prices, "HISTORY", tmp_path / "history.json")
    monkeypatch.setattr(prices, "price_file", lambda symbol: tmp_path / f"{symbol}.csv")
    days = weekdays(50)
    prices.write_series("A", walk(days[-20:], 1))  # stored before long histories were kept
    client = FakeClient({"A": walk(days, 1)})
    prices.update(client, ["A"])
    prices.update(client, ["A"])
    assert [call[1] for call in client.calls] == [None, prices.RECENT_DAYS]
    assert min(prices.read_series("A")) == days[0]


def test_distance_from_high_is_in_percent_and_daily_sds():
    days = weekdays(4)
    assert screen.from_high([None, 100, 80, 90], days, 2.0) == {"pct": -10.0, "sd": -5.0, "date": days[1].isoformat()}
    assert screen.from_high([None, 100, 80, 110], days, 2.0)["pct"] == 0


def test_long_series_go_to_their_own_files():
    days = weekdays(700)
    late = {d: v for d, v in walk(days, 2).items() if d >= days[100]}
    built = screen.build(config(ETF, {"symbol": "X", "name": "X"}), {"SPY": walk(days, 1), "X": late})
    files = screen.split_history(built)
    assert set(files) == {"SPY", "X", "corr-g"}  # two assets are too few for dispersion
    assert files["X"]["dates"][0] == days[100].isoformat() and len(files["X"]["values"]) == 600
    assert files["corr-g"]["daily"]["dates"][-1] == days[-1].isoformat()
    assert len(files["corr-g"]["weekly"]["dates"]) == len(files["corr-g"]["weekly"]["values"])
    assert "history" not in built["groups"][0]["assets"][0] and "calendar" not in built


def test_dispersion_is_the_spread_of_returns_around_their_average():
    rows = [[0.01, None], [0.02, 0.01], [0.06, 0.03], [-0.01, 0.02]]
    out = spread.cross_section(rows)
    assert out[0] == pytest.approx(statistics.stdev([0.01, 0.02, 0.06, -0.01]))
    assert out[1] == pytest.approx(statistics.stdev([0.01, 0.03, 0.02]))
    assert spread.cross_section([[0.01], [0.02], [None]]) == [None]


def test_gap_and_smoothing():
    out = spread.gap([[0.03], [0.01]], [[0.005]])
    assert out == [pytest.approx(0.015)]
    assert spread.smooth([None, *range(1, 11)]) == [None] * 10 + [5.5]


@pytest.mark.parametrize("centred", [True, False])
def test_standardise_uses_only_the_previous_two_years(centred):
    rng = random.Random(7)
    values = [None] * 10 + [rng.gauss(2, 1) for _ in range(1200)]
    out, mean, sd = spread.standardise(values, centred)
    assert out[10 + spread.MIN_STATS - 2] is None and out[10 + spread.MIN_STATS - 1] is not None
    for i in (900, len(values) - 1):
        window = values[i - spread.STATS + 1:i + 1]
        base = statistics.fmean(window) if centred else 0
        assert out[i] == pytest.approx((values[i] - base) / statistics.stdev(window))
    assert out[:900] == spread.standardise(values[:900], centred)[0]


def test_insights_cover_every_configured_item():
    cfg = load_config()
    days = weekdays(900)
    built = screen.build(cfg, {s: walk(days, i) for i, s in enumerate(series_symbols(cfg))})
    insights = built["insights"]
    assert [i["id"] for i in insights["dispersion"]] == [g["id"] for g in cfg["groups"]]
    assert [i["id"] for i in insights["cyclicals"]] == ["countries", "sectors"]
    files = screen.split_history(built)
    for kind in ("dispersion", "cyclicals"):
        for item in insights[kind]:
            assert item["z"] == item["chart"][-1] == files[f"{kind}-{item['id']}"]["z"]["values"][-1]
            assert "history" not in item


def test_early_closes_are_read_once_more_when_the_day_is_final(monkeypatch, tmp_path):
    clock, calls = [datetime(2026, 12, 23, 22, 23, tzinfo=timezone.utc)], []

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0]

    def update(client, symbols, days):
        calls.append(list(symbols))
        for symbol in symbols:
            prices.write_series(symbol, {date(2026, 12, 23): 1.0})
        prices.write_json(prices.HISTORY, {"EUR/USD": "2026-12-23"})
        return {}

    monkeypatch.setattr(prices, "datetime", Clock)
    monkeypatch.setattr(prices, "update", update)
    monkeypatch.setattr(prices, "series_symbols", lambda config: ["EUR/USD"])
    monkeypatch.setattr(prices, "HISTORY", tmp_path / "history.json")
    monkeypatch.setattr(prices, "EARLY", tmp_path / "early.json")
    monkeypatch.setattr(prices, "price_file", lambda symbol: tmp_path / "eurusd.csv")
    monkeypatch.setenv("TWELVE_DATA_API_KEY", "x")
    for now in ((23, 22, 23), (23, 23, 7), (24, 0, 37), (24, 6, 17)):
        clock[0] = datetime(2026, 12, *now, tzinfo=timezone.utc)
        prices.main()
    assert calls == [["EUR/USD"], [], ["EUR/USD"], []]


def test_us_holidays_follow_the_exchange_rules():
    assert days.us_holidays(2026) == {date(2026, *d) for d in (
        (1, 1), (1, 19), (2, 16), (4, 3), (5, 25), (6, 19), (7, 3), (9, 7), (11, 26), (12, 25))}
    assert days.us_holidays(2027) == {date(2027, *d) for d in (
        (1, 1), (1, 18), (2, 15), (3, 26), (5, 31), (6, 18), (7, 5), (9, 6), (11, 25), (12, 24))}
    assert days.us_open(date(2021, 12, 31))  # the next day was a holiday on a Saturday
    assert days.last_us_session(date(2026, 12, 27)) == date(2026, 12, 24)


def test_a_us_holiday_is_shown_with_prices_carried_forward():
    christmas = date(2026, 12, 25)
    every = weekdays(700, christmas)
    us, fx = walk(every, 1), {"USD/JPY": walk(every, 2, 150), "USD/SGD": walk(every, 3, 1.3)}
    del us[christmas]
    out = screen.build(config(ETF, JPY), {"SPY": us, **fx}, christmas)
    spy, yen = out["groups"][0]["assets"]
    assert out["as_of"] == "2026-12-25" and out["sessions"][-1] == "2026-12-24"
    assert spy["stale_from"] == "2026-12-24" and spy["moves"]["1d"]["pct"] == 0 and "stale_from" not in yen
    before = screen.build(config(ETF, JPY), {"SPY": us, **fx}, date(2026, 12, 24))["groups"][0]["assets"][0]
    assert spy["rsi"] == before["rsi"] and spy["peak"] == before["peak"]
    assert spy["moves"]["1d"]["normal"] == pytest.approx(before["moves"]["1d"]["normal"], rel=0.01)
    # With every market closed the day still shows.
    for values in fx.values():
        del values[christmas]
    out = screen.build(config(ETF, JPY), {"SPY": us, **fx}, christmas)
    assert out["as_of"] == "2026-12-25" and all("stale_from" in a for a in out["groups"][0]["assets"])


@pytest.mark.parametrize("answers, last, blocked, asked", [([200], "false", "false", 1), ([503, 200], "false", "false", 2), ([503, 503], "false", "true", 2), ([429, None], "false", "true", 2), ([503, 503], "true", "false", 2)])
def test_a_machine_that_google_refuses_hands_over_unless_it_is_the_last(answers, last, blocked, asked, monkeypatch, tmp_path):
    left = list(answers)

    def get(*args, **kwargs):
        status = left.pop(0)
        if status is None:
            raise news.requests.ConnectionError()
        return type("Answer", (), {"status_code": status})

    monkeypatch.setattr(news.requests, "get", get)
    monkeypatch.setattr(news.time, "sleep", lambda seconds: None)
    monkeypatch.setenv("LAST_TRY", last)
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "out"))
    news.check()
    assert (tmp_path / "out").read_text() == f"blocked={blocked}\n" and len(answers) - len(left) == asked
