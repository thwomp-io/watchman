"""Global markets quotes — futures, world indices, energy, metals, FX (keyless Yahoo).

The follow-the-sun surface: what the US tape can't show after its close. Yahoo's crumb-free
`/v8/finance/chart/{symbol}` meta covers index futures (ES=F), world indices (^N225), commodities
(BZ=F), and FX (EURUSD=X), with no cookie/crumb handshake at all (the v7 batch QUOTE endpoint needs
the crumb, and its getcrumb gate burst-throttles shared IPs). `/v7/finance/spark` answers the same
meta and closes for up to 20 symbols a request, also crumb-free, so a board is read in a few requests
and the per-symbol chart is the fallback for a symbol the batch leaves out.
Rails mirror the pre-market/Asia/Europe/oil/metals tab grammar of mainstream market sites, so an
overnight read (is the futures market panicking? did Asia confirm?) is one command instead of a
browser tour. Per-card resilience: one dead symbol never bricks a rail.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import httpx
from pydantic import Field

from harness import clock
from harness._http import get_with_retry
from harness.cache import StateFile
from harness.errors import ProviderError
from harness.finance.providers import twse_provider
from harness.finance.providers.futures_calendar import FUTURES_ROOTS, roll_check
from harness.finance.providers.twse_provider import ExchangeQuote
from harness.finance.venue_calendar import SYMBOL_MARKET, VenueCalendar

_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
_SPARK_URL = "https://query1.finance.yahoo.com/v7/finance/spark"
_SPARK_MAX = 20  # more symbols than this is an HTTP 400 (verified 2026-12-26)
_PACE_SECONDS = 0.15  # self-pacing between per-symbol calls (good-citizen posture: pace, don't burst)

# Browser UA is endpoint-required (query1 429s tool UAs; zero PII) — but DISTINCT from the
# ratings provider's string on purpose: Yahoo buckets its burst throttle per UA+IP, so sharing one
# string lets the ratings wire's daily diff starve this surface (identical requests with a
# shared UA get 429s while a distinct one succeeds). One static UA per provider + self-pacing keeps each
# component inside its own budget — good-citizen posture, not rotation. Note:
# Stooq's light-quote CSV endpoint is retired (404) and every keyed free tier gates this
# coverage — v8 chart is the last keyless source standing for futures/world-indices/commodities.
_BROWSER_UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"
_HDRS = {"User-Agent": _BROWSER_UA}

# The rails — section → [(yahoo symbol, display name)]. Ordered as read: US-overnight first,
# then the sun (Asia → Europe), then the barrels/metals/FX that price every session.
GLOBAL_RAILS: dict[str, list[tuple[str, str]]] = {
    "futures": [
        ("ES=F", "S&P 500 fut"),
        ("NQ=F", "Nasdaq 100 fut"),
        ("YM=F", "Dow fut"),
        ("RTY=F", "Russell 2000 fut"),
        ("^TNX", "US 10-yr yield"),
        ("^VIX", "VIX (spot)"),  # vol regime rides the US-risk rail with the 10-yr (level, not a future)
        ("^SKEW", "SKEW (tail)"),  # tail-hedge demand: what the options market pays for crash cover
    ],
    # The rates rail — the live tenors Yahoo publishes (3m/5y/10y/30y indices) plus the 2-year
    # NOTE FUTURES as a PRICE (Yahoo has no reliable live 2-year yield index; the cash 2-year
    # LEVEL comes from the Treasury curve — see treasury_provider). ZT=F's day% is the intraday
    # 2-year DIRECTION tell: a falling note price is a rising yield (~duration 1.9y, so −0.2% on
    # the price ≈ +10bp on the yield). The 10-year is deliberately listed on both this rail and
    # the US-risk rail (fetched once) — a curve reads as a curve.
    "rates": [
        ("^IRX", "US 3-mo bill"),
        ("ZT=F", "2-yr note fut (px)"),
        ("^FVX", "US 5-yr yield"),
        ("^TNX", "US 10-yr yield"),
        ("^TYX", "US 30-yr yield"),
    ],
    "asia": [
        ("^N225", "Nikkei 225"),
        ("^HSI", "Hang Seng"),
        ("000001.SS", "Shanghai Comp"),
        ("^TWII", "Taiwan TAIEX"),
        ("^KS11", "KOSPI"),
        ("^AXJO", "ASX 200"),
        ("^NSEI", "Nifty 50"),
    ],
    "europe": [
        ("^FTSE", "FTSE 100"),
        ("^GDAXI", "DAX"),
        ("^FCHI", "CAC 40"),
        ("^STOXX50E", "Euro Stoxx 50"),
    ],
    "oil": [
        ("CL=F", "WTI crude"),
        ("BZ=F", "Brent crude"),
        ("NG=F", "Nat gas"),
        ("RB=F", "RBOB gasoline"),
        ("HO=F", "ULSD diesel"),
    ],
    "metals": [
        ("GC=F", "Gold"),
        ("SI=F", "Silver"),
        ("HG=F", "Copper"),
        ("PL=F", "Platinum"),
    ],
    "fx": [
        ("DX-Y.NYB", "Dollar index"),
        ("EURUSD=X", "EUR/USD"),
        ("USDJPY=X", "USD/JPY"),
        ("USDCNY=X", "USD/CNY"),
        ("BTC-USD", "Bitcoin"),  # the risk-appetite currency — rides the FX rail as a currency, not a stock
    ],
}


# Flat scalar keys for dashboard stat tiles (value_path "scalars.<key>") — the same
# tile-first pattern as market's breadth scalars: tiles want one number, not an array walk.
SCALAR_KEYS: dict[str, str] = {
    "ES=F": "es_pct", "NQ=F": "nq_pct", "YM=F": "ym_pct", "RTY=F": "rty_pct",
    "^TNX": "us10y",  # level, not pct — the tile shows the yield itself
    "^VIX": "vix",  # level, not pct — regime reads care where vol SITS (16 vs 28), not its day%
    "^SKEW": "skew",  # level — where tail-hedge demand sits (~115 calm … 150+ = crash cover bid)
    "^IRX": "us3m", "^FVX": "us5y", "^TYX": "us30y",  # levels — the live curve tenors
    "ZT=F": "zt_pct",  # the 2-yr note future's day% (price) — the intraday 2-yr direction tell
    "^N225": "nikkei_pct", "^HSI": "hsi_pct", "000001.SS": "shanghai_pct",
    "^TWII": "taiex_pct", "^KS11": "kospi_pct", "^AXJO": "asx_pct", "^NSEI": "nifty_pct",
    "^FTSE": "ftse_pct", "^GDAXI": "dax_pct", "^FCHI": "cac_pct", "^STOXX50E": "stoxx_pct",
    "CL=F": "wti_pct", "BZ=F": "brent_pct", "NG=F": "natgas_pct", "RB=F": "rbob_pct", "HO=F": "ulsd_pct",
    "GC=F": "gold_pct", "SI=F": "silver_pct", "HG=F": "copper_pct", "PL=F": "platinum_pct",
    "DX-Y.NYB": "dxy_pct", "EURUSD=X": "eurusd_pct", "USDJPY=X": "usdjpy_pct",
    "USDCNY=X": "usdcny_pct", "BTC-USD": "btc_pct",
}
# Scalars that carry the LEVEL rather than the day% — yields + vol/tail indices, where the
# regime datapoint is where the number SITS.
LEVEL_KEYS: frozenset[str] = frozenset({"us10y", "vix", "skew", "us3m", "us5y", "us30y"})


def rail_scalars(rails: dict[str, list[GlobalQuote]]) -> dict[str, float]:
    """Tile-ready flat scalars from fetched rails (pct for most; LEVEL for yields + VIX/SKEW)."""
    out: dict[str, float] = {}
    for cards in rails.values():
        for q in cards:
            key = SCALAR_KEYS.get(q.symbol)
            if key is None:
                continue
            val = q.price if key in LEVEL_KEYS else q.change_pct
            if val is not None:
                out[key] = round(float(val), 2)
    return out


def rail_sessions(rails: dict[str, list[GlobalQuote]]) -> dict[str, str]:
    """Tile-ready session labels keyed like the scalars (`sessions.taiex_pct` → "live" or
    "Fri 09-18 close") — a stat tile's `title_path` shows which session its number measures."""
    out: dict[str, str] = {}
    for cards in rails.values():
        for q in cards:
            key = SCALAR_KEYS.get(q.symbol)
            if key is not None and q.session_label:
                out[key] = q.session_label
    return out


