"""Exchange calendars from the market-data provider: which days a venue trades, when a day's hours
differ from its usual ones, and which phase it is in at a given moment.

The provider's trading host publishes a calendar per market (one row per trading day: core hours,
and where they exist the pre-market, post-market, lunch and overnight windows). A holiday is a
weekday with no row; a half-day is a row whose core hours end earlier than that market's usual ones
(the response carries no flag for either). Verified 2026-12-06: New York, Nasdaq, the US bond market,
Tokyo, Seoul, Hong Kong, London, Frankfurt, Paris, Amsterdam, Milan and the overnight venue answer;
Taipei, Shanghai, Sydney, Mumbai and the futures exchanges are refused as invalid markets. Taipei comes
from its own exchange's holiday schedule instead (`twse_provider`), which knows scheduled closures but
not a typhoon day.

What is taken from it and what is not: the DAYS and the day-to-day CHANGES in hours are trusted.
The absolute hours are not: Tokyo's core session is published as ending 15:00, half an hour short of
the exchange's own close (the index prints to 15:30; verified 2026-12-06). `USUAL_CORE_END` corrects
the ones known to be off, moving every session of that market by the same amount so an early close
stays as early as it was; and a caller that already knows a venue's hours keeps them and applies
only the shift (an early close of four hours moves its own close four hours).

Everything here but `load` is pure. `load` reads one cache file and asks the provider at most once a
day per market; with no provider key or under a pinned clock it returns nothing, and on a
provider error what the cache holds and a note; never an exception.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from harness import clock
from harness.cache import read_json, write_json
from harness.errors import ProviderError
from harness.paths import cache_file

CACHE = "venue-calendar.json"
_TTL_S = 24 * 3600
_BACK_DAYS, _AHEAD_DAYS = 10, 35  # the window kept per market, around today

# provider market code → (the name rows and notes use, the short clock label)
MARKETS: dict[str, tuple[str, str]] = {
    "NYSE": ("New York", "ET"),
    "SIFMA": ("US bond market", "ET"),
    "BOATS": ("US overnight venue", "ET"),
    "XTKS": ("Tokyo", "JST"),
    "XKRX": ("Seoul", "KST"),
    "XHKG": ("Hong Kong", "HKT"),
    "XTAI": ("Taipei", "CST"),
    "XLON": ("London", "UK"),
    "XETR": ("Frankfurt", "CET"),
    "XPAR": ("Paris", "CET"),
}
# A market's usual core close where the provider's differs from the exchange's (local time).
USUAL_CORE_END: dict[str, time] = {"XTKS": time(15, 30)}

# Markets whose published hours are a convention, not a trading session: the bond market trades
# around the clock on a trading day, so only the day and an early recommended close are reported.
DAY_ONLY = frozenset({"SIFMA"})

# What the provider refuses, named so a reader knows these rows are still inferred.
UNCOVERED = ("Shanghai", "Sydney", "Mumbai", "the futures exchanges")

# Global-rail symbol → the market whose calendar decides its session.
SYMBOL_MARKET: dict[str, str] = {
    "^N225": "XTKS", "^KS11": "XKRX", "^HSI": "XHKG", "^TWII": "XTAI",
    "^FTSE": "XLON", "^GDAXI": "XETR", "^FCHI": "XPAR",
    # the cash Treasury yield indices trade when the bond market does
    "^IRX": "SIFMA", "^FVX": "SIFMA", "^TNX": "SIFMA", "^TYX": "SIFMA",
}
# Which markets each rail section reads, for the sessions table.
SECTION_MARKETS: dict[str, tuple[str, ...]] = {
    "futures": ("NYSE", "BOATS"),
    "rates": ("SIFMA",),
    "asia": ("XTKS", "XKRX", "XHKG", "XTAI"),
    "europe": ("XLON", "XETR", "XPAR"),
}


@dataclass(frozen=True)
class Session:
    """One trading day of one market. Every window but the core one is optional."""

    day: date
    core: tuple[datetime, datetime]
    pre: tuple[datetime, datetime] | None = None
    post: tuple[datetime, datetime] | None = None
    lunch: tuple[datetime, datetime] | None = None
    overnight: tuple[datetime, datetime] | None = None

    def windows(self) -> list[tuple[str, datetime, datetime]]:
        """(name, start, end) in the order a moment is tested: the lunch break before the core
        session that contains it."""
        out = []
        for name in ("lunch", "core", "pre", "post", "overnight"):
            w = getattr(self, name)
            if w is not None:
                out.append((name, w[0], w[1]))
        return out


@dataclass(frozen=True)
class Phase:
    """Where a market is at one moment. `name` is closed, overnight, pre, core, lunch or post;
    `until` is when that phase ends (for closed: when the next window of any kind starts)."""

    name: str
    until: datetime | None
    next_open: datetime | None  # the next core session's start
    next_close: datetime | None  # the next core session's end (today's, while it is running)
    then: str | None = None  # while closed: the window that starts at `until` (pre, overnight, core…)


def _window(row: dict[str, Any], name: str) -> tuple[datetime, datetime] | None:
    a, b = row.get(f"{name}_start"), row.get(f"{name}_end")
    if not (isinstance(a, str) and isinstance(b, str)):
        return None
    try:
        start, end = datetime.fromisoformat(a), datetime.fromisoformat(b)
    except ValueError:
        return None
    return (start, end) if end > start else None


def parse_sessions(rows: list[dict[str, Any]]) -> dict[date, Session]:
    """The provider's calendar rows as sessions by day. A row without a date or core hours is
    skipped: a day this cannot read is a day the calendar does not vouch for."""
    out: dict[date, Session] = {}
    for row in rows:
        core = _window(row, "core")
        try:
            day = date.fromisoformat(str(row.get("date")))
        except ValueError:
            continue
        if core is None:
            continue
        out[day] = Session(day=day, core=core, pre=_window(row, "pre"), post=_window(row, "post"),
                           lunch=_window(row, "lunch"), overnight=_window(row, "overnight"))
    return out


@dataclass(frozen=True)
class VenueCalendar:
    """One market's sessions between `start` and `end` (both inclusive). Outside that range the
    calendar answers nothing: `covers` is the first question to ask."""

    market: str
    tz: ZoneInfo
    start: date
    end: date
    sessions: dict[date, Session]

    @property
    def name(self) -> str:
        return MARKETS.get(self.market, (self.market, ""))[0]

    @property
    def clock_label(self) -> str:
        return MARKETS.get(self.market, ("", ""))[1]

    def covers(self, day: date) -> bool:
        return self.start <= day <= self.end

    def session(self, day: date) -> Session | None:
        return self.sessions.get(day)

    def is_holiday(self, day: date) -> bool:
        """A weekday inside the range with no session."""
        return self.covers(day) and day.weekday() < 5 and day not in self.sessions

    def usual_core(self) -> tuple[time, time] | None:
        """The most common core hours in the range (local wall-clock times)."""
        if not self.sessions:
            return None
        starts = Counter(s.core[0].astimezone(self.tz).time() for s in self.sessions.values())
        ends = Counter(s.core[1].astimezone(self.tz).time() for s in self.sessions.values())
        return starts.most_common(1)[0][0], ends.most_common(1)[0][0]

    def shifts(self, day: date) -> tuple[timedelta, timedelta]:
        """(how much later than usual `day` opens, how much earlier than usual it closes). Zero for
        a day with no session or a market with no usual hours."""
        s, usual = self.sessions.get(day), self.usual_core()
        zero = timedelta(0)
        if s is None or usual is None:
            return zero, zero
        opens, closes = s.core[0].astimezone(self.tz), s.core[1].astimezone(self.tz)
        late = opens - datetime.combine(opens.date(), usual[0], self.tz)
        early = datetime.combine(closes.date(), usual[1], self.tz) - closes
        return max(late, zero), max(early, zero)

    def early_close(self, day: date) -> datetime | None:
        """The core session's end on a day it ends earlier than usual, else None."""
        s = self.sessions.get(day)
        return s.core[1].astimezone(self.tz) if s is not None and self.shifts(day)[1] else None

    def late_open(self, day: date) -> datetime | None:
        s = self.sessions.get(day)
        return s.core[0].astimezone(self.tz) if s is not None and self.shifts(day)[0] else None

    def next_session(self, after: date) -> Session | None:
        days = sorted(d for d in self.sessions if d > after)
        return self.sessions[days[0]] if days else None

    def phase(self, now: datetime) -> Phase | None:
        """The phase at `now` (timezone-aware), or None when `now` is outside the range."""
        if not self.covers(now.astimezone(self.tz).date()):
            return None
        windows = sorted((w for s in self.sessions.values() for w in s.windows()), key=lambda w: w[1])
        cores = sorted(s.core for s in self.sessions.values())
        next_open = next((a for a, _ in cores if a > now), None)
        next_close = next((b for _, b in cores if b > now), None)
        for sess in self.sessions.values():
            for name, a, b in sess.windows():
                if a <= now < b:
                    if name == "core" and sess.lunch is not None and sess.lunch[0] > now:
                        b = sess.lunch[0]  # the morning session ends at the lunch break
                    return Phase(name, b, next_open, next_close)
        ahead = next(((name, a) for name, a, _ in windows if a > now), None)
        if ahead is None:
            return Phase("closed", None, next_open, next_close)
        return Phase("closed", ahead[1], next_open, next_close, then=ahead[0])


