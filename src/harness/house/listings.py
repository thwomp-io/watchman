"""Homes for sale, read out of the listing emails the user is sent, and the history they add up to.

The reader takes the HTML of one Redfin alert. Each home starts at its photo, and its fields are read by
their shape; everything else in the email is ignored, and nothing in it is treated as an instruction. A
home with no address, price or size, or a count that differs from the one the subject states, refuses the
whole email: a layout this cannot read must be loud, not a list with holes. A lot size is often left out
and is then unknown.

The history is one JSON file in the corpus, a home once per address, with the day it was first seen and
every price since. That record is the user's own (an email shows only today), so it lives with the
corpus and not in a cache. The email's links are click-trackers tied to the reader, so they are kept out
of it (see `alerts`).
"""

from __future__ import annotations

import json
import re
from datetime import date, datetime
from html import unescape
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from harness.errors import HarnessError

VERSION = 2
READS = (1, 2)  # 1 had no photo, features or status, and always a lot
MAX_CHARS = 400_000
_ACRE = 43_560

_ADDRESS = re.compile(
    r"(\d{1,6} (?:(?!\d{3,} [A-Z0-9]).){1,60}?), ([A-Z][A-Za-z .]{1,30}), ([A-Z]{2}) (\d{5})")
_LOT = re.compile(r"([\d,.]{1,9}) (sq ft|acre) lot")
_HOA = re.compile(r"\$([\d,]{1,7})/(mo|yr) HOA")
_OPEN = re.compile(r"Open House (\w{3}, \w{3} \d{1,2} [\d:apm-]{1,16})")
_FEATURE = re.compile(r"[A-Z0-9][A-Za-z0-9+/&' -]{2,38}")  # "Fenced Yard", "3+ Car Garage"; never a price


class Listing(BaseModel):
    address: str
    city: str
    state: str
    zip: str
    beds: int
    baths: float
    sqft: int
    lot: int | None = None  # some alerts leave it out
    hoa_month: int | None = None
    open_house: str | None = None
    first_seen: str = ""
    last_seen: str = ""
    features: list[str] = Field(default_factory=list)  # as the alert words them
    cut_from: int | None = None  # the struck-through price beside the asking one
    status: str = ""  # the alert's own word: Active, New Listing, Back on Market, Open House, Price Drop
    photo_id: str = ""
    prices: list[tuple[str, int]] = Field(default_factory=list)  # (day, asking), oldest first
    # read from the email and never written to the history: the link is a click-tracker tied to the reader
    photo_url: str = Field(default="", exclude=True)
    link: str = Field(default="", exclude=True)

    @property
    def was(self) -> int | None:
        """What it asked before a cut: the email's struck-through price, or a higher one seen earlier."""
        earlier = [p for _, p in self.prices[:-1]]
        before = self.cut_from or (earlier[-1] if earlier else None)
        return before if before is not None and before > self.price else None

    def open_day(self) -> str | None:
        """The open house's date. The email gives no year, so it is the such day nearest the alert's own:
        one just past stays in the past, and January's in a December alert is next year's."""
        m = re.search(r"([A-Z][a-z]{2}) (\d{1,2})\b", self.open_house or "")
        if m is None:
            return None
        sent, near = date.fromisoformat(self.last_seen), list[date]()
        for year in (sent.year - 1, sent.year, sent.year + 1):
            try:
                near.append(datetime.strptime(f"{m[1]} {m[2]} {year}", "%b %d %Y").date())
            except ValueError:
                continue
        return min(near, key=lambda d: abs(d - sent)).isoformat() if near else None

    @property
    def price(self) -> int:
        return self.prices[-1][1]


def _number(raw: str) -> float:
    return float(raw.replace(",", ""))


# ————— the alert as it is sent (HTML) —————

_PHOTO = re.compile(r'<img\b[^>]*?src="(https://www\.redfin\.com/stingray/do/api-get-listing-hero-shot/'
                    r'[0-9a-f]{64}/(\d{5,12})/[\w.]+\.jpg)[^"]*"[^>]*>', re.I)
_ALT = re.compile(r'\balt="([A-Za-z ]{1,30})"')
_CLICK = re.compile(r'<a\b[^>]*?href="(https://redmail\d*\.redfin\.com/a/click\?[^"]+)"', re.I)
_WAS = re.compile(r"<del\b[^>]*>\s*\$([\d,]{6,12})\s*</del>", re.I)
_PRICE = re.compile(r"\$([\d,]{6,12})")
_SIZE = re.compile(r"(\d{1,2}) Beds? · ([\d.]{1,4}) Baths? · ([\d,]{3,7}) Sq\. Ft\.")
_SPAN = re.compile(r"<span\b[^>]*>([^<]{2,40})</span>", re.I)
_SAID = re.compile(r"and (\d{1,3}) other updates?\s*$", re.I)
_ONE = re.compile(r"\bA home for you at \d", re.I)


def _words(html: str) -> str:
    text = unescape(re.sub(r"<[^>]+>", " ", html))
    return re.sub(r"[\s\u034f\u200b-\u200f\u00a0\u00ad\ufeff]+", " ", text).strip()


