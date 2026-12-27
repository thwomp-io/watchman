"""Scenario-grid projections — the deterministic data layer behind the Watchman PROJECTIONS tab.

The params registry (`finance/reference/projection-params.yaml`, tracker-resident; pack-overridable)
is a THIN machine projection authored by the agent (or you) at research time — one entry per
name, carrying the scenario inputs (forward EPS + a growth band + a multiple band) and their
provenance. The rich reasoning stays in the research artifact the entry points at; this module only
loads, validates, and runs the arithmetic (price = EPS × multiple, compounded per horizon). No
synthesis, no model in the loop (determinism doctrine — the same pattern as the print scorecards).

Honesty is structural, not decorative:
- every grid corner is a SCENARIO, never a forecast — the contract labels horizons ≤1y "estimate"
  and >1y "sketch" (bands compound wider the further out you look);
- params carry `as_of` + `provenance`; entries older than ~a quarter flag `stale` so the tab can
  dim them rather than render confident numbers off expired inputs;
- an entry whose company has reported since `as_of` is `overtaken` (see `bank`), the stronger of
  the two signals: the tab takes it out of the rarity census until it is re-anchored;
- prices are the latest trade during the regular session and that session's official close once it
  is over (`price_basis` says which), and degrade to the registry's `ref_price` with the source
  named (`price_source`), never silently.
"""

from __future__ import annotations

import datetime as _dt
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from harness import clock
from harness.yamlio import load_yaml

if TYPE_CHECKING:
    from harness.finance.bank import FilerCheck, PriceRange

# Horizons: (label, years). ≤1y renders as "estimate"; beyond that the compounding makes any
# point-band a sketch — the tier is part of the contract so every surface inherits the honesty.
HORIZONS: tuple[tuple[str, float], ...] = (
    ("6mo", 0.5),
    ("12mo", 1.0),
    ("24mo", 2.0),
    ("36mo", 3.0),
)
SKETCH_BEYOND_YEARS = 1.0
STALE_AFTER_DAYS = 100  # ~a quarter — params should be re-anchored at each print cycle
BAND_RULES = ("judgment", "bars")
# What the owner has decided about a name, apart from the values screen: declined (not wanted),
# no-new-money (kept, nothing added), waiting (interested, not yet).
RULING_KINDS = ("declined", "no-new-money", "waiting")
SECTOR_MAX = 32
QUOTE_MAX = 200


class ProjectionError(ValueError):
    """A malformed registry — raised with the offending entry named (fail loud, never guess)."""


@dataclass(frozen=True)
class Ruling:
    """The owner's decision on a name: which kind, when, in their words, and where it is recorded."""

    kind: str
    date: _dt.date
    quote: str
    source: str

    def to_dict(self) -> dict[str, str]:
        return {"kind": self.kind, "date": self.date.isoformat(), "quote": self.quote, "source": self.source}


@dataclass(frozen=True)
class ProjectionParams:
    """One name's scenario inputs, as authored by the agent at research time."""

    symbol: str
    fwd_eps: float  # next-12-months EPS estimate (basis stated in eps_basis)
    eps_basis: str  # e.g. "non-GAAP diluted, Q2A+Q3G annualized (latest 8-K)"
    growth_pct_low: float  # annual EPS growth band, in percent (e.g. 15 = 15%/yr)
    growth_pct_high: float
    # The forward-multiple band the market has recently paid / could pay. Authored under
    # band_rule "judgment"; under "bars" the verb computes it from the name's own 52-week closes
    # and these are an optional fallback for when the bars are unavailable.
    mult_low: float | None
    mult_mid: float | None
    mult_high: float | None
    ref_price: float | None  # price when params were authored — optional: an offline fallback only
    as_of: _dt.date
    provenance: str  # vault path of the research artifact the numbers derive from
    band_rule: str = "judgment"  # "judgment" | "bars"
    # A filer that reports in another currency: the currency, the rate fwd_eps was converted at,
    # where that rate came from and its date. Blank for a US filer.
    currency: str | None = None
    fx_rate: float | None = None
    fx_source: str | None = None
    fx_as_of: _dt.date | None = None
    notes: str | None = None
    # Values-screen status line, when the screen affects this name (e.g. excluded /
    # under review). Excluded names stay visible on the tab: the item
    # renders MARKED, never hidden — the screen gates what gets BOUGHT, not what gets seen.
    screen_note: str | None = None
    ruling: Ruling | None = None
    sector: str | None = None  # the business's sector, as the tab groups by it

    def to_dict(self) -> dict[str, Any]:
        return {
            "symbol": self.symbol,
            "fwd_eps": self.fwd_eps,
            "eps_basis": self.eps_basis,
            "growth_pct_low": self.growth_pct_low,
            "growth_pct_high": self.growth_pct_high,
            "mult_low": self.mult_low,
            "mult_mid": self.mult_mid,
            "mult_high": self.mult_high,
            "ref_price": self.ref_price,
            "as_of": self.as_of.isoformat(),
            "provenance": self.provenance,
            "band_rule": self.band_rule,
            "currency": self.currency,
            "fx_rate": self.fx_rate,
            "fx_source": self.fx_source,
            "fx_as_of": self.fx_as_of.isoformat() if self.fx_as_of else None,
            "notes": self.notes,
            "screen_note": self.screen_note,
            "ruling": self.ruling.to_dict() if self.ruling else None,
            "sector": self.sector,
        }


