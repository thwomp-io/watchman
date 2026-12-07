"""Macro release calendar sources — three primary, keyless feeds (the `calendar` verb's I/O).

- **Nasdaq economic events** (`api.nasdaq.com/api/calendar/economicevents?date=`) — every US
  release for a day with `actual` / `consensus` / `previous` once printed; published about two
  weeks ahead. The same host (and the same endpoint-required browser UA) as the earnings-date
  provider. The `gmt` field is Eastern time in practice (MBA 07:00, EIA crude 10:30), rendered at
  the offset of the day the request is made; `event_time` moves it to the event's own.
- **The Fed's FOMC calendar page** (`federalreserve.gov/monetarypolicy/fomccalendars.htm`) — every
  meeting of the year (month + day range, `*` = a Summary of Economic Projections meeting). Covers
  what Nasdaq's two-week window cannot.
- **TreasuryDirect upcoming auctions** (`treasurydirect.gov/TA_WS/securities/upcoming`) — the
  announced coupon auctions (Notes / Bonds / TIPS) with the offering amount and closing time.

Every fetch is per-source resilient: the calendar verb turns a dead source into a note.
The agencies' own numbers for a printed release, and the market-holiday schedules, are read in
agency_provider.py (the BLS website refuses tool User-Agents; its API host does not).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import httpx

from harness import clock
from harness._http import get_with_retry
from harness.errors import ProviderError
from harness.finance.providers import nasdaq_provider

_NASDAQ_ECON = "https://api.nasdaq.com/api/calendar/economicevents"
_FED_CAL = "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm"
_TD_UPCOMING = "https://www.treasurydirect.gov/TA_WS/securities/upcoming"

_MONTHS = {m: i for i, m in enumerate(
    ["January", "February", "March", "April", "May", "June", "July", "August", "September",
     "October", "November", "December"], start=1)}


@dataclass
class EconRow:
    day: str  # ISO date
    time_et: str | None
    name: str
    actual: str | None
    consensus: str | None
    previous: str | None


@dataclass
class FomcMeeting:
    decision_date: str  # ISO — the statement day (the meeting's last day)
    first_day: str
    sep: bool  # a Summary of Economic Projections meeting (the dot plot)


@dataclass
class Auction:
    day: str
    term: str  # "5-Year"
    kind: str  # Note | Bond | TIPS
    amount_bn: float | None
    close_et: str | None
    reopening: bool


def _clean(v: object) -> str | None:
    s = re.sub(r"&nbsp;|\s+", " ", str(v or "")).strip()
    return s or None


_ET = ZoneInfo("America/New_York")


def event_time(shown: str | None, day: date, asked_at: datetime) -> str | None:
    """A release's Eastern time on its own day, from the time the source shows (pure).

    The source renders every time at the Eastern offset in force when the request is made, not the
    event's own: asked in November, an 08:30 release on an October day still on daylight time reads
    07:30. For about two weeks either side of a clock change the far-side days were an hour off.
    The shown time is moved by the difference between the two offsets; text that is not HH:MM
    ("All Day") is returned as it is."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})", shown or "")
    if not m:
        return shown
    at = datetime.combine(day, time(int(m.group(1)) % 24, int(m.group(2))))
    there = datetime.combine(day, time(12), tzinfo=_ET).utcoffset() or timedelta(0)
    here = asked_at.astimezone(_ET).utcoffset() or timedelta(0)
    return f"{at + (there - here):%H:%M}"


def fetch_econ_day(day: date) -> list[EconRow]:
    """One day's US economic releases from Nasdaq (actual/consensus/previous when present).

    ⚠ The endpoint's `date=D` returns the releases of D−1 (verified live: `date=…-22` served a
    Monday's Chicago Fed index + bill auctions, `date=…-23` the Tuesday's Redbook + Richmond Fed
    with actuals). So day X is requested as X+1 and its rows are labeled X — without this every
    release lands a day late (EIA crude on a Thursday, durable goods on a Saturday)."""
    # Through the Nasdaq provider's transport: the site refuses the Python HTTP client and answers
    # the system curl, for this endpoint as for its analyst ones.
    asked = (day + timedelta(days=1)).isoformat()
    try:
        body = nasdaq_provider.get_json(f"{_NASDAQ_ECON}?date={asked}")
    except ProviderError as e:
        raise ProviderError(f"{e} (economic calendar {day})", transient=True) from e
    data = body.get("data") if isinstance(body, dict) else None
    rows = (data or {}).get("rows") or []
    out = []
    asked_at = clock.real_now(_ET)  # the source's rendering follows the real moment of the request
    for r in rows:
        if r.get("country") != "United States" or not _clean(r.get("eventName")):
            continue
        out.append(EconRow(
            day=day.isoformat(), time_et=event_time(_clean(r.get("gmt")), day, asked_at),
            name=str(_clean(r.get("eventName"))),
            actual=_clean(r.get("actual")), consensus=_clean(r.get("consensus")),
            previous=_clean(r.get("previous")),
        ))
    return out


