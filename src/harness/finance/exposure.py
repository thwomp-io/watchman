"""Exposure groups: how much of an account sits in a named set of holdings.

A plan often quotes one number for a theme ("technology is 30% of the account, 40% counting the
fund's holdings"). Recomputed by hand it drifts. Here a group is declared once in config and
one verb prints its dollars and its share of the account, directly held and again with a stated
fraction of each fund counted in.

Config: `finance.global_settings.exposure` in `harness.yaml`:

    exposure:
      stale_days: 100              # a look-through fraction older than this is marked (default 100)
      groups:
        - id: chips
          label: "Semiconductors"
          symbols: [NVDA, AVGO]
          account: brokerage       # optional; default: the account holding most of the group's dollars
          look_through:
            - {fund: SMH, fraction: 1.0, as_of: 2026-06-30, note: "a chip fund"}
            - {fund: QQQ, fraction: 0.22, as_of: 2026-06-30}

The share is of the ACCOUNT's value (every position in it that has a value, cash included), the
same denominator the allocation bands use, so a group's share and a band's share can be compared.
A fraction is a number the reader maintains (a fund's sector weight from its latest holdings
report); the verb multiplies, labels its age and never looks it up. Nothing here is advice.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

DEFAULT_STALE_DAYS = 100


class ExposureError(ValueError):
    """An exposure entry that cannot be read as written."""


@dataclass(frozen=True)
class LookThrough:
    fund: str
    fraction: float
    as_of: date | None = None
    note: str = ""


@dataclass(frozen=True)
class Group:
    id: str
    label: str
    symbols: tuple[str, ...]
    account: str = ""
    look_through: tuple[LookThrough, ...] = ()


@dataclass
class Member:
    symbol: str
    value: float | None  # None = not held in the account (or no value)
    pct_of_account: float | None
    pct_of_group: float | None
    valuation: str = ""  # live | last_known | static
    as_of: str = ""  # a last-known value's date


@dataclass
class FundSlice:
    fund: str
    fraction: float
    fraction_as_of: str
    stale: bool  # the fraction is older than the stale line, or has no date
    fund_value: float | None
    value: float | None  # fraction × fund_value
    pct_of_account: float | None
    valuation: str = ""
    as_of: str = ""
    note: str = ""


@dataclass
class GroupResult:
    id: str
    label: str
    account: str
    account_value: float
    direct_value: float
    direct_pct: float | None
    look_through_value: float
    total_value: float
    total_pct: float | None
    members: list[Member] = field(default_factory=list)
    funds: list[FundSlice] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def _group(raw: object, index: int) -> Group:
    if not isinstance(raw, dict) or not str(raw.get("id") or "").strip():
        raise ExposureError(f"exposure.groups[{index}]: each group needs an id")
    gid = str(raw["id"]).strip()
    symbols = raw.get("symbols")
    if not isinstance(symbols, list) or not symbols:
        raise ExposureError(f"{gid}: symbols is a list with at least one symbol")
    funds = []
    for item in raw.get("look_through") or []:
        if not isinstance(item, dict) or not item.get("fund") or item.get("fraction") is None:
            raise ExposureError(f"{gid}: each look_through entry needs fund and fraction")
        try:
            fraction = float(item["fraction"])
            when = item.get("as_of")
            as_of = when if isinstance(when, date) or when is None else date.fromisoformat(str(when))
        except (TypeError, ValueError) as exc:
            raise ExposureError(f"{gid}: look_through {item.get('fund')}: {exc}") from exc
        if not 0 <= fraction <= 1:
            raise ExposureError(f"{gid}: look_through {item['fund']}: fraction is between 0 and 1")
        funds.append(LookThrough(str(item["fund"]).upper(), fraction, as_of, str(item.get("note") or "")))
    members = tuple(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
    overlap = sorted(set(members) & {f.fund for f in funds})
    if overlap:
        raise ExposureError(f"{gid}: {', '.join(overlap)} is both a member and a look-through fund")
    return Group(id=gid, label=str(raw.get("label") or gid), symbols=members,
                 account=str(raw.get("account") or "").strip(), look_through=tuple(funds))


def groups_from_config(raw: object) -> tuple[list[Group], int]:
    """(the configured groups, the stale line in days). Nothing configured is an empty list."""
    if raw is None:
        return [], DEFAULT_STALE_DAYS
    if not isinstance(raw, dict):
        raise ExposureError("exposure must be a mapping with a groups list")
    entries = raw.get("groups") or []
    if not isinstance(entries, list):
        raise ExposureError("exposure.groups must be a list")
    groups = [_group(item, i) for i, item in enumerate(entries)]
    ids = [g.id for g in groups]
    twice = sorted({i for i in ids if ids.count(i) > 1})
    if twice:
        raise ExposureError(f"exposure group ids used twice: {', '.join(twice)}")
    try:
        stale_days = int(raw.get("stale_days") or DEFAULT_STALE_DAYS)
    except (TypeError, ValueError) as exc:
        raise ExposureError(f"exposure.stale_days: {exc}") from exc
    return groups, stale_days


def _pct(part: float | None, whole: float) -> float | None:
    return round(part / whole * 100, 2) if part is not None and whole else None


def compute(
    group: Group, positions: list[Any], today: date, stale_days: int = DEFAULT_STALE_DAYS
) -> GroupResult:
    """One group against the valued positions (pure). `positions` carry symbol, account,
    market_value, valuation, as_of."""
    valued = [p for p in positions if p.market_value is not None]
    totals: dict[str, float] = {}
    for p in valued:
        totals[p.account] = totals.get(p.account, 0.0) + float(p.market_value)
    wanted = set(group.symbols)
    account = group.account
    if not account:  # the account holding most of the group's dollars
        held: dict[str, float] = {}
        for p in valued:
            if p.symbol in wanted:
                held[p.account] = held.get(p.account, 0.0) + float(p.market_value)
        account = max(held, key=lambda a: held[a]) if held else ""
    notes: list[str] = []
    if account and account not in totals:
        notes.append(f"no valued position in account {account!r}")
    account_value = round(totals.get(account, 0.0), 2)
    here: dict[str, list[Any]] = {}
    for p in valued:
        if p.account == account:
            here.setdefault(p.symbol, []).append(p)
    members, direct = [], 0.0
    for sym in group.symbols:
        rows = here.get(sym) or []
        value = round(sum(float(p.market_value) for p in rows), 2) if rows else None
        direct += value or 0.0
        members.append(Member(sym, value, _pct(value, account_value), None,
                              rows[0].valuation if rows else "", rows[0].as_of if rows else ""))
    for m in members:
        m.pct_of_group = _pct(m.value, direct) if m.value is not None else None
    absent = [m.symbol for m in members if m.value is None]
    if absent:
        notes.append(f"not held in {account or 'any account'}: {', '.join(absent)}")
    funds, through = [], 0.0
    for lt in group.look_through:
        rows = here.get(lt.fund) or []
        fund_value = round(sum(float(p.market_value) for p in rows), 2) if rows else None
        value = round(fund_value * lt.fraction, 2) if fund_value is not None else None
        through += value or 0.0
        stale = lt.as_of is None or (today - lt.as_of).days > stale_days
        funds.append(FundSlice(
            fund=lt.fund, fraction=lt.fraction, fraction_as_of=lt.as_of.isoformat() if lt.as_of else "",
            stale=stale, fund_value=fund_value, value=value, pct_of_account=_pct(value, account_value),
            valuation=rows[0].valuation if rows else "", as_of=rows[0].as_of if rows else "", note=lt.note,
        ))
        if fund_value is None:
            notes.append(f"look-through fund {lt.fund} is not held in {account or 'any account'}")
        elif stale:
            age = f"dated {lt.as_of}" if lt.as_of else "undated"
            notes.append(f"{lt.fund}'s fraction is {age}: older than {stale_days} days, refresh it")
    direct, through = round(direct, 2), round(through, 2)
    total = round(direct + through, 2)
    return GroupResult(
        id=group.id, label=group.label, account=account, account_value=account_value,
        direct_value=direct, direct_pct=_pct(direct, account_value), look_through_value=through,
        total_value=total, total_pct=_pct(total, account_value), members=members, funds=funds, notes=notes,
    )


def display_rows(results: list[GroupResult]) -> list[dict[str, str]]:
    """Plain cells for a table: one line per group, then its members and fund slices."""

    def money(v: float | None) -> str:
        return "—" if v is None else f"${v:,.0f}"

    def pct(v: float | None) -> str:
        return "—" if v is None else f"{v:.1f}%"

    rows = []
    for r in results:
        rows.append({"group": r.label, "holding": "directly held", "value": money(r.direct_value),
                     "share": pct(r.direct_pct), "note": f"of {r.account} ({money(r.account_value)})"})
        if r.funds:
            rows.append({"group": "", "holding": "with fund look-through", "value": money(r.total_value),
                         "share": pct(r.total_pct), "note": ""})
        for m in r.members:
            rows.append({"group": "", "holding": m.symbol, "value": money(m.value),
                         "share": pct(m.pct_of_account), "note": "" if m.value is not None else "not held"})
        for f in r.funds:
            note = f"{f.fraction:.0%} of {f.fund}"
            if f.fraction_as_of:
                note += f", as of {f.fraction_as_of}"
            rows.append({"group": "", "holding": f"{f.fund} (part)", "value": money(f.value),
                         "share": pct(f.pct_of_account), "note": note + (" · STALE" if f.stale else "")})
    return rows


def payload(results: list[GroupResult], today: date) -> dict[str, Any]:
    return {
        "as_of": today.isoformat(),
        "groups": [asdict(r) for r in results],
        "rows": display_rows(results),
        "notes": ["A share is of the account's whole value. A fund's fraction is a config number with "
                  "its own date. Observation only, never a recommendation."],
    }
