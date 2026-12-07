"""A trip's option bank: the candidates for a trip that has no plan yet, as tiles.

A trip goes through two stages. While it is being decided it carries a bank of options (a set of
destinations, each with a reason, a few places to stay and a fare); once it is decided it carries a
schedule. This module reads the first stage from `options.json` beside the trip's folder-note, which
the travel workflow writes by hand or by agent. The console only reads it.

    {
      "format": 1,
      "researched": "2026-11-25",                 # the default snapshot date for prices below
      "lanes": [{"id": "near", "label": "Home-airport nonstop"}, {"id": "far", "label": "The bigger swings"}],
      "options": [
        {
          "id": "harbor-town",                    # unique in the file; defaults to the name, slugified
          "name": "Harbor Town",
          "lane": "near",                         # one of `lanes`, optional
          "destination": "harbor-town",           # a destination page's slug, optional
          "why": "One line on why it fits.",
          "note": "fly to the hub, then drive",   # one line on getting there, optional
          "tags": ["warm", "new"],                # free words; the console filters on them
          "hero": "assets/harbor.jpg",            # relative to the trip folder, optional
          "star": true,                           # the planner's own lead picks, optional
          "shortlist": false,                     # the agreed shortlist, optional
          "fare": {"origin": "ABC", "price": 240, "nonstop": true, "researched": "2026-11-25"},
          "drive": false,                         # true: no flight; the all-in is the stay alone
          "stays": [
            {"name": "The Inn", "nightly": 410, "tier": "in-band", "stars": 4, "rating": 4.7,
             "reviews": 320, "image": "assets/inn.jpg", "link": "https://…", "researched": "2026-11-25"}
          ],
          "food": "travel/destinations/…/food/2026-11-26-food-bank.md"
        }
      ]
    }

Prices: a `fare` in the file is used as written. Without one, the fare comes from the destination's
flights reports for the trip's window (`destinations.Pricer`), so the reports on file keep pricing the
bank as they are refreshed. A stay's `tier` is used as written, else the lodging band in the travel
weights labels it. The all-in cost is one fare per traveler plus the nights at the cheapest in-band stay
(else the cheapest of all), or the stay alone for a drive, and every output says which numbers it added.

`check` lists what is wrong with a file (unknown lanes, missing images, unknown destinations, stays
with no price) so the writer can fix it; the tiles render whatever is usable regardless.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from harness import clock
from harness.travel.destinations import Pricer, lodging_band
from harness.travel.models import Trip

if TYPE_CHECKING:
    from harness.travel.ranking.weights import WeightConfig

OPTIONS_FILE = "options.json"
FORMAT = 1
TIERS = ("under", "in-band", "splurge")


class OptionFare(BaseModel):
    origin: str
    price: int
    nonstop: bool
    researched: str | None = None
    age_days: int | None = None
    report: str | None = None  # the flights report it came from; None when the file states it
    source: str  # "file" | "report"


class OptionStay(BaseModel):
    name: str
    nightly: int | None = None
    tier: str | None = None  # under | in-band | splurge, from the file or the weights' band
    stars: int | None = None
    rating: float | None = None
    reviews: int | None = None
    image: str | None = None  # vault-relative
    link: str | None = None
    researched: str | None = None
    age_days: int | None = None


class OptionLodging(BaseModel):
    """The nightly range a lodging report gives when the file lists no stays for the option."""

    low: int
    high: int
    basis: int
    basis_name: str
    researched: str | None = None
    age_days: int | None = None
    report: str


class OptionCard(BaseModel):
    id: str
    rank: int  # the position in the file: the writer's own order
    name: str
    lane: str | None = None
    lane_label: str | None = None
    destination: str | None = None  # a destination page's slug, when one matched
    destination_doc: str | None = None
    why: str = ""
    note: str = ""  # getting there, in a line
    tags: list[str] = Field(default_factory=list)
    hero: str | None = None  # vault-relative image
    star: bool = False
    shortlist: bool = False
    drive: bool = False  # no flight: the all-in is the stay alone
    fare: OptionFare | None = None
    stays: list[OptionStay] = Field(default_factory=list)
    in_band: OptionStay | None = None  # the cheapest in-band stay: the one the all-in cost uses
    splurge: OptionStay | None = None  # the cheapest splurge
    lodging: OptionLodging | None = None
    all_in: int | None = None
    all_in_basis: str | None = None  # what was added, in words
    food: str | None = None  # a food bank's vault path


class OptionLane(BaseModel):
    id: str
    label: str
    count: int


class OptionTag(BaseModel):
    tag: str
    count: int


class OptionBank(BaseModel):
    trip: str  # the trip's slug; "" when no trip carries a bank
    trip_name: str = ""
    doc: str = ""
    start: str | None = None
    end: str | None = None
    nights: int | None = None
    travelers: int = 1
    researched: str | None = None
    lanes: list[OptionLane] = Field(default_factory=list)
    tags: list[OptionTag] = Field(default_factory=list)
    options: list[OptionCard] = Field(default_factory=list)
    problems: list[str] = Field(default_factory=list)
    note: str = ""


def read_options(folder: Path) -> dict[str, Any] | None:
    p = folder / OPTIONS_FILE
    try:
        data = json.loads(p.read_text()) if p.is_file() else None
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def option_count(folder: Path) -> int:
    data = read_options(folder) or {}
    return len([o for o in data.get("options") or [] if isinstance(o, dict)])


def has_options(folder: Path) -> bool:
    data = read_options(folder)
    return bool(data and isinstance(data.get("options"), list) and data["options"])


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def _int(v: Any) -> int | None:
    try:
        return None if v is None or isinstance(v, bool) else int(round(float(v)))
    except (TypeError, ValueError):
        return None


def _float(v: Any) -> float | None:
    try:
        return None if v is None or isinstance(v, bool) else float(v)
    except (TypeError, ValueError):
        return None


def _str(v: Any) -> str | None:
    return v.strip() if isinstance(v, str) and v.strip() else None


def _age(researched: str | None, today: date) -> int | None:
    try:
        return (today - date.fromisoformat(str(researched))).days if researched else None
    except ValueError:
        return None


def _usd(n: int) -> str:
    return f"${n:,}"


class _Builder:
    def __init__(
        self, trip: Trip, folder: Path, vault_root: Path, pricer: Pricer, weights: WeightConfig, today: date
    ):
        self.trip, self.folder, self.vault_root = trip, folder, vault_root
        self.pricer, self.band, self.today = pricer, list(weights.lodging.band_per_night), today
        self.problems: list[str] = []

    def image(self, value: Any, where: str) -> str | None:
        """A path relative to the trip folder (or already vault-relative) → vault-relative, if it exists."""
        raw = _str(value)
        if raw is None:
            return None
        for candidate in (self.folder / raw, self.vault_root / raw):
            if candidate.is_file():
                return str(candidate.resolve().relative_to(self.vault_root.resolve()))
        self.problems.append(f"{where}: image {raw!r} not found")
        return None

    def stay(self, raw: Any, where: str, default_researched: str | None) -> OptionStay | None:
        if not isinstance(raw, dict) or not _str(raw.get("name")):
            self.problems.append(f"{where}: a stay needs a name")
            return None
        nightly = _int(raw.get("nightly"))  # None = no rate returned (a hotel that sells direct)
        tier = _str(raw.get("tier"))
        if tier is not None and tier not in TIERS:
            self.problems.append(f"{where}: {raw['name']!r} tier {tier!r} is not one of {', '.join(TIERS)}")
            tier = None
        researched = _str(raw.get("researched")) or default_researched
        link = _str(raw.get("link"))
        return OptionStay(
            name=str(raw["name"]).strip(),
            nightly=nightly,
            tier=tier or lodging_band(nightly, self.band),
            stars=_int(raw.get("stars")),
            rating=_float(raw.get("rating")),
            reviews=_int(raw.get("reviews")),
            image=self.image(raw.get("image"), where),
            link=link if link and link.startswith(("http://", "https://")) else None,
            researched=researched,
            age_days=_age(researched, self.today),
        )

    def fare(
        self, raw: Any, slug: str | None, where: str, default_researched: str | None
    ) -> OptionFare | None:
        if isinstance(raw, dict):
            price, origin = _int(raw.get("price")), _str(raw.get("origin"))
            if price is None or origin is None:
                self.problems.append(f"{where}: a fare needs an origin and a price")
            else:
                researched = _str(raw.get("researched")) or default_researched
                return OptionFare(
                    origin=origin, price=price, nonstop=bool(raw.get("nonstop", True)),
                    researched=researched, age_days=_age(researched, self.today), source="file",
                )
        if slug and self.trip.start:
            f = self.pricer.price(slug, self.trip.start, self.trip.end)["fare"]
            if f:
                return OptionFare(
                    origin=f["origin"], price=int(f["price"]), nonstop=bool(f["nonstop"]),
                    researched=f["researched"], age_days=f["age_days"], report=f["report"], source="report",
                )
        return None

    def card(self, raw: dict[str, Any], rank: int, lanes: dict[str, str], seen: set[str],
             default_researched: str | None, travelers: int, nights: int | None) -> OptionCard | None:
        name = _str(raw.get("name"))
        if name is None:
            self.problems.append(f"option {rank}: no name")
            return None
        oid = _slug(_str(raw.get("id")) or name) or f"option-{rank}"
        if oid in seen:
            self.problems.append(f"{name}: id {oid!r} is used twice")
            oid = f"{oid}-{rank}"
        seen.add(oid)
        lane = _str(raw.get("lane"))
        if lane is not None and lanes and lane not in lanes:
            self.problems.append(f"{name}: lane {lane!r} is not in the file's lanes")
        dest = _str(raw.get("destination"))
        slug = dest if dest and self.pricer.dossier(dest) else self.pricer.slug_for(dest or name)
        if dest and slug != dest:
            self.problems.append(f"{name}: no destination page {dest!r}")
        dossier = self.pricer.dossier(slug) if slug else None
        stays = [
            s for i, r in enumerate(raw.get("stays") or [])
            if (s := self.stay(r, f"{name} stay {i + 1}", default_researched))
        ]
        priced = [s for s in stays if s.nightly is not None]
        by_price = sorted(priced, key=lambda s: s.nightly or 0)
        in_band = next((s for s in by_price if s.tier == "in-band"), None)
        splurge = next((s for s in by_price if s.tier == "splurge"), None)
        basis = in_band or min(priced, key=lambda s: s.nightly or 0, default=None)
        lodging: OptionLodging | None = None
        if not stays and slug and self.trip.start:
            lo = self.pricer.price(slug, self.trip.start, self.trip.end)["lodging"]
            if lo:
                lodging = OptionLodging(
                    low=int(lo["low"]), high=int(lo["high"]),
                    basis=int(lo["basis"]), basis_name=lo["basis_name"],
                    researched=lo["researched"], age_days=lo["age_days"], report=lo["report"],
                )
        drive = bool(raw.get("drive"))
        fare = None if drive else self.fare(raw.get("fare"), slug, name, default_researched)
        all_in: int | None = None
        basis_text: str | None = None
        nightly = basis.nightly if basis else (lodging.basis if lodging else None)
        stay_name = basis.name if basis else (lodging.basis_name if lodging else None)
        if drive and nightly is not None and nights:
            all_in = nightly * nights
            basis_text = f"drive + {nights} nights at {stay_name} {_usd(nightly)}"
        elif fare and nightly is not None and nights:
            all_in = fare.price * travelers + nightly * nights
            fares = f"{travelers} × " if travelers > 1 else ""
            basis_text = (
                f"{fares}{fare.origin} {_usd(fare.price)}{'' if fare.nonstop else ' 1-stop'}"
                f" + {nights} nights at {stay_name} {_usd(nightly)}"
            )
        hero = self.image(raw.get("hero"), name) or next((s.image for s in stays if s.image), None)
        if hero is None and dossier:
            hero = dossier.get("hero")
        food = _str(raw.get("food"))
        if food and not (self.vault_root / food).is_file() and not (self.folder / food).is_file():
            self.problems.append(f"{name}: food bank {food!r} not found")
            food = None
        elif food and (self.folder / food).is_file():
            food = str((self.folder / food).resolve().relative_to(self.vault_root.resolve()))
        if food is None and dossier and dossier.get("food"):
            food = dossier["food"][0]["report"]
        return OptionCard(
            id=oid, rank=rank, name=name, lane=lane, lane_label=lanes.get(lane or "", lane),
            destination=slug, destination_doc=dossier["doc"] if dossier else None,
            why=_str(raw.get("why")) or "", note=_str(raw.get("note")) or "",
            tags=[str(t).strip() for t in raw.get("tags") or [] if str(t).strip()],
            hero=hero, star=bool(raw.get("star")), shortlist=bool(raw.get("shortlist")), drive=drive,
            fare=fare, stays=stays, in_band=in_band, splurge=splurge, lodging=lodging,
            all_in=all_in, all_in_basis=basis_text, food=food,
        )


def _lanes(raw: Any) -> dict[str, str]:
    """`lanes` as a list of {id, label} (display order) or a mapping id → label."""
    if isinstance(raw, dict):
        return {str(k): str(v) for k, v in raw.items()}
    out: dict[str, str] = {}
    for item in raw or []:
        if isinstance(item, dict) and _str(item.get("id")):
            out[str(item["id"])] = _str(item.get("label")) or str(item["id"])
    return out


def build_option_bank(
    trip: Trip, vault_root: Path, pricer: Pricer, weights: WeightConfig, today: date | None = None
) -> OptionBank:
    today = today or clock.today()
    folder = (vault_root / trip.doc).parent
    nights = (trip.end - trip.start).days if trip.start and trip.end and trip.end > trip.start else None
    travelers = max(1, len(trip.travelers))
    base = OptionBank(
        trip=trip.slug, trip_name=trip.title or trip.anchor or trip.slug, doc=trip.doc,
        start=trip.start.isoformat() if trip.start else None, end=trip.end.isoformat() if trip.end else None,
        nights=nights, travelers=travelers,
    )
    data = read_options(folder) if folder.name == trip.slug else None
    if data is None:
        base.note = f"no {OPTIONS_FILE} beside this trip's note"
        return base
    b = _Builder(trip, folder, vault_root, pricer, weights, today)
    if data.get("format", FORMAT) != FORMAT:
        b.problems.append(f"format {data.get('format')!r} is not {FORMAT}; read as {FORMAT}")
    researched = _str(data.get("researched"))
    lanes = _lanes(data.get("lanes"))
    seen: set[str] = set()
    found = data.get("options")
    raws: list[Any] = found if isinstance(found, list) else []
    if not raws:
        b.problems.append("no options")
    cards = [
        c for i, r in enumerate(raws, start=1)
        if isinstance(r, dict) and (c := b.card(r, i, lanes, seen, researched, travelers, nights))
    ]
    for lane in {c.lane for c in cards if c.lane and c.lane not in lanes}:
        lanes[lane] = lane
    tags: dict[str, int] = {}
    for c in cards:
        for t in c.tags:
            tags[t] = tags.get(t, 0) + 1
    base.researched = researched
    base.options = cards
    base.lanes = [
        OptionLane(id=k, label=v, count=sum(1 for c in cards if c.lane == k)) for k, v in lanes.items()
    ]
    base.tags = [OptionTag(tag=t, count=n) for t, n in sorted(tags.items(), key=lambda x: (-x[1], x[0]))]
    base.problems = b.problems
    return base


def empty_option_bank(note: str = "no live trip carries an option bank") -> OptionBank:
    return OptionBank(trip="", note=note)
