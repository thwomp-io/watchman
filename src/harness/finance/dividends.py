"""Dividends on the held book: ex-dates, pay dates, the cash to expect, and what they do to an order.

Small cash surprises recur: a money-market balance that grew by an amount nobody logged, a resting
buy limit that a broker lowered overnight. Both are usually a dividend. This lists, for every held
or ordered name, the dividends around today (recently ex or paid, and upcoming) with the cash each
should bring, and names two side effects:

- **Expected cash** = the shares held BEFORE the ex-date × the rate, paid on the pay date. Shares
  bought on or after the ex-date do not earn it, so buys in the ledger's history dated from the
  ex-date on are taken off today's count. (Sales are not in that history: a name sold since its
  ex-date reads low. The row says how its share count was reached.)
- **A resting buy limit**: many brokers lower a good-til-cancelled buy limit by the dividend on
  the ex-date, rounded up to the cent. A resting buy placed before an ex-date gets that change
  named, as expected or as already due.

Splits and name changes on the same names are flagged too. Source: the market-data provider's
corporate-actions endpoint (a pack's fixture offline). A foreign issuer's rate is a converted
figure and is marked approximate. Mutual funds and money-market funds are not covered. Observation
only: no yield screens, no reinvestment modelling.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any

LOOKBACK_DAYS = 60  # how far back an ex-date or pay date is still listed
PAY_LAG_DAYS = 75  # how far past the last ex-date wanted the request reaches (the gap to payment)


@dataclass
class Dividend:
    symbol: str
    ex_date: str
    pay_date: str
    rate: float
    shares: float  # held before the ex-date
    expected_cash: float
    status: str  # "upcoming" (ex-date ahead) | "ex" (ex, not yet paid) | "paid"
    days_to_ex: int  # negative once ex
    days_to_pay: int
    special: bool = False
    foreign: bool = False  # the rate is a converted figure: approximate
    shares_note: str = ""  # how the share count was reached, when it is not today's
    order_note: str = ""  # a resting buy this ex-date touches


@dataclass
class Action:
    kind: str  # forward_split | reverse_split | name_change
    symbol: str
    date: str
    detail: str


@dataclass
class Board:
    as_of: str
    dividends: list[Dividend] = field(default_factory=list)
    actions: list[Action] = field(default_factory=list)
    by_pay_month: dict[str, float] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


def limit_change(rate: float) -> float:
    """What a dividend takes off a resting buy limit: the rate rounded UP to the cent."""
    return math.ceil(round(rate * 100, 6)) / 100


def shares_before(current: float, buys: list[tuple[date, float]], ex: date) -> tuple[float, str]:
    """(shares held before `ex`, a note when that differs from today's count). `buys` are the
    ledger's dated buys for the symbol."""
    later = sum(qty for day, qty in buys if day >= ex)
    if not later:
        return current, ""
    held = max(0.0, current - later)
    return held, f"{current:g} held today less {later:g} bought on or after the ex-date"


def _date(row: dict[str, Any], key: str) -> date | None:
    try:
        return date.fromisoformat(str(row.get(key) or ""))
    except ValueError:
        return None


def build(
    actions: dict[str, list[dict[str, Any]]], holdings: dict[str, float],
    buys: dict[str, list[tuple[date, float]]], orders: list[Any], today: date, days: int,
) -> Board:
    """The board from raw corporate actions (pure). `holdings` is symbol → shares today; `orders`
    carry symbol, side, limit, placed, expires."""
    board = Board(as_of=today.isoformat())
    horizon, floor = today + timedelta(days=days), today - timedelta(days=LOOKBACK_DAYS)
    for row in actions.get("cash_dividends") or []:
        sym = str(row.get("symbol") or "").upper()
        ex, pay = _date(row, "ex_date"), _date(row, "payable_date")
        try:
            rate = float(row["rate"])
        except (KeyError, TypeError, ValueError):
            continue
        if ex is None or ex > horizon or max(ex, pay or ex) < floor:
            continue
        shares, note = shares_before(holdings.get(sym, 0.0), buys.get(sym) or [], ex)
        status = "upcoming" if ex > today else "paid" if pay is not None and pay <= today else "ex"
        order_note = ""
        for o in orders:
            if str(o.symbol).upper() != sym or str(o.side).lower() != "buy":
                continue
            placed, expires = _as_date(o.placed), _as_date(o.expires)
            if (placed is not None and placed >= ex) or (expires is not None and expires < ex):
                continue
            cut = limit_change(rate)
            if ex > today:
                effect = f"lowers the limit by about {cut:.2f} on the ex-date"
            else:
                effect = (f"lowered the limit by about {cut:.2f} on the ex-date; confirm the ledger "
                          "carries the new limit")
            order_note = f"resting buy at {float(o.limit):,.2f}: a broker that adjusts for dividends {effect}"
        if not shares and not order_note:
            continue  # a watched or banked name with nothing at stake
        board.dividends.append(Dividend(
            symbol=sym, ex_date=ex.isoformat(), pay_date=pay.isoformat() if pay else "", rate=rate,
            shares=shares, expected_cash=round(shares * rate, 2), status=status,
            days_to_ex=(ex - today).days, days_to_pay=(pay - today).days if pay else 0,
            special=bool(row.get("special")), foreign=bool(row.get("foreign")),
            shares_note=note, order_note=order_note,
        ))
    board.dividends.sort(key=lambda d: (d.pay_date or d.ex_date, d.symbol))
    for d in board.dividends:
        if d.pay_date and d.expected_cash:
            month = d.pay_date[:7]
            board.by_pay_month[month] = round(board.by_pay_month.get(month, 0.0) + d.expected_cash, 2)
    for kind in ("forward_splits", "reverse_splits", "name_changes"):
        for row in actions.get(kind) or []:
            day = _date(row, "ex_date") or _date(row, "process_date")
            if day is None or day < floor:
                continue
            sym = str(row.get("symbol") or row.get("old_symbol") or "").upper()
            if kind == "name_changes":
                detail = f"{row.get('old_symbol', sym)} becomes {row.get('new_symbol', '?')}"
            else:
                detail = f"{row.get('new_rate', '?')} for {row.get('old_rate', '?')}"
            board.actions.append(Action(kind.rstrip("s"), sym, day.isoformat(), detail))
    board.actions.sort(key=lambda a: (a.date, a.symbol))
    if any(d.foreign for d in board.dividends):
        board.notes.append("A foreign issuer's rate is a converted figure: its cash is approximate.")
    board.notes.append("Expected cash counts shares held before the ex-date. Mutual funds and money-market "
                       "funds are not covered. Observation only.")
    return board


def _as_date(value: object) -> date | None:
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def display_rows(board: Board) -> list[dict[str, str]]:
    rows = []
    for d in board.dividends:
        marks = ("special" if d.special else "", "approx (foreign)" if d.foreign else "", d.order_note)
        flags = " · ".join(x for x in marks if x)
        states = {"upcoming": f"ex in {d.days_to_ex}d", "ex": f"pays in {d.days_to_pay}d", "paid": "paid"}
        when = states[d.status]
        rows.append({"symbol": d.symbol, "ex": d.ex_date, "pay": d.pay_date, "rate": f"{d.rate:g}",
                     "shares": f"{d.shares:g}", "cash": f"${d.expected_cash:,.2f}", "status": when,
                     "note": flags})
    return rows


def payload(board: Board) -> dict[str, Any]:
    out = asdict(board)
    out["rows"] = display_rows(board)
    return out