NO_PRINT_LABEL = "no print yet"  # a session_label that is neither "live" nor a dated close
PENDING_LABEL = "close pending"  # the bell has rung and the value shown is from before it

# Round-the-clock instruments legitimately print on a weekend; an exchange index does not.
_WEEKEND_OK = ("BTC-USD",)


def off_session_notes(rails: dict[str, list[GlobalQuote]]) -> list[str]:
    """A print stamped on a Saturday/Sunday for an exchange-traded row is a feed artifact (a closed
    Taipei 'moved' +3.31% on a Sunday): say so instead of letting it read as a move."""
    notes: list[str] = []
    seen: set[str] = set()
    for cards in rails.values():
        for q in cards:
            if q.symbol in seen or q.symbol in _WEEKEND_OK or q.symbol.endswith("=X"):
                continue
            seen.add(q.symbol)
            if q.session_note:
                notes.append(q.session_note)
                continue
            if q.session_date and date.fromisoformat(q.session_date).weekday() >= 5 and not q.live:
                notes.append(
                    f"{q.symbol}: print stamped {q.session_label.replace(' close', '')} — a day the venue "
                    f"does not trade; its day % is not a session move (read the last weekday close)"
                )
    return notes


@dataclass
class GlobalQuote:
    """One rail card: last price + day change vs previous close, with venue state/time.

    Futures rows also name the DATED contract they quote (see futures_calendar): `symbol` stays
    the rail's continuous key (`BZ=F` — scalars and dashboards key on it), `contract` is what was
    actually fetched (`BZX26.NYM`), `contract_month` is the printed month ('Nov 26'), and on a roll
    day `rolled_from` names the month the rule left. `contract_month` None on a future = the dated
    symbol was unavailable and the row fell back to Yahoo's continuous alias — the notes say so.
    """

    symbol: str
    name: str
    price: float | None
    change: float | None
    change_pct: float | None
    market_state: str  # Yahoo's venue state (REGULAR/CLOSED/PRE/POST…)
    market_time: int | None  # epoch seconds of the quote, venue-local meaning
    contract: str | None = None
    contract_month: str | None = None
    roll_day: bool = False
    rolled_from: str | None = None
    # Session labeling: a closed market's row keeps showing its LAST session's move, and a bare
    # time ("04:01Z") cannot say which day that was — a Friday close read as a live Sunday move.
    session_date: str | None = None  # the quote's date in the EXCHANGE's timezone (ISO)
    live: bool = False  # now inside Yahoo's current regular trading period for the venue
    session_label: str = ""  # "live" | "Fri 09-18 close" — what the day % measures
    session_note: str = ""  # a venue-clock caveat (open but no print yet) — rides the notes
    source: str = ""  # the exchange, when the row is its own quote; "" = the chart feed



# (symbol, range) → that chart's result, or None where Yahoo refused the batch it was in.
Charts = dict[tuple[str, str], dict[str, Any] | None]


def _fetch_charts(client: httpx.Client, symbols: list[str], rng: str) -> Charts:
    """The daily charts of `symbols` over `rng`, up to 20 a request, in the per-symbol chart's shape.

    A symbol missing from the answer is one the batch does not carry, or a batch answered in a shape
    this cannot read: the caller asks for it alone. A batch that was throttled or never answered marks
    its symbols None instead, because asking for each of them alone would be a burst at a host that
    just refused.

    Not for thin over-the-counter names: this endpoint leaves out the days a name did not trade and
    carries no volume (verified 2026-12-26), and `fetch_daily_history` callers read both."""
    out: Charts = {}
    for i in range(0, len(symbols), _SPARK_MAX):
        batch = symbols[i:i + _SPARK_MAX]
        if i:
            time.sleep(_PACE_SECONDS)
        try:
            resp = get_with_retry(
                _SPARK_URL, client=client, headers=_HDRS, retries=2,
                params={"symbols": ",".join(batch), "interval": "1d", "range": rng},
            )
            for row in resp.json()["spark"]["result"]:
                chart = row["response"][0]
                if row["symbol"] in batch and isinstance(chart.get("meta"), dict):
                    out[row["symbol"], rng] = chart
        except httpx.HTTPStatusError:  # a final refusal of this request, not of the host
            continue
        except httpx.HTTPError:
            out.update({(s, rng): None for s in batch})
        except (KeyError, IndexError, TypeError, AttributeError, ValueError):
            continue
    return out


