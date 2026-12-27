"""House sales from the King County (Washington) Assessor's bulk files.

Three CSVs, each in a zip and replaced weekly: every recorded sale since the 1980s, every house and every
parcel. They join on the parcel number. The sales file names buyers and sellers, so it is unpacked
nowhere: it is downloaded to a temporary folder, read straight out of the archive for a fixed list of
columns that leaves the names out, and deleted with the folder. No caller can ask for them.
"""

from __future__ import annotations

import csv
import io
import re
import tempfile
import zipfile
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx

from harness._http import USER_AGENT, describe_http_error
from harness.errors import ProviderError

COUNTY = "King County, WA"
_BASE = "https://aqua.kingcounty.gov/extranet/assessor"
SALES, HOUSES, PARCELS = "Real%20Property%20Sales.zip", "Residential%20Building.zip", "Parcel.zip"

# The only columns read. The sales file's others include the parties' names.
_SALE_COLUMNS = ("Major", "Minor", "DocumentDate", "SalePrice", "SaleInstrument", "SaleReason", "SaleWarning")
_HOUSE_COLUMNS = ("Major", "Minor", "NbrLivingUnits", "Address", "ZipCode", "SqFtTotLiving", "Bedrooms",
                  "BathFullCount", "Bath3qtrCount", "BathHalfCount", "YrBuilt", "YrRenovated",
                  "SqFtGarageAttached", "SqFtGarageBasement")
_PARCEL_COLUMNS = ("Major", "Minor", "SqFtLot")

_WARRANTY_DEEDS = frozenset({"2", "3"})
_ORDINARY_SALE = "1"
MIN_SQFT, MIN_LOT, MIN_PRICE, MAX_PRICE, MIN_PER_SQFT = 1200, 1500, 400_000, 3_500_000, 200

Row = dict[str, str]


def _only(rows: Iterable[Row], columns: tuple[str, ...]) -> Iterator[Row]:
    for row in rows:  # a renamed column is a KeyError here, never a silently empty join
        yield {c: (row[c] or "").strip() for c in columns}


def _pin(row: Row) -> str:
    return row["Major"].zfill(6) + row["Minor"].zfill(4)


def _address(raw: str) -> str:
    """The county's capitals made readable: "12 NE 3RD PL   00011" → "12 NE 3rd Pl"."""
    text = re.sub(r"\s*\d{5}$", "", re.sub(r"\s+", " ", raw).strip()).title()
    text = re.sub(r"\b(Ne|Nw|Se|Sw)\b", lambda m: m[0].upper(), text)
    return re.sub(r"(\d)(St|Nd|Rd|Th)\b", lambda m: m[1] + m[2].lower(), text)


def _int(raw: str) -> int:
    return int(float(raw)) if raw else 0