def _symbol(v: object, idx: int) -> str:
    """A ticker must load as a string. A number (an HK/TW code like 0700) or a boolean would be
    stringified into a symbol no quote ever matches — refuse it, naming the fix."""
    if not isinstance(v, str):
        raise ProjectionError(
            f"projections[{idx}]: symbol {v!r} loaded as {type(v).__name__}, not text — quote it "
            f'(symbol: "{v}")'
        )
    return v.upper()


def parse_ruling(raw: object, who: str = "ruling") -> Ruling:
    """A ruling as the registry writes one: {kind, date, quote, source}, every field required."""
    if not isinstance(raw, dict):
        raise ProjectionError(f"{who}: 'ruling' is {{kind, date, quote, source}} (got {raw!r})")
    unknown = set(raw) - {"kind", "date", "quote", "source"}
    if unknown:
        raise ProjectionError(f"{who}: 'ruling' has no field {', '.join(sorted(map(str, unknown)))}")
    if raw.get("kind") not in RULING_KINDS:
        raise ProjectionError(f"{who}: 'ruling' kind is one of {', '.join(RULING_KINDS)} "
                              f"(got {raw.get('kind')!r})")
    quote, source = (" ".join(str(raw.get(k) or "").split()) for k in ("quote", "source"))
    if not quote or not source:
        raise ProjectionError(f"{who}: 'ruling' needs a quote and a source")
    if len(quote) > QUOTE_MAX:
        raise ProjectionError(f"{who}: 'ruling' quote is at most {QUOTE_MAX} characters "
                              f"(it has {len(quote)})")
    when = raw.get("date")
    try:
        day = when if isinstance(when, _dt.date) else _dt.date.fromisoformat(str(when))
    except ValueError as e:
        raise ProjectionError(f"{who}: 'ruling' date must look like 2026-01-05 (got {when!r})") from e
    return Ruling(str(raw["kind"]), day, quote, source)


def parse_sector(raw: object, who: str = "sector") -> str:
    text = " ".join(str(raw).split())
    if not text or len(text) > SECTOR_MAX:
        raise ProjectionError(f"{who}: 'sector' is 1 to {SECTOR_MAX} characters (got {text!r})")
    return text


