"""Everything the corpus holds about a destination, as data: the index and the dossier.

A destination is a folder-note (`destinations/<group…>/<slug>/<slug>.md`). Research accretes beside it:
`flights/<depart>.md` and `lodging/<check-in>.md` reports (each with a JSON sidecar, see
`harness.travel.reports`), `food/*-food-bank.md` tables, and `assets/` images. Nothing here fetches:
the index and the dossier are read from the vault and the weights file, so a dashboard can ask for
them on every refresh.

Prices are snapshots. Every one carries the date it was researched and its age in days, and a window
that has already departed is marked past; nothing is estimated when no report exists.
"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from harness import clock
from harness.corpus import load_doc, split_sections
from harness.travel.ranking.weights import WeightConfig
from harness.travel.reports import read_sidecar

_HEADING = re.compile(r"^# (.+)$", re.M)
_EMBED = re.compile(r"!\[\[([^\]|]+\.(?:jpe?g|png|webp))", re.I)
_LABEL = re.compile(r"\*\*\[([a-z][a-z -]{1,20})\]\*\*")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp"}
SCREEN_SECTIONS = ("Screens", "Composite-screen status", "Screen calibration")
SEASON_SECTIONS = ("Best season", "Season note", "Getting there + season")


RESEARCH_FOLDERS = frozenset({"flights", "lodging", "food", "assets"})


def destination_notes(travel_root: Path) -> list[Path]:
    """Every destination folder-note, wherever it is filed. A research folder's own index page
    (`lodging/lodging.md`) is not a destination."""
    base = travel_root / "destinations"
    return sorted(
        p
        for p in base.glob("**/*.md")
        if p.stem == p.parent.name and not p.stem.startswith("_") and p.stem not in RESEARCH_FOLDERS
    )


def _plain(text: str) -> str:
    """Markdown emphasis and wikilink syntax removed; whitespace collapsed."""
    text = re.sub(r"!\[\[[^\]]*\]\]", "", text)
    text = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"[*_`]+", "", text)
    return " ".join(text.split())


def _section(sections: dict[str, str], *names: str) -> str:
    for name in names:
        for heading, text in sections.items():
            if heading.lower().startswith(name.lower()):
                return text
    return ""


def _first_paragraph(text: str) -> str:
    lines: list[str] = []
    for line in text.splitlines():
        if not line.strip():
            if lines:
                break
            continue
        lines.append(line.strip())
    return _plain(" ".join(lines))


def _bullets(text: str, limit: int = 6) -> list[str]:
    """A section's top-level bullets as plain text, each with its wrapped continuation lines."""
    items: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if re.match(r"^[-*]\s", line):
            items.append(stripped[1:].strip())
        elif items and stripped and line.startswith((" ", "\t")) and not re.match(r"^\s*[-*]\s", line):
            items[-1] += " " + stripped
        elif not stripped:
            continue
        elif items and not line.startswith((" ", "\t")):
            break
    return [b for b in (_plain(i) for i in items) if b][:limit]


def _rel(path: Path, vault_root: Path) -> str:
    return str(path.relative_to(vault_root))


def _hero(folder: Path, body: str, vault_root: Path) -> tuple[str | None, str]:
    """The page's first embedded image that exists (with the italic caption under it), else the first
    image in `assets/`."""
    lines = body.splitlines()
    for i, line in enumerate(lines):
        m = _EMBED.search(line)
        if m and (vault_root / m.group(1)).is_file():
            nxt = lines[i + 1].strip() if i + 1 < len(lines) else ""
            caption = _plain(nxt) if nxt.startswith("*") and not nxt.startswith("**") else ""
            return m.group(1), caption
    assets = folder / "assets"
    if assets.is_dir():
        for p in sorted(assets.iterdir()):
            if p.suffix.lower() in _IMAGE_SUFFIXES:
                return _rel(p, vault_root), ""
    return None, ""


def _age(researched: str | None, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(str(researched))).days
    except ValueError:
        return None