def _chart(client: httpx.Client, symbol: str, rng: str, charts: Charts) -> dict[str, Any]:
    """One symbol's daily chart: from the batch when it is there, else asked for alone. Raises when
    neither has it."""
    if (symbol, rng) in charts:
        got = charts[symbol, rng]
        if got is None:
            raise ProviderError(f"yahoo refused the batch {symbol} was in", transient=True)
        return got
    if charts:  # a request the batch should have saved: space it from the one before
        time.sleep(_PACE_SECONDS)
    resp = get_with_retry(
        _CHART_URL.format(symbol=symbol), client=client, headers=_HDRS,
        params={"interval": "1d", "range": rng}, retries=2,
    )
    result: dict[str, Any] = resp.json()["chart"]["result"][0]
    return result


def _quote_one(
    client: httpx.Client, symbol: str, calendars: dict[str, VenueCalendar] | None = None,
    charts: Charts | None = None,
) -> GlobalQuote | None:
    """One chart-meta quote. None on any per-symbol failure — the rail omits the card.
    `charts` holds what a batch already fetched; what is not in it is asked for alone.
    `calendars` (by market) lets the exchange calendar decide a covered row's trading day."""
    venue = VENUES.get(symbol)
    cal = (calendars or {}).get(SYMBOL_MARKET.get(symbol, ""))
    charts = charts or {}
    try:
        result = _chart(client, symbol, "1d", charts)
        meta = result["meta"]
    except Exception:  # noqa: BLE001 — per-card resilience is the contract
        if symbol in EXCHANGE_QUOTES:  # the chart feed is down; the exchange may not be
            return prefer_exchange(symbol, None, EXCHANGE_QUOTES[symbol](client), now_epoch=time.time(),
                                   cal=cal)
        return None
    price = meta.get("regularMarketPrice")
    if venue:
        # The 5d chart too for a cash index, every time: the 1d meta's previous close cannot be trusted
        # alone (see `reconcile_prev`), and nothing in the 1d response says when it is wrong.
        history = _history_bars(client, symbol, charts)
        row = label_venue(symbol, meta, _daily_bars(result), now_epoch=time.time(), history=history,
                          cal=cal)
        if symbol not in EXCHANGE_QUOTES:
            return row
        return prefer_exchange(symbol, row, EXCHANGE_QUOTES[symbol](client), now_epoch=time.time(), cal=cal)
    # At range=1d Yahoo now omits previousClose; chartPreviousClose is then the prior bar's close.
    # For a DATED contract that is its own prior settle (verified live against the 5d bars); for
    # a continuous `=F` alias it can be the previous month's close — why futures never quote the
    # alias when a dated contract resolves.
    raw_prev = meta.get("previousClose") or meta.get("chartPreviousClose")
    prev = usable_prev(price, raw_prev)
    change = change_pct = None
    if price is not None and prev:
        change = price - prev
        change_pct = (price / prev - 1.0) * 100.0
    note = "" if prev or raw_prev is None else _no_prior_note(symbol, raw_prev)
    q = GlobalQuote(
        symbol=symbol,
        name=meta.get("shortName") or symbol,
        price=price,
        change=change,
        change_pct=change_pct,
        market_state=meta.get("marketState") or "",
        market_time=meta.get("regularMarketTime"),
        session_note=note,
    )
    now_epoch = time.time()
    q = label_bond_day(label_session(q, meta, now_epoch=now_epoch), cal, now_epoch=now_epoch)
    return label_reopen(label_globex(q, meta, now_epoch=now_epoch), meta, now_epoch=now_epoch)


# No index or future moves 2x in a session; a prior close outside this band is a feed artifact.
_PREV_BAND = (0.5, 2.0)


def usable_prev(price: float | None, prev: float | None) -> float | None:
    """The previous close if it can measure a day move, else None. After a long exchange holiday
    Yahoo's range=1d chartPreviousClose can be a near-zero placeholder (Shanghai's first sessions
    after the October holiday read 0.0002) — a Day % of +1.8 billion percent.
    Zero, negative, or a ratio outside the band is rejected rather than rendered."""
    if prev is None or prev <= 0:
        return None
    if price is None:
        return prev
    lo, hi = _PREV_BAND
    return prev if lo <= price / prev <= hi else None


def _no_prior_note(symbol: str, raw_prev: float) -> str:
    return (f"{symbol}: the feed's previous close ({raw_prev:g}) is unusable and no earlier close was "
            f"found — the day move is n/a, not a number")


def _history_bars(client: httpx.Client, symbol: str, charts: Charts) -> list[tuple[int, float | None]]:
    """The last few daily bars (range=5d) — where the real prior close lives when the 1d meta's is
    broken. The 5d chart's own chartPreviousClose is not the prior SESSION (it is the close before
    the window), so the caller reads the bars, never that field. Empty on any failure."""
    try:
        return _daily_bars(_chart(client, symbol, "5d", charts))
    except Exception:  # noqa: BLE001 — the fallback degrades to n/a, never a dead card
        return []


# Two closes within this fraction of each other are the same close (the meta rounds to about six
# significant figures: 43675.1 for a bar's 43675.12).
_SAME_CLOSE = 1e-4


def _same_close(a: float, b: float) -> bool:
    return abs(a - b) <= _SAME_CLOSE * abs(b)


def reconcile_prev(
    chart_prev: float | None, history: list[tuple[int, float | None]], session: date, tz: ZoneInfo,
) -> tuple[float | None, tuple[date, float] | None]:
    """The previous close to measure `session` against, from the 1d meta's value and the 5d bars.

    Neither source is right alone. The meta's previous close can lag a whole session: for Taipei,
    Hong Kong and Shanghai it stayed on the close before last for most of a day after the session
    ended (verified 2026-11-17), so a one-session move printed as a two-session move. The bars have
    holes (a day's close can be None) and have carried a close the meta disagreed with. So:
    - they agree, or only one exists: that value.
    - the meta's value is an OLDER bar's close: it is a session stale; the newest prior bar wins.
    - the bars have a hole right before the session: they skipped a day; the meta wins.
    - anything else: the meta's value, and the second element names the bar's (day, close) so the
      row can say the previous close is disputed instead of printing one of them bare.
    """
    before = [(datetime.fromtimestamp(t, tz).date(), c) for t, c in history]
    before = [(d, c) for d, c in before if d < session]
    real = [(d, c) for d, c in before if c is not None]
    if not real:
        return chart_prev, None
    bar_day, bar_prev = real[-1]
    if chart_prev is None or _same_close(chart_prev, bar_prev):
        return bar_prev if chart_prev is None else chart_prev, None
    if before[-1][1] is None:
        return chart_prev, None
    if any(_same_close(chart_prev, c) for _, c in real[:-1]):
        return bar_prev, None
    return chart_prev, (bar_day, bar_prev)