def _parse_entry(raw: dict[str, Any], idx: int) -> ProjectionParams:
    def need(key: str) -> Any:
        if key not in raw or raw[key] in (None, ""):
            raise ProjectionError(f"projections[{idx}]: missing required field '{key}'")
        return raw[key]

    def num(key: str) -> float:
        v = need(key)
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            raise ProjectionError(
                f"projections[{idx}] ({raw.get('symbol', '?')}): '{key}' must be numeric"
            )
        return float(v)

    who = f"projections[{idx}] ({raw.get('symbol', '?')})"

    def opt_num(key: str) -> float | None:
        return None if raw.get(key) in (None, "") else num(key)

    def day(key: str, v: object) -> _dt.date:
        if isinstance(v, _dt.date):
            return v
        try:
            return _dt.date.fromisoformat(str(v))
        except ValueError as e:
            raise ProjectionError(f"{who}: bad {key} '{v}'") from e

    as_of = day("as_of", need("as_of"))
    band_rule = str(raw.get("band_rule") or "judgment")
    if band_rule not in BAND_RULES:
        raise ProjectionError(f"{who}: 'band_rule' must be one of {', '.join(BAND_RULES)} (got {band_rule})")
    growth_low, growth_high = num("growth_pct_low"), num("growth_pct_high")
    if growth_low > growth_high:
        raise ProjectionError(
            f"projections[{idx}] ({raw.get('symbol', '?')}): growth band inverted "
            f"({growth_low} > {growth_high})"
        )
    # A judgment band is authored, so all three are required. A bars band is computed; the entry
    # may still carry all three as the fallback, never one or two.
    mults = [opt_num(k) for k in ("mult_low", "mult_mid", "mult_high")]
    if band_rule == "judgment" or any(m is not None for m in mults):
        mult_low, mult_mid, mult_high = num("mult_low"), num("mult_mid"), num("mult_high")
        if not (mult_low <= mult_mid <= mult_high):
            raise ProjectionError(
                f"{who}: multiple band must be low ≤ mid ≤ high (got {mult_low}/{mult_mid}/{mult_high})"
            )
        mults = [mult_low, mult_mid, mult_high]
    currency = str(raw["currency"]).upper() if raw.get("currency") else None
    fx_rate = opt_num("fx_rate")
    if fx_rate is not None and fx_rate <= 0:
        raise ProjectionError(f"{who}: 'fx_rate' must be positive")
    return ProjectionParams(
        symbol=_symbol(need("symbol"), idx),
        fwd_eps=num("fwd_eps"),
        eps_basis=str(need("eps_basis")),
        growth_pct_low=growth_low,
        growth_pct_high=growth_high,
        mult_low=mults[0],
        mult_mid=mults[1],
        mult_high=mults[2],
        ref_price=opt_num("ref_price"),
        as_of=as_of,
        provenance=str(need("provenance")),
        band_rule=band_rule,
        currency=currency,
        fx_rate=fx_rate,
        fx_source=str(raw["fx_source"]) if raw.get("fx_source") else None,
        fx_as_of=day("fx_as_of", raw["fx_as_of"]) if raw.get("fx_as_of") else None,
        notes=str(raw["notes"]) if raw.get("notes") else None,
        screen_note=str(raw["screen_note"]) if raw.get("screen_note") else None,
        ruling=parse_ruling(raw["ruling"], who) if raw.get("ruling") else None,
        sector=parse_sector(raw["sector"], who) if raw.get("sector") else None,
    )


def parse_entry(raw: dict[str, Any], idx: int = 0) -> ProjectionParams:
    """One entry, validated: the same check the registry load applies (a proposal uses it)."""
    return _parse_entry(raw, idx)


def load_params(path: Path) -> list[ProjectionParams]:
    """Load + validate the registry, alphabetical by symbol (the tab re-sorts as it likes)."""
    data = load_yaml(path.read_text()) or {}
    entries = data.get("projections")
    if entries is None:
        raise ProjectionError("registry has no top-level 'projections:' list")
    if not isinstance(entries, list):
        raise ProjectionError("'projections:' must be a list")
    params = [_parse_entry(e, i) for i, e in enumerate(entries)]
    params.sort(key=lambda p: p.symbol)
    return params


def resolve_band(p: ProjectionParams, rng: PriceRange | None) -> tuple[ProjectionParams | None, str]:
    """The entry with a concrete multiple band, and where the band came from. Pure.

    `band_rule: bars` computes it from the name's own 52-week closes: low and high are the
    lowest and highest close over forward EPS, mid is the strongest shelf (the support level with
    the most touches) over forward EPS, held inside the two. With no bars stored it falls back to
    the entry's own band when it carries one; with neither there is no band (None) and the caller
    says so."""
    authored = p.mult_low is not None
    if p.band_rule == "bars" and rng is not None and p.fwd_eps > 0:
        low, high = rng.low / p.fwd_eps, rng.high / p.fwd_eps
        mid = min(max((rng.shelf or (rng.low + rng.high) / 2) / p.fwd_eps, low), high)
        banded = replace(p, mult_low=round(low, 1), mult_mid=round(mid, 1), mult_high=round(high, 1))
        return banded, "bars"
    if authored:
        return p, "entry" if p.band_rule == "judgment" else "entry (no bars stored)"
    return None, "none (band_rule bars, no bars stored, and the entry carries no band)"


