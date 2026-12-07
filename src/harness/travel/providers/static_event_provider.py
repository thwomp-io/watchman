"""Offline events from a pack's fixture: the events twin of the static weather.

A weight pack that carries `travel/events.json` reads what is on from that file: no ticketing
request, no key. The file holds made-up events with no dates on them, each placed a number of days
after today (`in_days`); under a pack that pins the clock, "today" is the pack's moment, so the
Calendar tab lists the same events every time the demo runs. A live scan cannot do that: it
answers for the real present.

Fixture shape (written by `scripts/gen_sample_events.py`):

    {"events": [{"in_days": 3, "name", "segment", "genre", "subgenre", "local_time": "19:30",
                 "venue", "city"}, …]}

Every city asked for is answered with the fixture's events: a pack has one sample home, and a
second city in the same scan gets none, so nothing is listed twice.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from harness import clock
from harness.travel.models import EventResult
from harness.travel.providers.base import ProviderError


class StaticEventProvider:
    """Serves the event-search contract from one fixture file."""

    name = "pack fixture"

    def __init__(self, path: Path) -> None:
        try:
            data: dict[str, Any] = json.loads(path.read_text())
            self._events: list[dict[str, Any]] = list(data["events"])
        except (OSError, ValueError, KeyError, TypeError) as exc:
            raise ProviderError(f"unreadable events fixture {path.name}: {exc}") from exc
        self._served = False

    def search_events(
        self,
        city: str,
        start_date: date,
        end_date: date,
        *,
        classification: str | None = None,
        size: int = 200,
        near: tuple[float, float, int] | None = None,
        keyword: str | None = None,
    ) -> list[EventResult]:
        if self._served:  # one sample home: a second city in the same scan repeats nothing
            return []
        self._served = True
        today = clock.today()
        want = (classification or "").lower()
        needle = (keyword or "").lower()
        out: list[EventResult] = []
        for row in self._events:
            day = today + timedelta(days=int(row.get("in_days", 0)))
            if not start_date <= day <= end_date:
                continue
            if want and want not in str(row.get("segment", "")).lower():
                continue
            if needle and needle not in str(row.get("name", "")).lower():
                continue
            out.append(EventResult(
                name=str(row.get("name", "")), segment=str(row.get("segment", "")),
                genre=str(row.get("genre", "")), subgenre=str(row.get("subgenre", "")),
                local_date=day.isoformat(), local_time=row.get("local_time"),
                venue=str(row.get("venue", "")), city=str(row.get("city", "")), source="sample",
            ))
        out.sort(key=lambda e: (e.local_date, e.local_time or ""))
        return out[:size]