# Cash-index venues: exchange timezone + regular hours (local; a lunch break counts as in session).
# The session of a cash index is decided HERE plus the daily bars, not from the chart meta alone:
# in the minutes around an open Yahoo's meta disagrees with itself: the trading period can still
# hold yesterday's bounds while a new print arrives (a live row reads CLOSED), and the print time
# can roll before the price does (yesterday's close wears today's label).
# Exchange holidays need no table: a holiday has no bar, so the row keeps the last real session.
VENUES: dict[str, tuple[str, str, str]] = {
    "^N225": ("Asia/Tokyo", "09:00", "15:30"),
    "^HSI": ("Asia/Hong_Kong", "09:30", "16:10"),
    "000001.SS": ("Asia/Shanghai", "09:30", "15:00"),
    "^TWII": ("Asia/Taipei", "09:00", "13:30"),
    "^KS11": ("Asia/Seoul", "09:00", "15:30"),
    "^AXJO": ("Australia/Sydney", "10:00", "16:00"),
    "^NSEI": ("Asia/Kolkata", "09:15", "15:30"),
    "^FTSE": ("Europe/London", "08:00", "16:30"),
    "^GDAXI": ("Europe/Berlin", "09:00", "17:30"),
    "^FCHI": ("Europe/Paris", "09:00", "17:30"),
    "^STOXX50E": ("Europe/Berlin", "09:00", "17:30"),
}


def _daily_bars(result: dict[str, Any]) -> list[tuple[int, float | None]]:
    """(timestamp, close) per daily bar; the close can be None (Yahoo leaves holes). Empty on any
    shape surprise."""
    try:
        ts = result.get("timestamp") or []
        closes = result["indicators"]["quote"][0]["close"]
    except (KeyError, IndexError, TypeError):
        return []
    return [(int(t), None if c is None else float(c)) for t, c in zip(ts, closes, strict=False)]


def _shift_hhmm(hhmm: str, by: timedelta) -> str:
    moved = datetime.combine(date(2000, 1, 3), datetime.strptime(hhmm, "%H:%M").time()) + by
    return f"{moved:%H:%M}"


def venue_hours(symbol: str, day: date, cal: VenueCalendar | None) -> tuple[str, str] | None:
    """A cash index's regular hours on `day` (local HH:MM), or None when the exchange calendar says
    the venue has no session that day. The table's own hours stand; the calendar only moves them by
    how far that day departs from the calendar's usual ones (an early close, a late open). Without a
    calendar that reaches `day` the table's hours are returned as they are."""
    _, open_s, close_s = VENUES[symbol]
    if cal is None or not cal.covers(day):
        return open_s, close_s
    if cal.session(day) is None:
        return None
    late, early = cal.shifts(day)
    return _shift_hhmm(open_s, late), _shift_hhmm(close_s, -early)


