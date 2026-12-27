"""The defensive view: what each name in a defensive wing is, and how it has behaved.

The projections bank ranks names by modeled upside. A name held for stability is judged on other
things: whether its earnings kept growing, its debt, whether free cash covers its dividend, how
far it has fallen, and what its price asks against its own history. The view leads with those,
grouped by kind of business, and keeps the bad-day tests as a final check. Two halves:

- A RECORD per name, written by the user from filings (kind, sleeve, earnings, debt, dividend
  cover, an earnings basis and the name's own multiple range). This module reads it and never
  guesses one: a name without a record says so.
- What prices say, computed here from daily closes: the worst fall since a start date, the worst
  fall inside one stress year (peak and trough both in that year), today's multiple on the
  record's own earnings basis, and the bad-day tests below.

The bad-day tests: a DAY-SET is every session in the window on which a factor symbol closed at or
below a threshold (a chip ETF down 4% or worse). Per name, its average close-to-close move on each
day-set, judged against a pass line only when the average is more than two standard errors from
zero; inside that band it is "no clear move". Plus correlation to the first rule's factor,
annualized volatility and distance from the window's high close.

Price returns only: dividends are not added back. The scoring functions are pure; `build_view`
does the fetching.
"""

from __future__ import annotations

import datetime as dt
import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from harness import clock
from harness.cache import StateFile
from harness.errors import ProviderError

DEFAULT_SESSIONS = 251
DEFAULT_PASS_LINE = 0.0
DEFAULT_HISTORY_START = "2018-01-01"  # long enough to include March 2020
DEFAULT_STRESS_YEAR = 2022  # the year both stocks and bonds fell
CLEAR_SE = 2.0  # an average this many standard errors from zero is a move, not noise
MIN_SESSIONS_FRACTION = 0.8  # a name with fewer closes than this share of the window is named thin
SUSPECT_DRAWDOWN_PCT = 45.0  # a drawdown this deep in a defensive roster is a data question first

_RULE_RE = re.compile(r"^([a-z][a-z0-9_]{0,23})=([A-Z][A-Z0-9.\-]{0,9}):(-?\d{1,2}(?:\.\d{1,2})?)$")


class DefensiveError(ValueError):
    """A rule or a roster that cannot be used, with the reason."""


@dataclass(frozen=True)
class Rule:
    """One kind of bad day: `symbol` closed at or below `pct` percent on the session."""

    key: str
    symbol: str
    pct: float
    label: str = ""
    test: bool = True  # whether a name is passed or failed on it; False = shown, not judged

    @property
    def text(self) -> str:
        return f"{self.symbol} {self.pct:+g}% or worse"


DEFAULT_RULES: tuple[Rule, ...] = (
    Rule("ai", "SOXX", -4.0, "AI days"),
    Rule("rates", "TLT", -1.0, "Rate days"),
    Rule("software", "IGV", -3.0, "Software days"),
)


def parse_rule(text: str, known: Mapping[str, Rule]) -> Rule:
    """`key=SYMBOL:PCT`, e.g. `ai=SOXX:-4`. A key the defaults know keeps its label and test flag."""
    m = _RULE_RE.match(text.strip())
    if not m:
        raise DefensiveError(f"a rule reads key=SYMBOL:PCT, e.g. ai=SOXX:-4 (got {text!r})")
    key, symbol, pct = m.group(1), m.group(2), float(m.group(3))
    base = known.get(key)
    return Rule(key, symbol, pct, base.label if base else key.replace("_", " ").capitalize(),
                base.test if base else True)


def rules_from_config(raw: object) -> tuple[Rule, ...]:
    """Rules from the user overlay: a list of {key, symbol, pct, label?, test?}. None = the defaults."""
    if raw is None:
        return DEFAULT_RULES
    if not isinstance(raw, list) or not raw:
        raise DefensiveError("defensive.rules must be a non-empty list of {key, symbol, pct}")
    out = []
    for r in raw:
        try:
            out.append(Rule(str(r["key"]), str(r["symbol"]).upper(), float(r["pct"]),
                            str(r.get("label") or str(r["key"]).replace("_", " ").capitalize()),
                            bool(r.get("test", True))))
        except (KeyError, TypeError, ValueError) as e:
            raise DefensiveError(f"defensive.rules: each rule needs key, symbol and pct ({r!r})") from e
    return tuple(out)


def merge_rules(base: Sequence[Rule], overrides: Sequence[Rule]) -> tuple[Rule, ...]:
    """`base` with each override replacing the rule of the same key, new keys appended."""
    by_key = {r.key: r for r in base}
    by_key.update({r.key: r for r in overrides})
    return tuple(by_key.values())


GRADES = ("strong", "mixed", "weak")


def grade(passed: int, total: int) -> str:
    """strong = passed every test · mixed = failed exactly one · weak = failed two or more."""
    return "strong" if passed == total else "mixed" if passed == total - 1 else "weak"


