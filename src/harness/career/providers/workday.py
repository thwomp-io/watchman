"""Workday CXS provider — the keyless JSON endpoint behind every Workday career portal.

POST https://{host}/wday/cxs/{tenant}/{site}/jobs {"limit","offset","searchText","appliedFacets"}
→ {"total": N, "jobPostings": [{title, externalPath, locationsText, postedOn}], "facets": [...]}.

**The whole board is read once**, 20 postings a page, and titles are matched here. One search per watchlist
keyword, as this did before, sent two to five times the requests for the same openings, because the keywords
overlap (measured 2026-12-25 on four tenants: 501 requests against about 200, and no opening lost).

`total` stops at 2,000 however many there are, so a bigger board is read by job family: the first page lists
the families with their true counts, several can ride in one request, and each group is kept under the
ceiling. A board that cannot be read whole (over the ceiling with no families, or one that comes back short)
falls back to the keyword searches, which say which keywords hit their page cap.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any

import httpx

from harness._http import describe_http_error, post_with_retry
from harness.career.models import Opening
from harness.errors import ProviderError

_JOBS_URL = "https://{host}/wday/cxs/{tenant}/{site}/jobs"
_PAGE = 20  # Workday CXS rejects limit>20 with HTTP 400 (found live against a real tenant)
_MAX_PAGES_PER_TERM = 5  # 100 hits per term is plenty for matching; politeness over completeness
_TERMS_AT_ONCE = 4  # searches in flight per tenant
_CEILING = 2000  # `total` never says more than this
_GROUP = 1900  # families read together, kept clear of the ceiling: a board grows while it is read
_LONG_READ = 60  # pages; a board longer than this is read twice as wide
_ENOUGH = 0.98  # postings move between pages during a read; fewer than this share is a failed read
_SERVER_ERROR = re.compile(r"\bHTTP 5\d\d\b")


def _page(
    client: httpx.Client, url: str, where: str, offset: int, *, term: str = "",
    facets: dict[str, list[str]] | None = None,
) -> dict[str, Any]:
    payload: dict[str, object] = {
        "limit": _PAGE, "offset": offset, "searchText": term, "appliedFacets": facets or {},
    }
    try:
        resp = post_with_retry(url, json_body=payload, client=client)
    except httpx.HTTPError as e:
        raise ProviderError(f"workday {where}: {describe_http_error(e)}") from e
    if resp.status_code != 200:
        raise ProviderError(f"workday {where}: HTTP {resp.status_code}")
    try:
        data = resp.json()
    except json.JSONDecodeError as e:
        raise ProviderError(f"workday {where}: bad JSON") from e
    return data if isinstance(data, dict) else {}


def _in_order[T](jobs: list[Callable[[], T]], at_once: int) -> list[T]:
    """Run the requests a few at a time and return their answers in the order asked."""
    with ThreadPoolExecutor(max_workers=at_once) as pool:
        waiting = [pool.submit(j) for j in jobs]
        try:
            return [w.result() for w in waiting]
        except ProviderError:
            pool.shutdown(cancel_futures=True)  # one refusal ends the board; do not keep asking
            raise


def _families(first: dict[str, Any]) -> tuple[str, list[dict[str, Any]]] | None:
    """(the facet's name, its values) for the board's job families; tenants spell it differently."""
    for f in first.get("facets") or []:
        name = str(f.get("facetParameter") or "")
        values = [v for v in f.get("values") or [] if v.get("id") and v.get("count")]
        if "family" in name.lower() and values:
            return name, values
    return None


def _slices(first: dict[str, Any], skip: list[str]) -> list[tuple[dict[str, list[str]], int]] | None:
    """The board as (facets, how many postings) reads, each under the ceiling. None = it can't be cut."""
    total = int(first.get("total") or 0)
    if total < _CEILING and not skip:
        return [({}, total)]
    found = _families(first)
    if found is None:
        return [({}, total)] if total < _CEILING else None
    name, values = found
    groups: list[tuple[list[str], int]] = []
    for v in sorted(values, key=lambda v: -int(v["count"])):
        n = int(v["count"])
        if str(v.get("descriptor") or "") in skip:
            continue
        if n >= _CEILING:
            return None
        at = next((i for i, (_, size) in enumerate(groups) if size + n <= _GROUP), None)
        if at is None:
            groups.append(([str(v["id"])], n))
        else:
            groups[at] = ([*groups[at][0], str(v["id"])], groups[at][1] + n)
    return [({name: ids}, n) for ids, n in groups]


def _read_board(
    client: httpx.Client, url: str, where: str, skip: list[str], *, at_once: int | None = None
) -> list[dict[str, Any]] | None:
    """Every posting on the board outside the skipped families, or None when it can't be read whole."""
    first = _page(client, url, where, 0)
    slices = _slices(first, skip)
    if slices is None:
        return None
    asks = [(facets, offset) for facets, n in slices for offset in range(0, n, _PAGE)]
    # An unfiltered read already holds its first page.
    held = [first] if asks and not asks[0][0] else []
    asks = asks[len(held):]
    width = at_once or (_TERMS_AT_ONCE * 2 if len(asks) > _LONG_READ else _TERMS_AT_ONCE)
    pages = held + _in_order(
        [partial(_page, client, url, where, offset, facets=facets) for facets, offset in asks], width)
    rows = [p for page in pages for p in page.get("jobPostings") or [] if p.get("externalPath")]
    expected = sum(n for _, n in slices)
    return rows if len({p["externalPath"] for p in rows}) >= expected * _ENOUGH else None


def _search_term(client: httpx.Client, url: str, where: str, term: str) -> list[dict[str, Any]]:
    """One keyword's postings, page by page until a short page or the cap."""
    hits: list[dict[str, Any]] = []
    for page in range(_MAX_PAGES_PER_TERM):
        postings = _page(client, url, where, page * _PAGE, term=term).get("jobPostings") or []
        hits.extend(postings)
        if len(postings) < _PAGE:
            break
    return hits


def _in_parallel_or_not[T](read: Callable[[int | None], T]) -> T:
    """`read(None)` at its own width, and once more one request at a time if the tenant errors. Some answer
    HTTP 500 to a share of parallel requests and to none in sequence. A refusal (403, 429) is final."""
    try:
        return read(None)
    except ProviderError as e:
        if not _SERVER_ERROR.search(str(e)):
            raise
        return read(1)


def fetch_workday(
    company: str, host: str, tenant: str, site: str, terms: list[str], capped: list[str] | None = None,
    skip_families: list[str] | None = None,
) -> list[Opening]:
    """The board's openings. `skip_families` names job families to leave unread, as the board spells them
    (a retailer's store jobs). `terms` are used only when the board can't be read whole; `capped`, when
    given, then collects the keywords that hit the page cap, since such a board holds more than this
    returns."""
    url = _JOBS_URL.format(host=host, tenant=tenant, site=site)
    seen: dict[str, Opening] = {}
    where = f"{tenant}/{site}"
    with httpx.Client(timeout=30.0) as client:
        rows = _in_parallel_or_not(
            lambda width: _read_board(client, url, where, skip_families or [], at_once=width))
        if rows is None:
            wanted = terms or [""]
            pages = _in_parallel_or_not(lambda width: _in_order(
                [partial(_search_term, client, url, where, t) for t in wanted], width or _TERMS_AT_ONCE))
            if capped is not None:
                full = _PAGE * _MAX_PAGES_PER_TERM
                capped.extend(t for t, hits in zip(wanted, pages, strict=True) if len(hits) >= full)
            rows = [p for hits in pages for p in hits]
    for p in rows:
        path = p.get("externalPath", "")
        if not path or path in seen:
            continue
        seen[path] = Opening(
            company=company,
            title=p.get("title", ""),
            url=f"https://{host}{site and '/' + site or ''}{path}",
            location=p.get("locationsText", ""),
            updated=p.get("postedOn", ""),
            source="workday",
        )
    return list(seen.values())
