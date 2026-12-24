import math
import random
from datetime import date, datetime, timedelta, timezone

import pytest

from pipeline import news, prices, screen, summary, vault
from pipeline.common import assets, load_config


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
    out = screen.moves(closes)
    for name, step in screen.HORIZONS.items():
        assert out[name]["pct"] == pytest.approx((closes[-1] / closes[-1 - step] - 1) * 100, abs=1e-3)
        assert out[name]["sd"] == pytest.approx(out[name]["pct"] / out[name]["normal"], abs=0.02)
    assert out["1m"]["normal"] > out["1w"]["normal"] > out["1d"]["normal"]


def test_sd_ignores_moves_older_than_two_years():
    days = weekdays(screen.SD_WINDOW + 1 + 100)
    calm = [100 * 1.001 ** (i % 2) for i in range(screen.SD_WINDOW + 1)]
    wild = [100 * 1.2 ** (i % 2) for i in range(100)]
    assert len(days) == len(wild + calm)
    assert screen.moves(wild + calm)["1d"]["normal"] < 0.2


def test_fx_prices_on_us_holidays_are_skipped():
    days = weekdays(700)
    us = walk(days, 1)
    del us[days[-2]]  # US holiday, FX still trades
    fx = {"USD/JPY": walk(days, 2, 150), "USD/SGD": walk(days, 3, 1.3)}
    out = screen.build(config(ETF, JPY), {"SPY": us, **fx})
    assert days[-2].isoformat() not in out["dates"]
    cross = screen.combine(JPY, fx)
    expected = (cross[days[-1]] / cross[days[-3]] - 1) * 100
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
    # 08:37 in Singapore: the previous day has just ended in London.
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
    heads = [{"title": "T", "link": "https://e.com", "source": "S", "symbol": "SPY"}]
    draft = summary.Briefing(headline="h", overview="o", groups=[{"id": "zz", "text": "x"}], movers=[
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
    with pytest.raises(SystemExit):
        vault.decrypt(sealed, "wrong passphrase")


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
