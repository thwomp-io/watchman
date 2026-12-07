"""The projections bank's upkeep: which entries a company's own results have overtaken.

An entry is OVERTAKEN when the company filed an earnings release after the entry's `as_of`. Age
alone is a weak signal: an entry written the day after a print is good for a quarter, one written
the day before is out of date tomorrow.

It also keeps each name's last year of daily closes in summary (`BankRanges`): the true 52-week
closing range with its dates, the strongest support shelf, and any split. Those are the mechanical
fields an entry used to carry by hand; the projections verb computes with them.

Two halves, kept apart so a dashboard never waits on a network:
- `refresh` asks EDGAR for each banked name's newest results filing and stores it in a state file
  (`BankFilings`). The standing pulse and `hn finance bank check` run it.
- `overtaken_fields` and `build_queue` compare that stored filing with the entry's `as_of`. They
  read the state only, so an entry re-anchored after its print stops being overtaken with no
  refetch.

What counts as a results filing:
- A US filer: the newest 8-K (or 8-K/A) carrying item 2.02, results of operations.
- A foreign filer has no item codes. Its results 6-K is recognized by its report date: a 6-K that
  reports on a fiscal quarter end (the fiscal year end comes from its annual report) and was filed
  at least a week after that date. Several 6-Ks can report on one quarter (the release, then the
  full statements); the earliest is the print. A foreign filer whose 6-Ks never state a period is
  UNCHECKED, with the reason, and is never shown as fresh.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any, ClassVar

from pydantic import BaseModel, Field

from harness import clock
from harness.cache import StateFile
from harness.errors import ProviderError
from harness.finance.models import Bar
from harness.finance.projections import ProjectionParams

CHECK_TTL_HOURS = 4.0  # a name is asked about at most this often
_ANNUAL_FORMS = ("20-F", "40-F", "10-K")
_QUARTER_SLACK_DAYS = 7  # a 52/53-week fiscal quarter ends within a week of the month end
# Results are filed at least this long after the quarter they report. Shorter is something else on
# a quarter-end date: a monthly revenue 6-K for the quarter's last month lands about a week in.
_MIN_REPORT_LAG_DAYS = 12
# A foreign filer reports at least twice a year. A newest quarter-end 6-K older than this means its
# later ones stopped stating a period (one filer's newest was five years old), not that it is fresh.
_FOREIGN_MAX_AGE_DAYS = 200

Fetch = Callable[[str], list[dict[str, str]]]


class ResultsFiling(BaseModel):
    """A company's newest earnings release on EDGAR."""

    form: str
    filed: str  # ISO date
    accession: str
    basis: str  # how it was recognized, shown beside the claim


class FilerCheck(BaseModel):
    """What the last look at one symbol found."""

    checked: str = ""  # ISO datetime (UTC) of the look
    results: ResultsFiling | None = None
    unchecked: str = ""  # why no results filing could be identified; blank when one was
    announced: str = ""  # the accession the pulse last raised a flag for


class Split(BaseModel):
    ex_date: str  # ISO date
    ratio: float  # new shares per old share: 25.0 for a 25-for-1


class PriceRange(BaseModel):
    """A name's last year of split-adjusted daily closes, in summary."""

    fetched: str = ""  # ISO datetime (UTC)
    low: float = 0.0
    low_date: str = ""
    high: float = 0.0
    high_date: str = ""
    last_close: float = 0.0
    through: str = ""  # the newest bar's date
    sessions: int = 0
    shelf: float | None = None  # the support level with the most touches in the window
    shelf_touches: int = 0
    splits: list[Split] = Field(default_factory=list)  # every split in the window

    def to_range(self) -> dict[str, Any]:
        return self.model_dump(include={"low", "low_date", "high", "high_date", "through", "sessions",
                                        "shelf", "shelf_touches"})


class BankRanges(StateFile):
    """Each banked symbol's 52-week closing range and splits, as last fetched."""

    filename: ClassVar[str] = "bank-ranges.json"

    names: dict[str, PriceRange] = Field(default_factory=dict)


RANGE_TTL_HOURS = 20.0  # daily closes change once a day
RANGE_WINDOW_DAYS = 365


