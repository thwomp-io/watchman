"""The US equity exchange calendar: which weekdays the market is shut and which close early, from the
exchange's published rules. Pure and deterministic: nothing is fetched.

Full holidays: New Year's Day, Martin Luther King Jr. Day, Washington's Birthday, Good Friday, Memorial
Day, Juneteenth, Independence Day, Labor Day, Thanksgiving, Christmas. A holiday on a Sunday is observed
the Monday after and one on a Saturday the Friday before, except New Year's Day, which is not moved back
into the old year.

Early closes (1:00 pm ET): the day after Thanksgiving, and July 3 and December 24 when they fall Monday
to Thursday (the day before a weekday holiday).

The rules are the exchange's standing ones; a one-off closing (a national day of mourning) is not in them,
so a day like that reads as a normal session.
"""

from __future__ import annotations

from datetime import date, time, timedelta
from functools import cache

EARLY_CLOSE = time(13, 0)
REGULAR_CLOSE = time(16, 0)


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """The n-th (1-based) given weekday of a month; n = -1 is the last."""
    if n > 0:
        d = date(year, month, 1)
        d += timedelta(days=(weekday - d.weekday()) % 7)
        return d + timedelta(weeks=n - 1)
    nxt = date(year + (month == 12), month % 12 + 1, 1)
    d = nxt - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def _easter(year: int) -> date:
    """Western Easter Sunday (the anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month = (h + m - 7 * n + 114) // 31
    day = (h + m - 7 * n + 114) % 31 + 1
    return date(year, month, day)


def _observed(d: date) -> date:
    return d + timedelta(days=1) if d.weekday() == 6 else d - timedelta(days=1) if d.weekday() == 5 else d


@cache
def holidays(year: int) -> dict[date, str]:
    """The full-day closings of a year, by date."""
    out: dict[date, str] = {}
    ny = date(year, 1, 1)
    if ny.weekday() != 5:  # a Saturday New Year's is not observed on the Friday before
        out[_observed(ny)] = "New Year's Day"
    out[_nth_weekday(year, 1, 0, 3)] = "Martin Luther King Jr. Day"
    out[_nth_weekday(year, 2, 0, 3)] = "Washington's Birthday"
    out[_easter(year) - timedelta(days=2)] = "Good Friday"
    out[_nth_weekday(year, 5, 0, -1)] = "Memorial Day"
    if year >= 2022:
        out[_observed(date(year, 6, 19))] = "Juneteenth"
    out[_observed(date(year, 7, 4))] = "Independence Day"
    out[_nth_weekday(year, 9, 0, 1)] = "Labor Day"
    out[_nth_weekday(year, 11, 3, 4)] = "Thanksgiving Day"
    out[_observed(date(year, 12, 25))] = "Christmas Day"
    return out


@cache
def early_closes(year: int) -> dict[date, str]:
    """The 1:00 pm closings of a year, by date."""
    out: dict[date, str] = {}
    for d, why in ((date(year, 7, 3), "the day before Independence Day"),
                   (date(year, 12, 24), "Christmas Eve")):
        if d.weekday() <= 3:
            out[d] = why
    out[_nth_weekday(year, 11, 3, 4) + timedelta(days=1)] = "the day after Thanksgiving"
    return out


def holiday_name(d: date) -> str | None:
    return holidays(d.year).get(d)


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in holidays(d.year)


def close_time(d: date) -> time | None:
    """The regular session's close in ET, or None on a day with no session."""
    if not is_trading_day(d):
        return None
    return EARLY_CLOSE if d in early_closes(d.year) else REGULAR_CLOSE


def prev_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def next_trading_day(d: date) -> date:
    d += timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d