def _mean(xs: Sequence[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _stdev(xs: Sequence[float]) -> float | None:
    if len(xs) < 2:
        return None
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def _corr(a: Sequence[float | None], b: Sequence[float | None]) -> float | None:
    pairs = [(x, y) for x, y in zip(a, b, strict=True) if x is not None and y is not None]
    if len(pairs) < 20:
        return None
    xs, ys = [p[0] for p in pairs], [p[1] for p in pairs]
    sx, sy = _stdev(xs), _stdev(ys)
    if not sx or not sy:
        return None
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    return sum((x - mx) * (y - my) for x, y in pairs) / ((len(pairs) - 1) * sx * sy)


def _path(moves: Sequence[float | None]) -> tuple[float | None, float | None]:
    """(distance of the last close from the highest close, deepest drawdown), in percent, from a
    window's daily moves. The close before the window is the base of 100."""
    level = peak = 100.0
    worst = 0.0
    seen = False
    for m in moves:
        if m is None:
            continue
        seen = True
        level *= 1 + m / 100
        peak = max(peak, level)
        worst = min(worst, (level / peak - 1) * 100)
    if not seen:
        return None, None
    return (level / peak - 1) * 100, worst


def score(
    sessions: Sequence[str], moves: Mapping[str, Sequence[float | None]], roster: Sequence[str],
    rules: Sequence[Rule], *, pass_line: float = DEFAULT_PASS_LINE,
    reasons: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """The scoreboard. `sessions` are the window's dates; `moves[sym]` is that symbol's percent move
    on each (None = no close); `roster` is scored against `rules`, whose factor symbols must be in
    `moves`. Pure."""
    reasons = reasons or {}
    n = len(sessions)
    day_sets: list[dict[str, Any]] = []
    index: dict[str, list[int]] = {}
    for rule in rules:
        factor = moves.get(rule.symbol)
        if factor is None or all(m is None for m in factor):
            raise DefensiveError(f"rule {rule.key}: no bars for the factor {rule.symbol}"
                               + (f" ({reasons[rule.symbol]})" if rule.symbol in reasons else ""))
        hits = [i for i, m in enumerate(factor) if m is not None and m <= rule.pct]
        index[rule.key] = hits
        day_sets.append({"key": rule.key, "label": rule.label or rule.key, "symbol": rule.symbol,
                         "pct": rule.pct, "rule": rule.text, "test": rule.test, "days": len(hits),
                         "dates": [sessions[i] for i in hits]})
    tested = [r for r in rules if r.test]
    lead = moves[rules[0].symbol] if rules else []
    rows: list[dict[str, Any]] = []
    for sym in roster:
        series = moves.get(sym)
        have = [m for m in series if m is not None] if series is not None else []
        row: dict[str, Any] = {"symbol": sym, "sessions": len(have), "data_note": ""}
        if not have:
            row.update({"available": False, "data_note": reasons.get(sym) or "no bars in the window",
                        "tests": {}, "passes": None, "tests_passed": None, "tests_total": None,
                        "grade": None})
            rows.append(row)
            continue
        assert series is not None
        tests: dict[str, Any] = {}
        for rule in rules:
            on = [series[i] for i in index[rule.key]]
            got = [m for m in on if m is not None]
            avg = _mean(got)
            sd = _stdev(got)
            se = None if sd is None else sd / math.sqrt(len(got))
            # A dozen days of a quiet stock average to a few hundredths either side of zero; a
            # verdict on that is a coin flip. Judge only an average clear of the noise band.
            clear = avg is not None and se is not None and abs(avg) > CLEAR_SE * se
            verdict = (None if avg is None or not rule.test
                       else "no clear move" if not clear
                       else "pass" if round(avg, 2) >= pass_line else "fail")
            tests[rule.key] = {
                "avg_pct": None if avg is None else round(avg, 2), "days": len(got),
                "se_pct": None if se is None else round(se, 2), "clear": clear,
                "pass": None if verdict in (None, "no clear move") else verdict == "pass",
                "verdict": verdict,
            }
        vol = _stdev(have)
        from_high, drawdown = _path(series)
        notes = []
        if len(have) < MIN_SESSIONS_FRACTION * n:
            notes.append(f"thin: {len(have)} of {n} sessions have a close")
        if drawdown is not None and -drawdown >= SUSPECT_DRAWDOWN_PCT:
            notes.append(f"suspect bars: a {-drawdown:.0f}% drawdown in the window; check for an "
                         f"unadjusted split")
        # Only clear verdicts count: a test inside the noise band is neither a pass nor a fail.
        verdicts = [tests[r.key]["pass"] for r in tested if tests[r.key]["pass"] is not None]
        corr = _corr(series, lead)
        judged = bool(verdicts)
        passed = sum(1 for v in verdicts if v) if judged else None
        row.update({
            "available": True, "tests": tests,
            "passes": None if not judged else all(verdicts),
            # How many of the clearly judged tests it passed, and the grade that count earns: every
            # one = strong, all but one = mixed, fewer = weak. One classification here, so every
            # surface colors alike.
            "tests_passed": passed, "tests_total": len(verdicts) if judged else None,
            "grade": grade(passed, len(verdicts)) if passed is not None else None,
            "unclear": [r.key for r in tested if tests[r.key]["verdict"] == "no clear move"],
            "failed": [r.key for r in tested if tests[r.key]["pass"] is False],
            "corr": None if corr is None else round(corr, 2),
            "vol_pct": None if vol is None else round(vol * math.sqrt(252), 1),
            "from_high_pct": None if from_high is None else round(from_high, 1),
            "max_drawdown_pct": None if drawdown is None else round(drawdown, 1),
            "data_note": "; ".join(notes),
        })
        rows.append(row)
    return {
        "window": {"sessions": n, "start": sessions[0] if sessions else None,
                   "end": sessions[-1] if sessions else None},
        "rules": day_sets, "pass_line": pass_line, "corr_to": rules[0].symbol if rules else None,
        "rows": rows,
    }


# --- assembling the view from the corpus and the market ------------------------------------------


ABOUT_MAX = 160  # a description is one line on a card, not a paragraph
TAGS_MAX = 6


@dataclass(frozen=True)
class Profile:
    """What the user's config says about a roster name. Every field is optional."""

    name: str = ""
    about: str = ""
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Roster:
    symbols: tuple[str, ...]
    screened_out: frozenset[str]
    target_pct: float | None
    profiles: Mapping[str, Profile] = field(default_factory=dict)


def _entry(raw: object) -> tuple[str, Profile | None]:
    """A roster entry is a symbol, or a mapping that says something about it:
    `{symbol, name?, about?, tags?}`."""
    if isinstance(raw, str):
        return raw.strip().upper(), None
    if not isinstance(raw, dict) or not isinstance(raw.get("symbol"), str) or not raw["symbol"].strip():
        raise DefensiveError(f"a defensive roster entry is a symbol or {{symbol, name, about, tags}} "
                             f"(got {raw!r})")
    sym = raw["symbol"].strip().upper()
    tags = raw.get("tags") or []
    if isinstance(tags, str):
        tags = [tags]
    if not isinstance(tags, list) or len(tags) > TAGS_MAX:
        raise DefensiveError(f"defensive roster, {sym}: tags is a list of at most {TAGS_MAX} short labels")
    about = " ".join(str(raw.get("about") or "").split())
    if len(about) > ABOUT_MAX:
        raise DefensiveError(f"defensive roster, {sym}: about is one line of at most {ABOUT_MAX} "
                             f"characters (it has {len(about)})")
    profile = Profile(name=" ".join(str(raw.get("name") or "").split()), about=about,
                      tags=tuple(t for t in (" ".join(str(t).split()) for t in tags) if t))
    return sym, profile if profile != Profile() else None


def roster_from_config(raw: object) -> Roster:
    """The sleeve's roster from the user overlay's `defensive` block: `roster` (the names),
    `screened_out` (names shown marked, in their own group) and `target_pct` (the sleeve's
    target weight). A name is a symbol, or `{symbol, name, about, tags}` to say what the company
    is and why it is here; the view shows that beside the numbers. A screened-out name need not
    also be in `roster`."""
    if not isinstance(raw, dict) or not raw.get("roster"):
        raise DefensiveError("no defensive roster configured")
    listed = [_entry(e) for e in raw["roster"]]
    gated = [_entry(e) for e in raw.get("screened_out") or []]
    names = list(dict.fromkeys(sym for sym, _ in [*listed, *gated]))
    profiles = {sym: prof for sym, prof in [*listed, *gated] if prof is not None}
    target = raw.get("target_pct")
    return Roster(tuple(names), frozenset(sym for sym, _ in gated),
                  float(target) if target is not None else None, profiles)


def roster_symbols() -> frozenset[str]:
    """The names on the configured defensive roster, less the screened-out ones; empty with no
    roster, or one that does not read (the Defensive view itself says why)."""
    from harness.settings import overlay_get

    try:
        roster = roster_from_config(overlay_get("finance", "defensive"))
    except DefensiveError:
        return frozenset()
    return frozenset(roster.symbols) - roster.screened_out


# --- the records: what the filings say, written by the user ----------------------------------------

RECORDS_VERSION = 1
RECORD_NOTE_MAX = 280  # a filing caveat (an open inquiry, the date a figure is from) reads in full
Tone = Literal["good", "watch", "bad", "neutral"]  # a reading aid for the cell's color, not a score


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Reading(_Strict):
    """A short judgment in words: "Never fell", "Fell once, −8% in 2020"."""

    text: str = Field(min_length=1, max_length=40)
    tone: Tone = "neutral"


class Cover(_Strict):
    """Dividends as a share of free cash flow. `pct` when there is a number; `text` says what a
    number cannot ("no dividend", "not covered", "by policy")."""

    pct: float | None = Field(default=None, ge=0, le=1000)
    text: str = Field(default="", max_length=40)
    tone: Tone = "neutral"


class EarningsBasis(_Strict):
    """The earnings a multiple is taken on. The record's range uses the same basis."""

    value: float = Field(gt=0)
    basis: str = Field(min_length=1, max_length=24)
    fiscal_year: int = Field(ge=1990, le=2100)
    note: str = Field(default="", max_length=ABOUT_MAX)  # how the basis was chosen, when it needs saying


class HistoryFrom(_Strict):
    """A later start for the price history, with its reason (a spin-off is not a fall)."""

    date: dt.date
    why: str = Field(min_length=1, max_length=80)


class Record(_Strict):
    """One name's filing read. Every company figure is optional; the view prints what is there."""

    symbol: str = Field(min_length=1, max_length=10)
    kind: str = Field(min_length=1, max_length=40)
    sleeve: str = Field(default="", max_length=32)
    earnings: Reading | None = None
    net_debt_ebitda: float | None = None  # negative = net cash
    dividend_cover: Cover | None = None
    eps_basis: EarningsBasis | None = None
    own_range: tuple[float, float] | None = None  # low and high multiple on eps_basis's basis
    own_range_from: int | None = Field(default=None, ge=1990, le=2100)  # first year of the range
    history_from: HistoryFrom | None = None
    note: str = Field(default="", max_length=RECORD_NOTE_MAX)  # a caveat for the card, not the table
    source: str = Field(default="", max_length=240)  # the research note, a path in the corpus
    as_of: dt.date | None = None

    @field_validator("symbol")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.strip().upper()

    @field_validator("own_range")
    @classmethod
    def _ordered(cls, v: tuple[float, float] | None) -> tuple[float, float] | None:
        if v is not None and not 0 < v[0] <= v[1]:
            raise ValueError("own_range is [low, high], both above zero")
        return v


def load_records(path: Path) -> tuple[dict[str, Record], list[str]]:
    """The records file, by symbol, in file order, and a warning for each record left out. A file
    this version does not know is refused whole; a record that does not read (a misspelled field,
    a symbol written twice) is left out by itself, so one slip in a hand-kept file costs one row."""
    import yaml

    from harness.yamlio import load_yaml

    try:
        raw = load_yaml(path.read_text(encoding="utf-8"))  # a ticker like ON stays a string
    except OSError as e:
        raise DefensiveError(f"the records file cannot be read: {path.name} ({e.strerror})") from e
    except yaml.YAMLError as e:
        raise DefensiveError(f"the records file is not valid YAML: {path.name}") from e
    if not isinstance(raw, dict) or raw.get("version") != RECORDS_VERSION:
        said = raw.get("version") if isinstance(raw, dict) else None
        raise DefensiveError(f"the records file says version {said!r}; "
                             f"this reader knows version {RECORDS_VERSION}")
    if set(raw) - {"version", "records"} or not isinstance(raw.get("records"), list):
        raise DefensiveError("the records file holds version and records (a list), nothing else")
    out: dict[str, Record] = {}
    warnings: list[str] = []
    for i, item in enumerate(raw["records"]):
        label = (item.get("symbol") if isinstance(item, dict) else None) or f"entry {i + 1}"
        try:
            rec = Record.model_validate(item)
        except ValidationError as e:
            first = e.errors()[0]
            where = ".".join(str(p) for p in first["loc"]) or "the entry"
            warnings.append(f"record {label} left out: {where}: {first['msg']}")
            continue
        if rec.symbol in out:
            warnings.append(f"record {rec.symbol} left out: the file lists it twice")
            continue
        out[rec.symbol] = rec
    return out, warnings


# --- sleeves: the parts of the wing, each against its own target ----------------------------------


@dataclass(frozen=True)
class Sleeve:
    """A named part of the wing with a target weight. Its members are the records that name it,
    plus `symbols`: names with no record, such as a fund."""

    key: str
    label: str
    target_pct: float | None = None
    symbols: tuple[str, ...] = ()


def sleeves_from_config(raw: object) -> tuple[Sleeve, ...]:
    """`sleeves`: a list of {key, label, target_pct?, symbols?}. None = no sleeves (the roster's one
    `target_pct` applies, as before)."""
    if raw is None:
        return ()
    if not isinstance(raw, list):
        raise DefensiveError("defensive.sleeves is a list of {key, label, target_pct, symbols}")
    out: list[Sleeve] = []
    for s in raw:
        if not isinstance(s, dict) or not str(s.get("key") or "").strip():
            raise DefensiveError(f"defensive.sleeves: each sleeve needs a key ({s!r})")
        key = str(s["key"]).strip()
        syms = s.get("symbols") or []
        if not isinstance(syms, list):
            raise DefensiveError(f"defensive.sleeves, {key}: symbols is a list")
        target = s.get("target_pct")
        try:
            out.append(Sleeve(key, " ".join(str(s.get("label") or key).split()),
                              float(target) if target is not None else None,
                              tuple(str(x).strip().upper() for x in syms if str(x).strip())))
        except (TypeError, ValueError) as e:
            raise DefensiveError(f"defensive.sleeves, {key}: target_pct is a number") from e
    if len({s.key for s in out}) != len(out):
        raise DefensiveError("defensive.sleeves: two sleeves share a key")
    return tuple(out)


def sleeve_lines(
    sleeves: Sequence[Sleeve], records: Mapping[str, Record], weights: Mapping[str, float],
    screened_out: frozenset[str] = frozenset(),
) -> tuple[list[dict[str, Any]], list[str]]:
    """Each sleeve's held weight against its own target, and a warning for each record that names
    a sleeve the config does not have. A held fund counts through the sleeve's `symbols`. Pure."""
    known = {s.key for s in sleeves}
    warnings = [f"{sym}: sleeve {rec.sleeve!r} is not one of the configured sleeves"
                for sym, rec in records.items() if rec.sleeve and rec.sleeve not in known]
    lines = []
    for s in sleeves:
        members = list(dict.fromkeys(
            [sym for sym, rec in records.items() if rec.sleeve == s.key] + list(s.symbols)))
        held = [m for m in members if weights.get(m) and m not in screened_out]
        lines.append({"key": s.key, "label": s.label, "target_pct": s.target_pct,
                      "held_weight_pct": round(sum(weights[m] for m in held), 1),
                      "held": held, "members": members})
    return lines, warnings


# --- what prices say: falls, and today's multiple on the record's basis ----------------------------


def _levels(moves: Sequence[float | None]) -> list[float | None]:
    """A price path from daily moves, 100 at the close before the first; None on a session with no
    close (the path carries through it)."""
    level = 100.0
    out: list[float | None] = []
    for m in moves:
        if m is None:
            out.append(None)
            continue
        level *= 1 + m / 100
        out.append(level)
    return out


def worst_fall(levels: Sequence[float | None]) -> float | None:
    """The deepest peak-to-trough fall in percent across the given closes, both ends among them."""
    peak: float | None = None
    worst = 0.0
    for lv in levels:
        if lv is None:
            continue
        peak = lv if peak is None else max(peak, lv)
        worst = min(worst, (lv / peak - 1) * 100)
    return None if peak is None else worst


LATE_START_DAYS = 10  # past a long weekend and a holiday, a later first close is a shorter history


def record_start(record: Record | None) -> dt.date | None:
    """The record's own later start for the price history, if it sets one."""
    return record.history_from.date if record is not None and record.history_from else None


def price_reads(
    sessions: Sequence[str], moves: Sequence[float | None], *, start: str,
    stress_year: int, last_close: float | None = None, record: Record | None = None,
) -> dict[str, Any]:
    """One name's falls and multiple. `sessions` and `moves` run from `start` (or earlier); a
    record's `history_from` moves the start later. The stress-year fall takes its peak and its
    trough inside that year. Today's multiple is `last_close` over the record's earnings basis,
    beside the record's own range. Pure."""
    begin = start
    if record is not None and record.history_from is not None:
        begin = max(begin, record.history_from.date.isoformat())
    path = _levels(moves)
    since = [lv for d, lv in zip(sessions, path, strict=True) if d >= begin]
    year = [lv for d, lv in zip(sessions, path, strict=True)
            if d >= begin and d[:4] == str(stress_year)]
    fall_since, fall_year = worst_fall(since), worst_fall(year)
    first = next((d for d, lv in zip(sessions, path, strict=True) if d >= begin and lv is not None), None)
    # Prices that start well after the start asked for (a young listing, a short sample) make
    # "the worst fall since" a shorter claim; say so rather than print it under the column's date.
    gap = (dt.date.fromisoformat(first) - dt.date.fromisoformat(begin)) if first is not None else None
    late = gap is not None and record_start(record) is None and gap > dt.timedelta(days=LATE_START_DAYS)
    out: dict[str, Any] = {
        "falls": {
            "since_pct": None if fall_since is None else round(fall_since, 1),
            "year_pct": None if fall_year is None else round(fall_year, 1),
            "from": first,
            "from_why": record.history_from.why if record is not None and record.history_from else "",
            "short_history": late,
        },
        "multiple": None,
    }
    if record is not None and record.eps_basis is not None and last_close:
        eps = record.eps_basis
        out["multiple"] = {
            "now": round(last_close / eps.value, 1), "price": last_close,
            "basis": eps.basis, "fiscal_year": eps.fiscal_year,
            "low": record.own_range[0] if record.own_range else None,
            "high": record.own_range[1] if record.own_range else None,
            "range_from": record.own_range_from,
        }
    return out


def group_order(
    rows: Sequence[Mapping[str, Any]], records: Mapping[str, Record],
) -> list[dict[str, Any]]:
    """The table's groups: each kind of business in the order the records file first names it,
    then kinds only the roster gives. Inside a group, held names first, then by symbol; the
    screened-out names last in their own group. Pure."""
    kinds: list[str] = list(dict.fromkeys(r.kind for r in records.values()))
    clear = [r for r in rows if not r.get("screened_out")]
    for r in clear:
        if r["kind"] not in kinds:
            kinds.append(r["kind"])

    def order(group: list[Mapping[str, Any]]) -> list[str]:
        return [r["symbol"] for r in sorted(group, key=lambda r: (r.get("held_weight_pct") is None,
                                                                   r["symbol"]))]

    out: list[dict[str, Any]] = [
        {"kind": k, "symbols": order([r for r in clear if r["kind"] == k])} for k in kinds]
    out = [g for g in out if g["symbols"]]
    gated = [r for r in rows if r.get("screened_out")]
    if gated:
        out.append({"kind": "Screened out", "screened_out": True, "symbols": order(gated)})
    return out


_REGISTRY_SUFFIX = re.compile(r"\s*/[A-Z]{2,4}/?\s*$")  # a registry's state marker: "/DE/", "/NEW"


def display_name(title: str, symbol: str = "") -> str:
    """A company's registered title made readable: the state marker dropped, and an all-capitals
    title set in title case (a word that is the ticker, or that carries an ampersand, is kept)."""
    text = _REGISTRY_SUFFIX.sub("", title.strip())
    if not text or text != text.upper():
        return text
    def word(w: str) -> str:
        if "&" in w or w.strip(".,") == symbol.upper():
            return w
        return re.sub(r"[A-Za-z]+", lambda m: m.group().capitalize(), w)
    return " ".join(word(w) for w in text.split())


def account_weights(positions: Sequence[Any]) -> dict[str, float]:
    """Each held symbol's market value as a percent of the account that holds it (every position
    in that account, cash included)."""
    totals: dict[str, float] = {}
    for p in positions:
        totals[p.account] = totals.get(p.account, 0.0) + (p.market_value or 0.0)
    out: dict[str, float] = {}
    for p in positions:
        if p.shares > 0 and p.market_value and totals.get(p.account):
            out[p.symbol.upper()] = out.get(p.symbol.upper(), 0.0) + p.market_value / totals[p.account] * 100
    return out


def attach(
    board: dict[str, Any], roster: Roster, *, weights: Mapping[str, float],
    bank: Mapping[str, Mapping[str, Any]],
    names: Mapping[str, str] | None = None, industries: Mapping[str, str] | None = None,
    records: Mapping[str, Record] | None = None, sleeves: Sequence[Sleeve] = (),
    reads: Mapping[str, Mapping[str, Any]] | None = None,
) -> dict[str, Any]:
    """Add what the bad-day tests cannot say: who the company is, its record, its falls and
    multiple (`reads`, from `price_reads`), held weight, the bank's reading, the screen mark, the
    sleeve lines and the table's groups. `bank` maps symbol → a projections contract entry; `names`
    and `industries` are the registry's title and industry label per symbol, used where the
    roster's own entry says nothing. Pure."""
    names, industries = names or {}, industries or {}
    records, reads = records or {}, reads or {}
    for row in board["rows"]:
        sym = row["symbol"]
        entry = bank.get(sym)
        said = roster.profiles.get(sym, Profile())
        rec = records.get(sym)
        row["profile"] = {
            "name": said.name or names.get(sym, ""),
            "about": said.about,
            "tags": list(said.tags),
            # the registry's label stands in only while the roster entry carries no tags of its own
            "industry": "" if said.tags else industries.get(sym, ""),
        }
        # The group: the record's kind, else the roster entry's first tag. The registry's industry
        # label stays on the card: its wording ("Grain Mill Products") makes poor group names.
        row["kind"] = rec.kind if rec else said.tags[0] if said.tags else "Not read yet"
        row["record"] = None if rec is None else rec.model_dump(mode="json", exclude={"symbol", "kind"})
        got = reads.get(sym) or {}
        row["falls"] = got.get("falls")
        row["multiple"] = got.get("multiple")
        row["screened_out"] = sym in roster.screened_out
        row["held_weight_pct"] = round(weights[sym], 1) if sym in weights else None
        if entry is None:
            row["bank"] = None
            continue
        year = next((g for g in entry["grid"] if g["horizon"] == "12mo"), None)
        row["bank"] = {
            "low_12mo_pct": year["return_pct"]["low"] if year else None,
            "mid_12mo_pct": year["return_pct"]["mid"] if year else None,
            "fwd_multiple": entry.get("fwd_multiple_now"),
            "as_of": entry.get("as_of"),
            "overtaken": bool(entry.get("overtaken")),
            "screen_note": entry.get("screen_note"),
            "provenance": entry.get("provenance"),
        }
    held = [r for r in board["rows"] if r["held_weight_pct"] and not r["screened_out"]]
    passing = [r for r in held if r.get("passes")]
    by_grade = {
        g: round(sum(weights[r["symbol"]] for r in held if r.get("grade") == g), 1) for g in GRADES
    }
    board["sleeve"] = {
        "held_weight_pct": round(sum(weights[r["symbol"]] for r in held), 1),
        "passing_weight_pct": round(sum(weights[r["symbol"]] for r in passing), 1),
        "weight_by_grade": by_grade,
        "target_pct": roster.target_pct,
        "held": [r["symbol"] for r in held],
        "passing": [r["symbol"] for r in passing],
    }
    lines, sleeve_warnings = sleeve_lines(sleeves, records, weights, roster.screened_out)
    if lines:
        board["sleeves"] = lines
    else:
        # No sleeves configured: the whole roster against its one target, as one line.
        board["sleeves"] = [{"key": "roster", "label": "Defensive names", "target_pct": roster.target_pct,
                             "held_weight_pct": board["sleeve"]["held_weight_pct"],
                             "held": board["sleeve"]["held"], "members": list(roster.symbols)}]
    if sleeve_warnings:
        board.setdefault("warnings", []).extend(sleeve_warnings)
    board["groups"] = group_order(board["rows"], records)
    dated = [r.as_of for r in records.values() if r.as_of is not None]
    board["records"] = {"count": len(records), "as_of": max(dated).isoformat() if dated else None}
    board["notes"] = [
        "Close-to-close price returns from split-adjusted daily bars; dividends are not added back.",
        "A day-set is every session in the window on which the rule's symbol closed at or below its "
        "threshold; a name's number is its plain average move on those sessions, judged only when it "
        f"is more than {CLEAR_SE:g} standard errors from zero.",
        "Held weight is a share of the account that holds the name.",
    ]
    return board


def build_view(
    svc: Any, roster: Roster, rules: Sequence[Rule], *, sessions: int = DEFAULT_SESSIONS,
    pass_line: float = DEFAULT_PASS_LINE, end: Any = None, feed_note: str = "",
    industries: Callable[[Sequence[str]], Mapping[str, str]] | None = None,
    records: Mapping[str, Record] | None = None, sleeves: Sequence[Sleeve] = (),
    history_start: str = DEFAULT_HISTORY_START, stress_year: int = DEFAULT_STRESS_YEAR,
    earnings_since: int | None = None,
) -> dict[str, Any]:
    """Fetch daily moves for the roster and the rules' factors from `history_start`, read each
    name's falls and multiple from them, score the last `sessions` on the bad-day tests, and attach
    the company profiles, records, the bank's reading and the held weights. `industries` returns
    the registry's industry label for the symbols it is given; the view asks only for names whose
    roster entry carries no tags, and stands without an answer."""
    from harness.finance.bank import BankFilings, BankRanges
    from harness.finance.config.settings import get_settings
    from harness.finance.projections import build_contract, load_params

    if not 20 <= sessions <= 1260:
        raise DefensiveError("the window is between 20 and 1260 sessions")
    end = end or clock.today()
    try:
        first = dt.date.fromisoformat(history_start)
    except ValueError as e:
        raise DefensiveError(f"history_start must look like 2018-01-01 (got {history_start!r})") from e
    # The tests need `sessions` sessions; the falls need everything since `history_start`.
    start = min(first, end - dt.timedelta(days=int(sessions * 1.5) + 15))
    factors = list(dict.fromkeys(r.symbol for r in rules))
    table = svc.moves(list(dict.fromkeys([*roster.symbols, *factors])), start, end)
    keep = slice(max(0, len(table.sessions) - sessions), None)
    moves = {r.symbol: r.moves[keep] for r in table.rows}
    reasons = {r.symbol: r.reason for r in table.rows if r.reason}
    board = score(table.sessions[keep], moves, roster.symbols, rules, pass_line=pass_line, reasons=reasons)
    records = records or {}
    reads = {
        r.symbol: price_reads(table.sessions, r.moves, start=first.isoformat(), stress_year=stress_year,
                              last_close=r.last_close, record=records.get(r.symbol))
        for r in table.rows if r.symbol in set(roster.symbols)
    }
    last = [r.last_date for r in table.rows if r.symbol in set(roster.symbols) and r.last_date]
    # The records' earnings lines cover their own span (the user's filing read), which need not be
    # the price history's; by default the two start in the same year.
    board["history"] = {"start": first.isoformat(), "through": max(last) if last else None,
                        "stress_year": stress_year, "earnings_since": earnings_since or first.year}

    bank: dict[str, Mapping[str, Any]] = {}
    path = get_settings().projections_path
    if path is not None:
        try:
            params = [p for p in load_params(path) if p.symbol in set(roster.symbols)]
            quotes = svc.valuation_prices([p.symbol for p in params])
            contract = build_contract(params, quotes, {}, filings=BankFilings.load().names,
                                      ranges=BankRanges.load().names)
            bank = {e["symbol"]: e for e in contract["projections"]}
        except Exception as e:  # noqa: BLE001 — the scoreboard stands without the bank's columns
            board.setdefault("warnings", []).append(f"the bank's columns are unavailable: {e}")
    try:
        weights = account_weights(svc.positions().positions)
    except Exception as e:  # noqa: BLE001 — no portfolio: every weight is blank and the view says so
        weights = {}
        board.setdefault("warnings", []).append(f"held weights are unavailable: {e}")
    from harness.finance.cik_resolver import CikResolver

    resolver = CikResolver()
    names = {s: display_name(hit.title, s) for s in roster.symbols if (hit := resolver.lookup(s))}
    untagged = [s for s in roster.symbols if not roster.profiles.get(s, Profile()).tags]
    labels: Mapping[str, str] = {}
    if industries is not None and untagged:
        try:
            labels = industries(untagged)
        except Exception:  # noqa: BLE001 — a card without its industry line is still the card
            labels = {}
    out = attach(board, roster, weights=weights, bank=bank, names=names, industries=labels,
                 records=records, sleeves=sleeves, reads=reads)
    if feed_note:
        out["notes"].append(feed_note)
    return out


def view_settings(cfg: object) -> dict[str, Any]:
    """The view's settings from the user overlay's `defensive` block, beyond the roster and rules:
    `records` (a path in the corpus to the records file), `sleeves`, `history_start`,
    `stress_year` and `earnings_since` (the year the records' earnings lines start). A records
    file that cannot be read leaves the view standing, with the reason as a warning; a malformed
    setting is an error."""
    from harness.finance.config.settings import get_settings

    cfg = cfg if isinstance(cfg, dict) else {}
    out: dict[str, Any] = {"sleeves": sleeves_from_config(cfg.get("sleeves")), "records": {},
                           "warnings": [],
                           "history_start": str(cfg.get("history_start") or DEFAULT_HISTORY_START)}
    for key, default in (("stress_year", DEFAULT_STRESS_YEAR), ("earnings_since", None)):
        try:
            got = cfg.get(key)
            out[key] = int(got) if got else default
        except (TypeError, ValueError) as e:
            raise DefensiveError(f"defensive.{key} is a year, e.g. 2022") from e
    where = cfg.get("records")
    if where:
        path = Path(str(where)).expanduser()
        if not path.is_absolute():
            path = get_settings().tracker_path.expanduser() / path
        try:
            out["records"], skipped = load_records(path)
            out["warnings"].extend(skipped)
        except DefensiveError as e:
            out["warnings"].append(str(e))
    return out


# --- the registry's industry labels, kept --------------------------------------------------------

LABEL_FETCH_LIMIT = 8  # new labels asked for in one run; the rest fill in on the next ones


class CompanyLabels(StateFile):
    """Each symbol's industry label as the registry gave it. "" = asked, and it has none."""

    filename: ClassVar[str] = "company-labels.json"

    industries: dict[str, str] = Field(default_factory=dict)


def stored_industries(
    symbols: Sequence[str], *, cik_for: Callable[[str], str | None], fetch: Callable[[str], str],
    limit: int = LABEL_FETCH_LIMIT,
) -> dict[str, str]:
    """Each symbol's industry label from the state file, asking the registry for at most `limit`
    that are not in it yet. A label is asked for once: an answer, an empty one included, is kept.
    A symbol the registry does not list is kept as empty; a failed request is asked again on a
    later run."""
    state = CompanyLabels.load()
    asked, changed = 0, False
    for sym in symbols:
        if sym in state.industries:
            continue
        cik = cik_for(sym)
        if cik is None:
            state.industries[sym] = ""
            changed = True
            continue
        if asked >= limit:
            continue
        asked += 1
        try:
            state.industries[sym] = fetch(cik)
            changed = True
        except ProviderError:
            continue
    if changed:
        state.save()
    return {s: state.industries[s] for s in symbols if state.industries.get(s)}


def industry_lookup(svc: Any) -> Callable[[Sequence[str]], Mapping[str, str]] | None:
    """The stored-label lookup for a live service; None on offline sample data, where no request
    is made and a name shows only what its roster entry says."""
    if getattr(svc._provider(), "name", "") == "static":
        return None

    def lookup(symbols: Sequence[str]) -> Mapping[str, str]:
        from harness.finance.cik_resolver import CikResolver
        from harness.finance.providers.news_provider import fetch_industry

        return stored_industries(symbols, cik_for=CikResolver().cik_for, fetch=fetch_industry)

    return lookup
