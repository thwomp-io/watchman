"""The conditions board: the measured lines a plan watches, each scored on completed closes.

A plan names things like "credit closes under this line for two weeks" or "the 30-year yield ends a
day above 5". Checked by hand they get missed, and a line written as a level hides when it was
crossed. Here each one is declared in config and one verb evaluates them all: the value, the line,
met or not, the distance, how many closes in a row, and the date the answer last changed.

Config: `finance.global_settings.conditions` in `harness.yaml`, a list of:

    - id: credit                  # required, unique
      label: "High-yield credit against Treasuries"   # optional
      series: HYG/IEF             # see below
      close: weekly               # daily (default) | weekly
      when: below                 # below | above (strict)
      line: 0.80                  # a number, or
      mark: 2026-06-30            #   the series' own close on that date
      streak: 2                   # closes in a row needed (default 1)
      note: "..."                 # optional, shown as written

    - id: plan-review             # a row marked by hand: the verb only displays it
      label: "The quarterly plan review is done"
      marked: {met: true, source: "plan review", date: 2026-08-18}

Series:

    SPY             a symbol's daily close (the market-data provider, or a pack's fixture closes)
    HYG/IEF         the ratio of two symbols' closes, on the days both closed
    curve:30y       a Treasury par yield in percent (the curve's tenor keys: 3m, 2y, 5y, 10y, 30y…)
    curve:2s10s     a curve spread in basis points
    global:BZ=F     a daily close from the global read's source (a dated futures contract, an index)

Only completed sessions count: while the market is open, today has no close. A weekly condition is
scored on each week's last session, and only once that session has closed; until then it shows the
last completed week's answer and the week so far beside it.

Nothing here recommends or acts. A row whose series cannot be read says so and the rest still print.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from harness import clock
from harness.finance.providers.base import ProviderError

LOOKBACK_DAYS = 400  # history gathered per series: enough to date most flips
CLOSES = ("daily", "weekly")
WHEN = ("below", "above")

Points = list[tuple[date, float]]


class ConditionsError(ValueError):
    """A condition entry that cannot be read as written."""


@dataclass(frozen=True)
class Marked:
    met: bool
    source: str
    date: str


@dataclass(frozen=True)
class Condition:
    id: str
    label: str
    series: str = ""
    close: str = "daily"
    when: str = "below"
    line: float | None = None
    mark: date | None = None
    streak: int = 1
    note: str = ""
    marked: Marked | None = None


@dataclass
class Result:
    id: str
    label: str
    kind: str  # "measured" | "marked"
    series: str = ""
    close: str = ""
    when: str = ""
    line: float | None = None
    line_source: str = ""  # "fixed" | "its close on 2026-06-30"
    value: float | None = None
    value_date: str = ""  # the close the answer is scored on
    met: bool | None = None  # None = could not be scored
    distance: float | None = None  # value minus line
    distance_pct: float | None = None
    streak: int = 0  # closes in a row on the met side, ending at value_date
    streak_needed: int = 1
    last_flip: str = ""  # the close at which the answer became what it is ("" = not in the history)
    history_from: str = ""  # the first close the history holds
    so_far: float | None = None  # weekly only: the latest close of a week not yet finished
    so_far_date: str = ""
    source: str = ""  # marked rows: who says so
    marked_date: str = ""
    note: str = ""
    problem: str = ""  # why a row could not be scored


# ————— config —————


def _one(raw: object, index: int) -> Condition:
    if not isinstance(raw, dict) or not str(raw.get("id") or "").strip():
        raise ConditionsError(f"conditions[{index}]: each entry needs an id")
    cid = str(raw["id"]).strip()
    label = str(raw.get("label") or "").strip()
    note = str(raw.get("note") or "").strip()
    if raw.get("marked") is not None:
        m = raw["marked"]
        if not isinstance(m, dict) or not isinstance(m.get("met"), bool) or not m.get("source"):
            raise ConditionsError(f"{cid}: marked needs met (true/false) and a source")
        marked = Marked(bool(m["met"]), str(m["source"]), str(m.get("date") or ""))
        return Condition(id=cid, label=label or cid, note=note, marked=marked)
    series = str(raw.get("series") or "").strip()
    if not series:
        raise ConditionsError(f"{cid}: needs a series, or marked for a row set by hand")
    close = str(raw.get("close") or "daily").strip().lower()
    when = str(raw.get("when") or "").strip().lower()
    if close not in CLOSES:
        raise ConditionsError(f"{cid}: close is {' or '.join(CLOSES)}, not {close!r}")
    if when not in WHEN:
        raise ConditionsError(f"{cid}: when is {' or '.join(WHEN)}, not {when!r}")
    line, mark = raw.get("line"), raw.get("mark")
    if (line is None) == (mark is None):
        raise ConditionsError(f"{cid}: give exactly one of line (a number) or mark (a date)")
    try:
        streak = int(raw["streak"]) if raw.get("streak") is not None else 1
        line_value = None if line is None else float(line)
        mark_date = mark if isinstance(mark, date) or mark is None else date.fromisoformat(str(mark))
    except (TypeError, ValueError) as exc:
        raise ConditionsError(f"{cid}: {exc}") from exc
    if streak < 1:
        raise ConditionsError(f"{cid}: streak is 1 or more")
    side = "under" if when == "below" else "over"
    target = f"{line_value:g}" if line_value is not None else f"its {mark_date} close"
    default = f"{series} closes {side} {target}"
    return Condition(id=cid, label=label or default, series=series, close=close, when=when,
                     line=line_value, mark=mark_date, streak=streak, note=note)


def conditions_from_config(raw: object) -> list[Condition]:
    """The configured conditions, in the order written. Nothing configured is an empty list."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConditionsError("conditions must be a list")
    out = [_one(item, i) for i, item in enumerate(raw)]
    ids = [c.id for c in out]
    twice = sorted({i for i in ids if ids.count(i) > 1})
    if twice:
        raise ConditionsError(f"condition ids used twice: {', '.join(twice)}")
    return out


