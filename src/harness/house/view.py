"""The House tab's contract: everything the page needs, from the stored parts, the ledger and the settings.

The page's three controls (price, down payment, rate) and its filters change many times a second, so the
arithmetic they drive runs in the page. What does not depend on them is worked out here: each zip's
change over the year, the payment on the typical home, the similar sales beside each listing, the
money that could be used. Every part carries its own status; one that failed or was never fetched leaves
the rest standing.
"""

from __future__ import annotations

from datetime import date
from pathlib import Path
from statistics import mean, median
from typing import Any

from pydantic import BaseModel, Field

from harness import clock
from harness.errors import HarnessError
from harness.house import alerts, store
from harness.house import listings as ls
from harness.house.config import HouseConfig
from harness.house.sources.zillow import MARKET

SIMILAR_SQFT, SIMILAR_LOT, SIMILAR_MIN = 0.15, (0.6, 1.7), 5
SALE_COLUMNS = ("zip", "date", "price", "sqft", "lot", "beds", "baths", "built", "renovated",
                "address", "garage")
_TYPICAL_DOWN = 0.2


class Status(BaseModel):
    ok: bool  # there is something to show
    fetched: str = ""  # the day the figures were last fetched
    error: str = ""  # why the newest attempt failed; the figures are then the last good ones


class Zip(BaseModel):
    zip: str
    city: str
    county: str
    has_sales: bool  # a county whose sales can be read
    value: int
    year_change: float | None
    geometry: dict[str, Any]


class Reading(BaseModel):
    key: str
    label: str
    format: str
    from_zero: bool
    months: list[tuple[str, float]]


class Payment(BaseModel):
    """The loan payment on the area's typical home in one month, 20% down at that month's rate."""

    month: str
    value: int
    rate: float
    payment: int


class MonthAhead(BaseModel):
    month: str
    added: int  # paycheck less living costs, plus anything that lands that month


class Money(BaseModel):
    usable: int
    free: int  # the part already in cash
    invested: int
    unrealized_gain: int | None
    reserves: list[tuple[str, int]]
    paycheck_month: int
    rent_month: int
    living_month: int
    ahead: list[MonthAhead]
    price_basis: str


class ListingRow(BaseModel):
    address: str
    city: str
    zip: str
    price: int
    beds: int
    baths: float
    sqft: int
    lot: int | None  # None when no alert gave it
    hoa_month: int | None
    open_house: str | None
    open_day: str | None  # its date, ISO
    status: str
    features: list[str]
    was: int | None  # the price before a cut
    photo: str | None  # a path the console can read, or None
    link: str  # the listing; empty when no alert gave one
    first_seen: str
    last_seen: str
    prices: list[tuple[str, int]]
    has_sales: bool
    similar: int  # sales like it in its zip over the year
    similar_median: int | None  # None below the count that makes a comparison


class Controls(BaseModel):
    price: float
    price_low: float
    price_high: float
    down_pct: float
    min_sqft: int
    min_lot: int
    closing_pct: float
    tax_pct: float
    insurance_month: float
    upkeep_pct: float
    conforming_limit: float | None


class HouseView(BaseModel):
    available: bool
    reason: str = ""
    hint: str = ""
    as_of: str = ""
    controls: Controls | None = None
    loop: list[tuple[float, float]] = Field(default_factory=list)
    loop_note: str = ""
    zips: list[Zip] = Field(default_factory=list)
    values_status: Status = Status(ok=False)
    values_month: str = ""
    metro: str = ""
    market: list[Reading] = Field(default_factory=list)
    rate_status: Status = Status(ok=False)
    rate: float | None = None
    rate_date: str = ""
    payments: list[Payment] = Field(default_factory=list)
    sales_status: Status = Status(ok=False)
    sales_counties: list[str] = Field(default_factory=list)
    sales_since: str = ""
    sale_columns: list[str] = Field(default_factory=lambda: list(SALE_COLUMNS))
    sales: list[list[Any]] = Field(default_factory=list)  # one row per sale, in `sale_columns` order
    money_status: Status = Status(ok=False)
    money: Money | None = None
    listings_status: Status = Status(ok=False)
    listings: list[ListingRow] = Field(default_factory=list)


