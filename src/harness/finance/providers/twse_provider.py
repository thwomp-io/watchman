"""The Taiwan Stock Exchange's own word on its index and its trading days (keyless).

Why beside the chart feed: that feed runs about twenty minutes behind Taipei, so for some twenty-five
minutes after the bell its "last" is a mid-session print, and on some days it kept the session before
for hours. The exchange's quote endpoint, the one its public site polls, carried the final close within six
minutes of the bell (verified 2026-12-22 across a live close: the last value is stamped 13:30:00,
then the closing auction's at 13:33:00). It is quick but not dependable: 3 of 41 paced requests came
back empty or timed out, so a caller keeps the chart feed as the fallback.

The exchange's daily table (`FMTQIK`) is the settled record, but it was still a day behind more than two
hours after that close, so nothing here waits on it.

The holiday schedule is one list per year, asked for as `date=YYYY0101` (a `year` parameter is ignored
and answers with the newest year). It lists scheduled closures only: a typhoon day is not in it.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx

from harness._http import describe_http_error, get_with_retry
from harness.errors import ProviderError

TZ = ZoneInfo("Asia/Taipei")
NAME = "Taiwan Stock Exchange"
_QUOTE_URL = "https://mis.twse.com.tw/stock/api/getStockInfo.jsp"
_HOLIDAYS_URL = "https://www.twse.com.tw/rwd/en/holidaySchedule/holidaySchedule"
_OPEN, _CLOSE = "09:00", "13:30"


@dataclass(frozen=True)
class ExchangeQuote:
    """An index as its own exchange states it: the value, when it was struck, the close before."""

    price: float
    prev_close: float | None
    at: datetime  # exchange-local


def _number(raw: Any) -> float | None:
    try:
        value = float(str(raw).replace(",", ""))
    except ValueError:
        return None
    return value if value > 0 else None


def parse_quote(raw: Any) -> ExchangeQuote | None:
    """The quote, or None when there is no value to read: before the open the day has rolled and
    the value is "-"."""
    try:
        row = raw["msgArray"][0]
        at = datetime.strptime(f"{row['d']} {row['t']}", "%Y%m%d %H:%M:%S").replace(tzinfo=TZ)
        price = _number(row["z"])
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    return None if price is None else ExchangeQuote(price, _number(row.get("y")), at)


def fetch_taiex(client: httpx.Client) -> ExchangeQuote | None:
    """The TAIEX from the exchange; None when it does not answer, twice."""
    for _ in range(2):
        try:
            resp = get_with_retry(_QUOTE_URL, client=client, retries=1,
                                  params={"ex_ch": "tse_t00.tw", "json": "1"})
            return parse_quote(resp.json())
        except (httpx.HTTPError, ProviderError, json.JSONDecodeError):
            continue
    return None


def parse_holidays(raw: Any, year: int) -> set[date]:
    """The scheduled closures of `year`. An answer about another year is an error, not an empty year."""
    if not isinstance(raw, dict) or raw.get("queryYear") != year or not raw.get("data"):
        raise ProviderError(f"{NAME}: no {year} holiday schedule in the answer")
    try:
        return {date.fromisoformat(row[0]) for row in raw["data"]}
    except (IndexError, TypeError, ValueError) as e:
        raise ProviderError(f"{NAME}: the holiday schedule has a new shape") from e


def market_calendar(start: date, end: date) -> dict[str, Any]:
    """The trading days from `start` through `end`, in the shape the market-data provider's
    calendars have, so one reader serves both."""
    closed: set[date] = set()
    for year in range(start.year, end.year + 1):
        try:
            resp = get_with_retry(_HOLIDAYS_URL, params={"response": "json", "date": f"{year}0101"},
                                  timeout=15, retries=2)
            closed |= parse_holidays(resp.json(), year)
        except (httpx.HTTPError, json.JSONDecodeError) as e:
            raise ProviderError(describe_http_error(e) if isinstance(e, httpx.HTTPError)
                                else f"{NAME}: the holiday schedule did not read") from e
    days = (start + timedelta(days=i) for i in range((end - start).days + 1))
    return {"market": {"timezone": str(TZ)}, "calendar": [
        {"date": d.isoformat(),
         "core_start": datetime.fromisoformat(f"{d}T{_OPEN}").replace(tzinfo=TZ).isoformat(),
         "core_end": datetime.fromisoformat(f"{d}T{_CLOSE}").replace(tzinfo=TZ).isoformat()}
        for d in days if d.weekday() < 5 and d not in closed]}
