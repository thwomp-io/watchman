"""Alpaca market-data provider — the v0 (and sole) provider.

Read-only Market Data API v2 (https://data.alpaca.markets). Free tier: real-time IEX feed +
15-min-delayed SIP — plenty for research use. Auth via key-id/secret headers. The raw-GET
seam (`_raw_get`) is monkeypatched in tests so unit tests never hit the network.

Coverage caveat (handled, not hidden): Alpaca covers US-listed equities/ETFs. Mutual funds
and many OTC/grey-market ADRs are NOT covered -> returned Quote(available=False)
with a note, so callers can degrade gracefully (this is exactly why fund-proxy exists).
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from typing import Any

import httpx

from harness import clock
from harness._http import describe_http_error, get_with_retry
from harness.finance.models import AuctionPrint, Bar, ExtendedTrade, Quote, SessionClose
from harness.finance.providers.base import ProviderError
from harness.finance.sessions import ET, equity_trade_date, print_phase, session_close

_DATA_BASE = "https://data.alpaca.markets"
_TRADING_BASE = "https://paper-api.alpaca.markets"  # contracts roster (read-only metadata; no orders)
_OPTION_PAGE_LIMIT = 1000  # data-API max page size for option snapshots
_CONTRACT_PAGE_LIMIT = 10000  # trading-API max page size for the contracts roster
# The contracts endpoint SILENTLY defaults its expiration window to ~1 week out (a multi-year ~900-contract
# chain comes back as only ~130 near-dated contracts) — an explicit far lte is load-bearing for LEAPS.
_CONTRACT_LOOKAHEAD_DAYS = 1200


def bars_feed(feed: str) -> str:
    """The feed to request from the bars endpoint. Alpaca's `delayed_sip` exists only for snapshots and
    latest quotes; the bars endpoint answers 400 "invalid feed: delayed_sip" (verified 2026-10-27). On
    the free plan `sip` bars are the same delayed consolidated data, so bars ask for `sip`."""
    return "sip" if feed == "delayed_sip" else feed


# The free plan serves SIP bars only from 15 minutes back ("subscription does not permit querying
# recent SIP data"); a minute of margin covers clock skew.
_SIP_DELAY = timedelta(minutes=16)


def delayed_end(end: str | None, now: datetime) -> str:
    """`delayed_sip` bars end no later than 16 minutes ago: an absent end, or one at or after the cutoff
    (a date-only end counts as reaching through that day), becomes the cutoff (RFC 3339, UTC).

    "Through that day" means midnight US Eastern, which is 04:00-05:00 UTC the next morning: comparing
    the bare date with the cutoff's UTC date let an evening request for today through, and Alpaca refused
    it ("subscription does not permit querying recent SIP data")."""
    cutoff = now - _SIP_DELAY
    stamp = cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")
    if not end:
        return stamp
    if len(end) == 10:  # YYYY-MM-DD
        through = datetime.combine(date.fromisoformat(end) + timedelta(days=1), time(0), tzinfo=ET)
        return stamp if through > cutoff else end
    given = datetime.fromisoformat(end.replace("Z", "+00:00"))
    if given.tzinfo is None:
        given = given.replace(tzinfo=UTC)
    return stamp if given > cutoff else end


# Trade conditions that report a price without being a trade at that moment: the listing market's
# official close ("M") and official open ("Q"), and a corrected consolidated close ("9").
_NOT_A_PRINT = frozenset({"M", "Q", "9"})

_AUCTION_MAX_PAGES = 5  # 10,000 trades a page: the first minute after the close fits in one for most names


def _alpaca_reason(e: httpx.HTTPError) -> str:
    """Alpaca's own one-line reason from an error body ({"message": "..."}), or ''."""
    if not isinstance(e, httpx.HTTPStatusError):
        return ""
    try:
        msg = e.response.json().get("message")
    except (ValueError, AttributeError):
        return ""
    return f" — {msg}" if isinstance(msg, str) and msg else ""