def summarize_bars(bars: Sequence[Bar], now: _dt.datetime) -> PriceRange | None:
    """The range summary of a year of daily bars (oldest first), or None with no bars. Pure."""
    from harness.finance.levels import support_levels

    if not bars:
        return None
    lo = min(bars, key=lambda b: b.c)
    hi = max(bars, key=lambda b: b.c)
    # every cluster, not the few nearest the last close: the shelf is the one touched most often,
    # the most recently touched of those on a tie
    levels = support_levels(list(bars), max_levels=len(bars))
    shelf = max(levels, key=lambda lv: (lv.touches, lv.last_touch), default=None)
    return PriceRange(
        fetched=now.isoformat(), low=lo.c, low_date=lo.t[:10], high=hi.c, high_date=hi.t[:10],
        last_close=bars[-1].c, through=bars[-1].t[:10], sessions=len(bars),
        shelf=shelf.level if shelf else None, shelf_touches=shelf.touches if shelf else 0,
    )


def refresh_ranges(
    state: BankRanges, symbols: Iterable[str], *,
    bars_for: Callable[[str, str], Sequence[Bar]],
    splits_for: Callable[[list[str], str], Mapping[str, Sequence[tuple[str, float]]]],
    now: _dt.datetime | None = None, ttl_hours: float = RANGE_TTL_HOURS, limit: int | None = None,
) -> dict[str, int]:
    """Fetch a year of daily closes for every symbol that is due, oldest fetch first, at most
    `limit`, and the splits of all of those in one request. A symbol with no bars (not on the feed)
    is left out and stays due. Returns counts: `checked`, `failed`, `waiting`."""
    now = now or clock.now(_dt.UTC)
    wanted = sorted({s.upper() for s in symbols})

    def is_due(sym: str) -> bool:
        have = state.names.get(sym)
        return _due(FilerCheck(checked=have.fetched) if have else None, now, ttl_hours)

    due = sorted((s for s in wanted if is_due(s)),
                 key=lambda s: (state.names[s].fetched if s in state.names else "", s))
    todo = due if limit is None else due[:limit]
    start = (now.date() - _dt.timedelta(days=RANGE_WINDOW_DAYS)).isoformat()
    checked = failed = 0
    done: list[str] = []
    for sym in todo:
        try:
            summary = summarize_bars(bars_for(sym, start), now)
        except ProviderError:
            summary = None
        if summary is None:
            failed += 1
            continue
        state.names[sym] = summary
        done.append(sym)
        checked += 1
    if done:
        try:
            found = splits_for(done, start)
        except ProviderError:
            found = {}
        for sym in done:
            state.names[sym].splits = [Split(ex_date=d, ratio=r) for d, r in found.get(sym, [])]
    return {"checked": checked, "failed": failed, "waiting": len(due) - len(todo)}


def held_symbols(holdings: Iterable[Any]) -> list[str]:
    """The symbols that count as held everywhere in the bank: a holding with a cost on record. A
    zero-share leftover has none."""
    return [h.symbol.upper() for h in holdings if getattr(h, "avg_cost", 0)]


class BankFilings(StateFile):
    """Each banked symbol's newest results filing, as last fetched."""

    filename: ClassVar[str] = "bank-filings.json"

    names: dict[str, FilerCheck] = Field(default_factory=dict)


def _date(s: str) -> _dt.date | None:
    try:
        return _dt.date.fromisoformat(s[:10])
    except ValueError:
        return None


def _quarter_ends(fiscal_year_end: _dt.date, year: int) -> list[_dt.date]:
    """The four fiscal quarter-end dates falling in `year`, as month ends, for a fiscal year that
    ends in `fiscal_year_end`'s month."""
    out = []
    for k in range(4):
        month = (fiscal_year_end.month - 1 + 3 * k) % 12 + 1
        first_of_next = _dt.date(year + (month == 12), month % 12 + 1, 1)
        out.append(first_of_next - _dt.timedelta(days=1))
    return out


def _is_quarter_end(d: _dt.date, fiscal_year_end: _dt.date) -> bool:
    candidates = [q for y in (d.year - 1, d.year, d.year + 1) for q in _quarter_ends(fiscal_year_end, y)]
    return any(abs((d - q).days) <= _QUARTER_SLACK_DAYS for q in candidates)