def payment(loan: float, rate_pct: float, years: int = 30) -> float:
    """The level monthly payment on a fixed loan."""
    n, i = years * 12, rate_pct / 1200
    return loan / n if i == 0 else loan * i / (1 - (1 + i) ** -n)


def _status(part: store.Part) -> Status:
    return Status(ok=part.data is not None, fetched=part.fetched[:10], error=part.error)


def typical_payments(zips: dict[str, Any], rates: list[Any]) -> list[Payment]:
    """Per month with a rate: the mean value of the zips that have one, and its payment. Pure."""
    by_month: dict[str, list[float]] = {}
    for z in zips.values():
        for month, value in z["months"]:
            by_month.setdefault(month, []).append(value)
    out = []
    for month, rate in rates:
        if month in by_month:
            value = mean(by_month[month])
            out.append(Payment(month=month, value=round(value), rate=rate,
                               payment=round(payment(value * (1 - _TYPICAL_DOWN), rate))))
    return out


def money_ahead(cfg_money: Any, today: date) -> list[MonthAhead]:
    """What each of the next twelve months adds."""
    pay = cfg_money.paycheck_week * 52 / 12
    lumps: dict[int, float] = {}
    for lump in cfg_money.lumps:
        lumps[lump.month] = lumps.get(lump.month, 0) + lump.amount
    out = []
    for i in range(1, 13):
        y, m = divmod(today.year * 12 + today.month - 1 + i, 12)
        out.append(MonthAhead(month=f"{y}-{m + 1:02d}",
                              added=round(pay - cfg_money.living_month + lumps.get(m + 1, 0))))
    return out


def read_money(cfg: HouseConfig, snapshot: Any, today: date) -> Money:
    """What the named accounts hold, less the reserves. Cash is what the ledger calls cash; the rest is
    invested. Pure, given the ledger's positions."""
    assert cfg.money is not None
    held = [p for p in snapshot.positions
            if p.account in cfg.money.accounts and (p.shares or p.market_value)]
    missing = [a for a in cfg.money.accounts if all(p.account != a for p in snapshot.positions)]
    if missing:
        raise HarnessError(f"the ledger has no account named {', '.join(missing)}")
    unpriced = [p.symbol for p in held if p.market_value is None]
    if unpriced:
        raise HarnessError(f"no price for {', '.join(unpriced)}")
    invested = sum(p.market_value for p in held if p.asset_type != "cash")
    cash = sum(p.market_value for p in held if p.asset_type == "cash")
    reserved = sum(r.amount for r in cfg.money.reserves)
    gains = [p.unrealized_gl for p in held if p.asset_type != "cash" and p.unrealized_gl is not None]
    return Money(
        usable=round(cash + invested - reserved), free=round(cash - reserved), invested=round(invested),
        unrealized_gain=round(sum(gains)) if gains else None,
        reserves=[(r.label, round(r.amount)) for r in cfg.money.reserves],
        paycheck_month=round(cfg.money.paycheck_week * 52 / 12), rent_month=round(cfg.money.rent_month),
        living_month=round(cfg.money.living_month), ahead=money_ahead(cfg.money, today),
        price_basis=snapshot.price_basis)


def similar(row: ls.Listing, sales: list[dict[str, Any]]) -> list[int]:
    """The prices of sales like `row`: its zip, a house within 15%, a lot 0.6 to 1.7 times as big."""
    lo, hi = SIMILAR_LOT
    if row.lot is None:
        return []
    return [s["price"] for s in sales if s["zip"] == row.zip
            and abs(s["sqft"] / row.sqft - 1) <= SIMILAR_SQFT and row.lot * lo <= s["lot"] <= row.lot * hi]


def _positions() -> Any:
    from harness.finance.service import FinanceService

    return FinanceService(feed="iex").positions()


def listings_path(cfg: HouseConfig) -> Any:
    from harness.settings import BaseToolkitSettings

    s = BaseToolkitSettings()
    if s.weights_pack is not None:
        return s.weights_pack / "house" / "listings.json"
    root = s.tracker_path.expanduser().resolve()
    path = (root / cfg.listings).resolve()
    if not path.is_relative_to(root):
        raise HarnessError("house settings, listings: a path inside the corpus")
    return path


