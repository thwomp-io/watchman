"""Generate each sample pack's destination research: pages, fare and lodging reports, food banks.

    python3 scripts/gen_sample_destinations.py            # rewrite every pack's destinations
    python3 scripts/gen_sample_destinations.py --check              # exit 1 if a pack differs

The Destinations tab reads a destination's folder: its page, `flights/` and `lodging/` reports with
their JSON sidecars, and `food/` banks. This writes that folder for every destination a pack's travel
weights name. The places are real; every price, hotel, restaurant and rating is made up, and
deterministic: one seed per pack and place, so a regenerated pack diffs clean.

Each pack also gets `travel/trips/sample-option-bank/`: a trip still being decided, with an `options.json`
naming every destination above. The first two options leave out their fare, so it is read from the flights
reports for the trip's window; the others carry their own, as a hand-written bank does.

Each pack also gets `travel/reference/seasonal.json` (made-up seasonal and free events, one left on last
year's dates to show the verify note).

Report dates are relative to the pack's `as_of` date in `pack.yaml` (travel windows about eight and thirteen
weeks out, researched a few days before). The pack pins the clock to that moment when it is loaded, so
the windows stay upcoming and the snapshots stay fresh on any day the demo runs. `--check` fails when
the committed files differ from a fresh run, which is what happens when `as_of` moves without a regen.

The reports are rendered by the engine's own writers, so the pages and sidecars here are exactly what
`hn travel flights --report` and `hn travel hotels --report` produce.
"""

from __future__ import annotations

import argparse
import json
import random
import re
import shutil
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from harness.travel.flights import write_flights_report  # noqa: E402
from harness.travel.lodging import write_lodging_report  # noqa: E402
from harness.travel.models import (  # noqa: E402
    FlightItinerary,
    FlightLeg,
    FlightSearch,
    HotelOffer,
    HotelSearch,
)
from harness.yamlio import load_yaml  # noqa: E402

PACKS = ROOT / "samples" / "packs"

