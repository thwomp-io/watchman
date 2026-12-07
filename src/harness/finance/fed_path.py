"""The policy path the market prices: the move implied at each of the next FOMC meetings, computed
from 30-day fed funds futures.

A fed funds contract settles at 100 minus the AVERAGE effective fed funds rate over its month, so
`100 - price` is the average rate the market expects for that month. The arithmetic is the standard
one:

- A month with no meeting has one rate all month: its contract gives that level directly. These
  months are the anchors.
- A month with a meeting has two: the rate before, for the days through the decision day (a change
  takes effect the day after), and the rate after, for the rest. Its average is the day-weighted mix,
  so knowing either rate gives the other:

      average = (days_before * rate_before + days_after * rate_after) / days_in_month

- A rate carries across a month boundary: the rate after one month's meeting is the rate before the
  next month's.

Starting from the anchors, each meeting month is solved from whichever side is known. A side resting
on fewer than five days is not solved for (a meeting on the 28th leaves three days of the new rate,
and a half-tick in the contract becomes several basis points): that month waits for the other side.

The implied move divided by 25 bp is the share of a quarter-point move that is priced: 0.94 reads as
"a 94% chance of a 25 bp hike" under the usual reading that the committee moves in quarter points
and by at most one step more than the last full one. Above 1, one step is fully priced and the
remainder is the chance of a second.

What this is not: the effective rate is taken from the contracts themselves, never from a published
fixing, so a reader should check the "now" level against the target range. Term premium and
month-end funding effects are in the prices and are not removed. Pure; `fed_path` does the fetching.
"""

from __future__ import annotations

import calendar
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from harness import clock
from harness.finance.providers.futures_calendar import MONTH_ABBR, MONTH_CODES

STEP_BP = 25.0
MIN_DAYS = 5  # a side of a meeting month resting on fewer days than this is not solved for
MAX_MONTHS = 9  # how far past the current month the contracts are read
METHOD = ("30-day fed funds futures, month-average method: 100 - price is the month's expected average "
          "rate; a meeting month splits at the decision day")

Month = tuple[int, int]  # (year, month)


def contract_symbol(month: Month) -> str:
    """The dated fed funds contract for a month, as the futures feed names it (`ZQF27.CBT`)."""
    year, mon = month
    return f"ZQ{MONTH_CODES[mon - 1]}{year % 100:02d}.CBT"


def month_label(month: Month) -> str:
    return f"{MONTH_ABBR[month[1] - 1]} {month[0] % 100:02d}"


def next_month(month: Month) -> Month:
    return (month[0] + 1, 1) if month[1] == 12 else (month[0], month[1] + 1)


@dataclass
class MeetingMove:
    """One meeting: the rate the market expects before and after it, and the move between them."""

    decision_date: str
    rate_before: float
    rate_after: float
    move_bp: float
    priced: float  # move_bp / 25: the share of a quarter-point move that is priced (signed)
    label: str  # the priced move in words: see `move_label`
    contracts: list[str] = field(default_factory=list)  # the contract months this row was solved from


@dataclass
class FedPath:
    as_of: str = ""  # which session the contract prices are from ("live", "Fri 12-04 close", mixed)
    rate_now: float | None = None  # the rate the contracts imply for today
    meetings: list[MeetingMove] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    method: str = METHOD

    def payload(self) -> dict[str, Any]:
        return asdict(self)


def move_label(move_bp: float) -> str:
    """The priced move in words. Under a 2% share nothing is called priced."""
    share = abs(move_bp) / STEP_BP
    word = "hike" if move_bp > 0 else "cut"
    if share < 0.02:
        return "no move priced"
    if share <= 1.0:
        return f"{word} 25bp: {share * 100:.0f}%"
    full = int(share)
    rest = share - full
    if rest < 0.02:
        return f"{word} {full * 25}bp priced"
    return f"{word} {full * 25}bp priced; {(full + 1) * 25}bp: {rest * 100:.0f}%"


def solve(
    averages: dict[Month, float], meeting_days: dict[Month, int], months: list[Month],
) -> tuple[dict[Month, float], dict[Month, float], dict[Month, set[Month]]]:
    """(rate at the start of each month, rate at its end, the contract months each month's two rates
    rest on) for the months that can be determined.

    `averages` is each month's implied average rate (a missing month is simply unknown);
    `meeting_days` gives the decision day of a month that has a meeting. Pure."""
    start: dict[Month, float] = {}
    end: dict[Month, float] = {}
    start_from: dict[Month, set[Month]] = {}
    end_from: dict[Month, set[Month]] = {}
    for m in months:
        if m not in meeting_days and m in averages:
            start[m] = end[m] = averages[m]
            start_from[m] = end_from[m] = {m}
    changed = True
    while changed:
        changed = False
        for i, m in enumerate(months):
            # a rate carries across the month boundary, both ways
            if i + 1 < len(months):
                nxt = months[i + 1]
                if m in end and nxt not in start:
                    start[nxt], start_from[nxt], changed = end[m], end_from[m], True
                if nxt in start and m not in end:
                    end[m], end_from[m], changed = start[nxt], start_from[nxt], True
            if m not in meeting_days or m not in averages:
                continue
            days = calendar.monthrange(*m)[1]
            before = meeting_days[m]  # the days through the decision day, at the old rate
            after = days - before
            if m in start and m not in end and after >= MIN_DAYS:
                end[m] = (days * averages[m] - before * start[m]) / after
                end_from[m], changed = start_from[m] | {m}, True
            elif m in end and m not in start and before >= MIN_DAYS:
                start[m] = (days * averages[m] - after * end[m]) / before
                start_from[m], changed = end_from[m] | {m}, True
    basis = {m: start_from[m] | end_from[m] for m in months if m in start_from and m in end_from}
    return start, end, basis


