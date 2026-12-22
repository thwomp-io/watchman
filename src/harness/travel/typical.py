"""Typical conditions: what a stretch of the calendar has been like, for dates no forecast reaches.

A trip is planned one to four months out and a daily forecast reaches about two weeks, so the dates
being compared are the ones it cannot answer. This reads the same calendar days in each of the last ten
full years and reduces them to an average, a range and how often it rained or snowed.

It is history, never a forecast, and the two are kept apart by shape: a forecast is
`WeatherForecast.days`, this is `WeatherForecast.typical`. Nothing that flags or scores a forecast day
can pick up a typical one by mistake.

Pure: the days come in, the summary goes out.
"""

from __future__ import annotations

from datetime import date, timedelta

from harness.errors import UsageError
from harness.travel.models import DailyWeather, TypicalConditions, WeatherHistory

FORECAST_DAYS = 16  # how far ahead the daily forecast reaches (today + 15)
HISTORY_YEARS = 10
WET_DAY_IN = 0.1  # a day with at least this much rain or melted snow counts as wet
SNOW_DAY_IN = 0.1
_FT_PER_M = 3.28084


def last_forecast_day(today: date) -> date:
    return today + timedelta(days=FORECAST_DAYS - 1)


def history_range(today: date) -> tuple[date, date]:
    """The last `HISTORY_YEARS` full calendar years. Whole years, so every window in a comparison is
    read from the same ones and one request per place answers them all."""
    return date(today.year - HISTORY_YEARS, 1, 1), date(today.year - 1, 12, 31)


def parse_window(text: str) -> tuple[date, date]:
    """`2027-01-08:2027-01-11` → its two dates."""
    start, sep, end = text.partition(":")
    try:
        window = date.fromisoformat(start.strip()), date.fromisoformat(end.strip())
    except ValueError:
        window = None
    if not sep or window is None:
        raise UsageError(f"not a window: {text!r}", hint="write it as 2027-01-08:2027-01-11")
    check_window(*window)
    return window


def check_window(start: date, end: date) -> None:
    if end < start:
        raise UsageError(f"the window ends before it starts: {start} to {end}")


def summarize(
    history: WeatherHistory, start: date, end: date, *, fahrenheit: bool = True
) -> TypicalConditions | None:
    """`history` (°F and inches) reduced to the calendar days from `start` to `end`, whatever their year.
    Matching on month and day lets a window cross New Year. None when no day has a temperature."""
    planned = [start + timedelta(days=i) for i in range(min((end - start).days + 1, 366))]
    wanted = {(d.month, d.day) for d in planned}

    def in_window(d: DailyWeather) -> bool:
        day = date.fromisoformat(d.date)
        return (day.month, day.day) in wanted

    sample = [d for d in history.days if in_window(d) and d.temp_max is not None and d.temp_min is not None]
    if not sample:
        return None

    def temp(f: float) -> float:
        return round(f if fahrenheit else (f - 32) * 5 / 9, 1)

    def share(values: list[float | None], at_least: float) -> int | None:
        known = [v for v in values if v is not None]
        return round(100 * sum(v >= at_least for v in known) / len(known)) if known else None

    highs = [d.temp_max for d in sample if d.temp_max is not None]
    lows = [d.temp_min for d in sample if d.temp_min is not None]
    years = sorted({int(d.date[:4]) for d in sample})
    height = history.elevation_m
    return TypicalConditions(
        start=start.isoformat(), end=end.isoformat(),
        first_year=years[0], last_year=years[-1], years=len(years), days_sampled=len(sample),
        high_avg=temp(sum(highs) / len(highs)), high_min=temp(min(highs)), high_max=temp(max(highs)),
        low_avg=temp(sum(lows) / len(lows)), low_min=temp(min(lows)), low_max=temp(max(lows)),
        wet_days_pct=share([d.precip_sum for d in sample], WET_DAY_IN),
        snow_days_pct=share([d.snowfall_sum for d in sample], SNOW_DAY_IN),
        elevation=None if height is None else round(height * _FT_PER_M if fahrenheit else height),
        elevation_unit="ft" if fahrenheit else "m",
        temperature_unit="°F" if fahrenheit else "°C",
    )