# slug → (display name, filed under, one-line blurb, trip shape, best-season line)
PLACES: dict[str, tuple[str, str, str, str, str]] = {
    "kona": (
        "Kona, Hawaii",
        "islands/beach",
        "The dry side of the Big Island: lava fields, calm snorkeling coves, coffee farms upslope.",
        "A slow week: mornings in the water, afternoons on a lanai, one long day up the volcano.",
        "November through April; the summer is hotter and stiller.",
    ),
    "barcelona": (
        "Barcelona, Spain",
        "europe/city",
        "A walking city of late dinners, a beach at the end of the metro line, and buildings worth a detour.",
        "Five or six nights on foot: a neighborhood a day, lunch as the main meal, one day trip out.",
        "April to June and September to October; August is crowded and hot.",
    ),
    "denver": (
        "Denver, Colorado",
        "mountain-west/city",
        "A sunny mid-size city with the Front Range an hour away and a strong brewery and food scene.",
        "A long weekend split between town and one day in the foothills.",
        "June through September for the mountains; winter for skiing nearby.",
    ),
    "chicago": (
        "Chicago, Illinois",
        "midwest/city",
        "Architecture, theater and one of the country's best restaurant cities, on a vast lake.",
        "Three nights downtown: a boat tour, a show, two serious dinners.",
        "May, June, September and October; December for the lights.",
    ),
    "door-county": (
        "Door County, Wisconsin",
        "midwest/lake",
        "A peninsula of small harbor towns, cherry orchards and state-park shoreline.",
        "A cabin weekend: bike a park loop, a fish boil, sunset from the bluff.",
        "June through October; fall color peaks in early October.",
    ),
    "scottsdale": (
        "Scottsdale, Arizona",
        "southwest/resort",
        "A desert resort town built around pools, spas, golf and patio dining.",
        "A winter long weekend where the resort is the day and Old Town is the evening.",
        "October through April; summer highs pass 105°F.",
    ),
    "new-orleans": (
        "New Orleans, Louisiana",
        "south/city",
        "Live music every night, a cuisine of its own, and neighborhoods made for wandering.",
        "Three nights: a streetcar, two long lunches, music on Frenchmen Street.",
        "February to May and October to November.",
    ),
    "nashville": (
        "Nashville, Tennessee",
        "south/city",
        "A music city with a serious food scene beyond the honky-tonks.",
        "A weekend of one big show, hot chicken and a slow Sunday.",
        "April, May, September and October.",
    ),
    "mexico-city": (
        "Mexico City, Mexico",
        "mexico/city",
        "A vast high-altitude capital of markets, museums and one of the world's great food cultures.",
        "Five nights in two neighborhoods: tacos by day, a tasting menu once, the pyramids as a day trip.",
        "March to May and October to November; summer afternoons are wet.",
    ),
    "big-bend": (
        "Big Bend, Texas",
        "southwest/park",
        "A remote desert park where the Rio Grande cuts canyons under very dark skies.",
        "Three days of early hikes, a hot spring, and stars.",
        "October through April; summer is dangerously hot.",
    ),
    "portland": (
        "Portland, Oregon",
        "pacific-northwest/city",
        "A compact, walkable food and coffee city with a gorge of waterfalls next door.",
        "A long weekend of eating, bookshops and one day in the gorge.",
        "June through September.",
    ),
    "moab": (
        "Moab, Utah",
        "southwest/park",
        "The base town for two national parks of red-rock arches and canyons.",
        "Four days: sunrise at the arches, a river afternoon, a long canyon drive.",
        "April, May, September and October.",
    ),
    "austin": (
        "Austin, Texas",
        "south/city",
        "Barbecue, live music and swimming holes in a fast-growing capital.",
        "A weekend built around one barbecue line, a show and a spring-fed pool.",
        "March to May and October to November.",
    ),
    "santa-fe": (
        "Santa Fe, New Mexico",
        "southwest/city",
        "An adobe high-desert town of galleries, green chile and big skies.",
        "Three nights: the plaza, the art road, a day trip to a hot spring.",
        "May, June, September and October.",
    ),
    "las-vegas": (
        "Las Vegas, Nevada",
        "southwest/resort",
        "Shows, restaurants by famous chefs, and resort pools, with red-rock desert at the edge of town.",
        "Two or three nights: one show, one big dinner, a morning out in the desert.",
        "March to May and October to November.",
    ),
    "sedona": (
        "Sedona, Arizona",
        "southwest/park",
        "Red-rock buttes, easy trailheads and a spa town at their feet.",
        "A long weekend of morning hikes and afternoon spa time.",
        "March to May and September to November.",
    ),
    "san-diego": (
        "San Diego, California",
        "california/beach",
        "Seventy degrees most days, long beaches, and tacos worth the trip.",
        "Four days between the coast, the park and a harbor dinner.",
        "Year-round; September and October are warmest.",
    ),
    "santa-barbara": (
        "Santa Barbara, California",
        "california/beach",
        "A red-tile-roofed beach town backed by mountains, with wine country behind them.",
        "A quiet long weekend: the waterfront, the mission, a day in the valley.",
        "April to June and September to October.",
    ),
    "kauai": (
        "Kauai, Hawaii",
        "islands/beach",
        "The greenest Hawaiian island: sea cliffs, a canyon, and beach towns that close early.",
        "A week with a car: the north shore, the canyon, one boat day.",
        "April to June and September to October.",
    ),
    "charleston": (
        "Charleston, South Carolina",
        "south/city",
        "A harbor city of old houses, church steeples and Lowcountry cooking.",
        "Three nights on foot: the peninsula, a plantation garden, oysters.",
        "March to May and October to November.",
    ),
    "lisbon": (
        "Lisbon, Portugal",
        "europe/city",
        "Hills, tiled facades, trams and grilled fish beside a wide river.",
        "Six nights: the old quarters, a day in Sintra, pastries daily.",
        "April to June and September to October.",
    ),
}