def label_venue(
    symbol: str, meta: dict[str, Any], bars: list[tuple[int, float | None]], *, now_epoch: float,
    history: list[tuple[int, float | None]] | None = None, cal: VenueCalendar | None = None,
) -> GlobalQuote:
    """A cash-index row from its venue clock + the range=1d bar (pure; `now` injected).

    The 1d chart's one bar is the newest session Yahoo has; `chartPreviousClose` is the close
    before THAT bar (the 5d bars were tried and have holes — a day can be None on every venue, so a
    bar-derived previous close skipped a day). So:
    - LIVE only when the venue is in its regular hours today AND today has printed (today's bar, or
      a price stamped today that differs from the bar's close — a print newer than the bar).
    - Otherwise the row is the bar's session: its date, its close, its move vs chartPreviousClose.
      A value is never labeled with a newer day than the bar it came from.
    - In hours with no print yet (the first minutes, or an exchange holiday) the row says so.
    - The previous close is the meta's checked against `history` (the 5d bars) by `reconcile_prev`:
      a stale or broken one is replaced by the last real close before the session, a disputed one
      is named in the note; with no usable value at all the move is n/a and the row says so.
    - With an exchange calendar (`cal`) that reaches today: a holiday is never in hours and the row
      says the venue is closed; an early close or a late open moves the hours for that day."""
    tz_name, open_s, close_s = VENUES[symbol]
    tz = ZoneInfo(tz_name)
    now = datetime.fromtimestamp(now_epoch, tz)
    today = now.date()
    hours = venue_hours(symbol, today, cal)
    vouched = cal is not None and cal.covers(today)  # the calendar, not the table, knows today
    holiday = hours is None and today.weekday() < 5
    if hours is not None:
        open_s, close_s = hours
    in_hours = hours is not None and now.weekday() < 5 and open_s <= f"{now:%H:%M}" <= close_s
    price = meta.get("regularMarketPrice")
    mt = meta.get("regularMarketTime")
    raw_prev = meta.get("previousClose") or meta.get("chartPreviousClose")
    chart_prev = usable_prev(price, raw_prev)
    q = GlobalQuote(symbol=symbol, name=meta.get("shortName") or symbol, price=price, change=None,
                    change_pct=None, market_state=meta.get("marketState") or "", market_time=mt)
    if not bars:  # no bar: the meta-only labeler
        if price is not None and chart_prev:
            q = replace(q, change=price - chart_prev, change_pct=(price / chart_prev - 1.0) * 100.0)
        elif raw_prev is not None:
            q = replace(q, session_note=_no_prior_note(symbol, raw_prev))
        return label_session(q, meta, now_epoch=now_epoch)
    bar_t, bar_close = bars[-1]
    bar_day = datetime.fromtimestamp(bar_t, tz).date()
    mt_day = datetime.fromtimestamp(mt, tz).date() if mt else None
    newer_print = (
        mt_day == today and bar_day < today and price is not None and bar_close is not None
        and abs(price - bar_close) > 1e-9 * abs(price)
    )
    if newer_print:  # today printed before Yahoo cut today's bar: measure vs the bar's close
        session, prev = today, bar_close
    else:
        session, prev = bar_day, chart_prev
        if bar_close is not None:
            price = bar_close if bar_day < today or not in_hours else price
        if mt_day != session:  # the stamp ran ahead of the value: stamp it at that session's close
            session_close = (venue_hours(symbol, session, cal) or VENUES[symbol][1:])[1]
            close_t = datetime.strptime(session_close, "%H:%M").time()
            mt = int(datetime.combine(session, close_t, tz).timestamp())
    note = ""
    if not newer_print:  # a newer print already measures against the bar's own close
        prev, disputed = reconcile_prev(prev, history or [], session, tz)
        if prev is None and raw_prev is not None:  # the meta's was rejected and no bar replaces it
            note = _no_prior_note(symbol, raw_prev)
        elif disputed is not None and price is not None and prev:
            d_day, d_close = disputed
            note = (f"{symbol}: the previous close is disputed — the quote's own is {prev:,.2f}, the "
                    f"daily bar for {d_day:%a %m-%d} closed {d_close:,.2f}; the row uses the first "
                    f"({(price / prev - 1.0) * 100.0:+.2f}%), the second gives "
                    f"{(price / d_close - 1.0) * 100.0:+.2f}%")
    change = change_pct = None
    if price is not None and prev:
        change, change_pct = price - prev, (price / prev - 1.0) * 100.0
    live = in_hours and session == today
    if in_hours and session < today:
        # a calendar knows the scheduled closures; a storm day is on none of them
        why = "the first minutes, or an unscheduled closure" if vouched else "first minutes, or a holiday"
        note = (note + " · " if note else "") + (
            f"{symbol}: the venue is in session ({open_s}-{close_s} {tz_name}) but has not printed "
            f"today — the row is {session:%a %m-%d}'s close ({why})")
    elif holiday and cal is not None:
        note = (note + " · " if note else "") + (
            f"{symbol}: {cal.name} is closed today (exchange holiday) — the row is "
            f"{session:%a %m-%d}'s close")
    elif hours is not None and now.weekday() < 5 and f"{now:%H:%M}" > close_s and session < today:
        note = (note + " · " if note else "") + (
            f"{symbol}: the feed has not published {today:%a %m-%d}'s close — the row is "
            f"{session:%a %m-%d}'s" + ("" if vouched else " (or today was a holiday)"))
    label = "live" if live else f"{session:%a %m-%d} close"
    if session == today and not live and mt and _before_the_bell(mt, now, close_s):
        label = PENDING_LABEL
        note = (note + " · " if note else "") + _pending_note(symbol, datetime.fromtimestamp(mt, tz))
    return replace(
        q, price=price, change=change, change_pct=change_pct, market_time=mt,
        session_date=session.isoformat(), live=live, session_label=label, session_note=note,
    )


# After the bell a delayed feed is still replaying the session: its newest value is a mid-session
# print, not the close. Some indices are stamped a little before their own close, hence the slack;
# and a feed that never moves on is a close again after the window, not pending forever.
_PENDING_WINDOW = timedelta(minutes=45)
_STAMP_SLACK = timedelta(minutes=5)


def _before_the_bell(stamp: float, now: datetime, close_s: str, *,
                     slack: timedelta = _STAMP_SLACK) -> bool:
    """Is a value stamped `stamp` from before today's close, `now` being shortly after it?"""
    bell = datetime.combine(now.date(), datetime.strptime(close_s, "%H:%M").time(), now.tzinfo)
    at = datetime.fromtimestamp(stamp, now.tzinfo)
    return bell < now <= bell + _PENDING_WINDOW and at < bell - slack


def _pending_note(symbol: str, at: datetime) -> str:
    return (f"{symbol}: the session is over and its close is not published yet — the row is the "
            f"{at:%H:%M} print")


# Indices whose own exchange is read as well as the chart feed.
EXCHANGE_QUOTES: dict[str, Callable[[httpx.Client], ExchangeQuote | None]] = {
    "^TWII": lambda client: twse_provider.fetch_taiex(client),
}
_DISPUTE_PCT = 0.5  # two sources further apart than this on one close are named, not averaged


def prefer_exchange(
    symbol: str, row: GlobalQuote | None, ex: ExchangeQuote | None, *, now_epoch: float,
    cal: VenueCalendar | None = None,
) -> GlobalQuote | None:
    """The chart feed's row with the exchange's own quote in it (pure; `now` injected).

    The exchange decides the value, the close before it and the session, unless it is a session
    behind the chart feed. The chart feed is then the second source: once both show the same
    finished session, a gap over half a percent on that close or on the one before is named in the note.
    When the exchange did not answer, the chart row stands and says so."""
    if ex is None:
        if row is None:
            return None
        said = f"{symbol}: the exchange did not answer; this is the chart feed, about 20 minutes behind"
        return replace(row, session_note=" · ".join(x for x in (row.session_note, said) if x))
    tz_name = VENUES[symbol][0]
    now = datetime.fromtimestamp(now_epoch, ZoneInfo(tz_name))
    today, session = now.date(), ex.at.date()
    if row is not None and row.session_date is not None and session.isoformat() < row.session_date:
        return row
    hours = venue_hours(symbol, today, cal)
    live = hours is not None and session == today and now.weekday() < 5 \
        and hours[0] <= f"{now:%H:%M}" <= hours[1]
    stamp = int(ex.at.timestamp())
    change = change_pct = None
    if ex.prev_close:
        change, change_pct = ex.price - ex.prev_close, (ex.price / ex.prev_close - 1.0) * 100.0
    label = "live" if live else f"{session:%a %m-%d} close"
    notes: list[str] = []
    if session == today and not live and hours is not None \
            and _before_the_bell(stamp - 1, now, hours[1], slack=timedelta(0)):
        label = PENDING_LABEL
        notes.append(_pending_note(symbol, ex.at))
    if row is not None and row.session_date == session.isoformat():
        if session < today:  # neither has today: the chart row's note already says why
            notes.append(row.session_note)
        finished = label not in ("live", PENDING_LABEL) and row.session_label != PENDING_LABEL
        prior = None if row.price is None or row.change is None else row.price - row.change
        pairs: list[tuple[str, float | None, float | None]] = [("the close before", ex.prev_close, prior)]
        if finished:
            pairs.append((f"{session:%a %m-%d}'s close", ex.price, row.price))
        for what, ours, theirs in pairs:
            if ours and theirs and abs(theirs / ours - 1.0) * 100.0 > _DISPUTE_PCT:
                notes.append(f"{symbol}: {what} is disputed — the exchange says {ours:,.2f}, the chart feed "
                             f"{theirs:,.2f}; the row uses the exchange's")
    base = row or GlobalQuote(symbol=symbol, name=symbol, price=None, change=None, change_pct=None,
                              market_state="", market_time=None)
    return replace(
        base, price=ex.price, change=change, change_pct=change_pct, market_time=stamp,
        session_date=session.isoformat(), live=live, session_label=label,
        session_note=" · ".join(n for n in notes if n), source=twse_provider.NAME,
    )