def latest_results(
    rows: Sequence[Mapping[str, str]], today: _dt.date | None = None,
) -> tuple[ResultsFiling | None, str]:
    """The newest results filing among `rows` (newest first), or None and the reason. Pure."""
    today = today or clock.today()
    if not rows:
        return None, "the filer has no recent filings on EDGAR"
    forms = {r["form"] for r in rows}
    if forms & {"8-K", "8-K/A"}:
        for r in rows:
            if r["form"] in ("8-K", "8-K/A") and "2.02" in r.get("items", ""):
                return ResultsFiling(form=r["form"], filed=r["filed"], accession=r["accession"],
                                     basis="8-K item 2.02"), ""
        return None, "no 8-K with item 2.02 among the filer's recent filings"
    if "6-K" not in forms:
        return None, "the filer files neither 8-Ks nor 6-Ks"
    annual = next((d for r in rows if r["form"] in _ANNUAL_FORMS and (d := _date(r.get("report_date", "")))),
                  None)
    fiscal_year_end = annual or _dt.date(2000, 12, 31)  # no annual report in view: calendar quarters
    by_period: dict[_dt.date, Mapping[str, str]] = {}
    for r in rows:  # newest first, so the last one kept per period is the earliest filed
        if r["form"] != "6-K":
            continue
        period, filed = _date(r.get("report_date", "")), _date(r["filed"])
        if period is None or filed is None or (filed - period).days < _MIN_REPORT_LAG_DAYS:
            continue
        if _is_quarter_end(period, fiscal_year_end):
            by_period[period] = r
    if not by_period:
        return None, ("a foreign filer whose 6-Ks state no fiscal quarter end; its results are not "
                      "identifiable")
    period = max(by_period)
    r = by_period[period]
    if (today - _dt.date.fromisoformat(r["filed"])).days > _FOREIGN_MAX_AGE_DAYS:
        return None, (f"a foreign filer whose newest 6-K stating a fiscal quarter end was filed "
                      f"{r['filed']}; its later results are not identifiable")
    return ResultsFiling(form="6-K", filed=r["filed"], accession=r["accession"],
                         basis=f"6-K reporting on the quarter ended {period.isoformat()}"), ""


def _due(check: FilerCheck | None, now: _dt.datetime, ttl_hours: float) -> bool:
    if check is None or not check.checked:
        return True
    try:
        age = now - _dt.datetime.fromisoformat(check.checked)
    except ValueError:
        return True
    return age > _dt.timedelta(hours=ttl_hours)


def refresh(
    state: BankFilings, symbols: Iterable[str], *, cik_for: Callable[[str], str | None], fetch: Fetch,
    now: _dt.datetime | None = None, ttl_hours: float = CHECK_TTL_HOURS, limit: int | None = None,
) -> dict[str, int]:
    """Look up every symbol that is due (never looked at, or last looked at over `ttl_hours` ago),
    oldest look first, at most `limit` of them. A failed fetch keeps what was known and leaves the
    symbol due. Returns counts: `checked`, `failed`, `waiting` (due but past the limit)."""
    now = now or clock.now(_dt.UTC)
    wanted = sorted({s.upper() for s in symbols})
    due = sorted((s for s in wanted if _due(state.names.get(s), now, ttl_hours)),
                 key=lambda s: (state.names[s].checked if s in state.names else "", s))
    todo = due if limit is None else due[:limit]
    checked = failed = 0
    for sym in todo:
        prior = state.names.get(sym) or FilerCheck()
        cik = cik_for(sym)
        if cik is None:
            state.names[sym] = prior.model_copy(update={
                "checked": now.isoformat(), "results": None,
                "unchecked": "no SEC filer id for this symbol"})
            checked += 1
            continue
        try:
            results, why = latest_results(fetch(cik), now.date())
        except ProviderError:
            failed += 1
            continue
        state.names[sym] = prior.model_copy(update={
            "checked": now.isoformat(), "results": results, "unchecked": why})
        checked += 1
    return {"checked": checked, "failed": failed, "waiting": len(due) - len(todo)}