HOTEL_A = (
    "Harbor",
    "Meridian",
    "Juniper",
    "Lantern",
    "Alder",
    "Saguaro",
    "Cypress",
    "Granite",
    "Marigold",
    "Tidewater",
)
HOTEL_B = ("House", "Inn", "Hotel", "Resort", "Lodge", "Suites")
FOOD_A = ("Copper", "Little", "Blue", "Old", "Bright", "Salt", "Corner", "Paper", "Wild", "Golden")
FOOD_B = (
    "Table",
    "Kitchen",
    "Oyster Bar",
    "Cantina",
    "Bakery",
    "Grill",
    "Noodle House",
    "Taqueria",
    "Bistro",
    "Diner",
)
AREAS = ("downtown", "the waterfront", "old town", "uptown", "the market district", "near the park")
LABELS = ("institution", "solid", "solid", None, "verify", None)
AIRLINES = (("Northline Air", "737-800"), ("Skyward", "A320"), ("Cascade Regional", "E175"))


def _minutes(rng: random.Random, base: int) -> int:
    return base + rng.randrange(-20, 25)


def flights(
    rng: random.Random,
    hub: str,
    home: str,
    dest: str,
    depart: date,
    researched: date,
    hours: float,
    vault: Path,
    slug: str,
) -> None:
    origins = [o for o in (home, hub) if o]
    base_min = int(hours * 60)
    options: list[FlightItinerary] = []
    for origin in origins:
        nonstop = 140 + int(hours * 55) + rng.randrange(0, 160)
        airline, plane = AIRLINES[rng.randrange(len(AIRLINES))]
        for cabin, price, stops in (
            ("Economy", nonstop, 0),
            ("Economy", nonstop - rng.randrange(25, 70), 1),
            ("First Class", int(nonstop * rng.uniform(2.1, 2.9)), 0),
        ):
            minutes = _minutes(rng, base_min) + (stops * rng.randrange(95, 200))
            hour = 6 + rng.randrange(0, 11)
            leg = FlightLeg(
                airline=airline,
                airplane=plane,
                depart_airport=origin,
                arrive_airport=dest,
                depart_time=f"{depart.isoformat()} {hour:02d}:{rng.choice((0, 15, 30, 45)):02d}",
                arrive_time=f"{depart.isoformat()} {min(23, hour + minutes // 60):02d}:{minutes % 60:02d}",
            )
            options.append(
                FlightItinerary(
                    origin_iata=origin,
                    dest_iata=dest,
                    price_usd=float(price),
                    cabin=cabin,
                    total_duration_minutes=minutes,
                    stops=stops,
                    legs=[leg],
                )
            )
    search = FlightSearch(
        origins=origins,
        dest_iata=dest,
        depart=depart,
        return_=depart + timedelta(days=3),
        round_trip=True,
        home_airport=home,
        comparison_airport=hub,
        cabins=["economy", "first"],
        options=options,
    )
    write_flights_report(search, slug, vault, force=True, researched_on=researched)


def lodging(rng: random.Random, name: str, check_in: date, researched: date, vault: Path, slug: str) -> None:
    names = [
        f"{a} {b}"
        for a, b in zip(rng.sample(HOTEL_A, 5), (rng.choice(HOTEL_B) for _ in range(5)), strict=True)
    ]
    offers = []
    for i, hotel in enumerate(names):
        nightly = [210, 340, 520, 760, 1180][i] + rng.randrange(-40, 60)
        offers.append(
            HotelOffer(
                name=f"{hotel} (sample)",
                type="hotel",
                hotel_class=5 if i >= 3 else 4,
                overall_rating=round(rng.uniform(4.2, 4.9), 1),
                reviews=rng.randrange(180, 4200),
                price_per_night_usd=float(nightly),
                total_usd=float(nightly * 3),
                description="A fictional property for the sample pack.",
                amenities=["Free Wi-Fi", "Pool"],
                booking_link="https://example.invalid/stay",
            )
        )
    search = HotelSearch(
        location=name, check_in=check_in, check_out=check_in + timedelta(days=3), nights=3, offers=offers
    )
    write_lodging_report(search, slug, vault, photos_per=0, force=True, researched_on=researched)