def fare_window(doc: dict[str, Any], home: str, today: date, report: str) -> dict[str, Any]:
    """One flights sidecar as a dossier row: per origin, the cheapest economy fare, the cheapest
    nonstop economy fare, and the cheapest first-class fare."""
    origins = []
    listed = list(dict.fromkeys([*doc.get("origins", []), *(f["origin"] for f in doc.get("fares", []))]))
    for origin in listed:
        fares = [f for f in doc.get("fares", []) if f.get("origin") == origin]
        economy = sorted((f for f in fares if f.get("cabin") == "economy"), key=lambda f: f["price"])
        nonstop = [f for f in economy if f.get("stops") == 0]
        first = sorted((f for f in fares if f.get("cabin") == "first"), key=lambda f: f["price"])
        lead = (nonstop or economy or [None])[0]
        origins.append(
            {
                "origin": origin,
                "home": bool(home) and origin == home,
                "economy": economy[0]["price"] if economy else None,
                "economy_nonstop": nonstop[0]["price"] if nonstop else None,
                "first": first[0]["price"] if first else None,
                "airline": lead.get("airline", "") if lead else "",
                "aircraft": lead.get("aircraft", "") if lead else "",
                "duration_min": lead.get("duration_min") if lead else None,
            }
        )
    origins.sort(key=lambda o: (not o["home"], o["origin"]))
    depart = str(doc.get("depart") or "")
    return {
        "depart": depart,
        "return": doc.get("return"),
        "researched": doc.get("researched"),
        "age_days": _age(doc.get("researched"), today),
        "past": bool(depart) and depart < today.isoformat(),
        "report": report,
        "dest_iata": doc.get("dest_iata"),
        "origins": origins,
    }


def lodging_band(price: float | None, band: list[float]) -> str | None:
    """Where a nightly price sits against the configured comfort band `[low, high]`."""
    if price is None or len(band) != 2:
        return None
    return "under" if price < band[0] else "in-band" if price <= band[1] else "splurge"


def lodging_window(doc: dict[str, Any], band: list[float], today: date, report: str) -> dict[str, Any]:
    props = [{**p, "band": lodging_band(p.get("price_per_night"), band)} for p in doc.get("properties", [])]
    props.sort(key=lambda p: (p.get("price_per_night") is None, p.get("price_per_night") or 0))
    check_in = str(doc.get("check_in") or "")
    return {
        "check_in": check_in,
        "check_out": doc.get("check_out"),
        "nights": doc.get("nights"),
        "researched": doc.get("researched"),
        "age_days": _age(doc.get("researched"), today),
        "past": bool(check_in) and check_in < today.isoformat(),
        "report": report,
        "hotels": props,
    }


def _cell(text: str) -> str | None:
    """A table cell's text, or None for an empty one or a dash."""
    plain = _plain(text)
    return plain if plain.strip("—–- ") else None


def parse_food_bank(text: str) -> list[dict[str, Any]]:
    """The rows of a food bank's table. The first column is the place; a column headed Rating or Area
    is read as such; the last column is the note, and a bold bracketed word in it is the row's label."""
    rows: list[dict[str, Any]] = []
    header: list[str] = []
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            header = [] if rows or not header else header
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not header:
            header = [c.lower() for c in cells]
            continue
        if all(set(c) <= set("-: ") for c in cells) or len(cells) != len(header):
            continue
        by = dict(zip(header, cells, strict=True))
        note = cells[-1] if len(cells) > 1 else ""
        label = _LABEL.search(note)
        name = _BOLD.search(cells[0])
        rows.append(
            {
                "place": _plain(name.group(1) if name else cells[0]),
                "rating": _cell(by.get("rating", "")),
                "area": _cell(by.get("area", "")),
                "label": label.group(1) if label else None,
                "note": _plain(_LABEL.sub("", note)),
            }
        )
    return rows


def _reports(folder: Path, kind: str, vault_root: Path) -> list[tuple[dict[str, Any], str]]:
    out = []
    for side in sorted((folder / kind).glob("*.json")) if (folder / kind).is_dir() else []:
        doc = read_sidecar(side)
        if doc and doc.get("kind") == kind:
            out.append((doc, _rel(side.with_suffix(".md"), vault_root)))
    return out