def label_session(q: GlobalQuote, meta: dict[str, Any], *, now_epoch: float) -> GlobalQuote:
    """Stamp the row with its session date + live flag from the chart meta (pure; `now` injected).

    Live = now inside the venue's current regular period AND the print is from inside it — Yahoo
    keeps serving the last period's bounds while a market is closed (a holiday Nikkei still shows
    Friday's 09:00-15:30), so a closed venue can never read as live."""
    tz_name = meta.get("exchangeTimezoneName") or "UTC"
    try:
        tz = ZoneInfo(tz_name)
    except Exception:  # noqa: BLE001 — an unknown zone degrades to UTC, never a dead card
        tz = ZoneInfo("UTC")
    period = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    start, end = period.get("start"), period.get("end")
    if q.market_time is None:
        return q
    when = datetime.fromtimestamp(q.market_time, tz)
    live = bool(start and end and start <= now_epoch <= end and q.market_time >= start)
    label = "live" if live else f"{when:%a %m-%d} close"
    return replace(q, session_date=when.date().isoformat(), live=live, session_label=label)


BOND_HOLIDAY_LABEL = "closed (bond holiday)"


def label_bond_day(q: GlobalQuote, cal: VenueCalendar | None, *, now_epoch: float) -> GlobalQuote:
    """A cash Treasury yield row on a day the bond market's calendar changes (pure; `now` injected).

    The yield indices keep ticking on a bond holiday while equities trade, and the feed calls that a
    regular session. On a holiday a row stamped today is not live and says the prints are
    indicative; after an early close a live row becomes that day's close. `cal` is the bond
    market's calendar, or None for any other row (returned as it is)."""
    if cal is None:
        return q
    now = datetime.fromtimestamp(now_epoch, cal.tz)
    today = now.date()
    if not cal.covers(today) or q.session_date != today.isoformat():
        return q
    if cal.is_holiday(today):
        note = (f"{q.symbol}: the bond market is closed today (holiday) — today's prints are "
                f"indicative, not a cash session")
        return replace(q, live=False, session_label=BOND_HOLIDAY_LABEL,
                       session_note=(q.session_note + " · " if q.session_note else "") + note)
    early = cal.early_close(today)
    if early is not None and q.live and now >= early:
        note = f"{q.symbol}: the bond market closed early today ({early:%H:%M} {cal.clock_label})"
        return replace(q, live=False, session_label=f"{today:%a %m-%d} close",
                       session_note=(q.session_note + " · " if q.session_note else "") + note)
    return q


# A future's print this recent, inside the exchange's trading week, is a market that is trading.
_GLOBEX_FRESH_S = 20 * 60


def globex_open(et: datetime) -> bool:
    """Is the electronic futures session running at this Eastern time, by the weekly clock alone:
    Sunday 18:00 through Friday 17:00, with an hour's break each day at 17:00. A holiday's halts are
    not in it, which is why `label_globex` also wants a fresh print."""
    minutes = et.hour * 60 + et.minute
    if et.weekday() == 5:
        return False
    if et.weekday() == 6:
        return minutes >= 18 * 60
    if et.weekday() == 4:
        return minutes < 17 * 60
    return not 17 * 60 <= minutes < 18 * 60


def label_globex(q: GlobalQuote, meta: dict[str, Any], *, now_epoch: float) -> GlobalQuote:
    """A future the feed calls closed while it is printing is live (pure; `now` injected).

    The feed's trading period for a future is the calendar day, midnight to midnight Eastern
    (verified 2026-12-06), and around a US holiday it can stay on an earlier day's bounds while
    the contract trades: the row then reads CLOSED with a print minutes old. No published calendar
    for the futures exchanges is available here, so the rule is the weekly clock plus the print's
    age: inside the trading week, a print from the last twenty minutes means the market is open.
    This only ever adds LIVE; a row the feed already calls live is left alone."""
    if meta.get("instrumentType") != "FUTURE" or q.live or q.market_time is None:
        return q
    age = now_epoch - q.market_time
    if not globex_open(datetime.fromtimestamp(now_epoch, _ET)) or not 0 <= age <= _GLOBEX_FRESH_S:
        return q
    return replace(q, live=True, session_label="live")


_REOPEN_WINDOW_MIN = 60  # how long after the 18:00 ET open an untouched settle is read as no print


def label_reopen(q: GlobalQuote, meta: dict[str, Any], *, now_epoch: float) -> GlobalQuote:
    """A future that has not traded since the evening reopen is not live (pure; `now` injected).

    In the first minutes after 18:00 ET the feed stamps the new session while the price is still the
    prior settle, so the row read LIVE +0.00% while the contract was already moving elsewhere. A
    live future sitting exactly on its prior settle inside the window is labeled as having no print
    yet. A contract that truly reopened unchanged gets the same label, at no cost: it reads +0.00%
    either way."""
    if meta.get("instrumentType") != "FUTURE" or not q.live or q.change is None:
        return q
    et = datetime.fromtimestamp(now_epoch, _ET)
    since_open = (et.hour - 18) * 60 + et.minute
    if not 0 <= since_open < _REOPEN_WINDOW_MIN or abs(q.change) > 1e-9:
        return q
    note = (f"{q.symbol}: no trade on this feed since the 18:00 ET reopen — the row is the prior "
            f"settle, not a flat open")
    return replace(q, live=False, session_label=NO_PRINT_LABEL, session_note=note)