def _bar_session(bar: dict[str, Any]) -> date | None:
    """A daily bar's session date: its timestamp is midnight New York time (e.g. 04:00Z in summer)."""
    t = bar.get("t")
    if not isinstance(t, str):
        return None
    return datetime.fromisoformat(t.replace("Z", "+00:00")).astimezone(ET).date()


def _session_close(symbol: str, snap: Any, session: date, feed: str) -> SessionClose | None:
    """The close for `session` from a snapshot's dailyBar / prevDailyBar, whichever is dated that day."""
    if not isinstance(snap, dict):
        return None
    daily, prev = snap.get("dailyBar") or {}, snap.get("prevDailyBar") or {}
    for bar, before in ((daily, prev), (prev, None)):
        if bar.get("c") is not None and _bar_session(bar) == session:
            prior = before.get("c") if before else None
            return SessionClose(
                symbol=symbol, close=float(bar["c"]), session=session.isoformat(), source=feed,
                prior_close=float(prior) if prior is not None else None,
            )
    return None


# A day's move at least this large (%) is checked for a split before it's believed. Snapshot bars aren't
# split-adjusted, so on a split's ex-date the prior close is the pre-split price (a 3:1 split read as
# -70%). The smallest common split, 5:4, moves a price 20%; a real move this size just finds no split.
_SPLIT_SUSPECT_PCT = 15.0


def _ratio_label(r: float) -> str:
    """3.0 -> '3:1', 0.1 -> '1:10', 1.25 -> '5:4' (as a split ratio is written)."""
    from fractions import Fraction

    f = Fraction(r).limit_denominator(100)
    return f"{f.numerator}:{f.denominator}"


def _bars(rows: object) -> list[Bar]:
    return [Bar.model_validate(b) for b in rows if isinstance(b, dict)] if isinstance(rows, list) else []


