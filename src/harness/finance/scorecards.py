"""Print-scorecard registry reader — the deterministic data layer behind the Watchman PRINTS tab.

The registry (`finance/reference/print-scorecards.yaml`, tracker-resident; pack-overridable) is a
THIN machine projection appended by the agent (or you) at grade time — one entry per print event.
The rich record stays in the card/take markdown the entry points at (`card_doc` is the DocPopup
target). This module only loads, validates, and sorts; no synthesis, no model in the loop
(determinism doctrine).
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from harness.yamlio import load_yaml

# The grade enum — the scorecard book's banner colors key on these exactly.
GRADES = ("GREAT", "GOOD", "OK", "BAD", "DISASTER", "PENDING")


class ScorecardError(ValueError):
    """A malformed registry — raised with the offending entry named (fail loud, never guess)."""


@dataclass(frozen=True)
class Scorecard:
    symbol: str
    period: str
    print_date: _dt.date
    grade: str
    headline: str
    card_doc: str
    price_reaction: float | None = None
    implied_move: float | None = None  # what the options priced before the print, in percent
    held: bool = False
    key_facts: list[str] = field(default_factory=list)
    take_doc: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "period": self.period,
            "print_date": self.print_date.isoformat(),
            "grade": self.grade,
            "headline": self.headline,
            "card_doc": self.card_doc,
            "price_reaction": self.price_reaction,
            "implied_move": self.implied_move,
            # the reaction measured against what was priced (1.0 = exactly the priced move)
            "reaction_vs_implied": (
                round(abs(self.price_reaction) / self.implied_move, 2)
                if self.price_reaction is not None and self.implied_move else None
            ),
            "held": self.held,
            "key_facts": list(self.key_facts),
            "take_doc": self.take_doc,
        }


def _parse_entry(raw: dict[str, Any], idx: int) -> Scorecard:
    def need(key: str) -> Any:
        if key not in raw or raw[key] in (None, ""):
            raise ScorecardError(f"scorecards[{idx}]: missing required field '{key}'")
        return raw[key]

    grade = str(need("grade")).upper()
    if grade not in GRADES:
        raise ScorecardError(
            f"scorecards[{idx}] ({raw.get('symbol', '?')}): grade '{grade}' not in {GRADES}"
        )
    raw_date = need("print_date")
    if isinstance(raw_date, _dt.date):
        print_date = raw_date
    else:
        try:
            print_date = _dt.date.fromisoformat(str(raw_date))
        except ValueError as e:
            raise ScorecardError(
                f"scorecards[{idx}] ({raw.get('symbol', '?')}): bad print_date '{raw_date}'"
            ) from e
    reaction = raw.get("price_reaction")
    if reaction is not None and not isinstance(reaction, (int, float)):
        raise ScorecardError(
            f"scorecards[{idx}] ({raw.get('symbol', '?')}): price_reaction must be numeric or null"
        )
    facts = raw.get("key_facts") or []
    if not isinstance(facts, list) or not all(isinstance(f, str) for f in facts):
        raise ScorecardError(
            f"scorecards[{idx}] ({raw.get('symbol', '?')}): key_facts must be a list of strings"
        )
    return Scorecard(
        symbol=str(need("symbol")).upper(),
        period=str(need("period")),
        print_date=print_date,
        grade=grade,
        headline=str(need("headline")),
        # card_doc is the DocPopup click target but a print can legitimately have NO prep card
        # (e.g. a spin-off stub graded straight off the 8-K); fall back to
        # take_doc so the block still clicks through to the narrative record. At least one of
        # the two must exist (a scorecard with no doc at all has no record to point at).
        card_doc=str(raw.get("card_doc") or raw.get("take_doc") or need("card_doc")),
        price_reaction=float(reaction) if reaction is not None else None,
        implied_move=_implied(raw, idx),
        held=bool(raw.get("held", False)),
        key_facts=[str(f) for f in facts],
        take_doc=str(raw["take_doc"]) if raw.get("take_doc") else None,
    )


def _implied(raw: dict[str, Any], idx: int) -> float | None:
    value = raw.get("implied_move")
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        raise ScorecardError(
            f"scorecards[{idx}] ({raw.get('symbol', '?')}): implied_move must be a positive number or null"
        )
    return float(value)


def load_scorecards(path: Path) -> list[Scorecard]:
    """Load + validate the registry. Newest print first (PENDING entries sort with their date,
    which is the *scheduled* print date — an upcoming card naturally leads the book)."""
    data = load_yaml(path.read_text()) or {}
    entries = data.get("scorecards")
    if entries is None:
        raise ScorecardError("registry has no top-level 'scorecards:' list")
    if not isinstance(entries, list):
        raise ScorecardError("'scorecards:' must be a list")
    cards = [_parse_entry(e, i) for i, e in enumerate(entries)]
    cards.sort(key=lambda c: (c.print_date, c.symbol), reverse=True)
    return cards


def to_contract(cards: list[Scorecard]) -> dict[str, Any]:
    """The dashboard/JSON contract: sorted cards + a by-grade summary for at-a-glance chips."""
    by_grade: dict[str, int] = {}
    for c in cards:
        by_grade[c.grade] = by_grade.get(c.grade, 0) + 1
    return {
        "scorecards": [c.to_dict() for c in cards],
        "summary": {"total": len(cards), "by_grade": by_grade},
    }


QUARTER = _dt.timedelta(weeks=13)


def next_print_from_cards(path: Path | None, symbol: str, today: _dt.date) -> _dt.date | None:
    """The symbol's next print, estimated from its newest scored print by stepping a quarter at a
    time until the date is not behind `today`. None when the registry has no card for the symbol.

    This is the offline estimate a pinned clock uses: a live earnings calendar answers for the real
    present, which is the wrong day for a pack whose clock is pinned to its own moment."""
    if path is None or not path.is_file():
        return None
    try:
        dates = [c.print_date for c in load_scorecards(path) if c.symbol == symbol]
    except ScorecardError:
        return None
    if not dates:
        return None
    nxt = max(dates)
    while nxt < today:
        nxt += QUARTER
    return nxt

