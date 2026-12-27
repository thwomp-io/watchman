"""Share of risk: how much of an account's day-to-day movement each holding accounts for.

A position's share of the money says how much is in it; its share of the risk says how much of the
account's swings come from it. Over a year of daily closes, a holding's share of the variance is

    value × cov(the holding's return, the book's dollar move) / var(the book's dollar move)

and the shares of the holdings measured add up to 100. A holding that tends to move against the rest
has a share near or below zero. The book is today's holdings at today's values, held constant through
the year: it describes what is owned now, not what the account went through.

Beta is each holding's slope against a market index over the same days; the account's beta weighs them
by value over the whole account, so cash counts as zero.

A mutual fund has no daily closes on an exchange feed, so config can name what stands in for it:

    finance.global_settings.holdings.stand_ins:
      FUNDX: {SPY: 0.6, EFA: 0.4}

Pure arithmetic over closes the caller supplies. It looks back one year and predicts nothing.
"""

from __future__ import annotations

import math

from pydantic import BaseModel, Field

from harness.errors import HarnessError

TRADING_DAYS = 252
MAX_UNREAD_PCT = 5.0  # past this much of the account unmeasured, its beta would mislead
MIN_SESSIONS = 200  # a name with fewer closes would cut the common window short for every other name


class RiskRow(BaseModel):
    """One holding's money and risk, each as a percent."""

    symbol: str
    value: float
    money_pct: float  # of the whole account, cash included
    risk_pct: float | None = None  # of the measured book's variance; None = not measured (see the notes)
    beta: float | None = None
    vol_pct: float | None = None  # annualized
    stand_in: str = ""  # "60% SPY, 40% EFA" when closes were stood in for


class RiskReport(BaseModel):
    """`hn finance risk --json`."""

    account: str = ""
    account_value: float = 0.0
    market: str = "SPY"
    start: str = ""
    end: str = ""
    sessions: int = 0
    beta: float | None = None  # the whole account's, cash included
    day_usd: float | None = None  # one standard deviation of the book's daily dollar move
    rows: list[RiskRow] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


StandIns = dict[str, dict[str, float]]


def stand_ins_from_config(raw: object) -> StandIns:
    """The configured stand-ins, or an error that names the entry. The weights of one add up to 1."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise HarnessError("holdings.stand_ins: a map of fund to {symbol: weight}")
    out: StandIns = {}
    for fund, parts in raw.items():
        try:
            weights = {str(s).upper(): float(w) for s, w in parts.items()}
        except (AttributeError, TypeError, ValueError) as exc:
            raise HarnessError(f"holdings.stand_ins.{fund}: a map of symbol to weight") from exc
        whole = math.isclose(sum(weights.values()), 1, abs_tol=0.005)
        if not whole or any(w <= 0 for w in weights.values()):
            raise HarnessError(f"holdings.stand_ins.{fund}: the weights are positive and add up to 1")
        out[str(fund).upper()] = weights
    return out


def wanted(symbols: list[str], stand_ins: StandIns, market: str) -> list[str]:
    """Every symbol whose closes the measure needs."""
    need = [market]
    for s in symbols:
        need += list(stand_ins[s]) if s in stand_ins else [s]
    return list(dict.fromkeys(need))


def _mean(xs: list[float]) -> float:
    return sum(xs) / len(xs)


def _cov(xs: list[float], ys: list[float]) -> float:
    mx, my = _mean(xs), _mean(ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys, strict=True)) / (len(xs) - 1)


def measure(
    values: dict[str, float],
    closes: dict[str, dict[str, float]],
    *,
    account: str,
    account_value: float,
    stand_ins: StandIns | None = None,
    market: str = "SPY",
) -> RiskReport:
    """`values` is each holding's market value; `closes` is symbol → {date: close}, stand-ins and the
    market included. A holding without a year of closes keeps its money share, is left out of the
    risk arithmetic, and is named in the notes."""
    stand_ins = stand_ins or {}
    out = RiskReport(account=account, account_value=round(account_value, 2), market=market)
    if account_value <= 0:
        out.notes.append("The account has no value to take a share of.")
        return out
    enough = {s for s, series in closes.items() if len(series) >= MIN_SESSIONS}
    needs = {s: list(stand_ins.get(s, {s: 1.0})) for s in values}
    measured = [s for s in values if values[s] > 0 and all(n in enough for n in needs[s])]
    short = [s for s in values if s not in measured]
    if short:
        out.notes.append(f"Not in the risk figures (under a year of closes): {', '.join(sorted(short))}.")
    for s in measured:
        if s in stand_ins:
            out.notes.append(f"{s} has no daily closes; {_mix(stand_ins[s])} stands in for it.")

    series = {n for s in measured for n in needs[s]} | ({market} if market in enough else set())
    days = sorted(set.intersection(*(set(closes[n]) for n in series))) if series else []
    stats: dict[str, tuple[float, float | None, float]] = {}
    if measured and len(days) > 2:
        pairs = list(zip(days, days[1:], strict=False))
        ret = {n: [closes[n][b] / closes[n][a] - 1 for a, b in pairs] for n in series}
        mix = {s: stand_ins.get(s, {s: 1.0}) for s in measured}
        own = {s: [sum(w * ret[n][i] for n, w in mix[s].items()) for i in range(len(pairs))]
               for s in measured}
        book = [sum(values[s] * own[s][i] for s in measured) for i in range(len(days) - 1)]
        var = _cov(book, book)
        base = ret.get(market)
        var_market = _cov(base, base) if base else 0.0
        out.start, out.end, out.sessions = days[0], days[-1], len(pairs)
        out.day_usd = round(math.sqrt(var), 2)
        for s in measured:
            beta = _cov(own[s], base) / var_market if base and var_market else None
            stats[s] = (values[s] * _cov(own[s], book) / var * 100 if var else 0.0, beta,
                        math.sqrt(_cov(own[s], own[s]) * TRADING_DAYS) * 100)
        betas = {s: b for s, (_, b, _) in stats.items() if b is not None}
        unread = sum(values[s] for s in values if s not in betas) / account_value * 100
        if betas and unread > MAX_UNREAD_PCT:
            # counting an unread holding as zero would make the account look calmer than it is
            out.notes.append(f"No beta for the whole account: {unread:.0f}% of it has no measured beta.")
        elif betas:
            out.beta = round(sum(values[s] * b for s, b in betas.items()) / account_value, 3)
        else:
            out.notes.append(f"No closes for {market}, so no beta.")
    elif measured:
        out.notes.append("The holdings share too few sessions to measure.")

    for s, v in values.items():
        risk, beta, vol = stats.get(s, (None, None, None))
        out.rows.append(RiskRow(
            symbol=s, value=round(v, 2), money_pct=round(v / account_value * 100, 1),
            risk_pct=None if risk is None else round(risk, 1), beta=None if beta is None else round(beta, 2),
            vol_pct=None if vol is None else round(vol, 1),
            stand_in=_mix(stand_ins[s]) if s in stand_ins and s in stats else ""))
    out.rows.sort(key=lambda r: -r.value)
    return out


def _mix(parts: dict[str, float]) -> str:
    return ", ".join(f"{w:.0%} {s}" for s, w in parts.items())