def food_bank(rng: random.Random, name: str, researched: date) -> str:
    rows = []
    for a, b, label in zip(rng.sample(FOOD_A, 6), rng.sample(FOOD_B, 6), LABELS, strict=True):
        mark = f"**[{label}]** " if label else ""
        rating = f"{rng.uniform(4.3, 4.9):.1f} ({rng.randrange(120, 5200):,})"
        rows.append(
            f"| **{a} {b}** | {rating} | {rng.choice(AREAS)} | {mark}a made-up place for the sample pack |"
        )
    return "\n".join(
        [
            "---",
            "tags: [travel, food, food-bank, sample]",
            f"researched: {researched.isoformat()}",
            "---",
            "",
            f"# {name} food bank — {researched.isoformat()} (sample data)",
            "",
            "Labels: **[institution]** beloved for years · **[solid]** known-good · **[verify]** check.",
            "",
            "| Place | Rating | Area | Read |",
            "|---|---|---|---|",
            *rows,
            "",
        ]
    )


def page(name: str, blurb: str, shape: str, season: str, access: str) -> str:
    return "\n".join(
        [
            "---",
            "tags: [travel, destination, sample]",
            f"access: {access}",
            "---",
            "",
            f"# {name}",
            "",
            f"> {blurb} *(A sample page: the place is real, the research below it is made up.)*",
            "",
            "## Trip-shape",
            shape,
            "",
            "## Best season",
            season,
            "",
            "## Lodging anchors",
            "- **A grand hotel downtown** — the special-occasion stay.",
            "- **A small inn** — quieter, and half the price.",
            "",
            "## Screens",
            "- **Natural hazards**: nothing notable in season.",
            "- **Getting around**: walkable core; the usual big-city care.",
            "",
        ]
    )


def build(pack: Path, today: date, out: Path) -> None:
    """Write the pack's `travel/destinations/<group>/<slug>/` folders under `out` (a vault root)."""
    weights = load_yaml((pack / "travel" / "weights.yaml").read_text())
    flight = weights.get("flight") or {}
    hub, home = str(flight.get("comparison_airport") or ""), str(flight.get("home_airport") or "")
    nudge = weights.get("destination_nudge") or {}
    for i, (slug, iata) in enumerate((weights.get("destination_airports") or {}).items()):
        if slug not in PLACES:
            raise SystemExit(f"{pack.name}: no sample profile for destination {slug!r}; add it to PLACES")
        name, group, blurb, shape, season = PLACES[slug]
        rng = random.Random(f"{pack.name}:{slug}")
        folder = out / "travel" / "destinations" / group / slug
        folder.mkdir(parents=True, exist_ok=True)
        cfg = nudge.get(slug) or {}
        hours = float(cfg.get("flight_hours") or 0)
        access = (
            "drive" if cfg.get("drive_hours") and not hours else "one connection" if hours > 6 else "nonstop"
        )
        (folder / f"{slug}.md").write_text(page(name, blurb, shape, season, access))
        researched = today - timedelta(days=2 + i % 4)
        if i < 5 and hours:  # the last destination stays a page with no research, as a real corpus has
            for weeks in WINDOWS:
                depart = weekend(today, weeks) + timedelta(days=i)
                flights(rng, hub, home, iata, depart, researched, hours, out, slug)
        if i < 5:  # a drive-to place has no fares, so it gets a lodging report at least
            lodging(rng, name, weekend(today, WINDOWS[0]) + timedelta(days=i), researched, out, slug)
        if i < 3:
            (folder / "food").mkdir(exist_ok=True)
            (folder / "food" / f"{researched.isoformat()}-food-bank.md").write_text(
                food_bank(rng, name, researched)
            )
    option_bank(pack, weights, today, out)
    seasonal(pack, weights, today, out)
    (out / "travel" / "destinations" / "_generated.json").write_text(
        json.dumps({"today": today.isoformat(), "by": "scripts/gen_sample_destinations.py"}, indent=1) + "\n"
    )


