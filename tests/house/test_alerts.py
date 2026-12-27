"""One email taken in whole: where its homes, photos and links go, and what the photo fetch refuses."""

from __future__ import annotations

import stat
from email.message import EmailMessage
from pathlib import Path

import httpx
import pytest
from tests.house.test_listings import SUBJECT, alert

from harness.errors import HarnessError
from harness.house import alerts
from harness.house import listings as ls

JPEG = b"\xff\xd8\xff\xe0picture"


def message(html: str = "", subject: str = SUBJECT) -> bytes:
    m = EmailMessage()
    m["Subject"], m["From"], m["Date"] = subject, "alerts@example.com", "Fri, 18 Dec 2026 19:47:00 +0000"
    m.set_content("text")
    m.add_alternative(html or alert(), subtype="html")
    return m.as_bytes()


def client(answer: object, asked: list[str]) -> httpx.Client:
    def handle(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return answer(request)  # type: ignore[operator]

    return httpx.Client(transport=httpx.MockTransport(handle), follow_redirects=False)


def ok(request: httpx.Request) -> httpx.Response:
    if request.url.host == "www.redfin.com":
        return httpx.Response(302, headers={"location": "https://ssl.cdn-redfin.com/photo/1.jpg"})
    return httpx.Response(200, headers={"content-type": "image/jpeg"}, content=JPEG)


def test_an_email_becomes_homes_photos_and_private_links(tmp_path: Path) -> None:
    path, asked, waits = tmp_path / "corpus" / "real-estate" / "listings.json", [], []
    got = alerts.take(message(), path, client=client(ok, asked), pause=waits.append)
    assert (got.added, got.photos, got.note) == (3, 3, "") and len(waits) == 2  # a pause between two photos
    assert (path.parent / "photos" / "10001.jpg").read_bytes() == JPEG
    assert "sashes=&" in asked[0]  # the plain picture, without the badge the email draws on it
    assert not any("redmail" in u for u in asked)  # the reader's own links are never requested
    assert ls.read(path)[0].last_seen == "2026-12-18"  # the email's own date
    assert "redmail" not in path.read_text()
    kept = alerts.links_path()
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600 and alerts.links()["10001"]["link"].endswith("_e=1")
    again = alerts.take(message(), path, client=client(ok, asked), pause=waits.append)
    assert (again.added, again.photos) == (0, 0) and len(asked) == 6  # each photo is asked for once


@pytest.mark.parametrize(
    ("answer", "why"),
    [
        (lambda r: httpx.Response(403), "answered 403"),
        (
            lambda r: httpx.Response(302, headers={"location": "https://elsewhere.example/a.jpg"}),
            "left the listing",
        ),
        (
            lambda r: httpx.Response(302, headers={"location": "http://ssl.cdn-redfin.com/a.jpg"}),
            "left the listing",
        ),
        (
            lambda r: httpx.Response(200, headers={"content-type": "image/jpeg"}, content=b"<html>"),
            "not a JPEG",
        ),
    ],
)
def test_the_first_refused_photo_stops_the_run_and_keeps_the_homes(
    tmp_path: Path, answer: object, why: str
) -> None:
    path, asked = tmp_path / "listings.json", []
    got = alerts.take(message(), path, client=client(answer, asked), pause=lambda s: None)
    assert got.added == 3 and got.photos == 0 and why in got.note and len(asked) == 1
    later = alerts.take(message(), path, client=client(ok, asked), pause=lambda s: None)
    assert later.photos == 3  # asked for again with the next email


def test_a_forwarded_alert_keeps_its_own_date() -> None:
    top = "<div>---------- Forwarded message ---------<br>From: <b>R</b><br>"
    head = top + "Date: Tue, Dec 15, 2026 at 11:47 AM<br></div>"
    assert alerts.read_email(message(head + alert()))[2] == "2026-12-15"
    assert alerts.read_email(message())[2] == "2026-12-18"


def test_an_unreadable_email_changes_nothing(tmp_path: Path) -> None:
    path = tmp_path / "listings.json"
    with pytest.raises(HarnessError):
        alerts.take(message(subject="A home for you, and 9 other updates"), path)
    assert not path.exists() and not alerts.links_path().exists()
    with pytest.raises(HarnessError, match="no HTML"):
        alerts.read_email(b"Subject: hi\n\nplain")


@pytest.mark.parametrize(
    ("url", "safe"),
    [
        ("https://redmail3.redfin.com/a/click?x=1", True),
        ("http://redmail3.redfin.com/a", False),
        ("https://redmail3.redfin.com.example/a", False),
        ("javascript:alert(1)", False),
        ("", False),
    ],
)
def test_only_an_alerts_own_link_is_shown(url: str, safe: bool) -> None:
    assert bool(alerts.safe_link(url)) is safe
