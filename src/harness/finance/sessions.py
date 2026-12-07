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

from datetime import UTC, date, datetime, time, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

from harness import clock
from harness.finance.exchange_calendar import close_time, next_trading_day, prev_trading_day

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
    et = (now or clock.now(UTC)).astimezone(ET)
    today = et.date()
    close = close_time(today)
    if close is None:
        return "closed", prev_trading_day(today)
    if et.time() < OPEN:
        return "pre-open", prev_trading_day(today)
    if et.time() < close:
        return "live", today
    return "closed", today


PrintPhase = Literal["regular", "post-market", "overnight", "pre-market"]

PRE_OPEN, EVENING_END = time(4, 0), time(20, 0)


def print_phase(stamp: datetime) -> PrintPhase:
    """Which part of the trading day a print belongs to, from its time alone (pure).

    On a trading day: 04:00 to 09:30 ET is the pre-market, 09:30 to the close (13:00 on an early-close
    day) the regular session, the close to 20:00 the post-market. Everything else is overnight: from
    20:00 ET, when the overnight venue opens (the exchanges follow at 21:00), to 04:00, and any print on
    a weekend or a holiday. Only a regular-session print can set a session's last, high, low or close."""
    et = stamp.astimezone(ET)
    close = close_time(et.date())
    if close is None or et.time() >= EVENING_END or et.time() < PRE_OPEN:
        return "overnight"
    if et.time() < OPEN:
        return "pre-market"
    return "regular" if et.time() < close else "post-market"


def equity_trade_date(stamp: datetime) -> date:
    """The trade date a print carries (pure). The date rolls in the evening: a print from 20:00 ET
    on belongs to the NEXT trading day, as does any print on a day with no session, so a Monday
    22:00 print is Tuesday's and a Sunday-night print is Monday's. It never belongs inside the
    session that closed that afternoon."""
    et = stamp.astimezone(ET)
    day = et.date()
    if close_time(day) is None or et.time() >= EVENING_END:
        return next_trading_day(day)
    return day


def overnight_started(now: datetime) -> bool:
    """Has the overnight session for the next regular session begun (pure)? True from 20:00 ET on
    the evening before a trading day, through that day's pre-market, until the 09:30 open. False on
    a Saturday, or a Friday night: no overnight session runs into a day with no session."""
    et = now.astimezone(ET)
    if close_time(et.date()) is not None and et.time() < OPEN:
        return True
    return et.time() >= EVENING_END and close_time(et.date() + timedelta(days=1)) is not None
