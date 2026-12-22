"""FINRA short-sale data: official short interest, daily short-sale volume, and the publication schedule.

Three keyless sources, read only:

- **Short interest** (`consolidatedShortInterest`, FINRA's query API): the short position member firms
  report for each security twice a month, exchange-listed names included (`marketClassCode` NNM, NYSE…),
  despite the dataset's `otcMarket` group name. One POST per symbol. The API refuses `sortFields` unless
  every partition key (`settlementDate`) is pinned by an EQUAL filter (HTTP 400), so rows are asked for by
  a date range and sorted here. Settled rows change only when FINRA revises them (`revisionFlag`).
- **Daily short-sale volume** (Reg SHO, consolidated): one pipe-delimited file per trading day on FINRA's
  CDN, `Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market`, about 12,000 rows, fractional
  volumes, the last line a bare row count. This counts every trade marked short, market makers' included:
  it is a share of the day's volume, never a measure of positioning. A day's file posts in the evening;
  a missing day (a holiday, not yet posted) answers 404.
- **The schedule** (FINRA's short-interest reporting page): settlement, due and publication dates in an
  HTML table per year, so a reader knows how old the newest figure is. Only the dates the page lists are
  known; nothing is inferred for the rest.

Verified 2026-12-17 with a generic User-Agent: 14 sequential symbol calls 0.4 s apart drew no throttling.
Nasdaq's per-symbol short-interest endpoint timed out twice the same day and is not a fallback.
"""

from __future__ import annotations

import re
import time
from datetime import date, datetime
from html import unescape
from typing import Any

import httpx

from harness import clock
from harness._http import describe_http_error, get_with_retry, post_with_retry
from harness.cache import ResponseCache
from harness.errors import ProviderError
from harness.paths import cache_file

_API = "https://api.finra.org/data/group/otcMarket/name/consolidatedShortInterest"
_VOLUME = "https://cdn.finra.org/equity/regsho/daily/CNMSshvol{day}.txt"
_SCHEDULE = "https://www.finra.org/filing-reporting/regulatory-filing-systems/short-interest"
_HOST_API, _HOST_CDN, _HOST_PAGE = "api.finra.org", "cdn.finra.org", "www.finra.org"

PACE_S = 0.4  # between requests to one host; evidence: 14 calls at this spacing drew no throttling
_INTEREST_TTL = 6 * 3600  # a new settlement appears twice a month; a revision is rare
_SCHEDULE_TTL = 7 * 86400
_VOLUME_TTL = 400 * 86400  # a posted day's file does not change

_last_call: dict[str, datetime] = {}


def _pace(host: str) -> None:
    last = _last_call.get(host)
    if last is not None:
        wait = PACE_S - (clock.real_now() - last).total_seconds()
        if wait > 0:
            time.sleep(wait)
    _last_call[host] = clock.real_now()


def _cache(name: str, ttl: float) -> ResponseCache:
    return ResponseCache(cache_file("finra", name), ttl)


def short_interest(symbol: str, start: date, end: date, *, refresh: bool = False) -> list[dict[str, Any]]:
    """Every short-interest row FINRA holds for `symbol` with a settlement date in [start, end],
    oldest first. An empty list means FINRA reports none in the range."""
    params = {"symbol": symbol.upper(), "start": start.isoformat(), "end": end.isoformat()}

    def source(p: dict[str, Any]) -> dict[str, Any]:
        body = {
            "limit": 500,
            "compareFilters": [
                {"compareType": "EQUAL", "fieldName": "symbolCode", "fieldValue": p["symbol"]}],
            "dateRangeFilters": [
                {"fieldName": "settlementDate", "startDate": p["start"], "endDate": p["end"]}],
        }
        _pace(_HOST_API)
        try:
            resp = post_with_retry(_API, json_body=body, headers={"Accept": "application/json"})
        except httpx.HTTPError as e:
            raise ProviderError(f"FINRA short interest ({_HOST_API}): {describe_http_error(e)}",
                                transient=True) from e
        if resp.status_code == 204 or not resp.content:
            return {"rows": []}  # the API answers an empty range with no body
        if resp.status_code != 200:
            raise ProviderError(f"FINRA short interest ({_HOST_API}): HTTP {resp.status_code}",
                                transient=resp.status_code in (429, 500, 502, 503, 504))
        try:
            rows = resp.json()
        except ValueError as e:
            raise ProviderError(f"FINRA short interest ({_HOST_API}): the answer was not JSON") from e
        if not isinstance(rows, list):
            raise ProviderError(f"FINRA short interest ({_HOST_API}): unexpected answer shape")
        return {"rows": rows}

    got, _ = _cache("interest", _INTEREST_TTL).fetch(params, source, refresh=refresh)
    rows = [r for r in got["rows"] if isinstance(r, dict) and r.get("settlementDate")]
    return sorted(rows, key=lambda r: str(r["settlementDate"]))