def from_response(market: str, raw: dict[str, Any], start: date, end: date) -> VenueCalendar | None:
    """One calendar response as a VenueCalendar; None when it names no usable timezone."""
    tz_name = (raw.get("market") or {}).get("timezone")
    try:
        tz = ZoneInfo(str(tz_name))
    except Exception:  # noqa: BLE001 — an unknown zone means the response is not one to build on
        return None
    rows = raw.get("calendar")
    cal = VenueCalendar(market, tz, start, end, parse_sessions(rows if isinstance(rows, list) else []))
    right, usual = USUAL_CORE_END.get(market), cal.usual_core()
    if right is None or usual is None or usual[1] == right:
        return cal
    day = date(2000, 1, 3)
    fix = datetime.combine(day, right) - datetime.combine(day, usual[1])
    moved = {d: replace(s, core=(s.core[0], s.core[1] + fix)) for d, s in cal.sessions.items()}
    return replace(cal, sessions=moved)


# ————— what a reader is told —————


def _when(moment: datetime | None, cal: VenueCalendar, now: datetime) -> str:
    """'Mon 09:00 JST (00:00Z)': local wall-clock time, the weekday only when it is not today."""
    if moment is None:
        return "—"
    local, today = moment.astimezone(cal.tz), now.astimezone(cal.tz).date()
    day = "" if local.date() == today else f"{local:%a} "
    return f"{day}{local:%H:%M} {cal.clock_label} ({moment.astimezone(UTC):%H:%MZ})"


