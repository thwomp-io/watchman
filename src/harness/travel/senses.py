"""Live reads about a place, all keyless: the daily forecast, air quality, recent earthquakes."""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING

from harness import clock
from harness.travel.models import (
    AirQualityReport,
    DailyWeather,
    SeismicReport,
    TypicalPlace,
    WeatherForecast,
)
from harness.travel.providers import (
    get_air_quality_provider,
    get_earthquake_provider,
    get_weather_provider,
)
from harness.travel.providers.air_quality_provider import aqi_category
from harness.travel.providers.base import ProviderError
from harness.travel.providers.geocoding import geocode, geocode_label
from harness.travel.providers.static_weather_provider import StaticWeatherProvider
from harness.travel.typical import check_window, history_range, last_forecast_day, summarize

if TYPE_CHECKING:
    from harness.travel.service import TravelService


def get_weather(svc: TravelService, city: str,
    start_date: date,
    end_date: date,
    *,
    fahrenheit: bool = True,
    typical: bool = False,
    provider_name: str = "open-meteo",
) -> WeatherForecast:
    """Live daily forecast for `city` over [start_date, end_date]. Keyless (Open-Meteo):
    geocode the name → fetch the daily forecast. Raises ProviderError if the city can't be
    resolved or the window is past the forecast horizon.

    `typical` answers the days past the horizon from past years, in the result's own `typical` field.
    It is off by default: most callers flag or score what they get back as a forecast."""
    horizon = last_forecast_day(clock.today())
    beyond = typical and end_date > horizon
    if beyond:
        check_window(start_date, end_date)
    provider = get_weather_provider(provider_name)
    loc = provider.geocode(city)
    if loc is None:
        raise ProviderError(f"no location match for {city!r}")
    days: list[DailyWeather] = []
    tz = ""
    if not beyond or start_date <= horizon:
        days, tz = provider.daily_forecast(
            loc.latitude, loc.longitude, start_date, horizon if beyond else end_date, fahrenheit=fahrenheit
        )
    past, note = None, ""
    if beyond:
        try:
            history = provider.daily_history(loc.latitude, loc.longitude, *history_range(clock.today()))
            past = summarize(
                history, max(start_date, horizon + timedelta(days=1)), end_date, fahrenheit=fahrenheit
            )
            if past is None:
                raise ProviderError(f"no past weather on file for {city!r}")
            tz = tz or history.timezone
        except ProviderError as err:
            if not days:
                raise
            note = f"typical conditions unavailable ({err})"  # the forecast half still stands
    label = ", ".join(p for p in (loc.name, loc.admin1, loc.country_code) if p)
    return WeatherForecast(
        location=label,
        latitude=loc.latitude,
        longitude=loc.longitude,
        timezone=tz or (loc.timezone or ""),
        temperature_unit="°F" if fahrenheit else "°C",
        precipitation_unit="inch" if fahrenheit else "mm",
        wind_unit="mph" if fahrenheit else "km/h",
        days=days,
        typical=past,
        note=note,
    )


def typical_conditions(svc: TravelService, cities: list[str],
    windows: list[tuple[date, date]],
    *,
    fahrenheit: bool = True,
    provider_name: str = "open-meteo",
) -> list[TypicalPlace]:
    """Past-years conditions for every city over every window, to compare them. History for all of them,
    including a window a forecast could reach, so no cell is a different kind of number from its
    neighbor. A city that fails carries its error; the rest still answer."""
    provider = get_weather_provider(provider_name)
    out = []
    for city in cities:
        place = TypicalPlace(city=city)
        try:
            loc = provider.geocode(city)
            if loc is None:
                raise ProviderError(f"no location match for {city!r}")
            place.location = geocode_label(loc)
            history = provider.daily_history(loc.latitude, loc.longitude, *history_range(clock.today()))
            found = [summarize(history, start, end, fahrenheit=fahrenheit) for start, end in windows]
            if None in found:
                raise ProviderError(f"no past weather on file for {city!r}")
            place.windows = [t for t in found if t is not None]
        except ProviderError as err:
            place.error = str(err)
        out.append(place)
    return out


def get_air_quality(svc: TravelService, city: str,
    start_date: date,
    end_date: date,
    *,
    provider_name: str = "open-meteo-aq",
) -> AirQualityReport:
    """Daily air-quality (US AQI / PM2.5 max) for `city` over a window — the wildfire-smoke sense.
    Keyless (Open-Meteo). Raises ProviderError if the city can't be resolved."""
    provider = get_air_quality_provider(provider_name)
    # a pack's weather fixture names its own place; the live source needs the geocoder
    loc = provider.geocode(city) if isinstance(provider, StaticWeatherProvider) else geocode(city)
    if loc is None:
        raise ProviderError(f"no location match for {city!r}")
    days, tz, current = provider.daily_air_quality(loc.latitude, loc.longitude, start_date, end_date)

    return AirQualityReport(
        location=geocode_label(loc),
        latitude=loc.latitude,
        longitude=loc.longitude,
        timezone=tz or (loc.timezone or ""),
        current_us_aqi=current,
        current_category=aqi_category(current),
        days=days,
    )


def get_earthquakes(svc: TravelService, city: str,
    *,
    radius_km: int = 300,
    days_back: int = 90,
    min_magnitude: float = 2.5,
    limit: int = 20,
    provider_name: str = "usgs",
) -> SeismicReport:
    """Recent earthquakes within radius_km of `city` over the last `days_back` — the geological-
    screen sense (USGS, keyless). Calibrates the screen with real data, not categorical priors."""

    loc = geocode(city)
    if loc is None:
        raise ProviderError(f"no location match for {city!r}")
    since = clock.today() - timedelta(days=days_back)
    quakes = get_earthquake_provider(provider_name).recent_quakes(
        loc.latitude, loc.longitude,
        radius_km=radius_km, since=since, min_magnitude=min_magnitude, limit=limit,
    )
    return SeismicReport(
        location=geocode_label(loc),
        latitude=loc.latitude,
        longitude=loc.longitude,
        radius_km=radius_km,
        since=since.isoformat(),
        min_magnitude=min_magnitude,
        count=len(quakes),
        quakes=quakes,
    )