def parse_alert(html: str, subject: str, day: str) -> list[Listing]:
    """Every home in one alert, from the email's own HTML. Each home starts at its photo.

    A price cut shows the new price and the old one struck through, so the two are told apart by the
    markup; a lot size is not always given and is then None. An address, a price or a size that is
    missing, or a count unlike the subject's, still refuses the whole email."""
    if len(html) > MAX_CHARS:
        raise HarnessError(f"the email is {len(html):,} characters; a listing alert is far shorter")
    photos = list(_PHOTO.finditer(html))
    out: list[Listing] = []
    for i, photo in enumerate(photos):
        part = html[photo.end(): photos[i + 1].start() if i + 1 < len(photos) else len(html)]
        flat = _words(_WAS.sub(" ", part))
        price, size = _PRICE.search(flat), _SIZE.search(flat)
        where = _ADDRESS.search(_LOT.sub(" ", _HOA.sub(" ", flat[size.end():]))) if size else None
        if price is None or size is None or where is None or price.start() > size.start():
            missing = "price" if price is None else "size" if size is None else "address"
            raise HarnessError(f"home {i + 1} of {len(photos)} has no {missing}; nothing was read from this "
                               "email", hint="the alert's layout may have changed")
        lot, hoa, opened, was = _LOT.search(flat), _HOA.search(flat), _OPEN.search(flat), _WAS.search(part)
        until = part.find(where[1].split(" ")[0] + " ", part.find("Baths") if "Baths" in part else 0)
        tags = [_words(t) for t in _SPAN.findall(part[: until if until > 0 else len(part)])]
        links = _CLICK.findall(html[: photo.start()])
        asking = int(_number(price[1]))
        before = int(_number(was[1])) if was else None
        out.append(Listing(
            address=where[1], city=where[2], state=where[3], zip=where[4], beds=int(size[1]),
            baths=float(size[2]), sqft=int(_number(size[3])),
            lot=round(_number(lot[1]) * (_ACRE if lot[2] == "acre" else 1)) if lot else None,
            hoa_month=round(_number(hoa[1]) / (12 if hoa[2] == "yr" else 1)) if hoa else None,
            open_house=opened[1] if opened else None, first_seen=day, last_seen=day, prices=[(day, asking)],
            cut_from=before if before and before > asking else None,
            features=[t for t in dict.fromkeys(tags) if _FEATURE.fullmatch(t) and not _LOT.search(t)],
            status=alt[1] if (alt := _ALT.search(photo[0])) else "",
            photo_id=photo[2], photo_url=photo[1], link=unescape(links[-1]) if links else ""))
    if not out:
        raise HarnessError("no home was found in the email", hint="is it a Redfin listing alert?")
    said, one = _SAID.search(subject), _ONE.search(subject)
    expected = int(said[1]) + 1 if said else 1 if one else len(_SIZE.findall(_words(html)))
    if expected != len(out):
        raise HarnessError(f"the email has {expected} homes and {len(out)} were read; nothing was kept",
                           hint="the alert's layout may have changed")
    return out


def _same(a: Listing, b: Listing) -> bool:
    return (a.address.lower(), a.zip) == (b.address.lower(), b.zip)


def merge(kept: list[Listing], new: list[Listing]) -> tuple[list[Listing], int, int]:
    """(the history with `new` in it, homes added, prices changed). An older email adds its price in
    its place and does not overwrite what a newer one said."""
    out = [k.model_copy(deep=True) for k in kept]
    added = changed = 0
    for n in new:
        old = next((k for k in out if _same(k, n)), None)
        if old is None:
            out.append(n)
            added += 1
            continue
        days = dict(old.prices) | dict(n.prices)
        series = sorted(days.items())
        prices = [p for i, p in enumerate(series) if i == 0 or p[1] != series[i - 1][1]]
        changed += len(prices) > len(old.prices)
        latest, other = (n, old) if n.last_seen >= old.last_seen else (old, n)
        facts = ("lot", "photo_id", "features", "hoa_month")
        kept_facts: dict[str, Any] = {k: getattr(other, k) for k in facts if not getattr(latest, k)}
        if latest.cut_from is None and latest.price == other.price:
            kept_facts["cut_from"] = other.cut_from  # the same asking price: the cut still stands
        out[out.index(old)] = latest.model_copy(update=kept_facts | {
            "first_seen": min(old.first_seen, n.first_seen), "last_seen": max(old.last_seen, n.last_seen),
            "prices": prices})
    out.sort(key=lambda k: (k.last_seen, k.address), reverse=True)
    return out, added, changed


def read(path: Path) -> list[Listing]:
    """The history file; an absent one is an empty history, an unreadable one an error."""
    if not path.is_file():
        return []
    try:
        doc: Any = json.loads(path.read_text(encoding="utf-8"))
        if doc["version"] not in READS:
            raise HarnessError(f"{path.name} is version {doc['version']}; this reads up to {VERSION}")
        return [Listing.model_validate(x) for x in doc["listings"]]
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise HarnessError(f"the listings file does not read: {path.name}") from e


def write(path: Path, rows: list[Listing]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    doc = {"version": VERSION, "listings": [r.model_dump(mode="json") for r in rows]}
    tmp.write_text(json.dumps(doc, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