def _next_label(phase: Phase, cal: VenueCalendar, now: datetime) -> str:
    """The next change a reader cares about: when a closed market opens, when an open one closes."""
    if phase.name == "closed" and phase.then == "overnight":
        return (f"overnight session from {_when(phase.until, cal, now)}; "
                f"opens {_when(phase.next_open, cal, now)}")
    if phase.name in ("closed", "pre"):
        return f"opens {_when(phase.next_open, cal, now)}"
    if phase.name == "core":
        return f"closes {_when(phase.next_close, cal, now)}"
    if phase.name == "lunch":
        return f"resumes {_when(phase.until, cal, now)}"
    return f"until {_when(phase.until, cal, now)}; opens {_when(phase.next_open, cal, now)}"


def venue_rows(
    calendars: dict[str, VenueCalendar], markets: list[str], now: datetime,
) -> list[dict[str, Any]]:
    """One row per covered market for the sessions table: its phase, when that ends, the next core
    open, and what is unusual about today or the next trading day."""
    out: list[dict[str, Any]] = []
    for market in markets:
        cal = calendars.get(market)
        phase = cal.phase(now) if cal is not None else None
        if cal is None or phase is None:
            continue
        today = now.astimezone(cal.tz).date()
        flags: list[str] = []
        if cal.is_holiday(today):
            flags.append("closed today (holiday)")
        early, late = cal.early_close(today), cal.late_open(today)
        if early is not None:
            flags.append(f"closes early today {early:%H:%M} {cal.clock_label}")
        if late is not None:
            flags.append(f"opens late today {late:%H:%M} {cal.clock_label}")
        # the weekdays skipped before the next session: the holiday a reader would otherwise assume open
        nxt = cal.next_session(today)
        skipped = []
        d = today + timedelta(days=1)
        while nxt is not None and d < nxt.day:
            if d.weekday() < 5:
                skipped.append(d)
            d += timedelta(days=1)
        if skipped:
            flags.append("closed " + ", ".join(f"{d:%a %m-%d}" for d in skipped) + " (holiday)")
        if nxt is not None and cal.early_close(nxt.day) is not None and not skipped:
            e = cal.early_close(nxt.day)
            assert e is not None
            flags.append(f"closes early {nxt.day:%a %m-%d} {e:%H:%M} {cal.clock_label}")
        phase_label, next_label = PHASE_WORDS.get(phase.name, phase.name), _next_label(phase, cal, now)
        if market in DAY_ONLY:
            phase_label = "trading day" if cal.session(today) is not None else "closed"
            next_label = (f"recommended close {early:%H:%M} {cal.clock_label}" if early is not None
                          else "" if cal.session(today) is not None or nxt is None
                          else f"next trading day {nxt.day:%a %m-%d}")
        out.append({
            "market": market, "name": cal.name, "phase": phase.name,
            "phase_label": phase_label,
            "phase_until": phase.until.isoformat() if phase.until else None,
            "next_open": phase.next_open.isoformat() if phase.next_open else None,
            "next_close": phase.next_close.isoformat() if phase.next_close else None,
            "next_label": next_label,
            "flags_label": "; ".join(flags),  # one string, for a table cell
            "flags": flags,
        })
    return out