def photo_path(history: Path, photo_id: str) -> str | None:
    """The stored photo of a listing as a path inside the corpus, or None."""
    from harness.settings import BaseToolkitSettings

    s = BaseToolkitSettings()
    root = (s.weights_pack or s.tracker_path).expanduser().resolve()
    for ext in ("jpg", "svg"):  # a sample pack's are drawings
        file = history.resolve().parent / alerts.PHOTOS / f"{photo_id}.{ext}"
        if photo_id.isalnum() and file.is_file() and file.is_relative_to(root):
            return file.relative_to(root).as_posix()
    return None


def build(cfg: HouseConfig, *, today: date | None = None, since: str | None = None) -> HouseView:
    """The whole view. `since` moves the start of the sales window (default: a year back)."""
    today = today or clock.today()
    since = since or store.since(today)
    area, values, rate, sold = (store.load(n) for n in store.PARTS)
    out = HouseView(
        available=True, as_of=today.isoformat(), loop=cfg.area.loop, loop_note=cfg.area.note, metro=cfg.metro,
        controls=Controls(
            price=cfg.start.price, price_low=cfg.start.price_range[0], price_high=cfg.start.price_range[1],
            down_pct=cfg.start.down_pct, min_sqft=cfg.start.min_sqft, min_lot=cfg.start.min_lot,
            closing_pct=cfg.costs.closing_pct, tax_pct=cfg.costs.tax_pct,
            insurance_month=cfg.costs.insurance_month, upkeep_pct=cfg.costs.upkeep_pct,
            conforming_limit=cfg.costs.conforming_limit),
        values_status=_status(values), rate_status=_status(rate), sales_status=_status(sold))
    if area.data is None:
        out.values_status = Status(ok=False, error=area.error or "not fetched yet")

    by_zip: dict[str, Any] = (values.data or {}).get("zips") or {}
    covered = set((sold.data or {}).get("counties") or [])
    for z in store.area_zips(cfg, area):
        v = by_zip.get(z["zip"])
        if v is None:
            continue
        series = v["months"]
        out.values_month = max(out.values_month, series[-1][0])
        out.zips.append(Zip(
            zip=z["zip"], city=v["city"], county=v["county"], has_sales=v["county"] in covered,
            value=series[-1][1], geometry=z["geometry"],
            year_change=round(series[-1][1] / series[-13][1] - 1, 4) if len(series) > 12 else None))
    for key, months in ((values.data or {}).get("market") or {}).items():
        label, fmt, zero = MARKET[key]
        out.market.append(Reading(key=key, label=label, format=fmt, from_zero=zero,
                                  months=[(m, x) for m, x in months if m >= "2018"]))
    if rate.data:
        out.rate_date, out.rate = rate.data["latest"]
        out.payments = typical_payments(by_zip, rate.data["months"])

    recent = [s for s in (sold.data or {}).get("rows") or [] if s["date"] >= since]
    out.sales = [[s[c] for c in SALE_COLUMNS] for s in recent]
    out.sales_counties, out.sales_since = sorted(covered), since

    if cfg.money is None:
        out.money_status = Status(ok=False, error="no money settings")
    else:
        try:
            out.money = read_money(cfg, _positions(), today)
            out.money_status = Status(ok=True, fetched=today.isoformat())
        except Exception as e:  # noqa: BLE001 — the map and the sales stand without the ledger
            out.money_status = Status(ok=False, error=f"the ledger did not read: {e}")

    zips = {z.zip: z for z in out.zips}
    try:
        path = listings_path(cfg)
        known = {} if store.in_pack() else alerts.links()
        for row in ls.read(path):
            like = similar(row, recent)
            home = zips.get(row.zip)
            out.listings.append(ListingRow(
                **row.model_dump(exclude={"state", "cut_from", "photo_id"}), price=row.price, was=row.was,
                open_day=row.open_day(), photo=photo_path(path, row.photo_id),
                link=alerts.safe_link(known.get(row.photo_id, {}).get("link", "")),
                has_sales=home is not None and home.has_sales, similar=len(like),
                similar_median=round(median(like)) if len(like) >= SIMILAR_MIN else None))
        out.listings_status = Status(ok=True, fetched=max((r.last_seen for r in out.listings), default=""))
    except HarnessError as e:
        out.listings_status = Status(ok=False, error=str(e))
    return out
