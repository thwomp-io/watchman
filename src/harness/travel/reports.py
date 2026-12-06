"""Report sidecars: the numbers of a flights or lodging report, as JSON beside the markdown.

A research report is a markdown page for a person. Every surface that wants its prices (a destination
dossier, a fare matrix, an option tile) would otherwise parse prose, so each report also gets a small
JSON file with the same stem: `flights/2027-01-08.md` + `flights/2027-01-08.json`. The markdown stays
the page; the sidecar is the data. A sidecar carries a format number, and a reader refuses one it does
not know.

Two ways a sidecar is made:

- at write time, from the search the report was rendered from (`source: "search"`);
- by `backfill`, for a report written before sidecars existed, read back from the report's own tables
  and headings (`source: "report"`). That reader handles the two layouts this engine writes and
  nothing else; a page it cannot read is skipped and named.

Prices are what the search returned on `researched`: a snapshot, never refreshed here.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from datetime import date
from pathlib import Path
from typing import Any

from harness.travel.models import FlightSearch, HotelSearch

FORMAT = 1
KINDS = ("flights", "lodging")


def _cabin(text: str) -> str:
    """'First Class' / 'first' → 'first'; 'Economy' → 'economy'."""
    word = text.strip().lower().split()[0] if text.strip() else ""
    return {"business": "business", "first": "first", "premium": "premium"}.get(word, "economy")


def flights_sidecar(search: FlightSearch, researched: date) -> dict[str, Any]:
    from harness.travel.flights import short_aircraft  # the report's own short names (E175, 737-800)

    fares = []
    for o in sorted(search.options, key=lambda o: (o.origin_iata, _cabin(o.cabin), o.price_usd)):
        aircraft = list(dict.fromkeys(short_aircraft(leg.airplane) for leg in o.legs if leg.airplane))
        fares.append(
            {
                "origin": o.origin_iata,
                "cabin": _cabin(o.cabin),
                "price": round(o.price_usd),
                "stops": o.stops,
                "duration_min": o.total_duration_minutes,
                "airline": o.primary_airline,
                "aircraft": " / ".join(aircraft),
                "depart_time": o.depart_time,
                "arrive_time": o.arrive_time,
            }
        )
    return {
        "format": FORMAT,
        "kind": "flights",
        "source": "search",
        "researched": researched.isoformat(),
        "origins": list(search.origins),
        "dest_iata": search.dest_iata,
        "depart": search.depart.isoformat(),
        "return": search.return_.isoformat() if search.return_ else None,
        "round_trip": search.round_trip,
        "home_airport": search.home_airport,
        "comparison_airport": search.comparison_airport,
        "fares": fares,
    }


def lodging_sidecar(
    search: HotelSearch, researched: date, photos: dict[str, str] | None = None
) -> dict[str, Any]:
    """`photos` maps a property's name to the vault path of its stored hero image."""
    photos = photos or {}
    return {
        "format": FORMAT,
        "kind": "lodging",
        "source": "search",
        "researched": researched.isoformat(),
        "location": search.location,
        "check_in": search.check_in.isoformat(),
        "check_out": search.check_out.isoformat(),
        "nights": search.nights,
        "properties": [
            {
                "name": o.name,
                "hotel_class": o.hotel_class,
                "rating": o.overall_rating,
                "reviews": o.reviews,
                "price_per_night": None if o.price_per_night_usd is None else round(o.price_per_night_usd),
                "total": None if o.total_usd is None else round(o.total_usd),
                "deal": o.deal,
                "link": o.booking_link,
                "photo": photos.get(o.name),
            }
            for o in search.offers
        ],
    }


def sidecar_path(report: Path) -> Path:
    return report.with_suffix(".json")


def write_sidecar(report: Path, doc: dict[str, Any]) -> Path:
    path = sidecar_path(report)
    path.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n")
    return path


def read_sidecar(path: Path) -> dict[str, Any] | None:
    """The sidecar at `path`, or None when it is absent, unreadable, or a format this version does
    not know."""
    try:
        doc = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(doc, dict) or doc.get("format") != FORMAT or doc.get("kind") not in KINDS:
        return None
    return doc


# --- reading a report this engine wrote, for the backfill ----------------------------------------

_ISO = r"(\d{4}-\d{2}-\d{2})"
_FLIGHTS_TITLE = re.compile(r"^# Flights — (?P<origins>[A-Z /]+?) → (?P<dest>[A-Z]{3})\s*$", re.M)
_FLIGHTS_META = re.compile(
    rf"^\*\*{_ISO}(?: → {_ISO})?\*\* · (?P<trip>round trip|one way) · researched {_ISO}", re.M
)
_FROM = re.compile(r"^## From (?P<origin>[A-Z]{3})\b")
_CABIN_HEAD = re.compile(r"^### (?P<cabin>.+?)\s*$")
_PRICE = re.compile(r"\$([\d,]+)")
_DUR = re.compile(r"(?:(\d+)h)?\s*(?:(\d+)m)?")
_LODGING_TITLE = re.compile(rf"^# Lodging — (?P<location>.+?) · {_ISO} → {_ISO}\s*$", re.M)
_RESEARCHED = re.compile(rf"Researched {_ISO}")
_NIGHTS = re.compile(r"\((\d+)n\)")
_STARS = re.compile(r"(\d)★ ·")
_RATING = re.compile(r"(\d\.\d)★ \(([\d,]+) reviews\)")
_NIGHTLY = re.compile(r"\*\*\$([\d,]+)/night\*\*")
_TOTAL = re.compile(r"\$([\d,]+) total")
_EMBED = re.compile(r"!\[\[([^\]|]+)")
_BOOK = re.compile(r"\[Book →\]\(([^)]+)\)")