def resolve_all(
    params: list[ProjectionParams], ranges: Mapping[str, PriceRange] | None,
) -> list[ProjectionParams]:
    """Every entry that has a band, with that band made concrete (see `resolve_band`)."""
    ranges = ranges or {}
    banded = (resolve_band(p, ranges.get(p.symbol))[0] for p in params)
    return [b for b in banded if b is not None]


def grid_for(
    p: ProjectionParams, price: float, rng: PriceRange | None = None,
) -> list[dict[str, Any]]:
    """Public seam for sibling contracts (the holdings appraisal) — same arithmetic, one home. An
    entry with no band to compute from has no grid."""
    banded, _ = resolve_band(p, rng)
    return _grid_for(banded, price) if banded is not None else []


def _grid_for(
    p: ProjectionParams, price: float
) -> list[dict[str, Any]]:
    """The arithmetic core: per horizon, the market prices the then-forward EPS
    (fwd_eps compounded by the growth band) at each multiple corner. Corners pair
    conservatively — low growth × low multiple through high × high — so the band edges are
    genuine worst/best of the stated scenario space, with mid × mid as the center read."""
    grid: list[dict[str, Any]] = []
    assert p.mult_low is not None and p.mult_mid is not None and p.mult_high is not None  # resolve_band
    g_mid = (p.growth_pct_low + p.growth_pct_high) / 2
    for label, years in HORIZONS:
        corners = {
            "low": p.fwd_eps * (1 + p.growth_pct_low / 100) ** years * p.mult_low,
            "mid": p.fwd_eps * (1 + g_mid / 100) ** years * p.mult_mid,
            "high": p.fwd_eps * (1 + p.growth_pct_high / 100) ** years * p.mult_high,
        }
        grid.append(
            {
                "horizon": label,
                "years": years,
                "tier": "estimate" if years <= SKETCH_BEYOND_YEARS else "sketch",
                "price": {k: round(v, 2) for k, v in corners.items()},
                "return_pct": {
                    k: round((v / price - 1) * 100, 1) for k, v in corners.items()
                },
            }
        )
    return grid


# Rarity ladder — tiles classify by the 12mo MID-corner return into loot-style tiers, so the
# book can be scanned ("hunted") by item
# quality at a glance. Anchors: ~4-8% conservative ballast = rare/blue · 10-22% = epic ·
# 22%+ = legendary; the gaps close at the tier floors below. Classification is ENGINE-side so
# every surface agrees on what's legendary — never recomputed in a UI.
RARITY_LADDER: tuple[tuple[float, str], ...] = (
    (22.0, "legendary"),
    (10.0, "epic"),
    (4.0, "rare"),
    (0.0, "common"),
)


def classify_rarity(mid_12mo_return_pct: float) -> str:
    for floor, name in RARITY_LADDER:
        if mid_12mo_return_pct >= floor:
            return name
    return "poor"


def is_declined(entry: Mapping[str, Any]) -> bool:
    return bool(entry.get("ruling")) and entry["ruling"]["kind"] == "declined"


