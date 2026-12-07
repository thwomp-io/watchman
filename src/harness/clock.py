"""The one clock: what day and time it is, for every verb and the console's door.

    from harness import clock
    clock.today()      # a date, as `date.today()` gives
    clock.now()        # a naive local datetime, as `datetime.now()` gives
    clock.now(UTC)     # an aware datetime in that zone

Normally this is the machine's clock. It can be pinned to one instant, and then every caller sees
that instant: a sample pack states the moment its made-up data describes (`as_of` in `pack.yaml`),
and while that pack is active the engine treats that moment as now. A sample portfolio's open
orders never expire, its next trip is always ahead, and a screenshot taken next year matches one
taken today.

Two ways to pin, checked in this order:

- `HARNESS_NOW`, an ISO instant with an offset (`2026-12-04T12:30:00-05:00`). The console sets it
  on every command it spawns under a sample pack; a test sets it with `monkeypatch.setenv`.
- a source registered with `use()`: a function returning the pinned instant or None, asked on every
  call. The console's door registers one, so its own process follows a pack switch with no restart.

A pinned clock does not tick. Its naive and `today()` readings are the wall time at the pin's own
offset, never the machine's zone, so the same pack reads the same date on every machine.

Not for measuring: a duration, a cache's age against a file's modification time, a certificate's
days left and a backup's stamp need the real clock. Those call `real_now()` or `time`.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import UTC, date, datetime, tzinfo

ENV = "HARNESS_NOW"

_source: Callable[[], datetime | None] | None = None


def parse(value: str) -> datetime:
    """An ISO instant as an aware datetime. One with no offset is read as UTC."""
    stamp = datetime.fromisoformat(value.strip())
    return stamp if stamp.tzinfo is not None else stamp.replace(tzinfo=UTC)


def use(source: Callable[[], datetime | None] | None) -> None:
    """Register (or with None, remove) the function asked for a pinned instant on every call."""
    global _source
    _source = source


def pinned() -> datetime | None:
    """The pinned instant (aware), or None when the clock is the machine's. An unreadable
    `HARNESS_NOW` is an error, never a silent fall back to the real time."""
    raw = os.environ.get(ENV, "").strip()
    if raw:
        try:
            return parse(raw)
        except ValueError as exc:
            raise ValueError(f"{ENV}={raw!r} is not an ISO instant (2026-12-04T12:30:00-05:00)") from exc
    return _source() if _source is not None else None


def real_now(tz: tzinfo | None = None) -> datetime:
    """The machine's clock, pinned or not."""
    return datetime.now(tz)


def now(tz: tzinfo | None = None) -> datetime:
    """The current time: aware in `tz`, or naive local with no argument."""
    pin = pinned()
    if pin is None:
        return datetime.now(tz)
    return pin.astimezone(tz) if tz is not None else pin.replace(tzinfo=None)


def today() -> date:
    """The current local date."""
    return now().date()
