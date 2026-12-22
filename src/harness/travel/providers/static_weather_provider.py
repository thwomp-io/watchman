"""Offline weather and air quality from a pack's fixture: the travel twin of the static quotes.

A weight pack that carries `travel/weather.json` reads its conditions from that file: no forecast
call, no key. The file holds one place and a short run of made-up days with no dates on them;
this provider lays those days on the calendar starting today, repeating the run when a window is
longer. Under a pack that pins the clock, "today" is the pack's moment, so the Conditions tab shows
the same four days every time the demo runs. A live forecast cannot do that: it answers for the
real present and refuses dates outside its window.

Fixture shape (written by `scripts/gen_sample_weather.py`):

    {"place": {"name", "admin1", "country_code", "latitude", "longitude", "timezone"},
     "daily":  [{"weather_code", "temp_max", "temp_min", "feels_max", "feels_min", "precip_prob",
                 "precip_sum", "precip_hours", "snowfall_sum", "uv_index_max", "wind_gusts_max",
                 "sunrise": "06:25", "sunset": "20:05", "us_aqi_max", "pm2_5_max"}, …],
     "hourly": [{"temp", "feels", "precip_prob", "uv", "gusts"} × 24]}   # day 0's hours

Temperatures are °F, precipitation inches, gusts mph. Every place name resolves to the fixture's
place: a pack has one sample climate, and a trip's destination is shown that climate too.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from harness import clock
from harness.travel.models import (
    CurrentConditions,
    DailyAirQuality,
    DailyWeather,
    GeoLocation,
    HourlyWeather,
    WeatherHistory,
)
from harness.travel.providers.air_quality_provider import aqi_category
from harness.travel.providers.base import ProviderError
from harness.travel.providers.open_meteo_provider import describe_wmo


def _celsius(f: float | None) -> float | None:
    return None if f is None else round((f - 32) * 5 / 9, 1)


class StaticWeatherProvider:
    """Serves both the weather and the air-quality contracts from one fixture file."""

    name = "static"

    def __init__(self, path: Path) -> None:
        try:
            data: dict[str, Any] = json.loads(path.read_text())
            self._place: dict[str, Any] = data["place"]
            self._daily: list[dict[str, Any]] = list(data["daily"])
            self._hourly: list[dict[str, Any]] = list(data.get("hourly") or [])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ProviderError(f"unreadable weather fixture {path.name}: {exc}") from exc
        if not self._daily:
            raise ProviderError(f"weather fixture {path.name} has no days")

    def _row(self, day: date) -> dict[str, Any]:
        return self._daily[(day - clock.today()).days % len(self._daily)]

    def _span(self, start: date, end: date) -> list[date]:
        return [start + timedelta(days=i) for i in range(max(0, (end - start).days) + 1)]

    def geocode(self, query: str) -> GeoLocation | None:
        p = self._place
        return GeoLocation(
            name=str(p["name"]), latitude=float(p["latitude"]), longitude=float(p["longitude"]),
            admin1=p.get("admin1"), country_code=p.get("country_code"), timezone=p.get("timezone"),
        )

    def daily_forecast(
        self, latitude: float, longitude: float, start_date: date, end_date: date, *, fahrenheit: bool = True
    ) -> tuple[list[DailyWeather], str]:
        temp = (lambda v: v) if fahrenheit else _celsius
        days = []
        for day in self._span(start_date, end_date):
            r = self._row(day)
            code = int(r.get("weather_code", -1))
            days.append(DailyWeather(
                date=day.isoformat(), weather_code=code, condition=describe_wmo(code),
                temp_max=temp(r.get("temp_max")), temp_min=temp(r.get("temp_min")),
                feels_max=temp(r.get("feels_max")), feels_min=temp(r.get("feels_min")),
                precip_prob=r.get("precip_prob"), precip_sum=r.get("precip_sum"),
                precip_hours=r.get("precip_hours"), snowfall_sum=r.get("snowfall_sum"),
                uv_index_max=r.get("uv_index_max"), wind_gusts_max=r.get("wind_gusts_max"),
                sunrise=f"{day.isoformat()}T{r['sunrise']}" if r.get("sunrise") else "",
                sunset=f"{day.isoformat()}T{r['sunset']}" if r.get("sunset") else "",
            ))
        return days, str(self._place.get("timezone") or "")

    def daily_history(
        self, latitude: float, longitude: float, start_date: date, end_date: date
    ) -> WeatherHistory:
        """The fixture's days laid over past years: a pack has one made-up climate, past and present."""
        days, tz = self.daily_forecast(latitude, longitude, start_date, end_date)
        return WeatherHistory(days=days, timezone=tz)

    def hourly_forecast(
        self, latitude: float, longitude: float, start_date: date, end_date: date, *, fahrenheit: bool = True
    ) -> tuple[list[HourlyWeather], CurrentConditions | None]:
        if len(self._hourly) != 24:
            raise ProviderError("the weather fixture has no hourly rows")
        temp = (lambda v: v) if fahrenheit else _celsius
        hours = [
            HourlyWeather(
                time=f"{day.isoformat()}T{h:02d}:00", temp=temp(r.get("temp")), feels=temp(r.get("feels")),
                precip_prob=r.get("precip_prob"), uv=r.get("uv"), gusts=r.get("gusts"),
            )
            for day in self._span(start_date, end_date)
            for h, r in enumerate(self._hourly)
        ]
        now = clock.now()
        r = self._hourly[now.hour]
        code = int(self._row(now.date()).get("weather_code", -1))
        current = CurrentConditions(
            time=now.strftime("%Y-%m-%dT%H:%M"), temp=temp(r.get("temp")), feels=temp(r.get("feels")),
            uv=r.get("uv"), gusts=r.get("gusts"), weather_code=code, condition=describe_wmo(code),
        )
        return hours, current

    def daily_air_quality(
        self, latitude: float, longitude: float, start_date: date, end_date: date
    ) -> tuple[list[DailyAirQuality], str, int | None]:
        days = []
        for day in self._span(start_date, end_date):
            r = self._row(day)
            aqi = r.get("us_aqi_max")
            days.append(DailyAirQuality(
                date=day.isoformat(), us_aqi_max=aqi, pm2_5_max=r.get("pm2_5_max"),
                category=aqi_category(aqi),
            ))
        today = self._row(clock.today()).get("us_aqi_max")
        return days, str(self._place.get("timezone") or ""), today
