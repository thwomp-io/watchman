"""The defensive view: how a defensive sleeve behaved on the days the rest of a book was hurt.

The projections bank ranks names by modeled upside. A name held for protection is judged the
other way: by what it did on bad days and how much it can lose. This module scores a roster on
exactly that, from daily closes, with no model and no judgment:

- A DAY-SET is every session in the window on which a factor symbol closed at or below a
  threshold (a chip ETF down 4% or worse). The rules are parameters; the output states the rules
  and the day counts it used.
- Per name: its average close-to-close move on each day-set, and pass or fail against a pass
  line; its correlation to the first rule's factor; annualized volatility; distance from the
  window's high close.

Price returns only: dividends are not added back. Pure functions; the caller supplies the moves.
"""

from __future__ import annotations

import math
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar

from pydantic import Field

from harness import clock
from harness.cache import StateFile
from harness.errors import ProviderError

DEFAULT_SESSIONS = 251
DEFAULT_PASS_LINE = 0.0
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
            tests[rule.key] = {
                "avg_pct": None if avg is None else round(avg, 2), "days": len(got),
                "pass": None if avg is None or not rule.test else round(avg, 2) >= pass_line,
            }
        vol = _stdev(have)
        from_high, drawdown = _path(series)
        notes = []
        if len(have) < MIN_SESSIONS_FRACTION * n:
            notes.append(f"thin: {len(have)} of {n} sessions have a close")
        if drawdown is not None and -drawdown >= SUSPECT_DRAWDOWN_PCT:
            notes.append(f"suspect bars: a {-drawdown:.0f}% drawdown in the window; check for an "
                         f"unadjusted split")
        verdicts = [tests[r.key]["pass"] for r in tested]
        corr = _corr(series, lead)
        judged = bool(verdicts) and not any(v is None for v in verdicts)
        passed = sum(1 for v in verdicts if v) if judged else None
        row.update({
            "available": True, "tests": tests,
            "passes": None if not judged else all(verdicts),
            # How many tests it passed, and the grade that count earns: every test = strong, all
            # but one = mixed, fewer = weak. One classification here, so every surface colors alike.
            "tests_passed": passed, "tests_total": len(verdicts) if judged else None,
            "grade": grade(passed, len(verdicts)) if passed is not None else None,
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
) -> dict[str, Any]:
    """Add what the price history cannot say: who the company is, held weight, the bank's reading,
    the screen mark, and the sleeve line. `bank` maps symbol → a projections contract entry;
    `names` and `industries` are the registry's title and industry label per symbol, used where
    the roster's own entry says nothing. Pure."""
    names, industries = names or {}, industries or {}
    for row in board["rows"]:
        sym = row["symbol"]
        entry = bank.get(sym)
        said = roster.profiles.get(sym, Profile())
        row["profile"] = {
            "name": said.name or names.get(sym, ""),
            "about": said.about,
            "tags": list(said.tags),
            # the registry's label stands in only while the roster entry carries no tags of its own
            "industry": "" if said.tags else industries.get(sym, ""),
        }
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
    board["notes"] = [
        "Close-to-close price returns from split-adjusted daily bars; dividends are not added back.",
        "A day-set is every session in the window on which the rule's symbol closed at or below its "
        "threshold; a name's number is its plain average move on those sessions.",
        "Held weight is a share of the account that holds the name.",
    ]
    return board


def build_view(
    svc: Any, roster: Roster, rules: Sequence[Rule], *, sessions: int = DEFAULT_SESSIONS,
    pass_line: float = DEFAULT_PASS_LINE, end: Any = None, feed_note: str = "",
    industries: Callable[[Sequence[str]], Mapping[str, str]] | None = None,
) -> dict[str, Any]:
    """Fetch the window's daily moves for the roster and the rules' factors, score them, and attach
    the company profiles, the bank's reading and the held weights. `industries` returns the
    registry's industry label for the symbols it is given; the view asks only for names whose
    roster entry carries no tags, and stands without an answer."""
    import datetime as dt

    from harness.finance.bank import BankFilings, BankRanges
    from harness.finance.config.settings import get_settings
    from harness.finance.projections import build_contract, load_params

    if not 20 <= sessions <= 1260:
        raise DefensiveError("the window is between 20 and 1260 sessions")
    end = end or clock.today()
    start = end - dt.timedelta(days=int(sessions * 1.5) + 15)
    factors = list(dict.fromkeys(r.symbol for r in rules))
    table = svc.moves(list(dict.fromkeys([*roster.symbols, *factors])), start, end)
    keep = slice(max(0, len(table.sessions) - sessions), None)
    moves = {r.symbol: r.moves[keep] for r in table.rows}
    reasons = {r.symbol: r.reason for r in table.rows if r.reason}
    board = score(table.sessions[keep], moves, roster.symbols, rules, pass_line=pass_line, reasons=reasons)

    bank: dict[str, Mapping[str, Any]] = {}
    path = get_settings().projections_path
    if path is not None:
        try:
            params = [p for p in load_params(path) if p.symbol in set(roster.symbols)]
            quotes = {q.symbol: q.price for q in svc.quote([p.symbol for p in params])
                      if q.available and q.price is not None} if params else {}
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
    out = attach(board, roster, weights=weights, bank=bank, names=names, industries=labels)
    if feed_note:
        out["notes"].append(feed_note)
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