def _windows_first(rows: list[dict[str, Any]], key: str) -> list[dict[str, Any]]:
    """Upcoming windows soonest first, then past ones newest first."""
    upcoming = sorted((r for r in rows if not r["past"]), key=lambda r: r[key])
    past = sorted((r for r in rows if r["past"]), key=lambda r: r[key], reverse=True)
    return [*upcoming, *past]


def cheapest_fare(fares: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The lowest economy fare across a destination's upcoming windows, a home-airport fare first."""
    best: tuple[tuple[bool, int], dict[str, Any]] | None = None
    for w in fares:
        if w["past"]:
            continue
        for o in w["origins"]:
            if o["economy"] is None:
                continue
            rank = (not o["home"], o["economy"])
            if best is None or rank < best[0]:
                best = (
                    rank,
                    {
                        "price": o["economy"],
                        "origin": o["origin"],
                        "home": o["home"],
                        "nonstop": o["economy_nonstop"] == o["economy"],
                        "depart": w["depart"],
                        "researched": w["researched"],
                        "age_days": w["age_days"],
                    },
                )
    return best[1] if best else None


def read_destination(
    note: Path, vault_root: Path, weights: WeightConfig, today: date, *, full: bool
) -> dict[str, Any]:
    """One destination. `full=False` is the index entry: identity, counts and the cheapest fare."""
    slug, folder = note.stem, note.parent
    meta, body = load_doc(note)
    sections = split_sections(body)
    title = _HEADING.search(body)
    groups = folder.relative_to(vault_root / "travel" / "destinations").parts[:-1]
    hero, caption = _hero(folder, body, vault_root)
    quote = " ".join(
        ln.lstrip("> ").strip() for ln in sections.get("_preamble", "").splitlines() if ln.startswith(">")
    )
    flight_docs = _reports(folder, "flights", vault_root)
    # the airport the weights name for it, else the one its newest fare report was searched to
    airport = weights.destination_airports.get(slug, "") or next(
        (str(d.get("dest_iata")) for d, _ in reversed(flight_docs) if d.get("dest_iata")), ""
    )
    home = weights.flight.home_airport
    nudge = weights.destination_nudge.get(slug)
    months = sorted(set(getattr(nudge, "best_windows", []) or []))
    fares = _windows_first([fare_window(d, home, today, rel) for d, rel in flight_docs], "depart")
    lodging = _windows_first(
        [
            lodging_window(d, list(weights.lodging.band_per_night), today, rel)
            for d, rel in _reports(folder, "lodging", vault_root)
        ],
        "check_in",
    )
    food_files = (
        sorted((folder / "food").glob("*food-bank*.md"), reverse=True) if (folder / "food").is_dir() else []
    )
    entry: dict[str, Any] = {
        "slug": slug,
        # a page title may carry a subtitle after a dash ("Harbor Town — a quiet weekend"): the name
        # is the part before it
        "name": re.split(r"\s+[—–]\s+", _plain(title.group(1)))[0] if title else slug,
        "doc": _rel(note, vault_root),
        # where it is filed is the grouping: every page has a place, few carry the frontmatter
        "region": groups[0] if groups else "",
        "archetype": groups[1] if len(groups) > 1 else "",
        "hero": hero,
        "blurb": _plain(quote)[:320],
        "airport": airport,
        "home_airport": home,
        "home_direct": bool(airport) and airport in weights.flight.home_airport_served_iata,
        "best_months": months,
        "in_season": today.month in months if months else None,
        "counts": {"flights": len(fares), "lodging": len(lodging), "food": len(food_files)},
        "cheapest": cheapest_fare(fares),
    }
    if not full:
        return entry
    screens = _bullets(_section(sections, *SCREEN_SECTIONS))
    food = []
    for f in food_files:
        fmeta, fbody = load_doc(f)
        rows = parse_food_bank(fbody)
        if rows:
            food.append(
                {
                    "report": _rel(f, vault_root),
                    "researched": str(fmeta.get("researched") or f.stem[:10]),
                    "rows": rows,
                }
            )
    from harness.travel.seasonal import dossier_rows, read_seasonal

    seasonal, _ = read_seasonal(vault_root / "travel")
    return {
        **entry,
        "seasonal": dossier_rows(seasonal, slug, today),
        "hero_caption": caption,
        "tags": [str(t) for t in meta.get("tags") or []],
        "access": str(meta.get("access") or ""),
        "trip_shape": _first_paragraph(_section(sections, "Trip-shape")),
        "season_note": _first_paragraph(_section(sections, *SEASON_SECTIONS))[:400],
        "lodging_anchors": _bullets(_section(sections, "Lodging anchors"), limit=5),
        "screens": screens,
        "fares": fares,
        "lodging": lodging,
        "food": food,
    }


def index(
    travel_root: Path, vault_root: Path, weights: WeightConfig, today: date | None = None
) -> dict[str, Any]:
    """Every destination as a picker entry. Researched ones first (most reports first), then by name;
    the default is the first entry."""
    today = today or clock.today()
    entries = [
        read_destination(n, vault_root, weights, today, full=False) for n in destination_notes(travel_root)
    ]
    entries.sort(
        key=lambda e: (-(e["counts"]["flights"] + e["counts"]["lodging"] + e["counts"]["food"]), e["name"])
    )
    return {
        "scope": "destination",
        "default": entries[0]["slug"] if entries else None,
        "home_airport": weights.flight.home_airport,
        "entries": entries,
        "regions": sorted({e["region"] for e in entries if e["region"]}),
        "archetypes": sorted({e["archetype"] for e in entries if e["archetype"]}),
    }


def dossier(
    slug: str, travel_root: Path, vault_root: Path, weights: WeightConfig, today: date | None = None
) -> dict[str, Any] | None:
    """The dossier for `slug`, or None when no destination has that slug."""
    note = next((n for n in destination_notes(travel_root) if n.stem == slug), None)
    if note is None:
        return None
    return read_destination(note, vault_root, weights, today or clock.today(), full=True)


# --- the console contracts: what the picker and the dossier widget read ---------------------------


class CheapestFare(BaseModel):
    price: int
    origin: str
    home: bool
    nonstop: bool
    depart: str
    researched: str | None
    age_days: int | None


class DestinationCounts(BaseModel):
    flights: int
    lodging: int
    food: int


class DestinationEntry(BaseModel):
    """One destination in the picker."""

    slug: str
    name: str
    doc: str
    region: str
    archetype: str
    hero: str | None
    blurb: str
    airport: str
    home_airport: str
    home_direct: bool
    best_months: list[int]
    in_season: bool | None
    counts: DestinationCounts
    cheapest: CheapestFare | None


class DestinationIndex(BaseModel):
    """`hn travel destinations --json`."""

    scope: str
    default: str | None
    home_airport: str
    entries: list[DestinationEntry]
    regions: list[str]
    archetypes: list[str]


class OriginFares(BaseModel):
    origin: str
    home: bool
    economy: int | None
    economy_nonstop: int | None
    first: int | None
    airline: str
    aircraft: str
    duration_min: int | None


class FareWindow(BaseModel):
    depart: str
    return_: str | None = Field(alias="return")
    researched: str | None
    age_days: int | None
    past: bool
    report: str
    dest_iata: str | None
    origins: list[OriginFares]

    model_config = {"populate_by_name": True}


class LodgingProperty(BaseModel):
    name: str
    hotel_class: int | None
    rating: float | None
    reviews: int | None
    price_per_night: int | None
    total: int | None
    deal: str
    link: str
    photo: str | None
    band: str | None


class LodgingWindow(BaseModel):
    check_in: str
    check_out: str | None
    nights: int | None
    researched: str | None
    age_days: int | None
    past: bool
    report: str
    hotels: list[LodgingProperty]  # the report's properties, lowest price first


class FoodRow(BaseModel):
    place: str
    rating: str | None
    area: str | None
    label: str | None
    note: str


class FoodBank(BaseModel):
    report: str
    researched: str
    rows: list[FoodRow]


class SeasonalRow(BaseModel):
    name: str
    place: str = ""
    start: str
    end: str
    times: str = ""
    cost: str = ""
    url: str = ""
    verified: str = ""
    note: str = ""
    verify: str = ""  # set when the dates are carried over from an earlier year


class DestinationDossier(DestinationEntry):
    """`hn travel destination SLUG --json`."""

    hero_caption: str
    tags: list[str]
    access: str
    trip_shape: str
    season_note: str
    lodging_anchors: list[str]
    screens: list[str]
    fares: list[FareWindow]
    lodging: list[LodgingWindow]
    food: list[FoodBank]
    seasonal: list[SeasonalRow] = Field(default_factory=list)  # reference/seasonal.json, this destination's


# --- the fare matrix: every researched route against every upcoming window ------------------------


def _window_label(depart: str, ret: str | None) -> str:
    start = date.fromisoformat(depart)
    text = f"{start.strftime('%a')} {start.month}/{start.day}"
    if ret:
        end = date.fromisoformat(ret)
        text += f" – {end.month}/{end.day}"
    return text


def fare_matrix(
    travel_root: Path, vault_root: Path, weights: WeightConfig, today: date | None = None
) -> dict[str, Any]:
    """Routes down, upcoming travel windows across. A cell is the cheapest nonstop economy round trip
    in that window's report, or the cheapest with stops when no nonstop was returned (`nonstop: false`),
    with the first-class fare when one was pulled, the snapshot's age, and the report it came from.
    Routes from the home airport come first. Past windows are left out; an empty cell means no report."""
    today = today or clock.today()
    home = weights.flight.home_airport
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    windows: dict[str, dict[str, Any]] = {}
    for note in destination_notes(travel_root):
        entry = read_destination(note, vault_root, weights, today, full=True)
        for w in entry["fares"]:
            if w["past"] or not w["dest_iata"]:
                continue
            key = f"{w['depart']}_{w['return'] or ''}"
            windows.setdefault(
                key,
                {
                    "key": key,
                    "depart": w["depart"],
                    "return": w["return"],
                    "label": _window_label(w["depart"], w["return"]),
                },
            )
            for o in w["origins"]:
                if o["economy"] is None:
                    continue
                row = rows.setdefault(
                    (o["origin"], w["dest_iata"]),
                    {
                        "origin": o["origin"],
                        "home": o["home"],
                        "dest_iata": w["dest_iata"],
                        "names": [],
                        "slugs": [],
                        "cells": {},
                    },
                )
                if entry["slug"] not in row["slugs"]:
                    row["slugs"].append(entry["slug"])
                    row["names"].append(entry["name"])
                nonstop = o["economy_nonstop"] is not None
                cell = {
                    "price": o["economy_nonstop"] if nonstop else o["economy"],
                    "nonstop": nonstop,
                    "with_stops": o["economy"] if nonstop and o["economy"] < o["economy_nonstop"] else None,
                    "first": o["first"],
                    "researched": w["researched"],
                    "age_days": w["age_days"],
                    "report": w["report"],
                }
                held = row["cells"].get(key)
                # two destinations can share an airport and a window: the newer snapshot stands
                if held is None or str(cell["researched"]) > str(held["researched"]):
                    row["cells"][key] = cell
    ordered = sorted(
        rows.values(),
        key=lambda r: (not r["home"], r["origin"], min(c["price"] for c in r["cells"].values())),
    )
    for r in ordered:
        r["low"] = min(c["price"] for c in r["cells"].values())
    return {
        "home_airport": home,
        "today": today.isoformat(),
        "windows": sorted(windows.values(), key=lambda w: w["depart"]),
        "rows": ordered,
    }


class FareCell(BaseModel):
    price: int
    nonstop: bool
    with_stops: int | None
    first: int | None
    researched: str | None
    age_days: int | None
    report: str


class FareRoute(BaseModel):
    origin: str
    home: bool
    dest_iata: str
    names: list[str]
    slugs: list[str]
    cells: dict[str, FareCell]
    low: int


class FareWindowHead(BaseModel):
    key: str
    depart: str
    return_: str | None = Field(alias="return")
    label: str

    model_config = {"populate_by_name": True}


class FareMatrix(BaseModel):
    """`hn travel fares --json`."""

    home_airport: str
    today: str
    windows: list[FareWindowHead]
    rows: list[FareRoute]


# --- a price for a destination and a window, for the cards that pitch one ---------------------------

WINDOW_SLACK_DAYS = 1  # a report researched for Friday prices a card whose window starts Thursday or Saturday


def _near(iso: str, start: date) -> int | None:
    try:
        gap = abs((date.fromisoformat(iso) - start).days)
    except ValueError:
        return None
    return gap if gap <= WINDOW_SLACK_DAYS else None


class Pricer:
    """What the reports on file say a destination costs for a window: the fare from the home airport
    (else the first origin with one) and the nightly lodging range. A report matches when its window
    starts within a day of the asked one. No report, no number: `fare` or `lodging` is None."""

    def __init__(self, travel_root: Path, vault_root: Path, weights: WeightConfig, today: date | None = None):
        self._args = (vault_root, weights, today or clock.today())
        self._notes = {n.stem: n for n in destination_notes(travel_root)}
        self._names: dict[str, str] = {}
        self._cache: dict[str, dict[str, Any] | None] = {}

    def _dossier(self, slug: str) -> dict[str, Any] | None:
        if slug not in self._cache:
            note = self._notes.get(slug)
            self._cache[slug] = read_destination(note, *self._args, full=True) if note else None
        return self._cache[slug]

    def dossier(self, slug: str) -> dict[str, Any] | None:
        """The full dossier for a destination slug, read once per Pricer; None when no page has it."""
        return self._dossier(slug)

    def slug_for(self, label: str) -> str | None:
        """The destination whose name or slug a display label means ("Harbor Town" → harbor-town)."""
        if not self._names:
            for slug in self._notes:
                d = self._dossier(slug)
                if d:
                    self._names[re.sub(r"[^a-z0-9]+", " ", d["name"].lower()).strip()] = slug
                self._names.setdefault(slug.replace("-", " "), slug)
        key = re.sub(r"[^a-z0-9]+", " ", label.lower()).strip()
        if key in self._names:
            return self._names[key]
        hits = {
            s for name, s in self._names.items() if name.startswith(key + " ") or key.startswith(name + " ")
        }
        return hits.pop() if len(hits) == 1 else None

    def price(self, slug: str, start: date, end: date | None = None) -> dict[str, Any]:
        d = self._dossier(slug)
        nights = (end - start).days if end and end > start else None
        out: dict[str, Any] = {"fare": None, "lodging": None, "nights": nights, "total": None}
        if d is None:
            return out
        fares = [(gap, w) for w in d["fares"] if (gap := _near(w["depart"], start)) is not None]
        for _, w in sorted(fares, key=lambda x: x[0]):
            origin = next((o for o in w["origins"] if o["economy"] is not None), None)
            if origin is None:
                continue
            nonstop = origin["economy_nonstop"] is not None
            out["fare"] = {
                "origin": origin["origin"],
                "home": origin["home"],
                "price": origin["economy_nonstop"] if nonstop else origin["economy"],
                "nonstop": nonstop,
                "depart": w["depart"],
                "researched": w["researched"],
                "age_days": w["age_days"],
                "report": w["report"],
            }
            break
        stays = [(gap, s) for s in d["lodging"] if (gap := _near(s["check_in"], start)) is not None]
        for _, s in sorted(stays, key=lambda x: x[0]):
            priced = [h for h in s["hotels"] if h["price_per_night"] is not None]
            if not priced:
                continue
            in_band = [h for h in priced if h["band"] == "in-band"]
            basis = (in_band or priced)[0]
            out["lodging"] = {
                "low": priced[0]["price_per_night"],
                "high": priced[-1]["price_per_night"],
                "basis": basis["price_per_night"],
                "basis_name": basis["name"],
                "basis_band": basis["band"],
                "check_in": s["check_in"],
                "researched": s["researched"],
                "age_days": s["age_days"],
                "report": s["report"],
            }
            break
        if out["fare"] and out["lodging"] and nights:
            # one traveler's fare plus the room for the stay, at the in-band hotel when a band is set
            out["total"] = out["fare"]["price"] + nights * out["lodging"]["basis"]
        return out


def pricer_for_settings() -> Pricer:
    from harness.travel.config.settings import get_settings
    from harness.travel.ranking.weights import load_weights

    settings = get_settings()
    return Pricer(settings.travel_corpus_path, settings.tracker_path, load_weights())