def build_contract(
    params: list[ProjectionParams],
    quotes: Mapping[str, float | tuple[float, str]],
    holdings: dict[str, float],
    today: _dt.date | None = None,
    filings: Mapping[str, FilerCheck] | None = None,
    ranges: Mapping[str, PriceRange] | None = None,
    defensive: Collection[str] = (),
) -> dict[str, Any]:
    """The dashboard/JSON contract. `quotes` maps symbol → price, or (price, basis) where the
    basis is "live", "close YYYY-MM-DD" or "last trade" (absent = degrade to
    ref_price, named); `holdings` maps symbol → avg cost for held names (from-basis returns);
    `filings` maps symbol → its newest results filing as last looked up (the bank's state file),
    which decides `overtaken`; `ranges` maps symbol → its stored 52-week closes and splits (the
    same state), which give the true range, a bars-rule band and the split check; `defensive`
    names the symbols on the defensive roster, which are tagged. Pure function —
    the service layer supplies the lookups, tests supply fixtures."""
    from harness.finance.bank import overtaken_fields

    today = today or clock.today()
    filings = filings or {}
    ranges = ranges or {}
    out: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for raw_p in params:
        rng = ranges.get(raw_p.symbol)
        banded, band_source = resolve_band(raw_p, rng)
        got = quotes.get(raw_p.symbol)
        live, basis = got if isinstance(got, tuple) else (got, "live")
        price, price_source = (
            (live, "close" if basis.startswith("close ") else basis) if live is not None
            else (raw_p.ref_price, "ref") if raw_p.ref_price is not None
            else (rng.last_close, "last close") if rng is not None
            else (None, "")
        )
        if banded is None or price is None:
            skipped.append({"symbol": raw_p.symbol, "reason": (
                f"no band: {band_source}" if banded is None
                else "no price: no live quote, no ref_price and no bars stored")})
            continue
        p = banded
        stale = (today - p.as_of).days > STALE_AFTER_DAYS
        grid = _grid_for(p, price)
        mid_12mo = next(r["return_pct"]["mid"] for r in grid if r["horizon"] == "12mo")
        splits = [s for s in (rng.splits if rng else []) if s.ex_date > p.as_of.isoformat()]
        entry: dict[str, Any] = {
            **p.to_dict(),
            "price": round(price, 2),
            "price_source": price_source,
            "price_basis": basis if live is not None else price_source,
            "fwd_multiple_now": round(price / p.fwd_eps, 1) if p.fwd_eps else None,
            "band_source": band_source,
            # The true 52-week closing range with its dates (None until the bars are stored), and
            # any split with an ex-date after as_of: the entry's per-share numbers predate it.
            "range_52w": rng.to_range() if rng is not None else None,
            "split_since": [s.model_dump() for s in splits],
            "stale": stale,
            # Overtaken = the company reported after as_of: the numbers predate a print. True,
            # false, or None with the reason when the filings could not decide it.
            **overtaken_fields(p.as_of, filings.get(p.symbol)),
            "held": p.symbol in holdings,
            "defensive": p.symbol in defensive,
            # The loot-tier read: item_level = the 12mo mid return (rounded), rarity from the
            # ladder above. A scannable convention, not a verdict — the disclaimer governs.
            "item_level": round(mid_12mo),
            "rarity": classify_rarity(mid_12mo),
            "grid": grid,
        }
        if p.symbol in holdings and holdings[p.symbol] > 0:
            cost = holdings[p.symbol]
            entry["basis"] = round(cost, 2)
            entry["basis_return_pct"] = round((price / cost - 1) * 100, 1)
        out.append(entry)
    return {
        "projections": out,
        "skipped": skipped,
        "summary": {
            "total": len(out),
            "skipped": len(skipped),
            "split_since": sum(1 for e in out if e["split_since"]),
            "held": sum(1 for e in out if e["held"]),
            "stale": sum(1 for e in out if e["stale"]),
            "overtaken": sum(1 for e in out if e["overtaken"]),
            "unchecked": sum(1 for e in out if e["overtaken"] is None),
            "declined": sum(1 for e in out if is_declined(e)),
            # Not counted: an overtaken entry, whose rarity rests on numbers a print has replaced, and
            # a declined one, which is not on offer whatever its level.
            "by_rarity": {
                r: n
                for r in ("legendary", "epic", "rare", "common", "poor")
                if (n := sum(1 for e in out if e["rarity"] == r and not e["overtaken"]
                             and not is_declined(e)))
            },
        },
        "disclaimer": (
            "Scenario grids from agent-authored params (growth × multiple bands) — "
            "surfaces to reason against, never forecasts; horizons beyond 1y are sketch-tier."
        ),
    }