OPTION_TRIP = "sample-option-bank"
GENERATED = ("travel/destinations", f"travel/trips/{OPTION_TRIP}", "travel/reference/seasonal.json")
WHY = [
    "The easy one: short flight, walkable, and nothing you have to plan.",
    "Big scenery for a long weekend; go for the views and the quiet.",
    "A food city with enough on to fill three days without a car.",
    "Mild in the season, with a spa and a pool to do nothing beside.",
    "The splurge pick: a resort weekend that feels like a week.",
    "The wildcard: farther, and new to both of you.",
]
TAGS = [["warm", "new"], ["outdoors"], ["food", "city"], ["warm", "spa"], ["warm", "resort"], ["new", "city"]]


# Weeks out for the two fare windows. The first is also the option-bank trip's window, and at eight
# weeks it falls clear of every pack's hand-written trips.
WINDOWS = (8, 13)


def weekend(today: date, weeks: int) -> date:
    """The first Saturday on or after `weeks` weeks out: travel windows start on a weekend whatever
    weekday the pack's moment falls on."""
    day = today + timedelta(weeks=weeks)
    return day + timedelta(days=(5 - day.weekday()) % 7)


def option_bank(pack: Path, weights: dict, today: date, out: Path) -> None:
    """A trip still being decided, priced for the window the first destination's reports cover."""
    flight = weights.get("flight") or {}
    home = str(flight.get("home_airport") or flight.get("comparison_airport") or "")
    nudge = weights.get("destination_nudge") or {}
    start = weekend(today, WINDOWS[0])
    end = start + timedelta(days=3)
    researched = (today - timedelta(days=2)).isoformat()
    options = []
    for i, slug in enumerate(weights.get("destination_airports") or {}):
        name = PLACES[slug][0].split(",")[0]
        rng = random.Random(f"{pack.name}:{slug}:options")
        cfg = nudge.get(slug) or {}
        hours = float(cfg.get("flight_hours") or 0)
        drive = bool(cfg.get("drive_hours")) and not hours
        stays = []
        for j, tier in enumerate(("in-band", "in-band", "splurge")):
            nightly = [260, 340, 690][j] + rng.randrange(-30, 50)
            stays.append({
                "name": f"{rng.choice(HOTEL_A)} {rng.choice(HOTEL_B)} (sample)",
                "nightly": nightly, "tier": tier,
                "stars": 5 if tier == "splurge" else 4, "rating": round(rng.uniform(4.3, 4.9), 1),
                "reviews": rng.randrange(150, 3000), "link": "https://example.invalid/stay",
            })
        opt: dict = {
            "id": slug, "name": name, "lane": "drive" if drive else "near" if hours and hours <= 4 else "far",
            "destination": slug, "why": WHY[i % len(WHY)], "tags": TAGS[i % len(TAGS)],
            "star": i in (0, 3), "shortlist": i == 0, "stays": stays,
        }
        if drive:
            opt["drive"] = True
            opt["note"] = f"a {cfg.get('drive_hours')}-hour drive"
        elif i >= 2:  # the first two read their fare from the reports for this window
            opt["fare"] = {"origin": home, "price": 180 + rng.randrange(0, 420), "nonstop": hours <= 4}
        options.append(opt)
    doc = {
        "format": 1,
        "researched": researched,
        "lanes": [
            {"id": "near", "label": "Short nonstop"},
            {"id": "far", "label": "Farther afield"},
            {"id": "drive", "label": "Drive"},
        ],
        "options": options,
    }
    folder = out / "travel" / "trips" / OPTION_TRIP
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "options.json").write_text(json.dumps(doc, indent=2) + "\n")
    (folder / f"{OPTION_TRIP}.md").write_text(
        "---\ntrip:\n  kind: trip\n  status: planning\n"
        f"  start: {start.isoformat()}\n  end: {end.isoformat()}\n"
        '  destination: "Not decided: the option bank"\n  travelers: [you, partner]\n'
        '  anchor: "A long weekend away"\n---\n\n'
        "# A long weekend away: the option bank (sample)\n\n"
        "A trip still being decided. `options.json` beside this note holds the candidates;\n"
        "the Trips tab shows them as tiles. Every price and property is made up.\n"
    )


