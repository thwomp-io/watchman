"""The Holdings tab: what was decided about each position, and whether anything has brought it back up.

The decisions are the reader's own, kept in one hand-written file (`finance/reference/
holdings-decisions.yaml`, or the path in `finance.global_settings.holdings.decisions`). This module joins
them to the live positions and to the share-of-risk figures; it decides nothing and fills nothing in.

    as_of: "2026-01-05"
    since: "2025-09-01"            # "added since" counts from the start of this day
    drawdown_limit_pct: 40         # the fall the reader said they could sit through
    basis_on_since: {AAA: 1200.00} # optional: cost basis at the start of `since`
    positions:
    - symbol: AAA
      decision: build              # build | hold | decide | leaving
      name: "Triple A"             # optional: a short name for the card
      job: "What it does for the book"
      quote: "the reader's words"
      quote_date: "2026-01-05"
      source: path/to/note.md#6    # the note the quote is in; after the # is a block in it
      revisit_if: null             # null = nobody has written it yet, and the tab says so
      revisit_words: reader        # who wrote it
      what_changed: price          # price | business | view
      decided: "2026-01-05"        # null = not discussed yet
    moves: [{from: [AAA], to: [BBB], usd: 500, state: ticket, ref: path/to/ticket.md}]
    checks: [{date: "2026-01-28", confirmed: false, label: "AAA report", symbols: [AAA]}]

An entry that cannot be read is named in a warning and the rest still loads. A held name with no entry
shows as not discussed; an entry for a name no longer held is left out.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from harness.errors import HarnessError
from harness.finance.risk import RiskReport
from harness.yamlio import load_yaml

Lane = Literal["build", "hold", "decide", "leaving"]
LANES: tuple[tuple[Lane, str], ...] = (
    ("build", "Build"), ("hold", "Hold"), ("decide", "To decide"), ("leaving", "Leaving"))
MARKET_FALL_PCT = 30


class _Entry(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Decision(_Entry):
    symbol: str = Field(min_length=1)
    decision: Lane
    name: str = ""
    job: str = ""
    quote: str | None = None
    quote_date: date | None = None
    source: str | None = None
    revisit_if: str | None = None
    revisit_words: str | None = None
    what_changed: Literal["price", "business", "view"] | None = None
    decided: date | None = None

    @field_validator("symbol")
    @classmethod
    def _upper(cls, v: str) -> str:
        return v.strip().upper()


class PlannedMove(_Entry):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    sells: list[str] = Field(alias="from", default_factory=list)
    buys: list[str] = Field(alias="to", default_factory=list)
    usd: float = Field(gt=0)
    state: Literal["ticket", "draft"]
    ref: str | None = None


class Check(_Entry):
    date: date
    confirmed: bool
    label: str = Field(min_length=1)
    symbols: list[str] = Field(default_factory=list)


class Decisions(BaseModel):
    """The file as read: every entry that parsed, and a sentence for each one that did not."""

    as_of: date | None = None
    since: date | None = None
    drawdown_limit_pct: float | None = None
    basis_on_since: dict[str, float] = Field(default_factory=dict)
    positions: list[Decision] = Field(default_factory=list)
    moves: list[PlannedMove] = Field(default_factory=list)
    checks: list[Check] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


# ————— what the tab reads —————


class Appraisal(BaseModel):
    """The entry appraisal against the projections bank, shown behind a click."""

    item_level: int
    entry_item_level: int
    entry_edge: int
    rarity: str
    as_of: str = ""
    provenance: str = ""


class HeldPosition(BaseModel):
    symbol: str
    name: str
    lane: Lane
    value: float
    money_pct: float
    risk_pct: float | None = None
    beta: float | None = None
    stand_in: str = ""
    shares: float = 0.0
    avg_cost: float | None = None
    gain_pct: float | None = None  # against cost
    day_pct: float | None = None
    day_estimated: bool = False  # a fund's move before its price is published
    added: float | None = None  # dollars bought since the file's `since`; None = nothing bought
    job: str = ""
    quote: str | None = None
    quote_date: str | None = None
    source: str | None = None
    revisit_if: str | None = None
    revisit_words: str | None = None
    what_changed: str | None = None
    discussed: bool = False
    appraisal: Appraisal | None = None
    appraisal_missing: str = ""  # why there is none


class LaneTotal(BaseModel):
    id: Lane
    label: str
    value: float
    pct: float
    count: int


class MoveView(BaseModel):
    sells: list[str]
    buys: list[str]
    usd: float
    state: str
    ref: str | None = None


class CheckView(BaseModel):
    date: str
    confirmed: bool
    label: str
    symbols: list[str]


class Fall(BaseModel):
    """What the account's beta says about one large market fall: a straight line, not a forecast."""

    market: str = "S&P 500"  # the index the fall is of
    market_pct: float
    account_pct: float | None = None
    limit_pct: float | None = None