def months_needed(meetings: list[date], today: date, count: int) -> list[Month]:
    """The contract months that decide the next `count` meetings: from the current month through
    the first month with no meeting after the last of them (the closing anchor), capped."""
    ahead = sorted(d for d in meetings if d >= today)[:count]
    if not ahead:
        return []
    with_meeting = {(d.year, d.month) for d in meetings}
    last = (ahead[-1].year, ahead[-1].month)
    months: list[Month] = []
    m: Month = (today.year, today.month)
    while len(months) < MAX_MONTHS:
        months.append(m)
        if m > last and m not in with_meeting:
            break
        m = next_month(m)
    return months


def build_path(
    prices: dict[Month, float], meetings: list[date], today: date, *, count: int = 3,
) -> FedPath:
    """The path for the next `count` meetings from contract prices by month (pure).

    `meetings` are decision dates, any order, past ones included. A meeting whose month cannot be
    solved from the contracts given is named in the notes and left out."""
    ahead = sorted(d for d in meetings if d >= today)[:count]
    path = FedPath()
    if not ahead:
        path.notes.append("no upcoming FOMC meeting is on the calendar")
        return path
    months = months_needed(meetings, today, count)
    meeting_days = {(d.year, d.month): d.day for d in meetings if d >= date(today.year, today.month, 1)}
    averages = {mo: 100.0 - prices[mo] for mo in months if mo in prices}
    missing = [month_label(mo) for mo in months if mo not in prices]
    if missing:
        path.notes.append(f"no usable price for the {', '.join(missing)} contract(s)")
    start, end, basis = solve(averages, meeting_days, months)
    this_month = (today.year, today.month)
    decided = this_month in meeting_days and today.day > meeting_days[this_month]
    now = end.get(this_month) if decided else start.get(this_month)
    path.rate_now = round(now, 3) if now is not None else None
    for d in ahead:
        mo = (d.year, d.month)
        if mo not in start or mo not in end:
            path.notes.append(f"the {d:%b %d} meeting cannot be solved from the contracts on the feed")
            continue
        move = (end[mo] - start[mo]) * 100.0
        used = [month_label(x) for x in sorted(basis[mo])]
        path.meetings.append(MeetingMove(
            decision_date=d.isoformat(), rate_before=round(start[mo], 3), rate_after=round(end[mo], 3),
            move_bp=round(move, 1), priced=round(move / STEP_BP, 3), label=move_label(move), contracts=used,
        ))
    return path


def path_scalars(path: FedPath) -> dict[str, float]:
    """Tile-ready scalars for the next meeting: the priced move in bp and its share of a quarter
    point (signed: a cut is negative), plus the rate the contracts imply now."""
    out: dict[str, float] = {}
    if path.rate_now is not None:
        out["fed_rate_now"] = path.rate_now
    if path.meetings:
        out["fed_next_move_bp"] = path.meetings[0].move_bp
        out["fed_next_priced"] = path.meetings[0].priced
    return out


def fed_path(count: int = 3, *, today: date | None = None) -> FedPath:
    """The path from live contract prices and the Fed's own meeting calendar. Never raises: a source
    that fails, a stale contract or an unsolvable month is a note on the result."""
    from harness.errors import ProviderError
    from harness.finance import global_fixture
    from harness.finance.calendar import fomc_decision_dates
    from harness.finance.providers.global_provider import NO_PRINT_LABEL, fetch_global_quotes

    sample = global_fixture.load()
    if sample is not None:  # a pack's made-up path for its own moment
        return global_fixture.fed_path(sample)
    if clock.pinned() is not None:
        return FedPath(notes=["the fed path is a live read and is not shown under a pinned clock"])
    today = today or clock.today()
    try:
        meetings = fomc_decision_dates()
    except ProviderError as exc:
        return FedPath(notes=[f"fed path unavailable: {exc}"])
    months = months_needed(meetings, today, count)
    if not months:
        return FedPath(notes=["fed path: no upcoming FOMC meeting is on the calendar"])
    symbols = {contract_symbol(mo): mo for mo in months}
    try:
        quotes = fetch_global_quotes(list(symbols))
    except ProviderError as exc:
        return FedPath(notes=[f"fed path unavailable: {exc}"])
    prices: dict[Month, float] = {}
    labels: list[str] = []
    skipped: list[str] = []
    for sym, mo in symbols.items():
        q = quotes.get(sym)
        if q is None or q.price is None:
            continue
        if q.session_label == NO_PRINT_LABEL:  # the reopen guard: a settle that has not traded yet
            skipped.append(month_label(mo))
            continue
        prices[mo] = float(q.price)
        if q.session_label and q.session_label not in labels:
            labels.append(q.session_label)
    path = build_path(prices, meetings, today, count=count)
    path.as_of = " / ".join(labels)
    if skipped:
        path.notes.append(f"of those, {', '.join(skipped)} has not printed since the evening reopen")
    return path