def fetch_global_quotes(
    symbols: list[str], calendars: dict[str, VenueCalendar] | None = None,
) -> dict[str, GlobalQuote]:
    """Quote `symbols` from the batch chart read, each alone where the batch left it out. Failures are
    simply absent.
    `calendars` are the exchange calendars by market, for the rows one of them covers."""
    out: dict[str, GlobalQuote] = {}
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        charts = _fetch_charts(client, symbols, "1d")
        venues = [s for s in symbols if s in VENUES]
        if venues:
            time.sleep(_PACE_SECONDS)
            charts.update(_fetch_charts(client, venues, "5d"))
        for sym in symbols:
            q = _quote_one(client, sym, calendars, charts)
            if q is not None:
                out[sym] = q
    if not out:
        raise ProviderError("yahoo global: every symbol failed (endpoint change or network)")
    return out


@dataclass
class DailyHistory:
    """A symbol's recent daily bars (exchange-local dates) and its last trade, for judging whether a thin
    OTC name's day move is real. `last_trade` is the date of the latest regular-session print."""

    symbol: str
    price: float | None
    last_trade: date | None
    bars: list[tuple[date, float | None, int | None]]  # (date, close, volume)


def parse_daily_history(symbol: str, result: dict[str, Any]) -> DailyHistory | None:
    """One v8 chart result (interval=1d) as a DailyHistory; None on a shape surprise."""
    try:
        meta = result["meta"]
        tz = ZoneInfo(meta.get("exchangeTimezoneName") or "America/New_York")
        quote = result["indicators"]["quote"][0]
        stamps = result.get("timestamp") or []
        closes, volumes = quote.get("close") or [], quote.get("volume") or []
    except (KeyError, IndexError, TypeError, ValueError):
        return None
    bars: list[tuple[date, float | None, int | None]] = []
    for i, t in enumerate(stamps):
        c = closes[i] if i < len(closes) else None
        v = volumes[i] if i < len(volumes) else None
        bars.append((datetime.fromtimestamp(int(t), tz).date(),
                     None if c is None else float(c), None if v is None else int(v)))
    rmt = meta.get("regularMarketTime")
    last = datetime.fromtimestamp(int(rmt), tz).date() if isinstance(rmt, int | float) else None
    price = meta.get("regularMarketPrice")
    return DailyHistory(symbol=symbol, price=None if price is None else float(price), last_trade=last,
                        bars=bars)


def fetch_daily_history(symbols: list[str], *, start: date | None = None,
                        end: date | None = None) -> dict[str, DailyHistory]:
    """Daily bars per symbol, self-paced: the last five (range=5d), or `start` through `end` when given. A
    failed symbol is simply absent: the chart's own previousClose is not trusted for thin names (it can
    be days old), so the bars decide."""
    if start is not None:
        lo = int(datetime.combine(start, datetime.min.time(), tzinfo=UTC).timestamp())
        hi = int(datetime.combine((end or clock.today()) + timedelta(days=1), datetime.min.time(),
                                  tzinfo=UTC).timestamp())
        params: dict[str, str | int] = {"interval": "1d", "period1": lo, "period2": hi}
    else:
        params = {"interval": "1d", "range": "5d"}
    out: dict[str, DailyHistory] = {}
    with httpx.Client(timeout=30.0, follow_redirects=True) as client:
        for i, sym in enumerate(symbols):
            if i:
                time.sleep(_PACE_SECONDS)
            try:
                resp = get_with_retry(
                    _CHART_URL.format(symbol=sym), client=client, headers=_HDRS, params=params, retries=2,
                )
                h = parse_daily_history(sym, resp.json()["chart"]["result"][0])
            except Exception:  # noqa: BLE001 — per-symbol resilience: absent means unavailable
                h = None
            if h is not None:
                out[sym] = h
    return out


class FinishedBars(StateFile):
    """The daily bars before one session, by symbol: they no longer change while it runs."""

    filename = "otc-finished-bars.json"

    session: date | None = None
    bars: dict[str, list[tuple[date, float | None, int | None]]] = Field(default_factory=dict)


def fetch_session_history(symbols: list[str], session: date) -> dict[str, DailyHistory]:
    """`fetch_daily_history` for a board of thin names read many times through one `session`.

    The full charts, with the volume that says whether a name traded, are asked for once per session
    and their finished days kept. After that one batch read brings the last trade and the session's
    own close. That close carries no volume (None): whether the name traded is `last_trade`'s to say.
    A symbol the store or the batch does not have is asked for in full, so a miss is never kept."""
    store = FinishedBars.load()
    kept = store.bars if store.session == session else {}
    charts: Charts = {}
    known = [s for s in symbols if s in kept]
    if known:
        with httpx.Client(timeout=30.0, follow_redirects=True) as client:
            charts = _fetch_charts(client, known, "1d")
    out: dict[str, DailyHistory] = {}
    for sym in known:
        chart = charts.get((sym, "1d"))
        today = parse_daily_history(sym, chart) if chart is not None else None
        if today is not None:
            out[sym] = replace(today, bars=[*kept[sym], *(b for b in today.bars if b[0] == session)])
    refused = {s for s in known if charts.get((s, "1d"), {}) is None}
    full = fetch_daily_history([s for s in symbols if s not in out and s not in refused])
    if full:
        done = {s: [b for b in h.bars if b[0] < session] for s, h in full.items()}
        FinishedBars(session=session, bars={**kept, **done}).save()
    return {**out, **full}


_ET = ZoneInfo("America/New_York")


def trade_date(now: datetime | None = None) -> date:
    """The futures TRADE date: Globex sessions open at 18:00 ET for the next day's date, so an
    evening read belongs to tomorrow's session (a Sunday-night read is Monday's)."""
    now = now or clock.now(UTC)
    return (now.astimezone(_ET) + timedelta(hours=6)).date()


@dataclass
class RailsResult:
    """Rails plus the notes a reader must see (fallbacks, roll days, continuity warnings)."""

    rails: dict[str, list[GlobalQuote]]
    notes: list[str] = field(default_factory=list)
    # one row per market the exchange calendar covers (phase, when it ends, the next open, flags)
    venues: list[dict[str, Any]] = field(default_factory=list)