def overtaken_fields(as_of: _dt.date, check: FilerCheck | None) -> dict[str, Any]:
    """The contract fields for one entry: `overtaken` is true, false, or None when it could not be
    decided, in which case `overtaken_unchecked` says why. `print_check` is the same in one word:
    overtaken, current, unchecked (looked up, not decidable) or pending (not looked up yet). Pure."""
    if check is None or not check.checked:
        return {"overtaken": None, "overtaken_by": None, "print_check": "pending",
                "overtaken_unchecked": "not looked up yet (the pulse does it, or `hn finance bank check`)"}
    if check.results is None:
        return {"overtaken": None, "overtaken_by": None, "print_check": "unchecked",
                "overtaken_unchecked": check.unchecked}
    filed = _date(check.results.filed)
    hit = filed is not None and filed > as_of
    return {"overtaken": hit, "overtaken_by": check.results.model_dump() if hit else None,
            "print_check": "overtaken" if hit else "current", "overtaken_unchecked": ""}


def build_queue(
    params: Sequence[ProjectionParams], state: BankFilings, held: Iterable[str],
) -> dict[str, Any]:
    """The refresh queue: every overtaken entry, oldest filing first, and the entries that could
    not be checked. Pure."""
    held_set = {s.upper() for s in held}
    rows: list[dict[str, Any]] = []
    unchecked: list[dict[str, str]] = []
    for p in params:
        f = overtaken_fields(p.as_of, state.names.get(p.symbol))
        if f["overtaken"] is None:
            unchecked.append({"symbol": p.symbol, "reason": f["overtaken_unchecked"]})
        elif f["overtaken"]:
            by = f["overtaken_by"]
            rows.append({
                "symbol": p.symbol, "held": p.symbol in held_set, "as_of": p.as_of.isoformat(),
                "filed": by["filed"], "form": by["form"], "accession": by["accession"],
                "basis": by["basis"], "research_dir": p.provenance.rsplit("/", 1)[0],
            })
    rows.sort(key=lambda r: (r["filed"], r["symbol"]))
    return {"queue": rows, "unchecked": unchecked,
            "summary": {"banked": len(params), "overtaken": len(rows), "unchecked": len(unchecked),
                        "held_overtaken": sum(1 for r in rows if r["held"])}}


def newly_overtaken(
    params: Sequence[ProjectionParams], state: BankFilings, *, mark: bool = True,
) -> list[tuple[ProjectionParams, ResultsFiling]]:
    """Entries overtaken by a filing the pulse has not announced yet. A symbol's first look sets
    the baseline without announcing: a bank that has never been checked would otherwise raise one
    flag per backlogged name."""
    out: list[tuple[ProjectionParams, ResultsFiling]] = []
    for p in params:
        check = state.names.get(p.symbol)
        if check is None or check.results is None:
            continue
        first_look = check.announced == ""
        accession = check.results.accession
        if check.announced == accession:
            continue
        if not first_look and overtaken_fields(p.as_of, check)["overtaken"]:
            out.append((p, check.results))
        if mark:
            check.announced = accession
    return out


def check_bank(
    params: Sequence[ProjectionParams], *, force: bool = False, limit: int | None = None,
    only: Iterable[str] | None = None,
) -> tuple[BankFilings, dict[str, int]]:
    """Refresh the stored filings for the bank's symbols from EDGAR and save. `only` narrows it to
    some symbols; `force` ignores the freshness window."""
    from harness.finance.cik_resolver import CikResolver
    from harness.finance.providers.news_provider import fetch_filing_rows

    symbols = {p.symbol for p in params}
    if only is not None:
        symbols &= {s.upper() for s in only}
    state = BankFilings.load()
    counts = refresh(state, symbols, cik_for=CikResolver().cik_for, fetch=fetch_filing_rows,
                     ttl_hours=0.0 if force else CHECK_TTL_HOURS, limit=limit)
    if counts["checked"]:
        state.save()
    return state, counts


def check_ranges(
    params: Sequence[ProjectionParams], svc: Any, *, force: bool = False, limit: int | None = None,
    only: Iterable[str] | None = None,
) -> tuple[BankRanges, dict[str, int]]:
    """Refresh the stored 52-week ranges and splits from the market-data provider and save."""
    symbols = {p.symbol for p in params}
    if only is not None:
        symbols &= {s.upper() for s in only}
    state = BankRanges.load()
    provider = svc._provider()  # noqa: SLF001 — the service's one provider seam
    counts = refresh_ranges(
        state, symbols, bars_for=lambda sym, start: svc.history(sym, start=start),
        splits_for=provider.get_splits_many, ttl_hours=0.0 if force else RANGE_TTL_HOURS, limit=limit)
    if counts["checked"]:
        state.save()
    return state, counts