class AlpacaProvider:
    name = "alpaca"

    def __init__(self, key_id: str | None, secret_key: str | None, *, feed: str = "iex") -> None:
        self._key_id = key_id
        self._secret_key = secret_key
        self._feed = feed
        self.request_count = 0

    def _headers(self) -> dict[str, str]:
        if not (self._key_id and self._secret_key):
            raise ProviderError(
                "ALPACA_API_KEY_ID / ALPACA_API_SECRET_KEY are not set — cannot query market data. "
                "Add them to .env (free keys at https://app.alpaca.markets/)."
            )
        return {"APCA-API-KEY-ID": self._key_id, "APCA-API-SECRET-KEY": self._secret_key}

    # --- seam for tests: override to feed canned JSON instead of hitting the network ---
    def _raw_get(self, path: str, params: dict[str, str | int]) -> dict[str, Any]:
        try:
            resp = get_with_retry(f"{_DATA_BASE}{path}", params=params, headers=self._headers())
        except httpx.HTTPError as e:  # one line for the caller (an unknown symbol is an HTTP 400)
            raise ProviderError(f"alpaca {path}: {describe_http_error(e)}{_alpaca_reason(e)}") from None
        self.request_count += 1
        data = resp.json()
        return data if isinstance(data, dict) else {}

    def get_splits(self, symbol: str, since: str) -> list[tuple[str, float]]:
        """Forward/reverse splits with an ex-date on or after `since` → [(ex_date, new/old)].
        The corporate-actions endpoint on the same data host."""
        raw = self._raw_get(
            "/v1/corporate-actions",
            {"symbols": symbol.upper(), "types": "forward_split,reverse_split", "start": since},
        )
        ca = raw.get("corporate_actions") or {}
        out: list[tuple[str, float]] = []
        for kind in ("forward_splits", "reverse_splits"):
            for row in ca.get(kind) or []:
                try:
                    out.append((str(row["ex_date"]), float(row["new_rate"]) / float(row["old_rate"])))
                except (KeyError, TypeError, ValueError, ZeroDivisionError):
                    continue
        return sorted(out)

    def get_splits_many(self, symbols: list[str], since: str) -> dict[str, list[tuple[str, float]]]:
        """Splits with an ex-date on or after `since` for many symbols → symbol: [(ex_date, new/old)].
        One corporate-actions request per 100 symbols (plus one per further page)."""
        out: dict[str, list[tuple[str, float]]] = {}
        wanted = [s.upper() for s in symbols]
        for i in range(0, len(wanted), 100):
            params: dict[str, str | int] = {
                "symbols": ",".join(wanted[i:i + 100]), "types": "forward_split,reverse_split",
                "start": since, "limit": 1000,
            }
            for _ in range(20):  # pages; a bound, not an expectation
                raw = self._raw_get("/v1/corporate-actions", params)
                ca = raw.get("corporate_actions") or {}
                for kind in ("forward_splits", "reverse_splits"):
                    for row in ca.get(kind) or []:
                        try:
                            ratio = float(row["new_rate"]) / float(row["old_rate"])
                            sym = str(row["symbol"]).upper()
                            out.setdefault(sym, []).append((str(row["ex_date"]), ratio))
                        except (KeyError, TypeError, ValueError, ZeroDivisionError):
                            continue
                token = raw.get("next_page_token")
                if not token:
                    break
                params = {**params, "page_token": str(token)}
        return {sym: sorted(rows) for sym, rows in out.items()}

    def get_corporate_actions(
        self, symbols: list[str], start: date, end: date,
        types: str = "cash_dividend,forward_split,reverse_split,name_change",
    ) -> dict[str, list[dict[str, Any]]]:
        """Corporate actions for many symbols → {kind: [raw rows]} (kinds as the API names them:
        `cash_dividends`, `forward_splits`, `reverse_splits`, `name_changes`). The window filters on
        each row's process date, which for a dividend is its PAY date, and with no `end` the API
        returns only a few days: pass both, and reach past the last ex-date wanted by the usual gap
        to payment (verified 2026-12-06). One request per 100 symbols, plus one per further page."""
        out: dict[str, list[dict[str, Any]]] = {}
        wanted = sorted({s.upper() for s in symbols})
        for i in range(0, len(wanted), 100):
            params: dict[str, str | int] = {
                "symbols": ",".join(wanted[i:i + 100]), "types": types, "limit": 1000,
                "start": start.isoformat(), "end": end.isoformat(),
            }
            for _ in range(20):  # pages; a bound, not an expectation
                raw = self._raw_get("/v1/corporate-actions", params)
                for kind, rows in (raw.get("corporate_actions") or {}).items():
                    out.setdefault(kind, []).extend(r for r in rows if isinstance(r, dict))
                token = raw.get("next_page_token")
                if not token:
                    break
                params = {**params, "page_token": str(token)}
        return out

    def _ex_date_splits(self, suspects: dict[str, date]) -> dict[str, float]:
        """symbol -> new/old for a split whose ex-date is that symbol's given session: the one day a
        snapshot's prior close is still the pre-split price. One corporate-actions call for every suspect;
        a failure adjusts nothing (the move then reads as the feed gave it)."""
        if not suspects:
            return {}
        try:
            raw = self._raw_get("/v1/corporate-actions", {
                "symbols": ",".join(sorted(suspects)), "types": "forward_split,reverse_split",
                "start": min(suspects.values()).isoformat(), "end": max(suspects.values()).isoformat(),
            })
        except ProviderError:
            return {}
        ca = raw.get("corporate_actions") or {}
        out: dict[str, float] = {}
        for kind in ("forward_splits", "reverse_splits"):
            for row in ca.get(kind) or []:
                try:
                    sym, ex = str(row["symbol"]).upper(), date.fromisoformat(str(row["ex_date"]))
                    ratio = float(row["new_rate"]) / float(row["old_rate"])
                except (KeyError, TypeError, ValueError, ZeroDivisionError):
                    continue
                if suspects.get(sym) == ex and ratio > 0:
                    out[sym] = out.get(sym, 1.0) * ratio
        return out

    @staticmethod
    def _split_suspect(price: float | None, prev: float | None) -> bool:
        return bool(price and prev and abs(price / prev - 1.0) * 100.0 >= _SPLIT_SUSPECT_PCT)

    def get_quotes(self, symbols: list[str]) -> list[Quote]:
        if not symbols:
            return []
        raw = self._raw_get(
            "/v2/stocks/snapshots",
            {"symbols": ",".join(s.upper() for s in symbols), "feed": self._feed},
        )
        # The snapshots endpoint returns {symbol: snapshot} (sometimes nested under "snapshots").
        snaps = raw.get("snapshots", raw)
        out: list[Quote] = []
        suspects: dict[str, date] = {}
        for sym in symbols:
            snap = snaps.get(sym.upper()) if isinstance(snaps, dict) else None
            q = self._quote_from_snapshot(sym.upper(), snap)
            out.append(q)
            day = _bar_session((snap or {}).get("dailyBar") or {}) if isinstance(snap, dict) else None
            if self._feed != "iex" and isinstance(snap, dict):
                day = self._next_session_print(q, snap) or day
            if day is not None and self._split_suspect(q.price, q.prev_close):
                suspects[q.symbol] = day
        if self._feed == "iex":
            self._reference_closes(out, snaps if isinstance(snaps, dict) else {})
        ratios = self._ex_date_splits(suspects)
        for q in out:
            if q.symbol in ratios and q.prev_close:
                r = ratios[q.symbol]
                q.prev_close = q.prev_close / r
                why = f"prior close adjusted for a {_ratio_label(r)} split (ex-date {suspects[q.symbol]})"
                q.note = f"{q.note} · {why}" if q.note else why
        return out

    @staticmethod
    def _next_session_print(q: Quote, snap: dict[str, Any]) -> date | None:
        """Re-base a consolidated-tape quote whose latest print belongs to a later trade date than
        the snapshot's daily bar, in place; returns that trade date, or None when nothing changed.

        The consolidated daily bar does not roll during the overnight session (verified
        2026-12-07), so from 20:00 ET the snapshot pairs a print for the NEXT trade date with a
        `prevDailyBar` two sessions back, and the day move then spans the whole prior session as
        well. The reference becomes the daily bar's own close (the last official one), the prior
        session's open, high, low and volume are dropped, and the note names the print's phase.
        A close re-report is not a print and is left alone."""
        trade, daily = snap.get("latestTrade") or {}, snap.get("dailyBar") or {}
        t, bar_day = trade.get("t"), _bar_session(daily)
        if not (q.available and isinstance(t, str) and trade.get("p") is not None):
            return None
        if bar_day is None or daily.get("c") is None or _NOT_A_PRINT & set(trade.get("c") or []):
            return None
        stamp = datetime.fromisoformat(t.replace("Z", "+00:00"))
        trade_date = equity_trade_date(stamp)
        if trade_date <= bar_day:
            return None
        q.prev_close = float(daily["c"])
        q.day_open = q.day_high = q.day_low = q.volume = None
        q.note = f"{print_phase(stamp)} print for {trade_date}; measured from the {bar_day} close"
        return trade_date

    def _reference_closes(self, quotes: list[Quote], venue_snaps: dict[str, Any]) -> None:
        """Set each quote's previous close from the consolidated daily bars, in place.

        The real-time venue's own bars are a poor reference: it has a daily bar only for a day the
        name traded THERE, so a thin fund's "previous close" can be two sessions old, and its close
        is its own last regular trade, which for a thin name can be hours before the bell and well
        off the official close (verified 2026-12-06). The consolidated tape's daily bar closes at
        the official close, and a day-old close loses nothing to that feed's 15-minute delay. The
        consolidated daily bar does not roll during the overnight session (verified 2026-12-07).

        The reference is the consolidated close of the latest session before the one the quote is
        in. Where the venue has not traded in a session the tape already shows, the price also
        comes from the tape (15 minutes delayed) and the note says so. One request; on a failure
        the venue's own values stand."""
        want = [q.symbol for q in quotes if q.available]
        if not want:
            return
        try:
            tape = self._raw_get("/v2/stocks/snapshots", {"symbols": ",".join(want), "feed": "delayed_sip"})
        except ProviderError:
            return
        tape = tape.get("snapshots", tape) if isinstance(tape, dict) else {}
        for q in quotes:
            mine, theirs = venue_snaps.get(q.symbol), tape.get(q.symbol)
            if not (q.available and isinstance(mine, dict) and isinstance(theirs, dict)):
                continue
            daily, prev = theirs.get("dailyBar") or {}, theirs.get("prevDailyBar") or {}
            closes = [(d, float(b["c"])) for b in (daily, prev)
                      if (d := _bar_session(b)) is not None and b.get("c") is not None]
            my_day = _bar_session(mine.get("dailyBar") or {})
            tape_day = _bar_session(daily)
            current = max((d for d in (my_day, tape_day) if d is not None), default=None)
            if current is None:
                continue
            notes: list[str] = []
            if my_day is not None and tape_day is not None and my_day < tape_day:
                trade = theirs.get("latestTrade") or {}
                real = trade.get("p") is not None and not _NOT_A_PRINT & set(trade.get("c") or [])
                price, stamp = (trade.get("p"), trade.get("t")) if real else (daily.get("c"), daily.get("t"))
                if price is not None:
                    q.price, q.as_of = float(price), stamp
                    q.day_open = float(daily["o"]) if daily.get("o") is not None else q.day_open
                    q.day_high = float(daily["h"]) if daily.get("h") is not None else q.day_high
                    q.day_low = float(daily["l"]) if daily.get("l") is not None else q.day_low
                    notes.append("price from the consolidated tape, 15 min delayed (no trade on the "
                                 f"real-time venue on {tape_day})")
            before = [(d, c) for d, c in closes if d < current]
            if not before:
                continue
            ref_day, ref = max(before)
            venue_prev_day = _bar_session(mine.get("prevDailyBar") or {})
            if venue_prev_day is not None and venue_prev_day < ref_day and not notes:
                notes.append(f"prior close from the consolidated tape ({ref_day}); the real-time venue's "
                             f"own previous bar was {venue_prev_day}")
            q.prev_close = ref
            if notes:
                q.note = " · ".join([n for n in (q.note,) if n] + notes)

    def get_session_closes(self, symbols: list[str], session: date) -> dict[str, SessionClose]:
        """The official close of the regular `session`, from snapshot daily bars. `delayed_sip` first:
        its daily bar closes at the consolidated official close (verified 2026-10-28, matching a broker's
        close to the cent), and the daily bar excludes extended hours. IEX's daily bar is the
        fallback (IEX's own last regular-session trade, a few cents off). The bar is picked by DATE, so
        a pre-open read the next morning still gets the prior session."""
        out: dict[str, SessionClose] = {}
        want = [s.upper() for s in symbols]
        for feed in ("delayed_sip", "iex"):
            missing = [s for s in want if s not in out]
            if not missing:
                break
            try:
                snaps = self._raw_get("/v2/stocks/snapshots", {"symbols": ",".join(missing), "feed": feed})
            except ProviderError:
                continue
            for sym in missing:
                close = _session_close(sym, snaps.get(sym), session, feed)
                if close is not None:
                    out[sym] = close
        suspects = {s: session for s, c in out.items() if self._split_suspect(c.close, c.prior_close)}
        for sym, r in self._ex_date_splits(suspects).items():
            prior = out[sym].prior_close
            if prior:
                out[sym].prior_close = prior / r
        return out

    def get_extended_trades(self, symbols: list[str], session: date) -> dict[str, ExtendedTrade]:
        """The latest `delayed_sip` print per symbol when it came after the session's close (16:00 ET,
        13:00 on an early-close day; the consolidated tape: IEX alone sees a sliver of extended hours).
        Each is labeled with its phase (post-market, overnight, pre-market) and its trade date.

        A snapshot's latest trade is not always a print: at 20:00 ET the listing market re-reports
        its official close (condition "M"), stamped four hours after the bell at the closing price,
        and it then reads as a flat extended-hours trade (verified 2026-12-06). Those re-reports are
        skipped and the snapshot's last minute bar, which is built from real trades, stands in."""
        cutoff = datetime.combine(session, session_close(session), tzinfo=ET)
        snaps = self._raw_get(
            "/v2/stocks/snapshots", {"symbols": ",".join(s.upper() for s in symbols), "feed": "delayed_sip"}
        )
        out: dict[str, ExtendedTrade] = {}
        for sym in (s.upper() for s in symbols):
            snap = snaps.get(sym)
            trade = (snap.get("latestTrade") or {}) if isinstance(snap, dict) else {}
            t, p, source = trade.get("t"), trade.get("p"), "trade"
            if _NOT_A_PRINT & set(trade.get("c") or []):
                bar = (snap.get("minuteBar") or {}) if isinstance(snap, dict) else {}
                t, p, source = bar.get("t"), bar.get("c"), "minute bar"
            if not isinstance(t, str) or p is None:
                continue
            stamp = datetime.fromisoformat(t.replace("Z", "+00:00"))
            if stamp > cutoff:
                out[sym] = ExtendedTrade(
                    symbol=sym, price=float(p), t=t, phase=print_phase(stamp),
                    trade_date=equity_trade_date(stamp).isoformat(), source=source)
        return out

    def get_closing_auction(self, symbol: str, session: date) -> AuctionPrint | None:
        """The closing cross from the SIP trade tape: the LARGEST trade carrying condition "6" (Closing Print)
        in the first minute after the close (16:00 ET; 13:00 on an early-close day). Other venues tag small
        prints "6" too (QQQ 10/30: Arca 139 @ 690.59 beside Nasdaq's 1,377,942 @ 690.49), NYSE prints its
        cross "6" without "X", and the official-close re-report ("M") isn't counted (verified 2026-10-30 on
        Nasdaq- and NYSE-listed names). The free plan serves SIP trades from 15 minutes back."""
        start = datetime.combine(session, session_close(session), tzinfo=ET).astimezone(UTC)
        params: dict[str, str | int] = {
            "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end": (start + timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "feed": "sip",
            "limit": 10000,
        }
        best: dict[str, Any] | None = None
        for _ in range(_AUCTION_MAX_PAGES):
            raw = self._raw_get(f"/v2/stocks/{symbol.upper()}/trades", params)
            for t in raw.get("trades") or []:
                if isinstance(t, dict) and "6" in (t.get("c") or []) and t.get("p") is not None:
                    if best is None or int(t.get("s") or 0) > int(best.get("s") or 0):
                        best = t
            token = raw.get("next_page_token")
            if not token:
                break
            params["page_token"] = str(token)
        if best is None:
            return None
        return AuctionPrint(symbol=symbol.upper(), price=float(best["p"]), size=int(best.get("s") or 0),
                            exchange=str(best.get("x") or ""))

    def _quote_from_snapshot(self, symbol: str, snap: Any) -> Quote:
        if not isinstance(snap, dict):
            return Quote(
                symbol=symbol,
                available=False,
                feed=self._feed,
                note="no snapshot returned (not on this feed — mutual fund / OTC / unknown symbol)",
            )
        trade = snap.get("latestTrade") or {}
        daily = snap.get("dailyBar") or {}
        prev = snap.get("prevDailyBar") or {}
        price = trade.get("p") if trade.get("p") is not None else daily.get("c")
        if price is None:
            return Quote(
                symbol=symbol,
                available=False,
                feed=self._feed,
                note="snapshot had no trade/daily price",
            )
        return Quote(
            symbol=symbol,
            available=True,
            price=float(price),
            prev_close=float(prev["c"]) if prev.get("c") is not None else None,
            day_open=float(daily["o"]) if daily.get("o") is not None else None,
            day_high=float(daily["h"]) if daily.get("h") is not None else None,
            day_low=float(daily["l"]) if daily.get("l") is not None else None,
            volume=int(daily["v"]) if daily.get("v") is not None else None,
            as_of=trade.get("t"),
            feed=self._feed,
        )

    def get_bars(
        self, symbol: str, *, start: str, end: str | None = None, timeframe: str = "1Day"
    ) -> list[Bar]:
        raw = self._raw_get(f"/v2/stocks/{symbol.upper()}/bars", self._bars_params(start, end, timeframe))
        return _bars(raw.get("bars"))

    def get_bars_many(
        self, symbols: list[str], *, start: str, end: str | None = None, timeframe: str = "1Day"
    ) -> dict[str, list[Bar]]:
        """`get_bars` for many symbols in one paged request → symbol: bars. A symbol the feed does not
        carry is absent; one it cannot parse (BRK-B) fails the whole request (verified 2026-12-21)."""
        params = {**self._bars_params(start, end, timeframe), "symbols": ",".join(s.upper() for s in symbols)}
        out: dict[str, list[Bar]] = {}
        while True:
            raw = self._raw_get("/v2/stocks/bars", params)
            for symbol, rows in (raw.get("bars") or {}).items():
                out.setdefault(symbol, []).extend(_bars(rows))  # a symbol can run across pages
            token = raw.get("next_page_token")
            if not token:
                return out
            params["page_token"] = str(token)

    def _bars_params(self, start: str, end: str | None, timeframe: str) -> dict[str, str | int]:
        params: dict[str, str | int] = {
            "timeframe": timeframe,
            "start": start,
            "feed": bars_feed(self._feed),
            "limit": 10000,
            # split-adjusted bars: Alpaca defaults to RAW, which renders a stock split as a giant
            # fake drawdown and can seed a bogus move-day. Request split-adjustment so a split is
            # not misread as a real move. Dividends stay raw (price history, not total return).
            "adjustment": "split",
        }
        if self._feed == "delayed_sip":
            end = delayed_end(end, clock.now(UTC))
        if end:
            params["end"] = end
        return params

    # --- seam for tests: the trading API (contracts roster) mirrors _raw_get on its own base ---
    def get_crypto_snapshots(self, pairs: list[str]) -> dict[str, dict[str, Any]]:
        """Latest quote, trade and daily bars per pair (`BTC/USD`) → raw {pair: snapshot}. The crypto
        market-data API answers around the clock, weekends included. It is the provider's own venue,
        which trades thinly: read the QUOTE (bid and ask track the wider market within a few basis
        points), not the last trade, which can be many minutes old (verified 2026-12-06)."""
        raw = self._raw_get("/v1beta3/crypto/us/snapshots", {"symbols": ",".join(pairs)})
        snaps = raw.get("snapshots")
        return snaps if isinstance(snaps, dict) else {}

    def get_crypto_hourly(self, pairs: list[str], start: datetime) -> dict[str, list[tuple[datetime, float]]]:
        """Hourly closes per pair since `start`, oldest first → {pair: [(bar start, close)]}. An hour
        with no trade on the venue has no bar. Pages until the window is exhausted."""
        out: dict[str, list[tuple[datetime, float]]] = {p: [] for p in pairs}
        params: dict[str, str | int] = {
            "symbols": ",".join(pairs), "timeframe": "1Hour", "limit": 10000, "sort": "asc",
            "start": start.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        }
        for _ in range(20):  # a week of hours for a handful of pairs is one page; the cap is a backstop
            raw = self._raw_get("/v1beta3/crypto/us/bars", params)
            for pair, bars in (raw.get("bars") or {}).items():
                for b in bars:
                    stamp = datetime.fromisoformat(str(b["t"]).replace("Z", "+00:00"))
                    out.setdefault(pair, []).append((stamp, float(b["c"])))
            token = raw.get("next_page_token")
            if not token:
                break
            params["page_token"] = str(token)
        return out

    def _raw_get_trading(self, path: str, params: dict[str, str | int]) -> dict[str, Any]:
        try:
            resp = get_with_retry(f"{_TRADING_BASE}{path}", params=params, headers=self._headers())
        except httpx.HTTPError as e:  # one line for the caller (an unknown symbol is an HTTP 400)
            raise ProviderError(f"alpaca {path}: {describe_http_error(e)}{_alpaca_reason(e)}") from None
        self.request_count += 1
        data = resp.json()
        return data if isinstance(data, dict) else {}

    def list_assets(self) -> list[dict[str, Any]]:
        """Every active US stock: symbol, name, exchange, status (about 14,000 rows, 6 MB). Reference data;
        nothing here reads or places an order."""
        try:
            resp = get_with_retry(
                f"{_TRADING_BASE}/v2/assets", params={"status": "active", "asset_class": "us_equity"},
                headers=self._headers(), timeout=60.0,
            )
        except httpx.HTTPError as e:
            raise ProviderError(f"alpaca /v2/assets: {describe_http_error(e)}{_alpaca_reason(e)}") from None
        self.request_count += 1
        data = resp.json()
        return [a for a in data if isinstance(a, dict)] if isinstance(data, list) else []

    def get_market_calendar(self, market: str, start: date, end: date) -> dict[str, Any]:
        """One market's trading days between two dates → the raw response: `market` (with its
        timezone) and `calendar`, one row per trading day with its core hours and, where the market
        has them, pre, post, lunch and overnight windows.

        Read-only reference data off the trading host (no account, order or position is touched). A
        holiday is a missing date and a half-day is an earlier `core_end`; neither is flagged. A
        market the provider does not publish is an HTTP 400 "invalid market" (verified 2026-12-06)."""
        return self._raw_get_trading(
            f"/v3/calendar/{market}", {"start": start.isoformat(), "end": end.isoformat()})

    def fetch_option_chain_snapshots(self, symbol: str) -> dict[str, Any]:
        """Full option-chain snapshots for one underlying → raw {OCC symbol: snapshot}.

        Uses the INDICATIVE feed (the free tier — indicative quotes, not the OPRA consolidated
        tape; plenty for sentiment gauges). Follows `next_page_token` until the chain is exhausted
        (a liquid underlying runs well past one 1000-contract page)."""
        snaps: dict[str, Any] = {}
        params: dict[str, str | int] = {"feed": "indicative", "limit": _OPTION_PAGE_LIMIT}
        while True:
            raw = self._raw_get(f"/v1beta1/options/snapshots/{symbol.upper()}", params)
            page = raw.get("snapshots")
            if isinstance(page, dict):
                snaps.update(page)
            token = raw.get("next_page_token")
            if not token or not page:
                return snaps
            params = {**params, "page_token": str(token)}

    def fetch_option_open_interest(self, symbol: str) -> tuple[dict[str, int], str | None]:
        """Open interest per contract from the trading-API roster → ({OCC symbol: OI}, newest
        OI date).

        Read-only metadata off the paper-trading host (no order capability is touched). The
        explicit expiration window is load-bearing — without it the endpoint silently truncates to
        ~1 week of expiries. Contracts with no reported OI yet (fresh listings) are omitted, and OI
        itself is exchange-reported on a ~1-day lag (the returned date says so)."""
        today = clock.today()
        oi: dict[str, int] = {}
        as_of: str | None = None
        params: dict[str, str | int] = {
            "underlying_symbols": symbol.upper(),
            "limit": _CONTRACT_PAGE_LIMIT,
            "expiration_date_gte": today.isoformat(),
            "expiration_date_lte": (today + timedelta(days=_CONTRACT_LOOKAHEAD_DAYS)).isoformat(),
        }
        while True:
            raw = self._raw_get_trading("/v2/options/contracts", params)
            contracts = raw.get("option_contracts") or []
            if isinstance(contracts, list):
                for c in contracts:
                    if not (isinstance(c, dict) and c.get("symbol") and c.get("open_interest")):
                        continue
                    oi[str(c["symbol"])] = int(float(c["open_interest"]))
                    d = c.get("open_interest_date")
                    if isinstance(d, str) and (as_of is None or d > as_of):
                        as_of = d
            token = raw.get("next_page_token")
            if not token or not contracts:
                return oi, as_of
            params = {**params, "page_token": str(token)}


def build_alpaca_provider(
    key_id: str | None, secret_key: str | None, *, feed: str = "iex"
) -> AlpacaProvider:
    return AlpacaProvider(key_id=key_id, secret_key=secret_key, feed=feed)
