"""Seasonal and free events: the ones no ticketing site lists (a tree lighting, a lights walk, a winter
market), from a file the travel workflow keeps: `reference/seasonal.json`.

    {
      "format": 1,
      "events": [
        {
          "name": "Harbor lights walk",
          "place": "Harbor Park",                 # where, in words
          "home": true,                           # near home: on the calendars
          "destination": "harbor-town",           # or a destination page's slug: on its dossier
          "start": "2026-11-27", "end": "2027-01-03",   # one day: start only
          "times": "nightly 5-9pm",
          "cost": "free",
          "url": "https://…",                     # the source the dates came from
          "verified": "2026-11-20",               # the day the dates were checked
          "recurs": true,                         # comes back every year
          "note": "busiest on weekends"
        }
      ]
    }

A run of days shows on its opening day and on each Saturday inside it, so a five-week lights walk does
not fill every cell. A recurring event whose dates are from an earlier year is carried into the window's
year and marked to verify: the same days, until someone checks this year's.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel

SEASONAL_FILE = Path("reference") / "seasonal.json"
FORMAT = 1


class SeasonalEvent(BaseModel):
    name: str
    place: str = ""
    home: bool = False
    destination: str | None = None
    start: date
    end: date
    times: str = ""
    cost: str = ""
    url: str = ""
    verified: str = ""
    recurs: bool = False
    note: str = ""


class SeasonalDay(BaseModel):
    """One event on one calendar day."""

    date: str
    label: str  # the name, with "opens" on a run's first day
    event: SeasonalEvent
    verify: str = ""  # "dates from 2025: verify for this year" when carried over


def read_seasonal(travel_root: Path) -> tuple[list[SeasonalEvent], list[str]]:
    """The file's events and what could not be read (a missing file is no events, not a problem)."""
    path = travel_root / SEASONAL_FILE
    if not path.is_file():
        return [], []
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as err:
        return [], [f"{SEASONAL_FILE}: not JSON ({err})"]
    if not isinstance(data, dict):
        return [], [f"{SEASONAL_FILE}: not an object"]
    events: list[SeasonalEvent] = []
    problems: list[str] = []
    for i, raw in enumerate(data.get("events") or [], start=1):
        if not isinstance(raw, dict):
            problems.append(f"event {i}: not an object")
            continue
        raw = {**raw, "end": raw.get("end") or raw.get("start")}
        try:
            ev = SeasonalEvent.model_validate(raw)
        except ValueError as err:
            problems.append(f"event {i} ({raw.get('name', '?')}): {str(err).splitlines()[0]}")
            continue
        if ev.end < ev.start:
            problems.append(f"{ev.name}: ends before it starts")
            continue
        events.append(ev)
    return events, problems


def _shift(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year + years)
    except ValueError:  # Feb 29
        return d.replace(year=d.year + years, day=28)


def season(ev: SeasonalEvent, start: date) -> tuple[date, date, str]:
    """The event's dates as of `start`: a recurring event whose dates are past is carried into the next
    year it lands in, with a note to verify them."""
    first, last = ev.start, ev.end
    if not ev.recurs or last >= start:
        return first, last, ""
    years = start.year - last.year
    if _shift(last, years) < start:
        years += 1
    return _shift(first, years), _shift(last, years), f"dates from {ev.start.year}: verify for this year"


def occurrences(ev: SeasonalEvent, start: date, end: date) -> list[SeasonalDay]:
    """The days `ev` shows on inside [start, end]."""
    first, last, verify = season(ev, start)
    if last < start or first > end:
        return []
    days: list[SeasonalDay] = []
    if first == last:
        return [SeasonalDay(date=first.isoformat(), label=ev.name, event=ev, verify=verify)]
    if start <= first <= end:
        days.append(SeasonalDay(date=first.isoformat(), label=f"{ev.name} opens", event=ev, verify=verify))
    d = max(first + timedelta(days=1), start)
    d += timedelta(days=(5 - d.weekday()) % 7)  # the next Saturday
    while d <= min(last, end):
        days.append(SeasonalDay(date=d.isoformat(), label=ev.name, event=ev, verify=verify))
        d += timedelta(days=7)
    return days


def for_window(
    events: list[SeasonalEvent],
    start: date,
    end: date,
    *,
    home: bool | None = None,
    destination: str | None = None,
) -> list[SeasonalDay]:
    """Every shown day in the window for the home events (`home=True`) or a destination's."""
    out: list[SeasonalDay] = []
    for ev in events:
        if home is not None and ev.home != home:
            continue
        if destination is not None and ev.destination != destination:
            continue
        out.extend(occurrences(ev, start, end))
    return sorted(out, key=lambda d: d.date)


def dossier_rows(events: list[SeasonalEvent], slug: str, today: date) -> list[dict[str, Any]]:
    """A destination's seasonal events in the coming year, one row per event (not per day)."""
    rows = []
    for ev in events:
        if ev.destination != slug:
            continue
        first, last, verify = season(ev, today)
        if last < today or first > today + timedelta(days=365):
            continue
        rows.append({
            "name": ev.name, "place": ev.place, "start": first.isoformat(), "end": last.isoformat(),
            "times": ev.times, "cost": ev.cost, "url": ev.url, "verified": ev.verified, "note": ev.note,
            "verify": verify,
        })
    return sorted(rows, key=lambda r: r["start"])
