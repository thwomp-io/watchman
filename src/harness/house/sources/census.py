"""Zip-code shapes from the Census Bureau's TIGERweb service, and how much of each is in the area."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

import httpx

from harness._http import USER_AGENT, describe_http_error
from harness.errors import ProviderError

_URL = ("https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/PUMA_TAD_TAZ_UGA_ZCTA/MapServer/1/query")
_GRID = 24  # each zip's box is sampled on a 24 by 24 grid

Point = Sequence[float]


def inside(p: Point, ring: Sequence[Point]) -> bool:
    """Is `p` inside the closed ring (even-odd rule)?"""
    x, y = p[0], p[1]
    hit = False
    for i in range(len(ring)):
        (ax, ay), (bx, by) = ring[i][:2], ring[i - 1][:2]
        if (ay > y) != (by > y) and x < (bx - ax) * (y - ay) / (by - ay) + ax:
            hit = not hit
    return hit


def share_inside(geometry: dict[str, Any], loop: Sequence[Point]) -> float:
    """The share of a zip's largest piece that lies inside the loop, by sampling."""
    polys = [geometry["coordinates"]] if geometry["type"] == "Polygon" else geometry["coordinates"]
    ring = max((p[0] for p in polys), key=len)
    xs, ys = [c[0] for c in ring], [c[1] for c in ring]
    x0, y0, w, h = min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys)
    n = k = 0
    for i in range(_GRID):
        for j in range(_GRID):
            p = (x0 + w * (i + 0.5) / _GRID, y0 + h * (j + 0.5) / _GRID)
            if inside(p, ring):
                n += 1
                k += inside(p, loop)
    return round(k / n, 2) if n else 0.0


def fetch_zips(loop: Sequence[Point]) -> list[dict[str, Any]]:
    """Every zip-code area that touches the loop: {zip, share, geometry} (GeoJSON, longitude first)."""
    ring = [list(p) for p in loop]
    params = {
        "geometry": json.dumps({"rings": [[*ring, ring[0]]], "spatialReference": {"wkid": 4326}}),
        "geometryType": "esriGeometryPolygon", "inSR": "4326", "spatialRel": "esriSpatialRelIntersects",
        "outFields": "ZCTA5", "returnGeometry": "true", "outSR": "4326",
        "maxAllowableOffset": "0.0006", "geometryPrecision": "4", "f": "geojson",
    }
    try:  # a POST: the loop makes the query longer than a URL may be
        resp = httpx.post(_URL, data=params, headers={"User-Agent": USER_AGENT}, timeout=60)
        resp.raise_for_status()
        raw = resp.json()
    except httpx.HTTPError as e:
        raise ProviderError(f"Census zip shapes: {describe_http_error(e)}") from e
    except ValueError as e:
        raise ProviderError("Census zip shapes: the answer was not JSON") from e
    features = raw.get("features") if isinstance(raw, dict) else None
    if not features:
        raise ProviderError("Census zip shapes: no zip touches the area")
    return [{"zip": f["properties"]["ZCTA5"], "share": share_inside(f["geometry"], ring),
             "geometry": f["geometry"]} for f in features if f.get("geometry")]