# ————— scoring (pure) —————


def week_end(day: date) -> date:
    """The Friday of `day`'s week."""
    return day + timedelta(days=4 - day.weekday())


def weekly_points(points: Points, as_of: date) -> tuple[Points, tuple[date, float] | None]:
    """(each finished week's last close, the latest close of an unfinished week or None). A week is
    finished once its Friday has closed: `as_of` is past that Friday, or is that Friday and the
    Friday's close is in the points. A week cut short by a Friday holiday finishes on the Saturday."""
    by_week: dict[date, tuple[date, float]] = {}
    for day, value in points:
        by_week[week_end(day)] = (day, value)  # ascending input: the last write is the week's last close
    done: Points = []
    open_week: tuple[date, float] | None = None
    for friday in sorted(by_week):
        day, value = by_week[friday]
        if as_of > friday or (as_of == friday and day == friday):
            done.append((day, value))
        else:
            open_week = (day, value)
    return done, open_week


def score(cond: Condition, points: Points, as_of: date) -> Result:
    """One measured condition against its series' closes (ascending), counting closes through `as_of`."""
    res = Result(id=cond.id, label=cond.label, kind="measured", series=cond.series, close=cond.close,
                 when=cond.when, streak_needed=cond.streak, note=cond.note)
    points = [(d, v) for d, v in points if d <= as_of]
    if not points:
        res.problem = "no closes for this series"
        return res
    if cond.mark is not None:
        at = [v for d, v in points if d == cond.mark]
        if not at:
            res.problem = f"no close on {cond.mark} to take the line from"
            return res
        res.line, res.line_source = at[0], f"its close on {cond.mark}"
    else:
        res.line, res.line_source = cond.line, "fixed"
    assert res.line is not None
    if cond.close == "weekly":
        points, open_week = weekly_points(points, as_of)
        if open_week is not None:
            res.so_far_date, res.so_far = open_week[0].isoformat(), open_week[1]
        if not points:
            res.problem = "no finished week in the history yet"
            return res
    res.history_from = points[0][0].isoformat()
    line = res.line
    side = [(v < line) if cond.when == "below" else (v > line) for _, v in points]
    # the answer at each close: the last `streak` closes all on the met side
    answers = [i + 1 >= cond.streak and all(side[i + 1 - cond.streak:i + 1]) for i in range(len(side))]
    day, value = points[-1]
    res.value, res.value_date, res.met = value, day.isoformat(), answers[-1]
    res.distance = round(value - line, 6)
    res.distance_pct = round((value / line - 1) * 100, 2) if line else None
    run = 0
    for on_side in reversed(side):
        if not on_side:
            break
        run += 1
    res.streak = run
    flip = len(answers) - 1
    while flip > 0 and answers[flip - 1] == answers[-1]:
        flip -= 1
    res.last_flip = points[flip][0].isoformat() if flip > 0 else ""
    return res