def join_sales(
    sales: Iterable[Row], houses: Iterable[Row], parcels: Iterable[Row], *, zips: Collection[str],
    since: date,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """The plain market sales of single houses in `zips` on or after `since`, newest first, and how many
    were left out for each reason. A sale counts when it is one house with one unit, on a warranty deed,
    with the ordinary sale reason and no warning code, inside the size and price limits above."""
    recent: list[tuple[str, date, int, Row]] = []
    for r in _only(sales, _SALE_COLUMNS):
        try:
            day, price = datetime.strptime(r["DocumentDate"], "%m/%d/%Y").date(), int(r["SalePrice"])
        except ValueError:
            continue
        if day >= since and price >= MIN_PRICE // 2:
            recent.append((_pin(r), day, price, r))
    pins = {pin for pin, *_ in recent}
    houses_at: dict[str, list[Row]] = {}
    for r in _only(houses, _HOUSE_COLUMNS):
        if (pin := _pin(r)) in pins:
            houses_at.setdefault(pin, []).append(r)
    lots = {pin: r["SqFtLot"] for r in _only(parcels, _PARCEL_COLUMNS) if (pin := _pin(r)) in pins}

    out: list[dict[str, Any]] = []
    left: Counter[str] = Counter()
    seen: set[tuple[str, date]] = set()
    for pin, day, price, sale in recent:
        built = houses_at.get(pin)
        if not built or pin not in lots:
            left["no house on record"] += 1
            continue
        if len(built) != 1 or built[0]["NbrLivingUnits"] != "1":
            left["not one home"] += 1
            continue
        h = built[0]
        if (z := (h["ZipCode"] or h["Address"][-5:])[:5]) not in zips:
            left["outside the area"] += 1
            continue
        if (sale["SaleWarning"] or sale["SaleReason"] != _ORDINARY_SALE
                or sale["SaleInstrument"] not in _WARRANTY_DEEDS):
            left["not a plain market sale"] += 1
            continue
        sqft, lot = _int(h["SqFtTotLiving"]), _int(lots[pin])
        if sqft < MIN_SQFT or lot < MIN_LOT or not MIN_PRICE <= price <= MAX_PRICE:
            left["outside the size or price limits"] += 1
            continue
        if price / sqft < MIN_PER_SQFT:
            left["price too low for the house"] += 1
            continue
        if (pin, day) in seen:  # one sale recorded on two documents
            continue
        seen.add((pin, day))
        out.append({
            "zip": z, "date": day.isoformat(), "price": price, "sqft": sqft, "lot": lot,
            "beds": _int(h["Bedrooms"]),
            "baths": (_int(h["BathFullCount"]) + 0.75 * _int(h["Bath3qtrCount"])
                      + 0.5 * _int(h["BathHalfCount"])),
            "built": _int(h["YrBuilt"]), "renovated": _int(h["YrRenovated"]) or None,
            "address": _address(h["Address"]),
            "garage": _int(h["SqFtGarageAttached"]) + _int(h["SqFtGarageBasement"]) > 0,
        })
    out.sort(key=lambda s: (s["date"], s["address"]), reverse=True)
    return out, dict(left)


def _csv_rows(path: Path) -> Iterator[Row]:
    with zipfile.ZipFile(path) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        with z.open(name) as raw:
            yield from csv.DictReader(io.TextIOWrapper(raw, encoding="latin-1", newline=""))


def _download(name: str, folder: Path) -> Path:
    path = folder / name
    try:
        with httpx.stream("GET", f"{_BASE}/{name}", headers={"User-Agent": USER_AGENT}, timeout=300,
                          follow_redirects=True) as resp:
            resp.raise_for_status()
            with path.open("wb") as fh:
                for chunk in resp.iter_bytes(1 << 20):
                    fh.write(chunk)
    except httpx.HTTPError as e:
        raise ProviderError(f"King County Assessor: {describe_http_error(e)}") from e
    return path


def published() -> str:
    """When the sales file was last replaced (its Last-Modified), so an unchanged week costs one
    small request and not 200 MB. "" when the server does not say."""
    try:
        resp = httpx.head(f"{_BASE}/{SALES}", headers={"User-Agent": USER_AGENT}, timeout=30)
        resp.raise_for_status()
    except httpx.HTTPError as e:
        raise ProviderError(f"King County Assessor: {describe_http_error(e)}") from e
    return str(resp.headers.get("last-modified", ""))


def fetch(zips: Collection[str], since: date, *, download: Callable[[str, Path], Path] = _download,
          ) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """`join_sales` over the live files (about 205 MB), which are gone when this returns."""
    with tempfile.TemporaryDirectory(prefix="house-sales-") as tmp:
        with ThreadPoolExecutor(3) as pool:
            paths = list(pool.map(lambda n: download(n, Path(tmp)), (SALES, HOUSES, PARCELS)))
        try:
            return join_sales(*(_csv_rows(p) for p in paths), zips=zips, since=since)
        except (zipfile.BadZipFile, StopIteration, KeyError, csv.Error) as e:
            raise ProviderError("King County Assessor: a file did not read as expected") from e