def _minutes(text: str) -> int | None:
    m = _DUR.fullmatch(text.strip())
    if not m or not (m.group(1) or m.group(2)):
        return None
    return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def parse_flights_report(text: str) -> dict[str, Any] | None:
    title, meta = _FLIGHTS_TITLE.search(text), _FLIGHTS_META.search(text)
    if not title or not meta:
        return None
    origin = cabin = ""
    fares: list[dict[str, Any]] = []
    for line in text.splitlines():
        if m := _FROM.match(line):
            origin, cabin = m.group("origin"), ""
        elif m := _CABIN_HEAD.match(line):
            cabin = _cabin(m.group("cabin"))
        elif origin and cabin and line.startswith("|") and "$" in line:
            cells = _cells(line)
            if len(cells) < 7 or not (price := _PRICE.search(cells[-1])):
                continue
            times = [t.strip() for t in cells[0].split("→")]
            fares.append(
                {
                    "origin": origin,
                    "cabin": cabin,
                    "price": int(price.group(1).replace(",", "")),
                    "stops": 0
                    if cells[1].lower().startswith("nonstop")
                    else int((re.match(r"\d+", cells[1]) or [1])[0]),
                    "duration_min": _minutes(cells[2]),
                    "airline": cells[3],
                    "aircraft": cells[4],
                    "depart_time": times[0],
                    "arrive_time": times[1] if len(times) > 1 else "",
                }
            )
    origins = [o.strip() for o in title.group("origins").split("/") if o.strip()]
    return {
        "format": FORMAT,
        "kind": "flights",
        "source": "report",
        "researched": meta.group(4),
        "origins": origins,
        "dest_iata": title.group("dest"),
        "depart": meta.group(1),
        "return": meta.group(2),
        "round_trip": meta.group("trip") == "round trip",
        "home_airport": "",
        "comparison_airport": "",
        "fares": fares,
    }


def parse_lodging_report(text: str) -> dict[str, Any] | None:
    title, researched = _LODGING_TITLE.search(text), _RESEARCHED.search(text)
    if not title or not researched:
        return None
    properties: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = {
                "name": line[3:].strip(),
                "hotel_class": None,
                "rating": None,
                "reviews": None,
                "price_per_night": None,
                "total": None,
                "deal": "",
                "link": "",
                "photo": None,
            }
            properties.append(current)
        elif current is None:
            continue
        elif (
            line.startswith("*")
            and "★" in line
            and current["rating"] is None
            and current["hotel_class"] is None
        ):
            if m := _STARS.search(line):
                current["hotel_class"] = int(m.group(1))
            if m := _RATING.search(line):
                current["rating"], current["reviews"] = float(m.group(1)), int(m.group(2).replace(",", ""))
            if m := _NIGHTLY.search(line):
                current["price_per_night"] = int(m.group(1).replace(",", ""))
            if m := _TOTAL.search(line):
                current["total"] = int(m.group(1).replace(",", ""))
        elif current["photo"] is None and (m := _EMBED.search(line)):
            current["photo"] = m.group(1).strip()
        elif m := _BOOK.search(line):
            current["link"] = m.group(1)
    nights = _NIGHTS.search(text)
    return {
        "format": FORMAT,
        "kind": "lodging",
        "source": "report",
        "researched": researched.group(1),
        "location": title.group("location"),
        "check_in": title.group(2),
        "check_out": title.group(3),
        "nights": int(nights.group(1)) if nights else None,
        "properties": properties,
    }


def report_files(travel_root: Path) -> Iterator[tuple[str, Path]]:
    """Every `(kind, report.md)` under a travel corpus: a dated page in a `flights/` or `lodging/` folder."""
    for kind in KINDS:
        for path in sorted(travel_root.glob(f"**/{kind}/*.md")):
            if re.fullmatch(r"\d{4}-\d{2}-\d{2}", path.stem):
                yield kind, path


def backfill(travel_root: Path, *, write: bool = False) -> dict[str, Any]:
    """Make a sidecar for each report that has none. Returns what was (or would be) written, what
    already had one, and the pages that could not be read."""
    made: list[str] = []
    unreadable: list[str] = []
    had = 0
    for kind, report in report_files(travel_root):
        if sidecar_path(report).exists():
            had += 1
            continue
        text = report.read_text()
        doc = parse_flights_report(text) if kind == "flights" else parse_lodging_report(text)
        rows = (doc or {}).get("fares" if kind == "flights" else "properties")
        rel = str(report.relative_to(travel_root))
        if not doc or not rows:
            unreadable.append(rel)
            continue
        if write:
            write_sidecar(report, doc)
        made.append(rel)
    return {"written": write, "made": made, "already": had, "unreadable": unreadable}
