"""The destination landscape: every destination in the corpus as a row of the characteristics matrix.

The rows come from the destination pages, so a new page appears on its own. The scores stay the
travel workflow's: a page's frontmatter `characteristics` (a mapping axis → 1-5), else the matching row
of the hand-scored matrix file (`destinations/_meta/meta-ranking.json`, matched by name). A page with
neither is listed as unscored, never dropped, so it is visible what is left to score. A scored row with no
page stays too, without a link.

Reach is data where data exists: whether the home airport flies there nonstop, and the cheapest fare on
file with its window. The hand-written reach line is kept beside it.

The output is the `matrix` viz shape ({title, subtitle, axes, max, rows, reachLabel}), with `values: null`
on an unscored row: the Landscape tab's interactive matrix reads it. The hand-scored file stays the static
renderer's input.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path
from typing import Any

from harness.corpus import load_doc
from harness.travel.destinations import index
from harness.travel.ranking.weights import WeightConfig

MATRIX_FILE = Path("destinations") / "_meta" / "meta-ranking.json"


def _key(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _core(text: str) -> str:
    """The name before its first comma, slash or parenthesis: "Springfield, IL" and "Springfield,
    Illinois" are one place."""
    return _key(re.split(r"[(/]", text)[0])


def _title(slug: str) -> str:
    return " ".join(w.capitalize() for w in slug.split("-"))


def _short(iso: str) -> str:
    try:
        d = date.fromisoformat(iso)
    except ValueError:
        return iso
    return f"{d.strftime('%b')} {d.day}"


def _frontmatter_scores(vault_root: Path, doc: str, axes: list[str]) -> list[int] | None:
    meta, _ = load_doc(vault_root / doc)
    raw = meta.get("characteristics")
    if not isinstance(raw, dict):
        return None
    by_axis = {_key(str(k)): v for k, v in raw.items()}
    values = [by_axis.get(_key(a)) for a in axes]
    if any(not isinstance(v, int) for v in values):
        return None
    return [int(v) for v in values if isinstance(v, int)]


def landscape(
    travel_root: Path, vault_root: Path, weights: WeightConfig, today: date | None = None
) -> dict[str, Any]:
    path = travel_root / MATRIX_FILE
    try:
        base = json.loads(path.read_text()) if path.is_file() else {}
    except (OSError, ValueError):
        base = {}
    axes = [str(a) for a in base.get("axes") or []]
    scored = {_key(str(r.get("label", ""))): r for r in base.get("rows") or [] if isinstance(r, dict)}
    entries = index(travel_root, vault_root, weights, today)["entries"]
    home = weights.flight.home_airport

    def match(entry: dict[str, Any]) -> dict[str, Any] | None:
        for k in (_key(entry["name"]), _key(entry["slug"].replace("-", " "))):
            if k in scored:
                return scored[k]
        # "Lakeside, CA" in the file, "Lakeside" on the page: a prefix on a word boundary
        hits = [r for k, r in scored.items() if k.startswith(_key(entry["name"]) + " ")]
        if len(hits) == 1:
            return hits[0]
        # the same place with a different qualifier: "Springfield, IL" / "Springfield, Illinois"
        core = [r for r in scored.values() if _core(str(r.get("label", ""))) == _core(entry["name"])]
        return core[0] if len(core) == 1 else None

    groups: dict[tuple[str, str], str] = {}  # (region, type) → the file's group label, learned from matches
    by_region: dict[str, set[str]] = {}  # region → every group label its matched rows carry
    pairs: list[tuple[dict[str, Any], dict[str, Any] | None]] = []
    used: set[int] = set()
    for e in entries:
        row = match(e)
        if row is not None:
            used.add(id(row))
            if row.get("group"):
                groups.setdefault((e["region"], e["archetype"]), str(row["group"]))
                by_region.setdefault(e["region"], set()).add(str(row["group"]))
        pairs.append((e, row))

    rows: list[dict[str, Any]] = []
    unscored = 0
    for e, row in pairs:
        values = _frontmatter_scores(vault_root, e["doc"], axes) if axes else None
        if values is None and row is not None and len(row.get("values") or []) == len(axes):
            values = [int(v) for v in row["values"]]
        if values is None:
            unscored += 1
        one = by_region.get(e["region"], set())
        group = (
            (row or {}).get("group")
            or groups.get((e["region"], e["archetype"]))
            or (next(iter(one)) if len(one) == 1 else "")  # a region the file groups as one: "Europe"
            or " · ".join(x for x in (_title(e["region"]), _title(e["archetype"])) if x)
        )
        cheapest = e.get("cheapest")
        fare = None
        if cheapest:
            stop = "" if cheapest.get("nonstop") else " 1-stop"
            fare = f"from ${cheapest['price']:,}{stop} · {cheapest['origin']} · {_short(cheapest['depart'])}"
        rows.append({
            "label": e["name"],
            "slug": e["slug"],
            "group": group,
            "values": values,
            "unscored": values is None,
            "reach": (row or {}).get("reach") or (e["airport"] or ""),
            "direct": bool(e["home_direct"]),
            "fare": fare,
            "ref": {"zone": "dash", "follows": "destination", "pick": e["slug"]},
        })
    for r in base.get("rows") or []:  # a scored row with no page stays, unlinked
        if isinstance(r, dict) and id(r) not in used and len(r.get("values") or []) == len(axes):
            rows.append({
                "label": str(r.get("label")), "slug": None, "group": r.get("group") or "",
                "values": [int(v) for v in r["values"]], "unscored": False, "reach": r.get("reach") or "",
                "direct": False, "fare": None, "ref": None,
            })
    listed = dict.fromkeys(str(r.get("group") or "") for r in base.get("rows") or [])
    order = {g: i for i, g in enumerate(listed)}
    rows.sort(key=lambda r: (order.get(r["group"], len(order)), r["group"], r["unscored"], r["label"]))
    scored_n = len(rows) - unscored
    return {
        "title": base.get("title") or "Destination characteristics",
        "subtitle": (
            f"{len(rows)} destinations · {scored_n} scored, {unscored} not yet · "
            + str(base.get("note") or "1-5, more = more of that quality")
        ),
        "axes": axes,
        "max": base.get("max") or 5,
        "reachLabel": base.get("reachLabel") or "Reach",
        "home_airport": home,
        "rows": rows,
    }