def parse_volume(text: str) -> dict[str, tuple[float, float]]:
    """A daily short-volume file → symbol: (short volume, total volume). The trailing count line and
    any malformed row are skipped."""
    out: dict[str, tuple[float, float]] = {}
    for line in text.splitlines()[1:]:
        parts = line.split("|")
        if len(parts) < 5:
            continue
        try:
            out[parts[1].strip().upper()] = (float(parts[2]), float(parts[4]))
        except ValueError:
            continue
    return out


def short_volume(day: date, symbols: list[str]) -> dict[str, tuple[float, float]] | None:
    """The day's short and total volume for `symbols` (a symbol absent from the file is absent here),
    or None when FINRA has no file for the day (a holiday, or not yet posted)."""
    wanted = sorted({s.upper() for s in symbols})
    params = {"day": day.isoformat()}

    def source(p: dict[str, Any]) -> dict[str, Any]:
        _pace(_HOST_CDN)
        url = _VOLUME.format(day=p["day"].replace("-", ""))
        try:
            resp = get_with_retry(url, retries=2, allow_status={403, 404})
        except httpx.HTTPError as e:
            raise ProviderError(f"FINRA short volume ({_HOST_CDN}): {describe_http_error(e)}",
                                transient=True) from e
        if resp.status_code in (403, 404):  # the CDN answers a missing file with either
            return {"missing": True}
        return {"rows": {s: list(v) for s, v in parse_volume(resp.text).items()}}

    # a missing day is not kept: tonight's file will be there tomorrow
    got, _ = _cache("volume", _VOLUME_TTL).fetch(params, source, keep=lambda r: not r.get("missing"))
    if got.get("missing"):
        return None
    rows = got.get("rows") or {}
    return {s: (float(rows[s][0]), float(rows[s][1])) for s in wanted if s in rows}


_MONTH_DAY = re.compile(r"([A-Z][a-z]+)\s+(\d{1,2})")


def parse_schedule(html: str) -> list[tuple[date, date]]:
    """FINRA's reporting-dates page → (settlement date, publication date) pairs, oldest first. Each
    year's table follows a heading naming the year; a publication in January after a December
    settlement falls in the next year."""
    out: list[tuple[date, date]] = []
    for m in re.finditer(r"(\d{4})(?:&nbsp;|\s)+Short Interest Reporting Dates", html):
        year = int(m.group(1))
        start = html.find("<table", m.end())
        stop = html.find("</table>", start)
        if start < 0 or stop < 0:
            continue
        for row in re.findall(r"<tr>(.*?)</tr>", html[start:stop], flags=re.S):
            found = re.findall(r"<td[^>]*>(.*?)</td>", row, flags=re.S)
            cells = [unescape(re.sub(r"<[^>]+>", " ", c)) for c in found]
            if len(cells) < 3:
                continue
            settle, publish = _MONTH_DAY.search(cells[0]), _MONTH_DAY.search(cells[2])
            if not settle or not publish:
                continue
            try:
                s = datetime.strptime(f"{settle.group(1)} {settle.group(2)} {year}", "%B %d %Y").date()
                p = datetime.strptime(f"{publish.group(1)} {publish.group(2)} {year}", "%B %d %Y").date()
            except ValueError:
                continue
            if p < s:
                p = p.replace(year=year + 1)
            out.append((s, p))
    return sorted(set(out))


def schedule(*, refresh: bool = False) -> list[tuple[date, date]]:
    """The publication schedule FINRA's page lists, oldest first."""

    def source(_: dict[str, Any]) -> dict[str, Any]:
        _pace(_HOST_PAGE)
        try:
            resp = get_with_retry(_SCHEDULE, retries=2, follow_redirects=True)
        except httpx.HTTPError as e:
            raise ProviderError(f"FINRA reporting dates ({_HOST_PAGE}): {describe_http_error(e)}",
                                transient=True) from e
        return {"pairs": [[s.isoformat(), p.isoformat()] for s, p in parse_schedule(resp.text)]}

    got, _ = _cache("schedule", _SCHEDULE_TTL).fetch({"page": "reporting-dates"}, source, refresh=refresh,
                                                     keep=lambda r: bool(r.get("pairs")))
    return [(date.fromisoformat(s), date.fromisoformat(p)) for s, p in got.get("pairs") or []]