def marked_result(cond: Condition) -> Result:
    assert cond.marked is not None
    return Result(id=cond.id, label=cond.label, kind="marked", met=cond.marked.met,
                  source=cond.marked.source, marked_date=cond.marked.date, note=cond.note)


# ————— gathering the closes —————


def series_symbols(series: str) -> list[str]:
    """The market-data symbols a series needs ([] for a curve or global series)."""
    if ":" in series:
        return []
    return [part.strip().upper() for part in series.split("/") if part.strip()]


def ratio(a: Points, b: Points) -> Points:
    """a over b on the days both closed."""
    other = dict(b)
    return [(d, v / other[d]) for d, v in a if d in other and other[d]]


@dataclass
class Sources:
    """Where closes come from. Each is a function so tests and packs can swap one."""

    symbol: Callable[[str, date, date], Points]
    curve: Callable[[], dict[date, dict[str, float]]]
    global_series: Callable[[str, date, date], Points]
    _symbols: dict[str, Points] = field(default_factory=dict)
    _curve: dict[date, dict[str, float]] | None = None

    def closes(self, series: str, start: date, end: date) -> Points:
        kind, _, name = series.partition(":")
        if not name:  # a symbol or a ratio of two
            parts = series_symbols(series)
            if len(parts) not in (1, 2):
                raise ConditionsError(f"series {series!r}: one symbol, or two as A/B")
            got = []
            for sym in parts:
                if sym not in self._symbols:
                    self._symbols[sym] = self.symbol(sym, start, end)
                got.append(self._symbols[sym])
            return got[0] if len(got) == 1 else ratio(got[0], got[1])
        kind = kind.strip().lower()
        name = name.strip()
        if kind == "curve":
            if self._curve is None:
                self._curve = self.curve()
            return curve_points(self._curve, name)
        if kind in ("global", "future"):
            return self.global_series(name, start, end)
        raise ConditionsError(f"series {series!r}: unknown kind {kind!r} (curve, global)")


def curve_points(days: dict[date, dict[str, float]], name: str) -> Points:
    """A tenor's yield in percent per day, or a named spread (2s10s) in basis points."""
    from harness.finance.providers.treasury_provider import SPREADS

    key = name.lower()
    spread = next(((long, short) for label, long, short in SPREADS if label == key), None)
    out: Points = []
    for day in sorted(days):
        rates = days[day]
        if spread is not None:
            if spread[0] in rates and spread[1] in rates:
                out.append((day, round((rates[spread[0]] - rates[spread[1]]) * 100, 2)))
        elif key in rates:
            out.append((day, rates[key]))
    if not out:
        raise ConditionsError(f"curve:{name}: no such tenor or spread in the curve")
    return out


