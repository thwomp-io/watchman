"""Conditions at the destination of a trip coming up: the forecast, air quality and daylight for each
place the trip could be, while it is inside the forecast horizon; before that, the date the forecast
opens and whether the trip's month is in the place's season.

The places are the trip's destination when it names one, else the candidates of its option bank (lead
picks first): a trip still being decided is forecast for every place it might go. A trip that names
neither says so. Visits are left out: they happen at home, which the home conditions already cover.

Weather and air are fetched live (the keyless Open-Meteo services), a call or two per place.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from harness import clock
from harness.travel.models import is_live
from harness.travel.options import read_options
from harness.travel.providers.base import ProviderError

if TYPE_CHECKING:
    from harness.travel.service import TravelService

FORECAST_DAYS = 16  # how far ahead the daily forecast reaches (today + 15)
AIR_DAYS = 5  # the air-quality forecast is shorter
LOOKAHEAD_DAYS = 60  # trips further out than this are left off the card
MAX_PLACES = 4


class PlaceConditions(BaseModel):
    name: str
    location: str = ""  # what the name resolved to
    rows: list[dict[str, str]] = Field(default_factory=list)  # WeatherForecast.rows() for the trip's days
    air: list[dict[str, Any]] = Field(default_factory=list)  # date, us_aqi_max, category
    # the trip's month is one of the destination's best months (`best_windows` in the travel weights)
    in_season: bool | None = None
    note: str = ""  # why something is missing


class TripConditions(BaseModel):
    slug: str
    kind: str
    title: str
    status: str
    start: str
    end: str
    starts_in: int  # days from today (0 = today, negative = under way)
    forecast_from: str  # the first day a forecast covers ("" when it already does)
    places: list[PlaceConditions] = Field(default_factory=list)
    note: str = ""
    doc: str = ""


class TripConditionsReport(BaseModel):
    today: str
    horizon_days: int
    trips: list[TripConditions] = Field(default_factory=list)


def _places(svc: TravelService, trip: Any) -> list[str]:
    dest = (trip.destination or "").strip()
    if dest and not dest.upper().startswith("TBD"):
        return [dest]
    vault_root = svc.reader._root.parent
    folder = (vault_root / trip.doc).parent
    data = read_options(folder) if folder.name == trip.slug else None
    opts = [o for o in (data or {}).get("options") or [] if isinstance(o, dict) and o.get("name")]
    opts.sort(key=lambda o: not o.get("star"))  # a stable sort: lead picks first, the file's order kept
    return [str(o["name"]).split(" / ")[0] for o in opts][:MAX_PLACES]


def trip_conditions(svc: TravelService, today: date | None = None) -> TripConditionsReport:
    from harness.travel.destinations import Pricer

    today = today or clock.today()
    last_forecast = today + timedelta(days=FORECAST_DAYS - 1)
    last_air = today + timedelta(days=AIR_DAYS - 1)
    pricer = Pricer(svc.reader._root, svc.reader._root.parent, svc.weights, today)
    out: list[TripConditions] = []
    trips = sorted(
        (t for t in svc.reader.scan_trips() if t.kind == "trip" and is_live(t.status) and t.start),
        key=lambda t: t.sort_date,
    )
    for t in trips:
        assert t.start is not None
        end = t.end or t.start
        if end < today or (t.start - today).days > LOOKAHEAD_DAYS:
            continue
        card = TripConditions(
            slug=t.slug, kind=t.kind, title=t.anchor or t.title or t.slug, status=t.status,
            start=t.start.isoformat(), end=end.isoformat(), starts_in=(t.start - today).days,
            forecast_from=(
                "" if t.start <= last_forecast else (t.start - timedelta(days=FORECAST_DAYS - 1)).isoformat()
            ),
            doc=t.doc,
        )
        names = _places(svc, t)
        if not names:
            card.note = "no place to forecast: the trip names no destination and has no option bank"
        lo, hi = max(t.start, today), min(end, last_forecast)
        for name in names:
            place = PlaceConditions(name=name)
            slug = pricer.slug_for(name)
            dossier = pricer.dossier(slug) if slug else None
            months = (dossier or {}).get("best_months") or []
            place.in_season = t.start.month in months if months else None
            if lo <= hi:
                try:
                    fc = svc.get_weather(name, lo, hi)
                    place.location, place.rows = fc.location, fc.rows()
                except ProviderError as err:
                    place.note = f"forecast unavailable ({err})"
                if lo <= last_air:
                    try:
                        aq = svc.get_air_quality(name, lo, min(hi, last_air))
                        place.air = [
                            {"date": d.date, "us_aqi_max": d.us_aqi_max, "category": d.category}
                            for d in aq.days
                        ]
                    except ProviderError:
                        pass  # air is a nice-to-have beside the forecast
            card.places.append(place)
        out.append(card)
    return TripConditionsReport(today=today.isoformat(), horizon_days=FORECAST_DAYS, trips=out)