PHASE_WORDS = {"core": "open", "pre": "pre-market", "post": "post-market", "lunch": "lunch break",
               "overnight": "overnight session", "closed": "closed"}

# The venues whose closures get a calendar row. The US markets are left to the schedules their own
# bodies publish, which name the holiday.
EVENT_MARKETS = ("XTKS", "XKRX", "XHKG", "XTAI", "XLON", "XETR", "XPAR")
EVENT_FAMILY = "Venue holiday"


def venue_events(calendars: dict[str, VenueCalendar], start: date, end: date) -> list[Any]:
    """Pure: one calendar row per day on which a covered venue outside the US is closed for a
    holiday, closes early or opens late, naming each venue ("Tokyo, Seoul closed (holiday); Hong
    Kong closes early 12:00 HKT")."""
    from harness.finance.calendar import CalEvent

    out = []
    day = start
    while day <= end:
        if day.weekday() < 5:
            closed, bits = [], []
            for market in EVENT_MARKETS:
                cal = calendars.get(market)
                if cal is None or not cal.covers(day):
                    continue
                if cal.is_holiday(day):
                    closed.append(cal.name)
                    continue
                early, late = cal.early_close(day), cal.late_open(day)
                if late is not None:
                    bits.append(f"{cal.name} opens late {late:%H:%M} {cal.clock_label}")
                if early is not None:
                    bits.append(f"{cal.name} closes early {early:%H:%M} {cal.clock_label}")
            if closed:
                bits.insert(0, ", ".join(closed) + " closed (holiday)")
            if bits:
                out.append(CalEvent(date=day.isoformat(), name="; ".join(bits), source="exchange calendar",
                                    tier="normal", family=EVENT_FAMILY))
        day += timedelta(days=1)
    return out


def markets_for(sections: list[str] | None) -> list[str]:
    """The markets the given rail sections read, in table order (every section when None)."""
    wanted = SECTION_MARKETS if sections is None else {s: SECTION_MARKETS[s] for s in sections
                                                       if s in SECTION_MARKETS}
    return list(dict.fromkeys(m for ms in wanted.values() for m in ms))


