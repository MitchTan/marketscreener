"""Which days count. The screener covers every weekday. US holidays only tell a closed market from a late price."""
from datetime import date, timedelta


def easter(year: int) -> date:
    """The Gregorian calculation of Easter Sunday."""
    a, (b, c) = year % 19, divmod(year, 100)
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    i = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * i) // 451
    month, day = divmod(h + i - 7 * m + 114, 31)
    return date(year, month, day + 1)


def us_holidays(year: int) -> set[date]:
    """Days the New York Stock Exchange is closed by rule. One-off closures are not known here."""
    def nth(month: int, weekday: int, n: int) -> date:
        first = date(year, month, 1)
        return first + timedelta(days=(weekday - first.weekday()) % 7 + 7 * (n - 1))

    def observed(month: int, day: int) -> date:
        actual = date(year, month, day)
        return actual + timedelta(days={5: -1, 6: 1}.get(actual.weekday(), 0))

    last_monday_in_may = nth(6, 0, 1) - timedelta(days=7)
    out = {nth(1, 0, 3), nth(2, 0, 3), easter(year) - timedelta(days=2), last_monday_in_may, observed(6, 19), observed(7, 4),
           nth(9, 0, 1), nth(11, 3, 4), observed(12, 25)}
    if date(year, 1, 1).weekday() != 5:  # a New Year's Day on a Saturday is not moved to the Friday
        out.add(observed(1, 1))
    return out


def us_open(day: date) -> bool:
    return day.weekday() < 5 and day not in us_holidays(day.year)


def decide_by(day: date) -> int:
    """The New York hour before which weights for this day's close must be written. The currency closes used here are read at 7am in
    Sydney, which is 3pm in New York in winter and later in summer. Funds close at 4pm, or at 1pm before some holidays."""
    thanksgiving = date(day.year, 11, 1) + timedelta(days=(3 - date(day.year, 11, 1).weekday()) % 7 + 21)
    early = us_open(day) and (day == thanksgiving + timedelta(days=1) or (day.month, day.day) in ((7, 3), (12, 24)))
    return 13 if early else 15


def last_us_session(day: date) -> date:
    while not us_open(day):
        day -= timedelta(days=1)
    return day


def weekdays(first: date, last: date) -> list[date]:
    every = (first + timedelta(days=i) for i in range((last - first).days + 1))
    return [day for day in every if day.weekday() < 5]
