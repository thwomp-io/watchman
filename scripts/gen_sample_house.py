"""Generate the demo-investor pack's `house/` files: an invented town for the House tab's offline demo.

    python3 scripts/gen_sample_house.py            # rewrite the files
    python3 scripts/gen_sample_house.py --check    # exit 1 if they differ from a fresh run

The town, its zips, its two counties, every value, sale and listing are made up, and the map sits in the
middle of an ocean so no shape can be taken for a place. `sample.json` holds the four parts `hn house
refresh` would have fetched; `listings.json` is a listings history, with a drawing
for each home's photo. The dates are written for the packs'
shared moment, so `--check` fails if a pack's `as_of` moves. The search loop is in the pack's harness.yaml.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from datetime import date, timedelta
from pathlib import Path

PACK = Path(__file__).resolve().parents[1] / "samples" / "packs" / "demo-investor"
TODAY = date(2026, 8, 24)
LAST_MONTH = (2026, 7)
COLS, ROWS = 6, 5
WEST, NORTH, STEP_X, STEP_Y = -40.30, 35.25, 0.065, 0.055
TOWNS = [
    "Harrow Bay",
    "Millbrook",
    "Fenwick",
    "Eastmere",
    "Port Ellery",
    "Alder Point",
    "Quarry Hill",
    "Lowfield",
    "Saltmarsh",
    "Kestrel Cove",
]
STREETS = [
    "Lantern Ln",
    "Cooper St",
    "Tidewater Rd",
    "Orchard Ave",
    "Foundry St",
    "Heron Way",
    "Beacon Rd",
    "Juniper Ct",
    "Mill Race Dr",
    "Granary Ln",
]
READ, UNREAD = "Ellery County, ZZ", "Marsh County, ZZ"  # the second has no sales source, as some won't


def corners(rng: random.Random) -> list[list[tuple[float, float]]]:
    """A grid of shared corners, each nudged, so neighboring zips meet exactly."""
    return [
        [
            (
                round(WEST + c * STEP_X + rng.uniform(-0.016, 0.016), 4),
                round(NORTH - r * STEP_Y + rng.uniform(-0.013, 0.013), 4),
            )
            for c in range(COLS + 1)
        ]
        for r in range(ROWS + 1)
    ]


def edge(a: tuple[float, float], b: tuple[float, float]) -> list[tuple[float, float]]:
    """A wandering line from a to b, the same points whichever neighbor asks."""
    if b < a:
        return edge(b, a)[::-1]
    rng = random.Random(f"{a}{b}")
    out = [a]
    for i in range(1, 6):
        t = i / 6
        out.append(
            (
                round(a[0] + (b[0] - a[0]) * t + rng.uniform(-0.004, 0.004), 4),
                round(a[1] + (b[1] - a[1]) * t + rng.uniform(-0.003, 0.003), 4),
            )
        )
    return out


def months(first: int = 2012) -> list[str]:
    y, m = LAST_MONTH
    return [f"{yy}-{mm:02d}" for yy in range(first, y + 1) for mm in range(1, 13) if (yy, mm) <= (y, m)]


def rate_at(i: int, n: int) -> float:
    """A made-up rate path: low for years, a climb, a plateau."""
    t = i / (n - 1)
    return round(3.6 - 0.8 * math.sin(t * 5) + 3.1 / (1 + math.exp(-(t - 0.74) * 40)), 2)


def build() -> tuple[dict, dict]:
    rng = random.Random(20260824)
    grid, names = corners(rng), months()
    area, values, sales = [], {}, []
    for r in range(ROWS):
        for c in range(COLS):
            if (r, c) in {(0, 0), (ROWS - 1, 0), (0, COLS - 1)}:  # a coastline, not a rectangle
                continue
            z = f"00{r + 1}{c + 1}0"
            a, b, d, e = grid[r][c], grid[r][c + 1], grid[r + 1][c + 1], grid[r + 1][c]
            ring = [*edge(a, b), *edge(b, d), *edge(d, e), *edge(e, a), a]
            area.append({"zip": z, "share": 1.0, "geometry": {"type": "Polygon", "coordinates": [ring]}})
            base = 240_000 + 38_000 * c + 21_000 * (ROWS - r) + rng.randint(-15_000, 15_000)
            drift = rng.uniform(-0.05, 0.015)
            series = []
            for i, m in enumerate(names):
                t = i / (len(names) - 1)
                late = max(0.0, (i - (len(names) - 13)) / 12)
                series.append([m, round(base * (0.46 + 0.62 * t**1.3) * (1 + drift * late))])
            county = UNREAD if r == 0 or c == 0 else READ
            values[z] = {"city": TOWNS[(r * 2 + c // 2) % len(TOWNS)], "county": county, "months": series}
            if county == UNREAD:
                continue
            for _ in range(24):
                sqft = int(rng.triangular(1200, 3900, 1900)) // 10 * 10
                lot = int(math.exp(rng.gauss(9.05, 0.62)))
                price = (
                    series[-1][1]
                    * (0.55 + sqft / 4200)
                    * (0.9 + min(lot, 60_000) / 90_000)
                    * rng.uniform(0.86, 1.16)
                )
                day = TODAY - timedelta(days=rng.randint(3, 364))
                sales.append(
                    {
                        "zip": z,
                        "date": day.isoformat(),
                        "price": max(400_000 // 2, round(price / 1000) * 1000),
                        "sqft": sqft,
                        "lot": max(1500, lot),
                        "beds": rng.choice([2, 3, 3, 4, 4, 5]),
                        "baths": rng.choice([1.5, 2, 2.5, 2.5, 3]),
                        "built": rng.randint(1924, 2021),
                        "renovated": rng.choice([None, None, None, rng.randint(2005, 2024)]),
                        "address": f"{rng.randint(10, 980)} {rng.choice(STREETS)}",
                        "garage": rng.random() < 0.8,
                    }
                )
    sales.sort(key=lambda s: (s["date"], s["address"]), reverse=True)

    def season(level: float, swing: float, trend: float, digits: int) -> list[list[object]]:
        recent = [m for m in names if m >= "2018"]
        return [
            [
                m,
                round(
                    level
                    * (1 + swing * math.sin((int(m[5:]) - 4) / 12 * 2 * math.pi) + trend * i / len(recent))
                    + 0.0,
                    digits,
                ),
            ]
            for i, m in enumerate(recent)
        ]

    market = {
        "invt_fs": season(2100, 0.28, 0.35, 0),
        "mean_doz_pending": season(31, 0.3, 0.4, 0),
        "perc_listings_price_cut": season(0.2, 0.25, 0.3, 4),
        "median_sale_to_list": season(1.0, 0.012, -0.012, 4),
    }
    rates = [[m, rate_at(i, len(names))] for i, m in enumerate(names)]
    fetched = f"{TODAY.isoformat()}T12:00:00+00:00"
    sample = {
        "area": {"fetched": fetched, "data": area},
        "values": {"fetched": fetched, "data": {"zips": values, "market": market}},
        "rate": {"fetched": fetched, "data": {"latest": ["2026-08-20", rates[-1][1]], "months": rates}},
        "sales": {"fetched": fetched, "data": {"counties": [READ], "rows": sales}},
    }

    def home(
        address: str,
        z: str,
        price: int,
        sqft: int,
        lot: int | None,
        beds: int,
        baths: float,
        *,
        was: int | None = None,
        hoa: int | None = None,
        features: tuple[str, ...] = (),
        opened: str | None = None,
        status: str = "Active",
        seen: str = "2026-08-21",
    ) -> dict:
        prices = [["2026-08-07", was], [seen, price]] if was else [[seen, price]]
        return {
            "address": address,
            "city": values[z]["city"],
            "state": "ZZ",
            "zip": z,
            "beds": beds,
            "baths": baths,
            "sqft": sqft,
            "lot": lot,
            "hoa_month": hoa,
            "open_house": opened,
            "first_seen": prices[0][0],
            "last_seen": seen,
            "features": list(features),
            "cut_from": was,
            "status": status,
            "photo_id": f"9{z}{len(address)}{price // 500}",
            "prices": prices,
        }

    listings = {
        "version": 2,
        "listings": [
            home("118 Heron Way", "00330", 449_000, 1980, 8200, 3, 2.5,
                 seen="2026-08-23", status="New Listing",
                 features=("Fenced Yard", "Updated Kitchen"), opened="Sat, Aug 29 1-3pm"),
            home("40 Lantern Ln", "00440", 489_500, 2240, 10400, 4, 2.5, was=512_000, seen="2026-08-23",
                 features=("Covered Patio", "Hardwood Floors"), status="Price Drop"),
            home("702 Orchard Ave", "00240", 515_000, 2100, 7600, 3, 2, hoa=85, seen="2026-08-22",
                 features=("Bonus Room", "Natural Light")),
            home("26 Cooper St", "00320", 472_000, 2050, None, 4, 2, seen="2026-08-22",
                 features=("2 Car Garage", "Quartz Counters"), opened="Sun, Aug 30 11am-1pm"),
            home("9 Quarry Rd", "00130", 398_000, 1720, 21500, 3, 1.5,
                 features=("Single Story", "Corner Lot"), status="Back on Market"),
            home("311 Beacon Rd", "00430", 535_000, 2600, 9100, 5, 3,
                 features=("Private Yard", "High Ceilings")),
        ],
    }
    return sample, listings


WALLS = ["#7d8f8a", "#c9b79a", "#5b6b7a", "#b98d74", "#8a9a6b", "#a6a9ad"]
SKIES = [("#9cc3e0", "#e6f0f5"), ("#e9b98f", "#f6e3cf"), ("#6f86a8", "#d9c3c0")]


def drawing(seed: str) -> str:
    """A small flat drawing of a house, so no sample home can be taken for a real one."""
    rng = random.Random(seed)
    wall, (top, low) = rng.choice(WALLS), rng.choice(SKIES)
    left, width, high = rng.randint(130, 170), rng.randint(260, 320), rng.randint(120, 165)
    base, right = 330, left + width
    eave, peak = base - high, base - high - rng.randint(55, 90)
    glass, trunk = rng.choice(["#f4d88a", "#dfeaf0"]), rng.randint(38, 80)
    windows = "".join(
        f'<rect x="{x}" y="{eave + 28}" width="42" height="46" fill="{glass}" '
        'stroke="#fff" stroke-width="5"/>'
        for x in range(left + 26, right - 60, 82)
    )
    trees = "".join(
        f'<rect x="{x - 5}" y="{base - 40}" width="10" height="44" fill="#5d4a3a"/>'
        f'<circle cx="{x}" cy="{base - 70 - r / 3:.0f}" r="{r}" fill="#4f7358"/>'
        for x, r in ((trunk, rng.randint(34, 52)), (right + rng.randint(60, 120), rng.randint(30, 58)))
    )
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 400">'
        '<defs><linearGradient id="s" x2="0" y2="1">'
        f'<stop stop-color="{top}"/><stop offset="1" stop-color="{low}"/></linearGradient></defs>'
        '<rect width="600" height="400" fill="url(#s)"/>'
        f'<rect y="{base}" width="600" height="70" fill="#6f8f5a"/>{trees}'
        f'<path d="M{right - 84} {base}h64l30 70h-120z" fill="#b9b4ab"/>'
        f'<rect x="{left}" y="{eave}" width="{width}" height="{high}" fill="{wall}"/>'
        f'<path d="M{left - 18} {eave}L{(left + right) // 2} {peak}L{right + 18} {eave}z" fill="#3f4348"/>'
        f'{windows}'
        f'<rect x="{right - 84}" y="{base - 52}" width="64" height="52" fill="#eceae4"/>'
        f'<rect x="{left + 34}" y="{base - 58}" width="30" height="58" fill="#7a3b2e"/></svg>\n'
    )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true")
    check = ap.parse_args().check
    if f"as_of: {TODAY.isoformat()}" not in (PACK / "pack.yaml").read_text().replace('"', ""):
        print(f"the pack's as_of is no longer {TODAY}: rewrite this script's dates", file=sys.stderr)
        return 1
    sample, listings = build()
    files = {
        "sample.json": json.dumps(sample, separators=(",", ":")) + "\n",
        "listings.json": json.dumps(listings, indent=1) + "\n",
    }
    for row in listings["listings"]:
        files[f"photos/{row['photo_id']}.svg"] = drawing(row["photo_id"])
    stale = []
    for name, text in files.items():
        path = PACK / "house" / name
        if check:
            if not path.is_file() or path.read_text() != text:
                stale.append(name)
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        print(f"wrote {path.relative_to(PACK.parents[2])} ({len(text):,} bytes)")
    if stale:
        print(f"stale: {', '.join(stale)}; run python3 scripts/gen_sample_house.py", file=sys.stderr)
    return 1 if stale else 0


if __name__ == "__main__":
    raise SystemExit(main())
