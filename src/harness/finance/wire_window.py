"""Reading the wire a second time: only what is newer than a moment, and a day check on one story.

`parse_since` turns what a reader types (an ISO time, or `last-take`) into a UTC instant; the wire's
own timestamps are UTC. `lede_day_note` compares the day an article was published with the first
weekday its opening names: a story published Friday that opens "on Tuesday" is about an older
session, whatever the feed's timestamp says.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path

TAKES_REL = Path("finance") / "market" / "takes"
_TAKE = re.compile(r"^(\d{4}-\d{2}-\d{2})-(\d{2})(\d{2})-take\.md$")
_DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
_DAY = re.compile(r"\b(" + "|".join(_DAYS) + r")\b")
LEDE_CHARS = 600


def last_take_time(tracker_path: Path) -> datetime | None:
    """When the newest take was written (its file name carries local time), as a UTC instant."""
    folder = tracker_path.expanduser() / TAKES_REL
    names = sorted(p.name for p in folder.glob("*-take.md") if _TAKE.match(p.name))
    newest = _TAKE.match(names[-1]) if names else None
    if newest is None:
        return None
    day, hh, mm = newest.groups()
    return datetime.fromisoformat(f"{day}T{hh}:{mm}:00").astimezone().astimezone(UTC)


def parse_since(text: str, tracker_path: Path) -> datetime:
    """`last-take`, or an ISO time. A time with no offset is read as local time, since that is how a
    reader thinks of "since my last read"; the caller echoes the instant in both zones."""
    value = text.strip()
    if value.lower() == "last-take":
        found = last_take_time(tracker_path)
        if found is None:
            raise ValueError(f"--since last-take: no take in {TAKES_REL}")
        return found
    try:
        stamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"--since {text!r}: an ISO time (2026-12-05T09:25) or last-take") from exc
    return (stamp if stamp.tzinfo is not None else stamp.astimezone()).astimezone(UTC)


def wire_stamp(moment: datetime) -> str:
    """A UTC instant in the wire's own `published` form, for comparing."""
    return moment.astimezone(UTC).strftime("%Y-%m-%d %H:%M")


def lede_day_note(published: str, body: str) -> str:
    """"" when the opening names no weekday, or names the publish day. Otherwise a note naming both."""
    if not published or not body:
        return ""
    try:
        stamp = datetime.fromisoformat(published.replace("Z", "+00:00"))
    except ValueError:
        return ""
    found = _DAY.search(body[:LEDE_CHARS])
    if not found or found.group(1) == _DAYS[stamp.weekday()]:
        return ""
    return (f"published {stamp:%a} {stamp.month}/{stamp.day}; the opening speaks of {found.group(1)}: "
            "check which session the story is about")
