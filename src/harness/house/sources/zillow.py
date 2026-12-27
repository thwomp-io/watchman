"""Zillow Research's monthly files: home values by zip, and four readings of a metro's market.

They are wide CSVs, a row per region and a column per month. The zip file is about 125 MB, so it is read
as it arrives and only the wanted rows are kept."""

from __future__ import annotations

import csv
from collections.abc import Collection, Iterator

import httpx

from harness._http import USER_AGENT, describe_http_error
from harness.errors import ProviderError

_BASE = "https://files.zillowstatic.com/research/public_csvs"
VALUES_URL = f"{_BASE}/zhvi/Zip_zhvi_uc_sfr_tier_0.33_0.67_sm_sa_month.csv"
FIRST_MONTH = "2012"  # how far back the values are kept

# key → (label, how to print it, whether the line's scale starts at zero)
MARKET: dict[str, tuple[str, str, bool]] = {
    "invt_fs": ("Homes for sale", "count", True),
    "mean_doz_pending": ("Days until a sale is pending", "count", True),
    "perc_listings_price_cut": ("Listings with a price cut", "percent", True),
    "median_sale_to_list": ("Sale price against asking", "percent1", False),
}


def _rows(url: str) -> Iterator[dict[str, str]]:
    try:
        with httpx.stream("GET", url, headers={"User-Agent": USER_AGENT}, timeout=120,
                          follow_redirects=True) as resp:
            resp.raise_for_status()
            yield from csv.DictReader(resp.iter_lines())
    except httpx.HTTPError as e:
        raise ProviderError(f"Zillow: {describe_http_error(e)}") from e


def _months(row: dict[str, str], first: str = "") -> list[tuple[str, float]]:
    """(YYYY-MM, value) for each month column that has one."""
    return [(k[:7], float(v)) for k, v in row.items() if k and k[:2] == "20" and k >= first and v]


def pick_values(rows: Iterator[dict[str, str]], zips: Collection[str]) -> dict[str, dict[str, object]]:
    """{zip: {city, county, months}} for the wanted zips that have a value. `county` is "Name, ST"."""
    out: dict[str, dict[str, object]] = {}
    for row in rows:
        if row.get("RegionName") in zips and (months := _months(row, FIRST_MONTH)):
            out[row["RegionName"]] = {
                "city": row.get("City") or "", "county": f"{row.get('CountyName')}, {row.get('State')}",
                "months": [[m, round(v)] for m, v in months]}
    return out


def fetch_values(zips: Collection[str]) -> dict[str, dict[str, object]]:
    got = pick_values(_rows(VALUES_URL), zips)
    if not got:
        raise ProviderError("Zillow: the values file has none of the area's zips")
    return got


def fetch_market(metro: str) -> dict[str, list[tuple[str, float]]]:
    """Each market reading's monthly history for `metro` ("City, ST")."""
    out = {}
    for key in MARKET:
        url = f"{_BASE}/{key}/Metro_{key}_uc_sfrcondo_sm_month.csv"
        row = next((r for r in _rows(url) if r.get("RegionName") == metro), None)
        if row is None:
            raise ProviderError(f"Zillow: no metro named {metro!r} in {key}")
        out[key] = [(m, round(v, 4)) for m, v in _months(row)]
    return out