def resolve_rails(
    sections: list[str] | None = None, *, now: datetime | None = None,
) -> RailsResult:
    """The rails, resolved: one batch call, grouped + ordered per GLOBAL_RAILS.

    Every mapped future is quoted through its DATED contract for today's trade date (the
    futures_calendar rule), labeled with the month, and flagged on a roll day; a dated symbol
    Yahoo does not serve falls back to the continuous alias with a note. Unknown/unavailable
    symbols are omitted from their rail rather than failing the read — an overnight surface must
    degrade gracefully per-card, never brick on one delisted future.
    """
    from harness.finance import global_fixture

    sample = global_fixture.load()
    if sample is not None:  # a pack's made-up answer for its own moment: nothing is requested
        return global_fixture.rails(sample, sections)
    wanted = {k: v for k, v in GLOBAL_RAILS.items() if sections is None or k in sections}
    td = trade_date(now)
    # de-duplicated, order-preserving: a symbol on two rails (the 10-yr) is fetched once
    flat = list(dict.fromkeys(sym for rail in wanted.values() for sym, _ in rail))
    resolved = {sym: roll_check(sym, td) for sym in flat if sym in FUTURES_ROOTS}
    dated = {sym: pair[0].symbol for sym, pair in resolved.items() if pair[0] is not None}
    from harness.finance import venue_calendar as vc

    table_markets = vc.markets_for(sections)
    markets = list(dict.fromkeys([*table_markets, *(SYMBOL_MARKET[s] for s in flat if s in SYMBOL_MARKET)]))
    calendars, cal_notes = vc.load(markets) if markets else ({}, [])
    quotes = fetch_global_quotes([dated.get(s, s) for s in flat], calendars)
    notes: list[str] = list(cal_notes)
    # A dated contract Yahoo does not serve: quote the continuous alias instead (labeled as such)
    missing_dated = [s for s, d in dated.items() if d not in quotes]
    if missing_dated:
        try:
            quotes.update(fetch_global_quotes(missing_dated, calendars))
        except ProviderError:
            pass
    by_sym: dict[str, GlobalQuote] = {}
    for sym in flat:
        today, rolled = resolved.get(sym, (None, None))
        if today is not None and today.symbol in quotes:
            by_sym[sym] = replace(
                quotes[today.symbol], symbol=sym, contract=today.symbol,
                contract_month=today.label, roll_day=rolled is not None,
                rolled_from=rolled.label if rolled is not None else None,
            )
            if rolled is not None:
                notes.append(
                    f"{sym}: ROLL DAY — now {today.label} ({today.symbol}), was {rolled.label}; "
                    f"the day % is same-contract, the LEVEL steps by the calendar spread"
                )
        elif sym in quotes:
            alias = quotes[sym]
            by_sym[sym] = alias if today is None else replace(alias, contract=sym)
            if today is not None:
                notes.append(
                    f"{sym}: dated contract {today.symbol} unavailable — showing Yahoo's continuous "
                    f"alias (month unverified; its day % can straddle a roll)"
                )
    out: dict[str, list[GlobalQuote]] = {}
    for section, rail in wanted.items():
        cards = []
        for sym, display in rail:
            q = by_sym.get(sym)
            if q is not None:
                # display names are ours, not Yahoo's marketing strings; copy per rail so a shared
                # symbol carries each rail's own label. A future's month rides the name so every
                # table (CLI + the dashboard's name column) shows which contract it is reading.
                name = display
                if q.contract_month:
                    name = f"{display} · {q.contract_month}"
                    if q.rolled_from:
                        name += " (roll)"  # short: the month it left rides the note + JSON
                elif q.contract:
                    name = f"{display} · continuous"
                cards.append(replace(q, name=name))
        out[section] = cards
    notes.extend(off_session_notes(out))
    if "oil" in wanted:
        notes.extend(oil_continuity_notes(out["oil"], now=now))
    venues = vc.venue_rows(calendars, table_markets, now or clock.now(UTC))
    return RailsResult(out, notes, venues)


def fetch_global_rails(sections: list[str] | None = None) -> dict[str, list[GlobalQuote]]:
    """The rails without the notes (kept for callers that only want the cards)."""
    return resolve_rails(sections).rails


# The continuity belt: each crude future vs the ETF that holds it. A roll artifact or a bad
# print shows up as a day-% gap the ETF does not share (a roll read as −5% while BNO
# closed −0.5%). ETFs only price in US hours, so the check runs only then — overnight their day %
# is the prior session and the comparison would be noise.
CONTINUITY_PAIRS: dict[str, str] = {"BZ=F": "BNO", "CL=F": "USO"}
CONTINUITY_GAP_PP = 2.0


def _us_session_open(now: datetime) -> bool:
    from harness.finance.exchange_calendar import close_time

    et = now.astimezone(_ET)
    close = close_time(et.date())  # None on a weekend or an exchange holiday; 13:00 on an early close
    if close is None:
        return False
    minutes = et.hour * 60 + et.minute
    return 9 * 60 + 35 <= minutes <= close.hour * 60 + close.minute  # 5 min in, so the ETF has a real print


def continuity_gaps(
    cards: list[GlobalQuote], etf_quotes: dict[str, GlobalQuote],
) -> list[str]:
    """Pure: warning lines for each future whose day % disagrees with its ETF by > the gap."""
    out: list[str] = []
    for q in cards:
        etf_sym = CONTINUITY_PAIRS.get(q.symbol)
        etf = etf_quotes.get(etf_sym) if etf_sym else None
        if etf is None or q.change_pct is None or etf.change_pct is None:
            continue
        gap = q.change_pct - etf.change_pct
        if abs(gap) > CONTINUITY_GAP_PP:
            out.append(
                f"CONTINUITY: {q.symbol} {q.contract_month or 'continuous'} day {q.change_pct:+.2f}% "
                f"vs {etf_sym} {etf.change_pct:+.2f}% ({gap:+.2f}pp) — suspect a roll or a bad "
                f"print; read the ETF for direction"
            )
    return out


def oil_continuity_notes(cards: list[GlobalQuote], *, now: datetime | None = None) -> list[str]:
    now = now or clock.now(UTC)
    if not _us_session_open(now):
        return []
    try:
        etfs = fetch_global_quotes(list(CONTINUITY_PAIRS.values()))
    except ProviderError:
        return ["continuity check skipped: BNO/USO unavailable"]
    return continuity_gaps(cards, etfs)