def seasonal(pack: Path, weights: dict, today: date, out: Path) -> None:
    """Seasonal and free events: two near home, one recurring entry left on last year's dates (so the
    calendar shows its verify note), and one at the pack's first destination during the option-bank trip."""
    first = next(iter(weights.get("destination_airports") or {}), None)
    d = lambda n: (today + timedelta(days=n)).isoformat()  # noqa: E731
    events = [
        {"name": "Downtown tree lighting", "place": "the town square", "home": True, "start": d(20),
         "times": "5pm", "cost": "free", "url": "https://example.invalid/tree", "verified": d(-3),
         "recurs": True},
        {"name": "Garden lights walk", "place": "the botanical garden", "home": True, "start": d(5),
         "end": d(40), "times": "nightly 5-9pm", "cost": "$12", "url": "https://example.invalid/lights",
         "verified": d(-3), "recurs": True},
        {"name": "Winter makers market", "place": "the old armory", "home": True, "start": d(16 - 365),
         "end": d(17 - 365), "cost": "free", "url": "https://example.invalid/market", "verified": d(-380),
         "recurs": True, "note": "last year's dates: check this year's"},
    ]
    if first:
        events.append({"name": "Luminaria evening", "place": "the old town plaza", "destination": first,
                       "start": d(43), "cost": "free", "url": "https://example.invalid/luminaria",
                       "verified": d(-3)})
    path = out / "travel" / "reference" / "seasonal.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"format": 1, "events": events}, indent=2) + "\n")


def tree(root: Path) -> dict[str, bytes]:
    out: dict[str, bytes] = {}
    for sub in GENERATED:
        base = root / sub
        if base.is_file():
            out[str(base.relative_to(root))] = base.read_bytes()
            continue
        for p in sorted(base.rglob("*")) if base.is_dir() else []:
            if p.is_file() and "_meta" not in p.parts:
                out[str(p.relative_to(root))] = p.read_bytes()
    return out


def pack_moment(pack: Path) -> str | None:
    """The date in the pack's `as_of` (pack.yaml): the day its clock is pinned to, so the day every
    report here must be relative to."""
    m = re.search(r'^as_of:\s*"?(\d{4}-\d{2}-\d{2})', (pack / "pack.yaml").read_text(), re.M)
    return m.group(1) if m else None


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument(
        "--today", help="the date reports are relative to, YYYY-MM-DD (default: the pack's as_of date)"
    )
    ap.add_argument("--check", action="store_true", help="verify the committed files against a fresh run")
    args = ap.parse_args()
    bad = 0
    for pack in sorted(p for p in PACKS.iterdir() if (p / "travel" / "weights.yaml").is_file()):
        stamp = pack / "travel" / "destinations" / "_generated.json"
        recorded = json.loads(stamp.read_text())["today"] if stamp.is_file() else None
        today = date.fromisoformat(args.today or pack_moment(pack) or recorded or date.today().isoformat())
        with tempfile.TemporaryDirectory() as tmp:
            build(pack, today, Path(tmp))
            fresh = tree(Path(tmp))
            if args.check:
                have = tree(pack)
                if have != fresh:
                    bad += 1
                    print(
                        f"✗ {pack.name}: destinations differ from a fresh run "
                        f"({len(set(have) ^ set(fresh))} files added or missing)"
                    )
                continue
            for sub in GENERATED:
                base = pack / sub
                for child in base.iterdir() if base.is_dir() else []:
                    if child.name != "_meta":
                        shutil.rmtree(child) if child.is_dir() else child.unlink()
            for rel, blob in fresh.items():
                target = pack / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(blob)
            print(f"{pack.name}: {len(fresh)} files, relative to {today.isoformat()}")
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
