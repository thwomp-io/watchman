"""The county join: which sales count, and that the parties' names go nowhere."""

from __future__ import annotations

import csv
import io
import json
import zipfile
from datetime import date
from pathlib import Path

import pytest

from harness.errors import ProviderError
from harness.house.sources import king_county as kc

SALE = {
    "Major": "12",
    "Minor": "3",
    "DocumentDate": "06/02/2026",
    "SalePrice": "900000",
    "SaleInstrument": "3",
    "SaleReason": "1",
    "SaleWarning": " ",
    "SellerName": "SELLER PRIVATE",
    "BuyerName": "BUYER PRIVATE",
}
HOUSE = {
    "Major": "12",
    "Minor": "3",
    "NbrLivingUnits": "1",
    "Address": "12 NE  3RD PL   00011",
    "ZipCode": "00011",
    "SqFtTotLiving": "2400",
    "Bedrooms": "4",
    "BathFullCount": "2",
    "Bath3qtrCount": "1",
    "BathHalfCount": "1",
    "YrBuilt": "1990",
    "YrRenovated": "0",
    "SqFtGarageAttached": "400",
    "SqFtGarageBasement": "0",
}
PARCEL = {"Major": "000012", "Minor": "0003", "SqFtLot": "8000"}


def _join(
    sale: dict[str, str] | None = None,
    house: dict[str, str] | None = None,
    *,
    houses: int = 1,
    lot: str = "8000",
) -> tuple[list[dict[str, object]], dict[str, int]]:
    return kc.join_sales(
        [{**SALE, **(sale or {})}],
        [{**HOUSE, **(house or {})}] * houses,
        [{**PARCEL, "SqFtLot": lot}],
        zips={"00011"},
        since=date(2025, 6, 1),
    )


def test_a_plain_sale_is_kept_with_its_house_and_lot() -> None:
    rows, left = _join()
    assert left == {} and rows == [
        {
            "zip": "00011",
            "date": "2026-06-02",
            "price": 900_000,
            "sqft": 2400,
            "lot": 8000,
            "beds": 4,
            "baths": 3.25,
            "built": 1990,
            "renovated": None,
            "address": "12 NE 3rd Pl",
            "garage": True,
        }
    ]


@pytest.mark.parametrize(
    ("sale", "house", "lot", "why"),
    [
        ({"SaleWarning": "15"}, {}, "8000", "not a plain market sale"),
        ({"SaleReason": "18"}, {}, "8000", "not a plain market sale"),
        ({"SaleInstrument": "15"}, {}, "8000", "not a plain market sale"),
        ({}, {"NbrLivingUnits": "2"}, "8000", "not one home"),
        ({}, {"ZipCode": "00099"}, "8000", "outside the area"),
        ({}, {"SqFtTotLiving": "1199"}, "8000", "outside the size or price limits"),
        ({}, {}, "1499", "outside the size or price limits"),
        ({"SalePrice": "3500001"}, {}, "8000", "outside the size or price limits"),
        ({"SalePrice": "400000"}, {}, "8000", "price too low for the house"),
    ],
)
def test_what_does_not_count(sale: dict[str, str], house: dict[str, str], lot: str, why: str) -> None:
    rows, left = _join(sale, house, lot=lot)
    assert rows == [] and left == {why: 1}


def test_two_houses_on_a_parcel_an_old_sale_and_a_duplicate() -> None:
    assert _join(houses=2)[1] == {"not one home": 1}
    assert _join({"DocumentDate": "05/31/2025"}) == ([], {})
    twice, _ = kc.join_sales([SALE, SALE], [HOUSE], [PARCEL], zips={"00011"}, since=date(2025, 6, 1))
    assert len(twice) == 1


def _zip(folder: Path, name: str, row: dict[str, str]) -> Path:
    text = io.StringIO()
    w = csv.DictWriter(text, fieldnames=list(row))
    w.writeheader()
    w.writerow(row)
    path = folder / name
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("EXTR.csv", text.getvalue())
    return path


def test_the_files_are_gone_afterward_and_no_name_comes_out(tmp_path: Path) -> None:
    folders: set[Path] = set()

    def download(name: str, folder: Path) -> Path:
        folders.add(folder)
        return _zip(folder, name, {kc.SALES: SALE, kc.HOUSES: HOUSE, kc.PARCELS: PARCEL}[name])

    got = kc.fetch({"00011"}, date(2025, 6, 1), download=download)
    assert len(got[0]) == 1 and "PRIVATE" not in json.dumps(got).upper()
    assert folders and not any(f.exists() for f in folders)
    assert not any("name" in c.lower() for c in kc._SALE_COLUMNS)


def test_a_renamed_column_is_an_error_not_an_empty_year(tmp_path: Path) -> None:
    def download(name: str, folder: Path) -> Path:
        house = {k: v for k, v in HOUSE.items() if k != "SqFtTotLiving"}
        return _zip(folder, name, {kc.SALES: SALE, kc.HOUSES: house, kc.PARCELS: PARCEL}[name])

    with pytest.raises(ProviderError, match="did not read as expected"):
        kc.fetch({"00011"}, date(2025, 6, 1), download=download)