class HoldingsView(BaseModel):
    """`hn finance holdings-view --json`."""

    today: str
    decisions_as_of: str | None = None
    since: str | None = None
    account: str = ""
    account_value: float = 0.0
    cash: float = 0.0
    day_usd: float | None = None
    day_pct: float | None = None
    price_basis: str = ""
    lanes: list[LaneTotal] = Field(default_factory=list)
    positions: list[HeldPosition] = Field(default_factory=list)
    fall: Fall
    risk_from: str = ""
    risk_to: str = ""
    moves: list[MoveView] = Field(default_factory=list)
    checks: list[CheckView] = Field(default_factory=list)
    risk_error: str = ""
    added_note: str = ""
    warnings: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


# ————— reading the file —————


def _why(exc: ValidationError) -> str:
    first = exc.errors()[0]
    where = ".".join(str(p) for p in first["loc"])
    return f"{where}: {first['msg']}" if where else str(first["msg"])


def _each[E: BaseModel](raw: object, model: type[E], what: str, title: Callable[[dict[str, Any]], object],
          warnings: list[str]) -> list[E]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        warnings.append(f"`{what}` is not a list, so none of it was read.")
        return []
    out = []
    for i, item in enumerate(raw, 1):
        label = (title(item) if isinstance(item, dict) else None) or f"number {i}"
        try:
            out.append(model.model_validate(item))
        except ValidationError as exc:
            warnings.append(f"{what}: {label} could not be read ({_why(exc)}).")
    return out


def _scalar(raw: dict[str, Any], key: str, kind: Callable[[Any], Any], warnings: list[str]) -> Any:
    value = raw.get(key)
    if value is None:
        return None
    try:
        return kind(value)
    except (TypeError, ValueError):
        warnings.append(f"`{key}` could not be read ({value!r}).")
        return None


def _day(v: Any) -> date:
    return v if isinstance(v, date) else date.fromisoformat(str(v))


def parse_decisions(raw: object) -> Decisions:
    """One bad entry costs only itself. A file that is not a map is an error: there is nothing to show."""
    if raw is None:
        return Decisions()
    if not isinstance(raw, dict):
        raise HarnessError("the holdings decisions file is not a map of keys",
                           hint="see `hn finance holdings-view --help`")
    warnings: list[str] = []
    basis: dict[str, float] = {}
    given = raw.get("basis_on_since") or {}
    if isinstance(given, dict):
        for symbol, usd in given.items():
            try:
                basis[str(symbol).upper()] = float(usd)
            except (TypeError, ValueError):
                warnings.append(f"basis_on_since: {symbol} is not a number.")
    else:
        warnings.append("`basis_on_since` is not a map of symbol to dollars.")
    positions = _each(raw.get("positions"), Decision, "positions", lambda d: d.get("symbol"), warnings)
    seen: dict[str, Decision] = {}
    for p in positions:
        if p.symbol in seen:
            warnings.append(f"positions: {p.symbol} appears twice; the first is shown.")
        seen.setdefault(p.symbol, p)
    return Decisions(
        as_of=_scalar(raw, "as_of", _day, warnings), since=_scalar(raw, "since", _day, warnings),
        drawdown_limit_pct=_scalar(raw, "drawdown_limit_pct", float, warnings), basis_on_since=basis,
        positions=list(seen.values()),
        moves=_each(raw.get("moves"), PlannedMove, "moves", lambda d: d.get("ref"), warnings),
        checks=_each(raw.get("checks"), Check, "checks", lambda d: d.get("label"), warnings),
        warnings=warnings)


