"""Which US equity session a price-derived number measures — pure, `now` injected.

A day % built from quotes is only meaningful relative to a session. Outside the regular session
(09:30-16:00 ET) the fund proxy's "EOD estimate" still divides today's thin after-hours ADR ticks
by the prior close — it measures a session whose NAV is already struck, drifting on no new
information, while the next session (Asia's) is not in the number at all. Naming the session is
what keeps an overnight read from passing as a live one.

Weekends, exchange holidays and early closes come from the exchange calendar
(`harness.finance.exchange_calendar`): on a holiday the number measures the last real session, and
on an early-close day the session ends at 1:00 pm ET.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time
from typing import Literal
from zoneinfo import ZoneInfo

from harness.finance.exchange_calendar import close_time, prev_trading_day

ET = ZoneInfo("America/New_York")

# US zone abbreviations → the corpus's two-letter labels ("20:50 PT"); anything else keeps %Z.
TZ_LABEL = {"PDT": "PT", "PST": "PT", "MDT": "MT", "MST": "MT", "CDT": "CT", "CST": "CT",
            "EDT": "ET", "EST": "ET"}


def tz_label(stamp: datetime) -> str:
    """The two-letter label for an aware datetime's zone ("PT"), else its %Z abbreviation."""
    return TZ_LABEL.get(stamp.strftime("%Z"), stamp.strftime("%Z"))


def local_stamp(iso: str) -> datetime:
    """An ISO timestamp (a provider's UTC 'Z' form included) in this machine's local zone."""
    return datetime.fromisoformat(iso.replace("Z", "+00:00")).astimezone()
OPEN, CLOSE = time(9, 30), time(16, 0)

SessionState = Literal["live", "pre-open", "closed"]


def session_close(d: date) -> time:
    """The regular session's close on `d` in ET: 1:00 pm on an early-close day, else 4:00 pm."""
    return close_time(d) or CLOSE


def us_session(now: datetime | None = None) -> tuple[SessionState, date]:
    """(state, the session date a quote-derived day % measures right now). A weekend or an exchange
    holiday is closed and measures the last trading day; an early-close day ends at 1:00 pm ET."""
    et = (now or datetime.now(UTC)).astimezone(ET)
    today = et.date()
    close = close_time(today)
    if close is None:
        return "closed", prev_trading_day(today)
    if et.time() < OPEN:
        return "pre-open", prev_trading_day(today)
    if et.time() < close:
        return "live", today
    return "closed", today
