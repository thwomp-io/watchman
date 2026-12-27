"""The Pay tab's contract: every cached ladder with a pay split, on terms that compare across companies.

Liquid pay = base + bonus + stock, where the stock counts only if it trades publicly. The figures are the
site's averages for a level, so a level's total here is an average and sits beside its median.

A company's Staff level is often not named by any source. The band picker then guesses, by years of
experience or by the first level paying above the anchor, and ranking such a pick by pay is circular: a
guess is marked `confirmed: false` and the tab lists it apart.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

GUESSES = ("anchor-heuristic", "yoe", "next-above-staff")


class PayLevel(BaseModel):
    level: str
    title: str | None
    base: int
    bonus: int
    stock: int
    total: int  # base + bonus + stock, all averages
    liquid: int  # the part that can be spent or sold
    median: int
    p10: int | None
    p90: int | None


class PaySeat(BaseModel):
    level: str
    confirmed: bool  # False = no source names this level; the engine guessed


class PayCompany(BaseModel):
    company: str
    slug: str
    on_watchlist: bool
    ticker: str  # "" = private
    parent: str  # the listed parent whose stock it pays in, if that is why it is liquid
    fetched: str
    doc: str | None
    url: str
    seats: dict[str, PaySeat]
    places: dict[str, list[PayLevel]]


class PayTotal(BaseModel):
    """A company with a median on file but no split between cash and stock."""

    company: str
    median: int
    fetched: str


class PayOption(BaseModel):
    key: str
    label: str


class PayView(BaseModel):
    companies: list[PayCompany] = Field(default_factory=list)
    totals_only: list[PayTotal] = Field(default_factory=list)
    no_level_data: list[str] = Field(default_factory=list)
    seats: list[PayOption] = Field(default_factory=list)
    places: list[PayOption] = Field(default_factory=list)
    default_seat: str = ""
    anchor: int | None = None
    target: int | None = None  # the liquid pay the user is aiming for
    attribution: str = ""


def _levels(levels: list[dict[str, Any]], *, listed: bool) -> list[PayLevel]:
    out = []
    for lv in levels:
        if not lv.get("base"):
            continue
        base, bonus, stock = int(lv["base"]), int(lv.get("bonus") or 0), int(lv.get("stock") or 0)
        out.append(PayLevel(
            level=lv["level"], title=lv.get("title"), base=base, bonus=bonus, stock=stock,
            total=base + bonus + stock, liquid=base + bonus + (stock if listed else 0),
            median=lv["median_tc"], p10=lv.get("p10_tc"), p90=lv.get("p90_tc"),
        ))
    return out


def build_pay(
    ladders: list[dict[str, Any]],
    elsewhere: dict[str, dict[str, list[dict[str, Any]]]],
    *,
    band_words: list[str],
    anchor: int | None,
    target: int | None,
    attribution: str,
) -> PayView:
    """`ladders` = the contract's rows, one per company; `elsewhere` = slug → place → levels, for the
    places a company was also fetched for."""
    first = band_words[0] if band_words else "staff"
    below = "senior" if first == "staff" else f"below-{first}"
    view = PayView(
        seats=[PayOption(key=below, label="Senior" if first == "staff" else f"Below {first}")]
        + [PayOption(key=w, label=w.capitalize()) for w in band_words],
        default_seat=first, anchor=anchor, target=target, attribution=attribution,
    )
    seen: dict[str, None] = {}
    for d in ladders:
        name = str(d["company"])
        if name == d["slug"]:
            name = " ".join(w.capitalize() for w in name.split("-"))
        seats = {
            band: PaySeat(level=spec["level"], confirmed=spec["basis"] not in GUESSES)
            for band, spec in d["bands"].items()
        }
        order = [lv["level"] for lv in d["levels"]]
        if first in seats and (i := order.index(seats[first].level)) > 0:
            seats[below] = PaySeat(level=order[i - 1], confirmed=seats[first].confirmed)
        listed = bool(d["ticker"] or d["parent"])
        places = {
            place: got
            for place, levels in {d["location"]: d["levels"], **elsewhere.get(d["slug"], {})}.items()
            if (got := _levels(levels, listed=listed))
        }
        if places:
            seen.update(dict.fromkeys(places))
            view.companies.append(PayCompany(
                company=name, slug=d["slug"], on_watchlist=d["on_watchlist"],
                ticker=d["ticker"] or d["parent_ticker"], parent=d["parent"], fetched=d["fetched_at"][:10],
                doc=d["doc"], url=d["url"], seats=seats, places=places,
            ))
            continue
        pick = next((lv for lv in d["levels"] if first in seats and lv["level"] == seats[first].level), None)
        if pick:
            view.totals_only.append(
                PayTotal(company=name, median=pick["median_tc"], fetched=d["fetched_at"][:10])
            )
        else:
            view.no_level_data.append(name)
    view.totals_only.sort(key=lambda t: -t.median)
    order_of = sorted(seen, key=lambda p: (p != "united-states", p))
    view.places = [PayOption(key=p, label=p.replace("-", " ").title()) for p in order_of]
    return view
