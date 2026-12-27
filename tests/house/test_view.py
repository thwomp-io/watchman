"""The stored parts and the view: when each is asked for, what a failure leaves, and the figures."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from typer.testing import CliRunner

from harness.cli import app
from harness.errors import HarnessError, ProviderError
from harness.house import config, store, view
from harness.house import listings as ls
from harness.house.config import HouseConfig
from harness.house.sources import census, freddie, zillow

NOW = datetime(2026, 12, 21, 12, tzinfo=UTC)
TODAY = date(2026, 12, 21)


def _square(x: float, y: float, size: float) -> dict[str, Any]:
    return {
        "type": "Polygon",
        "coordinates": [[[x, y], [x + size, y], [x + size, y + size], [x, y + size], [x, y]]],
    }


def _months(first: int, last: int) -> list[list[Any]]:
    """Fourteen months ending 2026-11, moving from `first` to `last` over the final twelve."""
    names = [
        f"{y}-{m:02d}" for y, m in [(2025, m) for m in range(10, 13)] + [(2026, m) for m in range(1, 12)]
    ]
    return [
        [n, first if i < 2 else round(first + (last - first) * (i - 1) / 12)] for i, n in enumerate(names)
    ]


class Source:
    """The three live sources, counted, each able to fail."""

    def __init__(self) -> None:
        self.asked: list[str] = []
        self.down: set[str] = set()
        self.stamp = "Sat, 19 Dec 2026"

    def _ask(self, name: str) -> None:
        self.asked.append(name)
        if name in self.down:
            raise ProviderError(f"{name} is down")

    def fetch_zips(self, loop: Any) -> list[dict[str, Any]]:
        self._ask("area")
        return [
            {"zip": "00001", "share": 1.0, "geometry": _square(1, 1, 3)},
            {"zip": "00002", "share": 0.4, "geometry": _square(8, 1, 4)},
            {"zip": "00003", "share": 0.05, "geometry": _square(9.9, 9, 5)},
        ]

    def fetch_values(self, zips: Any) -> dict[str, Any]:
        self._ask("values")
        assert set(zips) == {"00001", "00002"}  # the third is barely inside
        return {
            "00001": {"city": "Ada", "county": "Read County, ZZ", "months": _months(500_000, 450_000)},
            "00002": {"city": "Bly", "county": "Dark County, ZZ", "months": _months(300_000, 330_000)},
        }

    def fetch_market(self, metro: str) -> dict[str, Any]:
        return {k: [["2017-12", 1.0], ["2018-01", 2.0]] for k in zillow.MARKET}

    def rate(self) -> list[tuple[date, float]]:
        self._ask("rate")
        return [(date(2026, 11, 5), 7.0), (date(2026, 11, 12), 7.2), (date(2026, 12, 17), 7.15)]

    def published(self) -> str:
        self._ask("sales-date")
        return self.stamp

    def fetch(self, zips: Any, since: date) -> tuple[list[dict[str, Any]], dict[str, int]]:
        self._ask("sales")
        row = {
            "zip": "00001",
            "date": "2026-12-01",
            "price": 500_000,
            "sqft": 2000,
            "lot": 8000,
            "beds": 3,
            "baths": 2.0,
            "built": 1990,
            "renovated": None,
            "address": "1 A St",
            "garage": True,
        }
        near = [{**row, "address": f"{i} B St", "price": 500_000 + i * 10_000} for i in range(4)]
        return [row, *near, {**row, "date": "2025-12-20", "address": "9 Old Rd"}], {}


@pytest.fixture
def src(monkeypatch: pytest.MonkeyPatch) -> Source:
    s = Source()
    monkeypatch.setattr(census, "fetch_zips", s.fetch_zips)
    monkeypatch.setattr(zillow, "fetch_values", s.fetch_values)
    monkeypatch.setattr(zillow, "fetch_market", s.fetch_market)
    monkeypatch.setattr(freddie, "fetch", s.rate)
    monkeypatch.setattr(store, "SALES_COUNTIES", {"Read County, ZZ": s})
    positions = [
        SimpleNamespace(
            symbol=sym, account=acct, asset_type=kind, shares=n, market_value=v, unrealized_gl=g
        )
        for sym, acct, kind, n, v, g in [
            ("AAA", "broker", "stock", 5, 1000.0, 40.0),
            ("SWEEP", "broker", "cash", 0, 200.0, None),
            ("SAVE", "bank", "cash", 0, 300.0, None),
            ("IRA", "retirement", "retirement", 0, 9e6, None),
            ("SOLD", "broker", "stock", 0, None, None),
        ]
    ]
    monkeypatch.setattr(
        view, "_positions", lambda: SimpleNamespace(positions=positions, price_basis="live")
    )
    return s


def test_each_part_is_asked_for_only_when_due(cfg: HouseConfig, src: Source) -> None:
    assert set(store.refresh(cfg, now=NOW).values()) == {"fetched"}
    src.asked.clear()
    assert set(store.refresh(cfg, now=NOW + timedelta(hours=2)).values()) == {"fresh"} and src.asked == []
    # a day on: the rate, and the date of the county's file, which has not moved
    store.refresh(cfg, now=NOW + timedelta(days=1))
    assert src.asked == ["rate", "sales-date"]
    src.asked.clear()
    src.stamp = "Sat, 26 Dec 2026"
    store.refresh(cfg, now=NOW + timedelta(days=8))
    assert src.asked == ["values", "rate", "sales-date", "sales"]


def test_a_failure_keeps_the_last_good_figures_and_is_retried(cfg: HouseConfig, src: Source) -> None:
    store.refresh(cfg, now=NOW)
    src.down = {"values", "sales-date"}
    later = NOW + timedelta(days=8)
    did = store.refresh(cfg, now=later)
    assert did["values"] == "failed: values is down" and did["rate"] == "fetched"
    v = view.build(cfg, today=TODAY)
    assert v.values_status.ok and v.values_status.error == "values is down"
    assert v.values_status.fetched == "2026-12-21" and len(v.zips) == 2 and len(v.sales) == 5
    src.down = set()
    assert store.refresh(cfg, now=later + timedelta(minutes=1))["values"] == "fetched"
    assert view.build(cfg, today=TODAY).values_status.error == ""


def test_a_new_area_does_not_wear_the_old_ones_figures(cfg: HouseConfig, src: Source) -> None:
    store.refresh(cfg, now=NOW)
    moved = cfg.model_copy(
        update={"area": cfg.area.model_copy(update={"loop": [(50, 50), (60, 50), (60, 60)]})}
    )
    src.down = {"area"}
    store.refresh(moved, ("area",), now=NOW)
    v = view.build(moved, today=TODAY)
    assert v.zips == [] and v.values_status.error == "area is down"


def test_the_figures(cfg: HouseConfig, src: Source) -> None:
    store.refresh(cfg, now=NOW)
    v = view.build(cfg, today=TODAY)
    ada, bly = v.zips
    assert (ada.value, ada.year_change, ada.has_sales) == (450_000, -0.1, True)
    assert (bly.value, bly.year_change, bly.has_sales) == (330_000, 0.1, False)
    assert v.rate == 7.15 and v.rate_date == "2026-12-17" and v.values_month == "2026-11"
    # the typical home is the zips' mean; November's rate is the average of its weeks
    p = v.payments[-1]
    assert (p.month, p.value, p.rate) == ("2026-11", 390_000, 7.1)
    assert p.payment == round(view.payment(390_000 * 0.8, 7.1)) == 2097
    assert [r.months for r in v.market] == [[("2018-01", 2.0)]] * 4
    assert len(v.sales) == 5 and v.sales_since == "2025-12-21"  # the year-old sale has aged out
    m = v.money
    assert m is not None and (m.free, m.invested, m.usable, m.unrealized_gain) == (400, 1000, 1400, 40)
    assert m.paycheck_month == 1300 and [a.added for a in m.ahead[:3]] == [300, 350, 300]
    assert [a.month for a in (m.ahead[0], m.ahead[-1])] == ["2027-01", "2027-12"]


def test_similar_sales_stand_beside_a_listing(cfg: HouseConfig, src: Source) -> None:
    store.refresh(cfg, now=NOW)

    def listing(z: str, sqft: int, lot: int) -> ls.Listing:
        return ls.Listing(
            address=f"{sqft} C St",
            city="Ada",
            state="ZZ",
            zip=z,
            beds=3,
            baths=2,
            sqft=sqft,
            lot=lot,
            first_seen="2026-12-18",
            last_seen="2026-12-18",
            prices=[("2026-12-18", 510_000)],
        )

    ls.write(
        view.listings_path(cfg),
        [listing("00001", 2200, 9000), listing("00001", 2400, 9000), listing("00002", 2000, 8000)],
    )
    alike, bigger, dark = view.build(cfg, today=TODAY).listings
    assert (alike.similar, alike.similar_median, alike.has_sales) == (5, 510_000, True)
    assert (bigger.similar, bigger.similar_median) == (0, None) and not dark.has_sales


def test_one_broken_part_leaves_the_rest(
    cfg: HouseConfig, src: Source, monkeypatch: pytest.MonkeyPatch
) -> None:
    store.refresh(cfg, now=NOW)

    def broken() -> None:
        raise HarnessError("no ledger here")

    monkeypatch.setattr(view, "_positions", broken)
    view.listings_path(cfg).parent.mkdir(parents=True)
    view.listings_path(cfg).write_text("{")
    v = view.build(cfg, today=TODAY)
    assert v.money is None and "no ledger here" in v.money_status.error
    assert not v.listings_status.ok and len(v.zips) == 2 and len(v.sales) == 5


def test_an_account_the_ledger_does_not_have_is_named(cfg: HouseConfig, src: Source) -> None:
    assert cfg.money is not None
    odd = cfg.model_copy(update={"money": cfg.money.model_copy(update={"accounts": ["broker", "attic"]})})
    assert "no account named attic" in view.build(odd, today=TODAY).money_status.error


def test_the_listings_path_stays_in_the_corpus(cfg: HouseConfig) -> None:
    with pytest.raises(HarnessError, match="inside the corpus"):
        view.listings_path(cfg.model_copy(update={"listings": "../elsewhere.json"}))


@pytest.mark.parametrize(
    ("raw", "says"),
    [
        (None, "no search area"),
        ({"area": {"loop": [[0, 0]]}}, "area.loop"),
        ({"area": {"loop": [[0, 95], [1, 1], [2, 2]]}}, "longitude, latitude"),
        ({"area": {"lop": []}}, "area.loop"),
    ],
)
def test_settings_that_do_not_read_say_where(raw: Any, says: str) -> None:
    with pytest.raises(HarnessError, match=says):
        config.load(raw)


def test_the_tab_says_how_to_start_and_never_fails() -> None:
    got = CliRunner().invoke(app, ["house", "view", "--json"])
    doc = json.loads(got.stdout)
    assert got.exit_code == 0 and doc["available"] is False and "harness.yaml" in doc["hint"]


def test_the_share_of_a_zip_inside_the_loop() -> None:
    loop = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
    assert census.share_inside(_square(1, 1, 3), loop) == 1.0
    assert census.share_inside(_square(8, 1, 4), loop) == 0.5
    assert census.share_inside(_square(20, 20, 4), loop) == 0.0


def test_the_rate_file_reads_both_of_its_date_styles_and_skips_the_header() -> None:
    weeks = freddie.parse('date,pmms30\n4/2/1971,7.33,,\n"12/17/2026","7.15",""\n')
    assert weeks == [(date(1971, 4, 2), 7.33), (date(2026, 12, 17), 7.15)]
