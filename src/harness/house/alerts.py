"""One listing email, taken in whole: its homes into the history, their photos and links beside it.

- The history (`listings.json`) is the corpus's. Photos go in a `photos` folder next to it, one JPEG per
  listing, so the console's guarded image read serves them and a page load asks nobody for a picture.
- The links and photo addresses go in a private file in the state directory. The link is the email's own
  click-tracker: it opens the listing and it identifies the reader, so it is never written to the corpus.
  Opening it is the reader's click; nothing here requests it.
- A photo is asked for once, from the address in the email, with a pause between two. The first refusal
  stops the run; a photo that did not come is asked for again with the next email.
"""

from __future__ import annotations

import email
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from email import policy
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from harness import clock
from harness._http import USER_AGENT
from harness.cache import read_json, write_json
from harness.errors import HarnessError
from harness.house import listings as ls

PHOTOS = "photos"
_IMAGE_HOSTS = frozenset({"www.redfin.com", "ssl.cdn-redfin.com"})
_LINK_HOST = re.compile(r"redmail\d*\.redfin\.com")
# the email's own query, less the badges it would draw over the picture
_CLEAN = {"size": "160", "zoom": "11", "channel": "listing-alerts-heroshot", "sashes": "",
          "sashPosition": "1"}
_FORWARDED = re.compile(
    r"Forwarded message.{0,400}?Date:\s*[A-Z][a-z]{2}, ([A-Z][a-z]{2} \d{1,2}, \d{4})", re.S)
_MAX_PHOTO = 3_000_000
_PER_RUN = 30
_PAUSE = 1.5


@dataclass
class Taken:
    homes: list[ls.Listing] = field(default_factory=list)
    added: int = 0
    changed: int = 0
    photos: int = 0
    note: str = ""  # why photos stopped, when they did


def read_email(raw: bytes) -> tuple[str, str, str]:
    """(HTML, subject, the day it was sent) of a saved email, or of bare HTML (no subject, today)."""
    if raw.lstrip()[:1] == b"<":
        return raw.decode("utf-8", "replace"), "", clock.today().isoformat()
    msg = email.message_from_bytes(raw, policy=policy.default)
    body = msg.get_body(("html",))
    if body is None:
        raise HarnessError("the email has no HTML part", hint="save the whole message (.eml), not its text")
    try:
        day = parsedate_to_datetime(str(msg["Date"])).astimezone().date().isoformat()
    except (TypeError, ValueError):
        day = clock.today().isoformat()
    html = str(body.get_content())
    if sent := _FORWARDED.search(re.sub(r"<[^>]+>", " ", html[:20_000])):
        try:  # passed on by hand: the alert's own date, not the day it was forwarded
            day = datetime.strptime(sent[1], "%b %d, %Y").date().isoformat()
        except ValueError:
            pass
    return html, str(msg["Subject"] or ""), day


def links_path() -> Path:
    from harness.bus.store import harness_state_dir

    return harness_state_dir() / "house" / "links.json"


def links() -> dict[str, dict[str, str]]:
    """photo id → {"link", "photo"}; only addresses on the hosts an alert uses."""
    doc: dict[str, dict[str, str]] = read_json(links_path(), {})
    return doc if isinstance(doc, dict) else {}


def safe_link(url: str) -> str:
    """The listing link if it is one an alert would carry, else nothing."""
    parts = urlsplit(url)
    ok = parts.scheme == "https" and _LINK_HOST.fullmatch(parts.hostname or "") is not None
    return url if ok else ""


def _keep_links(homes: list[ls.Listing]) -> None:
    doc = links()
    for h in homes:
        if h.photo_id:
            doc[h.photo_id] = {"link": safe_link(h.link), "photo": h.photo_url}
    path = links_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, doc)
    os.chmod(path, 0o600)


def _photo(client: httpx.Client, url: str) -> bytes:
    """The JPEG at `url`, following at most two redirects and only between the image hosts."""
    params: dict[str, str] | None = _CLEAN
    for _ in range(3):
        if urlsplit(url).scheme != "https" or urlsplit(url).hostname not in _IMAGE_HOSTS:
            raise HarnessError("the photo's address left the listing site")
        r = client.get(url, params=params)
        if not r.is_redirect:
            break
        url, params = r.headers.get("location", ""), None
    if r.status_code != 200 or not r.headers.get("content-type", "").startswith("image/jpeg"):
        raise HarnessError(f"the photo host answered {r.status_code}")
    if len(r.content) > _MAX_PHOTO or r.content[:2] != b"\xff\xd8":
        raise HarnessError("the photo is not a JPEG of a usual size")
    return r.content


def fetch_photos(rows: list[ls.Listing], folder: Path, *, client: httpx.Client | None = None,
                 pause: Callable[[float], None] = time.sleep) -> tuple[int, str]:
    """The photos the history lacks, newest homes first. Returns (how many came, why it stopped)."""
    known = links()
    want = [r.photo_id for r in rows if r.photo_id and known.get(r.photo_id, {}).get("photo")
            and not (folder / f"{r.photo_id}.jpg").exists()][:_PER_RUN]
    if not want:
        return 0, ""
    folder.mkdir(parents=True, exist_ok=True)
    got = 0
    session = client or httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=15, follow_redirects=False)
    with session:
        for i, pid in enumerate(want):
            if i:
                pause(_PAUSE)
            try:
                data = _photo(session, known[pid]["photo"])
            except (HarnessError, httpx.HTTPError) as e:
                return got, f"photos stopped after {got} of {len(want)}: {e or type(e).__name__}"
            tmp = folder / f"{pid}.tmp"
            tmp.write_bytes(data)
            tmp.replace(folder / f"{pid}.jpg")
            got += 1
    return got, ""


def take(raw: bytes, path: Path, *, day: str = "", photos: bool = True,
         client: httpx.Client | None = None, pause: Callable[[float], None] = time.sleep) -> Taken:
    """Read one email into the history at `path`. An email it cannot read whole changes nothing."""
    html, subject, sent = read_email(raw)
    homes = ls.parse_alert(html, subject, day or sent)
    rows, added, changed = ls.merge(ls.read(path), homes)
    ls.write(path, rows)
    _keep_links(homes)
    got, note = fetch_photos(rows, path.parent / PHOTOS, client=client, pause=pause) if photos else (0, "")
    return Taken(homes=homes, added=added, changed=changed, photos=got, note=note)