def live_sources(svc: Any) -> Sources:
    """Closes from the service's market-data provider (a pack's fixture closes under a pack), the
    Treasury curve and the global read's source. Under a pinned clock the two live ones are not
    asked: the curve and a global series answer for the real present."""

    def symbol(sym: str, start: date, end: date) -> Points:
        bars = svc.history(sym, start=start.isoformat(), end=end.isoformat())
        points = [(date.fromisoformat(b.t[:10]), float(b.c)) for b in bars]
        return [(d, c) for d, c in points if d <= end]

    def curve() -> dict[date, dict[str, float]]:
        if clock.pinned() is not None:
            raise ProviderError("the Treasury curve is a live read and is not asked under a pinned clock")
        from harness.finance.providers.treasury_provider import fetch_curve_days

        return {c.day: c.rates for c in fetch_curve_days()}

    def global_series(sym: str, start: date, end: date) -> Points:
        if clock.pinned() is not None:
            raise ProviderError("a global series is a live read and is not asked under a pinned clock")
        from harness.finance.providers.global_provider import fetch_daily_history

        hist = fetch_daily_history([sym], start=start, end=end).get(sym)
        if hist is None:
            raise ProviderError(f"no daily history for {sym}")
        return [(d, c) for d, c, _ in hist.bars if c is not None and d <= end]

    return Sources(symbol=symbol, curve=curve, global_series=global_series)


def last_completed_session(now: datetime | None = None) -> date:
    """The latest session whose close has printed: today once the market has closed, the trading
    day before while it is open or not yet open."""
    from harness.finance.exchange_calendar import prev_trading_day
    from harness.finance.sessions import us_session

    state, session = us_session(now)
    return prev_trading_day(session) if state == "live" else session


def evaluate(conditions: list[Condition], sources: Sources, as_of: date) -> list[Result]:
    """Every condition scored through `as_of`. A series that cannot be read marks its row and the
    others still score."""
    start = as_of - timedelta(days=LOOKBACK_DAYS)
    out = []
    for cond in conditions:
        if cond.marked is not None:
            out.append(marked_result(cond))
            continue
        try:
            points = sources.closes(cond.series, start, as_of)
            out.append(score(cond, sorted(points), as_of))
        except (ProviderError, ConditionsError) as exc:
            out.append(Result(id=cond.id, label=cond.label, kind="measured", series=cond.series,
                              close=cond.close, when=cond.when, streak_needed=cond.streak,
                              note=cond.note, problem=str(exc)))
    return out


def _num(v: float) -> str:
    return f"{v:,.4g}"


def display_row(r: Result) -> dict[str, str]:
    """One result as plain cells, for a table: the same reading the terminal prints."""
    state = "?" if r.met is None else "MET" if r.met else "no"
    row = {"state": state, "condition": r.label, "value": "—", "line": "—", "distance": "—",
           "run": "—", "since": ""}
    if r.kind == "marked":
        row["since"] = "marked: " + " · ".join(x for x in (r.source, r.marked_date) if x)
    elif r.problem:
        row["since"] = r.problem
    elif r.value is not None and r.line is not None and r.distance is not None:
        row["value"] = f"{_num(r.value)} ({r.close} {r.value_date[5:]})"
        row["line"] = ("< " if r.when == "below" else "> ") + _num(r.line)
        # in words, not a signed number: a table colors a signed cell as a gain or a loss, and
        # being over a line is neither
        where = "over" if r.distance > 0 else "under" if r.distance < 0 else "on the line"
        row["distance"] = (f"{_num(abs(r.distance))} {where}" if r.distance else where) + (
            f" ({abs(r.distance_pct):.2f}%)" if r.distance_pct is not None else "")
        row["run"] = f"{r.streak} of {r.streak_needed}" if r.streak_needed > 1 else str(r.streak)
        row["since"] = r.last_flip or f"before {r.history_from}"
        if r.so_far is not None:
            row["since"] += f" · week so far {_num(r.so_far)}"
    return row


def payload(results: list[Result], as_of: date) -> dict[str, Any]:
    measured = [r for r in results if r.kind == "measured"]
    return {
        "as_of": as_of.isoformat(),
        "summary": {
            "total": len(results), "met": sum(1 for r in results if r.met),
            "not_met": sum(1 for r in results if r.met is False),
            "unscored": sum(1 for r in measured if r.met is None),
        },
        "conditions": [asdict(r) for r in results],
        "rows": [display_row(r) for r in results],
        "notes": ["Measured rows are scored on completed closes. Nothing here is a recommendation."],
    }
