"""What the house lane keeps on disk, and when each part is asked for again.

Four parts, each its own cache file: the area's zip shapes, home values, the mortgage rate, and sales.
A page load reads these files and never downloads; `refresh` is the only thing that does, and it asks a
source only when that part is due. A failed fetch keeps the last good copy and records why, so the view
can show the figure with its date and the reason beside it.

Under a sample pack that carries `house/sample.json`, the parts come from that file and nothing is
fetched.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

from pydantic import BaseModel, Field

from harness import clock
from harness.cache import read_json, write_json
from harness.errors import HarnessError, ProviderError
from harness.house.config import HouseConfig
from harness.house.sources import census, freddie, king_county, zillow
from harness.paths import cache_file

PARTS = ("area", "values", "rate", "sales")
_DUE = {"area": timedelta(days=365), "values": timedelta(days=7), "rate": timedelta(days=1),
        "sales": timedelta(days=1)}  # sales ask only for the file's date; 200 MB follow when it moved
SALES_DAYS = 365
_KEEP_DAYS = SALES_DAYS + 35  # a margin, so the window can slide between downloads
SALES_COUNTIES = {king_county.COUNTY: king_county}


class Part(BaseModel):
    """One part as kept: when it was fetched, what it was fetched for, and the last failure since."""

    fetched: str = ""  # ISO datetime (UTC); "" = never
    key: str = ""  # what it was asked for (the area, the zips); a different one is due at once
    stamp: str = ""  # the source's own version, where it gives one
    data: Any = None
    error: str = ""
    notes: list[str] = Field(default_factory=list)


def sample() -> dict[str, Any] | None:
    """The active pack's made-up parts, or None when no pack carries them."""
    from harness.settings import BaseToolkitSettings

    path = BaseToolkitSettings().pack_file("house", "sample.json")
    if path is None or not path.is_file():
        return None
    doc: dict[str, Any] = read_json(path, {})
    return doc


def in_pack() -> bool:
    from harness.settings import BaseToolkitSettings

    return BaseToolkitSettings().weights_pack is not None


def _path(name: str) -> Any:
    return cache_file(f"house-{name}.json")


def load(name: str) -> Part:
    if in_pack():
        doc = (sample() or {}).get(name)
        return Part.model_validate(doc) if isinstance(doc, dict) else Part()
    try:
        return Part.model_validate(read_json(_path(name), {}))
    except ValueError:
        return Part()


def _key(value: Any) -> str:
    return hashlib.sha1(json.dumps(value, sort_keys=True).encode()).hexdigest()[:16]


def area_zips(cfg: HouseConfig, area: Part | None = None) -> list[dict[str, Any]]:
    """The zips far enough inside the loop to count, from the stored shapes."""
    part = area or load("area")
    return [z for z in part.data or [] if z["share"] >= cfg.area.min_share]


def _fetch_area(cfg: HouseConfig, old: Part) -> Part:
    return Part(data=census.fetch_zips(cfg.area.loop))


def _fetch_values(cfg: HouseConfig, old: Part) -> Part:
    zips = {z["zip"] for z in area_zips(cfg)}
    return Part(data={"zips": zillow.fetch_values(zips),
                      "market": zillow.fetch_market(cfg.metro) if cfg.metro else {}})


def _fetch_rate(cfg: HouseConfig, old: Part) -> Part:
    weeks = freddie.fetch()
    return Part(data={"latest": [weeks[-1][0].isoformat(), weeks[-1][1]], "months": freddie.monthly(weeks)})


def counties_in(values: Part) -> set[str]:
    return {str(z["county"]) for z in ((values.data or {}).get("zips") or {}).values()}


def _fetch_sales(cfg: HouseConfig, old: Part) -> Part:
    covered = sorted(counties_in(load("values")) & set(SALES_COUNTIES))
    if not covered:
        return Part(data={"counties": [], "rows": []})
    stamp = "; ".join(SALES_COUNTIES[c].published() for c in covered)
    if stamp and stamp == old.stamp and old.data:
        return old.model_copy(update={"error": ""})
    zips = {z["zip"] for z in area_zips(cfg)}
    since = clock.today() - timedelta(days=_KEEP_DAYS)
    rows: list[dict[str, Any]] = []
    for county in covered:
        rows += SALES_COUNTIES[county].fetch(zips, since)[0]
    if not rows:  # a year with no sale at all is a file that changed shape
        raise ProviderError("no sale in the area counted: the county files may have changed")
    return Part(data={"counties": covered, "rows": rows}, stamp=stamp)


_FETCH: dict[str, Callable[[HouseConfig, Part], Part]] = {
    "area": _fetch_area, "values": _fetch_values, "rate": _fetch_rate, "sales": _fetch_sales}


def wanted_key(cfg: HouseConfig, name: str) -> str:
    if name == "area":
        return _key(cfg.area.loop)
    if name == "values":
        return _key([sorted(z["zip"] for z in area_zips(cfg)), cfg.metro])
    if name == "sales":
        return _key([sorted(z["zip"] for z in area_zips(cfg)), sorted(counties_in(load("values")))])
    return ""


def is_due(part: Part, name: str, key: str, now: datetime) -> bool:
    if not part.fetched or part.key != key or part.error:
        return True
    return now - datetime.fromisoformat(part.fetched) >= _DUE[name]


def refresh(cfg: HouseConfig, names: tuple[str, ...] = PARTS, *, force: bool = False,
            now: datetime | None = None) -> dict[str, str]:
    """Fetch each named part that is due, in order (values need the area, sales need the values).
    Returns what happened to each: "fetched", "fresh", or "failed: why"."""
    if in_pack():
        raise HarnessError("a sample pack's house data is not refreshed")
    now = now or clock.now(UTC)
    did: dict[str, str] = {}
    for name in (n for n in PARTS if n in names):
        old, key = load(name), wanted_key(cfg, name)
        if not force and not is_due(old, name, key, now):
            did[name] = "fresh"
            continue
        if force:
            old = old.model_copy(update={"stamp": ""})
        elif old.key != key:  # asked about somewhere else: the old copy answers nothing
            old = Part()
        try:
            new = _FETCH[name](cfg, old)
        except ProviderError as e:
            write_json(_path(name), old.model_copy(update={"key": key, "error": str(e)}).model_dump())
            did[name] = f"failed: {e}"
            continue
        write_json(_path(name), new.model_copy(
            update={"fetched": now.isoformat(timespec="seconds"), "key": key}).model_dump())
        did[name] = "fetched"
    return did


def since(today: date) -> str:
    return (today - timedelta(days=SALES_DAYS)).isoformat()