def parse_fomc_page(html: str) -> list[FomcMeeting]:
    """Pure: every meeting on the Fed calendar page (all year sections)."""
    out: list[FomcMeeting] = []
    years = [(m.start(), int(m.group(1))) for m in re.finditer(r"(\d{4}) FOMC Meetings", html)]
    for i, (start, year) in enumerate(years):
        end = years[i + 1][0] if i + 1 < len(years) else len(html)
        seg = html[start:end]
        months = re.findall(r'fomc-meeting__month[^>]*>\s*<strong>([^<]+)</strong>', seg)
        dates = re.findall(r'fomc-meeting__date[^>]*>([^<]+)</div>', seg)
        for mon, rng in zip(months, dates, strict=False):
            sep = "*" in rng
            rng = rng.replace("*", "").strip()
            mnames = [m.strip() for m in mon.split("/")]
            try:
                d1s, d2s = (rng.split("-") + [rng])[:2]
                m1 = _MONTHS[mnames[0]]
                m2 = _MONTHS[mnames[-1]]
                first = date(year, m1, int(d1s))
                last = date(year, m2, int(d2s))
            except (KeyError, ValueError):
                continue  # "(notation vote)"-style rows and unparseable entries are skipped
            out.append(FomcMeeting(last.isoformat(), first.isoformat(), sep))
    return out


def fetch_fomc_meetings(client: httpx.Client) -> list[FomcMeeting]:
    try:
        return parse_fomc_page(get_with_retry(_FED_CAL, client=client, retries=2).text)
    except httpx.HTTPError as e:
        raise ProviderError(f"fed FOMC calendar: {e}") from e


def _close_et(v: object) -> str | None:
    """'01:00 PM' → '13:00' — the same 24-hour ET form the Nasdaq rows carry, so a day sorts right."""
    s = _clean(v)
    m = re.match(r"(\d{1,2}):(\d{2})\s*([AaPp])[Mm]", s or "")
    if not m:
        return s
    hour = int(m.group(1)) % 12 + (12 if m.group(3).lower() == "p" else 0)
    return f"{hour:02d}:{m.group(2)}"


def fetch_auctions(client: httpx.Client) -> list[Auction]:
    """Announced coupon auctions (Notes/Bonds/TIPS); bills + floating-rate notes skipped."""
    try:
        rows = get_with_retry(_TD_UPCOMING, client=client, params={"format": "json"}, retries=2).json()
    except (httpx.HTTPError, ValueError) as e:
        raise ProviderError(f"treasurydirect auctions: {e}") from e
    out = []
    for r in rows or []:
        kind = str(r.get("securityType") or "")
        if kind not in ("Note", "Bond", "TIPS"):
            continue
        if str(r.get("floatingRate") or "").lower() == "yes":
            continue
        tips_keys = ("tips", "type", "inflationIndexSecurity")
        if any(str(r.get(k) or "").lower() in ("yes", "tips") for k in tips_keys):
            kind = "TIPS"
        amt = r.get("offeringAmount")
        try:
            amount = round(float(amt) / 1e9, 1) if amt not in (None, "") else None
        except (TypeError, ValueError):
            amount = None
        out.append(Auction(
            day=str(r.get("auctionDate") or "")[:10], term=str(r.get("securityTerm") or ""),
            kind=kind, amount_bn=amount, close_et=_close_et(r.get("closingTimeCompetitive")),
            reopening=str(r.get("reopening") or "").lower() == "yes",
        ))
    return [a for a in out if a.day]
