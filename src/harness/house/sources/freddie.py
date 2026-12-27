"""The average 30-year fixed mortgage rate: Freddie Mac's weekly survey, published on Thursdays."""

from __future__ import annotations

import csv
from datetime import date, datetime

import httpx

from harness._http import describe_http_error, get_with_retry
from harness.errors import ProviderError

_URL = "https://www.freddiemac.com/pmms/docs/PMMS_history.csv"


def parse(text: str) -> list[tuple[date, float]]:
    """(survey date, percent) for each week, oldest first; a line that is not a week is skipped."""
    out = []
    for row in csv.reader(text.splitlines()):
        try:
            out.append((datetime.strptime(row[0], "%m/%d/%Y").date(), float(row[1])))
        except (IndexError, ValueError):
            continue
    return sorted(out)


def fetch() -> list[tuple[date, float]]:
    try:
        weeks = parse(get_with_retry(_URL, timeout=60, follow_redirects=True).text)
    except httpx.HTTPError as e:
        raise ProviderError(f"Freddie Mac: {describe_http_error(e)}") from e
    if not weeks:
        raise ProviderError("Freddie Mac: no weekly rate in the file")
    return weeks


def monthly(weeks: list[tuple[date, float]], first: str = "2012") -> list[tuple[str, float]]:
    """Each month's average of its weeks."""
    months: dict[str, list[float]] = {}
    for day, pct in weeks:
        months.setdefault(day.isoformat()[:7], []).append(pct)
    return [(m, round(sum(v) / len(v), 3)) for m, v in sorted(months.items()) if m >= first]
