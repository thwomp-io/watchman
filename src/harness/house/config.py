"""The house lane's settings: the user overlay's `house.global_settings` block.

The search area, the money rules and the assumptions are the user's, so none has a value here that
stands for a real person's. The cost assumptions have ordinary defaults; the area and the money do not:
without an area there is nothing to show, and the view says how to set one.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from harness.errors import HarnessError


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Area(_Strict):
    """The search area: a hand-drawn loop of [longitude, latitude] points."""

    loop: list[tuple[float, float]] = Field(min_length=3)
    note: str = Field(default="your search area", max_length=80)  # what the map's dashed line is
    min_share: float = Field(default=0.1, gt=0, le=1)  # a zip counts when this much of it is inside

    @field_validator("loop")
    @classmethod
    def _on_earth(cls, v: list[tuple[float, float]]) -> list[tuple[float, float]]:
        if any(not (-180 <= x <= 180 and -90 <= y <= 90) for x, y in v):
            raise ValueError("each point is [longitude, latitude]")
        return v


class Reserve(_Strict):
    label: str = Field(min_length=1, max_length=40)
    amount: float = Field(ge=0)


class Lump(_Strict):
    """Money that lands once a year, after tax."""

    month: int = Field(ge=1, le=12)
    amount: float
    label: str = Field(default="", max_length=40)


class Money(_Strict):
    """Which ledger accounts could go toward a home, and what is held back."""

    accounts: list[str] = Field(min_length=1)
    reserves: list[Reserve] = Field(default_factory=list)
    paycheck_week: float = Field(gt=0)  # after tax
    living_month: float = Field(ge=0)
    rent_month: float = Field(ge=0)
    lumps: list[Lump] = Field(default_factory=list)


class Costs(_Strict):
    closing_pct: float = Field(default=1.5, ge=0, le=20)
    tax_pct: float = Field(default=0.9, ge=0, le=10)  # property tax, a year
    insurance_month: float = Field(default=250, ge=0)
    upkeep_pct: float = Field(default=1.0, ge=0, le=10)  # a year
    conforming_limit: float | None = Field(default=None, gt=0)  # a loan above it is a jumbo


class Start(_Strict):
    """Where the page's controls begin."""

    price: float = Field(default=500_000, gt=0)
    price_range: tuple[float, float] = (200_000, 1_500_000)
    down_pct: float = Field(default=20, ge=0, le=100)
    min_sqft: int = Field(default=1200, ge=0)
    min_lot: int = Field(default=1500, ge=0)

    @field_validator("price_range")
    @classmethod
    def _ordered(cls, v: tuple[float, float]) -> tuple[float, float]:
        if not 0 < v[0] < v[1]:
            raise ValueError("price_range is [low, high]")
        return v


class HouseConfig(_Strict):
    area: Area
    metro: str = ""  # as Zillow names it, e.g. "Chicago, IL"; empty = no market panel
    money: Money | None = None
    costs: Costs = Costs()
    start: Start = Start()
    listings: str = "real-estate/listings.json"  # the listings history, a path in the corpus


HINT = "add house.global_settings to harness.yaml: area: {loop: [[lon, lat], …]}, metro, money, costs, start"


def load(raw: Any = None) -> HouseConfig:
    """The settings, or a HarnessError naming the first field that does not read."""
    from harness.settings import user_overlay

    if raw is None:
        block = user_overlay().get("house")
        raw = block.get("global_settings") if isinstance(block, dict) else None
    if not raw:
        raise HarnessError("no search area is configured", hint=HINT)
    try:
        return HouseConfig.model_validate(raw)
    except ValidationError as e:
        first = e.errors()[0]
        where = ".".join(str(p) for p in first["loc"]) or "house"
        raise HarnessError(f"house settings, {where}: {first['msg']}", hint=HINT) from e