def load_decisions(path: Path | None) -> Decisions:
    import yaml

    if path is None:
        return Decisions()
    try:
        raw = load_yaml(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise HarnessError(f"the holdings decisions file could not be read ({path.name}): {exc}") from exc
    return parse_decisions(raw)


# ————— the join —————

_SUFFIX = re.compile(r",?\s+(?:inc|corp|corporation|co|company|ltd|plc|holdings|& co)\.?$", re.I)


def short_name(name: str, symbol: str) -> str:
    """A ledger name without its notes in brackets or its corporate suffix: "Acme Corp (a note)" is "Acme"."""
    out = re.split(r"\s+[(—]", name.strip(), maxsplit=1)[0].strip()
    while (cut := _SUFFIX.sub("", out)) != out:
        out = cut
    return out or symbol


def added_since(
    basis_now: dict[str, float], bought: dict[str, float], basis_then: dict[str, float],
) -> tuple[dict[str, float], str]:
    """Dollars put into each name since a day, and a sentence when any of it is a weaker reading.

    `bought` is the ledger's buys since that day; a name without one was not added to, so a reinvested
    distribution never counts. With a recorded starting basis the answer is basis now less basis then,
    which holds even where the ledger's history is missing a fill."""
    out: dict[str, float] = {}
    weaker: list[str] = []
    for symbol, usd in bought.items():
        if symbol not in basis_now:
            continue
        if basis_then:
            out[symbol] = round(basis_now[symbol] - basis_then.get(symbol, 0.0), 2)
        else:
            out[symbol] = round(usd, 2)
            weaker.append(symbol)
    note = "Summed from the ledger's recorded buys, which can miss older ones." if weaker else ""
    return {s: v for s, v in out.items() if v > 0}, note


def build(
    decisions: Decisions,
    held: list[dict[str, Any]],
    risk: RiskReport | None,
    *,
    today: date,
    account: str,
    account_value: float,
    cash: float,
    days: dict[str, tuple[float | None, float, bool]] | None = None,
    added: dict[str, float] | None = None,
    added_note: str = "",
    appraisals: dict[str, dict[str, Any]] | None = None,
    risk_error: str = "",
    price_basis: str = "",
) -> HoldingsView:
    """Join the pieces. `held` rows carry symbol, name, value, shares, avg_cost and cost_basis; `days` is
    symbol → (percent, dollars, is an estimate). Pure: every live read is the caller's."""
    by_symbol = {d.symbol: d for d in decisions.positions}
    risks = {r.symbol: r for r in (risk.rows if risk else [])}
    days, added, appraisals = days or {}, added or {}, appraisals or {}
    positions: list[HeldPosition] = []
    for h in sorted(held, key=lambda r: -r["value"]):
        s = h["symbol"]
        d, r, a = by_symbol.get(s), risks.get(s), appraisals.get(s, {})
        cost = h.get("cost_basis") or 0.0
        day = days.get(s)
        positions.append(HeldPosition(
            symbol=s, name=(d.name if d and d.name else short_name(h.get("name") or s, s)),
            lane=d.decision if d else "decide", value=round(h["value"], 2),
            money_pct=round(h["value"] / account_value * 100, 1) if account_value else 0.0,
            risk_pct=r.risk_pct if r else None, beta=r.beta if r else None,
            stand_in=r.stand_in if r else "",
            shares=h.get("shares") or 0.0, avg_cost=h.get("avg_cost") or None,
            gain_pct=round((h["value"] / cost - 1) * 100, 1) if cost else None,
            day_pct=round(day[0], 2) if day and day[0] is not None else None,
            day_estimated=bool(day and day[2]),
            added=added.get(s), job=d.job if d else "", quote=d.quote if d else None,
            quote_date=d.quote_date.isoformat() if d and d.quote_date else None,
            source=d.source if d else None,
            revisit_if=d.revisit_if if d else None, revisit_words=d.revisit_words if d else None,
            what_changed=d.what_changed if d else None, discussed=bool(d and d.decided),
            appraisal=Appraisal(
                item_level=a["item_level"], entry_item_level=a["entry_item_level"],
                entry_edge=a["entry_edge"], rarity=a["rarity"], as_of=a.get("as_of") or "",
                provenance=a.get("provenance") or "",
            ) if a.get("appraised") else None,
            appraisal_missing="" if a.get("appraised") else str(a.get("unappraised_reason") or "no entry")))
    lanes = []
    for lane, label in LANES:
        mine = [p for p in positions if p.lane == lane]
        total = sum(p.value for p in mine)
        lanes.append(LaneTotal(id=lane, label=label, value=round(total, 2), count=len(mine),
                               pct=round(total / account_value * 100, 1) if account_value else 0.0))
    beta = risk.beta if risk else None
    moved = [days[p.symbol][1] for p in positions if p.symbol in days]
    before = account_value - sum(moved)
    return HoldingsView(
        today=today.isoformat(), decisions_as_of=decisions.as_of.isoformat() if decisions.as_of else None,
        since=decisions.since.isoformat() if decisions.since else None, account=account,
        account_value=round(account_value, 2), cash=round(cash, 2),
        day_usd=round(sum(moved), 2) if moved else None,
        day_pct=round(sum(moved) / before * 100, 2) if moved and before else None, price_basis=price_basis,
        lanes=lanes, positions=positions,
        fall=Fall(market="S&P 500" if risk is None or risk.market == "SPY" else risk.market,
                  market_pct=-MARKET_FALL_PCT,
                  account_pct=None if beta is None else round(-MARKET_FALL_PCT * beta, 1),
                  limit_pct=-abs(decisions.drawdown_limit_pct) if decisions.drawdown_limit_pct else None),
        risk_from=risk.start if risk else "", risk_to=risk.end if risk else "",
        moves=[MoveView(sells=m.sells, buys=m.buys, usd=m.usd, state=m.state, ref=m.ref)
               for m in decisions.moves],
        checks=[CheckView(date=c.date.isoformat(), confirmed=c.confirmed, label=c.label, symbols=c.symbols)
                for c in sorted(decisions.checks, key=lambda c: c.date) if c.date >= today],
        risk_error=risk_error, added_note=added_note if added else "", warnings=decisions.warnings,
        notes=list(risk.notes) if risk else [])