# ————— cache + provider —————


def _window_for(today: date) -> tuple[date, date]:
    return today - timedelta(days=_BACK_DAYS), today + timedelta(days=_AHEAD_DAYS)


def _from_cache(market: str, entry: dict[str, Any]) -> VenueCalendar | None:
    try:
        start, end = date.fromisoformat(entry["start"]), date.fromisoformat(entry["end"])
    except (KeyError, ValueError, TypeError):
        return None
    return from_response(market, entry.get("raw") or {}, start, end)


def _taipei(start: date, end: date) -> dict[str, Any]:
    from harness.finance.providers.twse_provider import market_calendar

    return market_calendar(start, end)


# Markets whose days come from the exchange itself, in the provider's response shape.
OWN_CALENDAR: dict[str, Callable[[date, date], dict[str, Any]]] = {"XTAI": _taipei}


def _build_provider() -> Any | None:
    """The market-data provider, or None without its key (then no calendar is asked for and the
    rows stay on venue hours and the feed's own clock)."""
    from harness.finance.config.settings import get_settings

    settings = get_settings()
    if not settings.has_alpaca_keys:
        return None
    from harness.finance.providers.alpaca_provider import build_alpaca_provider

    return build_alpaca_provider(settings.alpaca_api_key_id, settings.alpaca_api_secret_key)


def load(
    markets: list[str], *, today: date | None = None, refresh: bool = False, offline: bool = False,
    provider: Any | None = None,
) -> tuple[dict[str, VenueCalendar], list[str]]:
    """(calendars by market, notes). A market is asked for again when its cached copy is a day old
    or does not reach from `today` back and forward far enough; a failed request keeps the cached
    copy. Never raises. `offline` reads the cache only. `today` moves the window (a calendar asked
    about another date); under a pinned clock nothing is asked and nothing is returned, since the
    provider's calendar describes the real present."""
    if clock.pinned() is not None:
        return {}, []
    keep = today is None or today == clock.today()  # a window moved to another date is not cached
    today = today or clock.today()
    start, end = _window_for(today)
    cache: dict[str, Any] = read_json(cache_file(CACHE), {})
    now_s = clock.real_now().timestamp()
    out: dict[str, VenueCalendar] = {}
    notes: list[str] = []
    stale: list[str] = []
    for market in markets:
        entry = cache.get(market)
        cal = _from_cache(market, entry) if isinstance(entry, dict) else None
        reaches = (cal is not None and cal.start <= today - timedelta(days=3)
                   and cal.end >= today + timedelta(days=14))
        fresh = isinstance(entry, dict) and now_s - float(entry.get("fetched", 0)) < _TTL_S
        if cal is not None and reaches:
            out[market] = cal
        if offline or (reaches and fresh and not refresh):
            continue
        stale.append(market)
    if stale:
        provider = provider or _build_provider()
        if provider is None:  # no key: only a market whose own exchange publishes its days is asked
            stale = [m for m in stale if m in OWN_CALENDAR]
        dirty = False
        for market in stale:
            try:
                own = OWN_CALENDAR.get(market)
                if own is not None:
                    raw = own(start, end)
                else:
                    assert provider is not None  # with none, only markets with their own calendar are left
                    raw = provider.get_market_calendar(market, start, end)
            except ProviderError as exc:
                notes.append(f"exchange calendar ({MARKETS.get(market, (market,))[0]}): {exc}"
                             + ("; using the cached copy" if market in out else ""))
                continue
            cal = from_response(market, raw, start, end)
            if cal is None or not cal.sessions:
                notes.append(f"exchange calendar ({MARKETS.get(market, (market,))[0]}): the provider's "
                             f"answer had no sessions" + ("; using the cached copy" if market in out else ""))
                continue
            out[market] = cal
            if keep:
                cache[market] = {"fetched": now_s, "start": start.isoformat(), "end": end.isoformat(),
                                 "raw": raw}
                dirty = True
        if dirty:
            write_json(cache_file(CACHE), cache)
    return out, notes
