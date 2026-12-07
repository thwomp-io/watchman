"""Static-quote provider — offline market data from a corpus/pack fixture.

The clone-and-run path: when no Alpaca keys are configured but a corpus (or loaded weight pack) ships a
`finance/quotes.json`, the finance dashboards render from those fictional last-prices — no live calls, no
keys. It implements the same `MarketDataProvider` protocol, so every quote-based call site (net worth,
positions, concentration, day-moves, pulse, and the whole-market `market` snapshot) works unchanged.

Daily history is a second, optional fixture beside the quotes: `finance/bars.json`, one list of
closes per symbol, oldest first. The closes carry no dates. `get_bars` lays them on the weekdays
ending today, so a demo started any day shows a history that ends now, and every verb that reads
daily bars (the price chart, moves, the defensive view) runs offline. A symbol with no closes, or
no fixture at all, has no bars and the caller degrades as before.

Fixture formats:
- quotes — `{ "SYM": {"price": 1.0, "prev_close": 0.99, ...}, ... }`. A bare number (`"SYM": 1.0`)
  is accepted as just the price. Fields mirror the `Quote` model.
- bars — `{ "closes": { "SYM": [c0, c1, ...], ... } }`. Open, high, low and volume are derived:
  open is the prior close, high and low sit 0.4% outside the open-close range.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from harness import clock
from harness.finance.models import AuctionPrint, Bar, ExtendedTrade, Quote, SessionClose
from harness.finance.providers.base import ProviderError

_OPTIONAL_FLOATS = ("prev_close", "day_open", "day_high", "day_low")


class StaticQuoteProvider:
    name = "static"

    def __init__(self, quotes_path: Path, bars_path: Path | None = None) -> None:
        self._path = Path(quotes_path)
        self._quotes = self._load()
        self._closes = self._load_closes(Path(bars_path)) if bars_path else {}

    @staticmethod
    def _load_closes(path: Path) -> dict[str, list[float]]:
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            closes = raw["closes"]
            return {str(k).upper(): [float(c) for c in v] for k, v in closes.items()}
        except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            raise ProviderError(f"static bars unreadable ({path}): {e}") from e

    def _load(self) -> dict[str, dict[str, Any]]:
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise ProviderError(f"static quotes unreadable ({self._path}): {e}") from e
        if not isinstance(raw, dict):
            raise ProviderError(f"static quotes must be a JSON object of symbol→quote ({self._path})")
        # a bare number is shorthand for {"price": n}
        return {
            str(k).upper(): (v if isinstance(v, dict) else {"price": v})
            for k, v in raw.items()
        }

    def get_quotes(self, symbols: list[str]) -> list[Quote]:
        out: list[Quote] = []
        for sym in symbols:
            q = self._quotes.get(sym.upper())
            price = q.get("price") if q is not None else None
            if q is None or price is None:
                out.append(Quote(symbol=sym.upper(), available=False, feed="static",
                                 note="no static quote (offline demo data)"))
                continue
            kwargs: dict[str, Any] = {
                k: float(q[k]) for k in _OPTIONAL_FLOATS if q.get(k) is not None
            }
            if q.get("volume") is not None:
                kwargs["volume"] = int(q["volume"])
            out.append(Quote(symbol=sym.upper(), available=True, price=float(price),
                             as_of=q.get("as_of"), feed="static", note="offline demo data", **kwargs))
        return out

    def get_session_closes(self, symbols: list[str], session: date) -> dict[str, SessionClose]:
        """Offline demo data has no session history: positions keep the static price."""
        return {}

    def get_extended_trades(self, symbols: list[str], session: date) -> dict[str, ExtendedTrade]:
        """Offline demo data has no extended-hours prints."""
        return {}

    def get_closing_auction(self, symbol: str, session: date) -> AuctionPrint | None:
        """Offline demo data has no trade tape."""
        return None

    def get_bars(
        self, symbol: str, *, start: str, end: str | None = None, timeframe: str = "1Day"
    ) -> list[Bar]:
        """The symbol's fixture closes on the weekdays ending at `end` (default today), from `start`
        on. Daily only: another timeframe, or a symbol with no closes, is no bars."""
        closes = self._closes.get(symbol.upper())
        if not closes or timeframe != "1Day":
            return []
        last = date.fromisoformat(end[:10]) if end else self._today()
        first = date.fromisoformat(start[:10])
        days: list[date] = []
        d = last
        while len(days) < len(closes):
            if d.weekday() < 5:
                days.append(d)
            d -= timedelta(days=1)
        days.reverse()
        bars: list[Bar] = []
        for i, (day, c) in enumerate(zip(days, closes, strict=True)):
            if day < first:
                continue
            o = closes[i - 1] if i else c
            bars.append(Bar(t=f"{day.isoformat()}T05:00:00Z", o=o, h=round(max(o, c) * 1.004, 4),
                            l=round(min(o, c) * 0.996, 4), c=c, v=1_000_000))
        return bars

    def get_corporate_actions(
        self, symbols: list[str], start: date, end: date, types: str = ""
    ) -> dict[str, list[dict[str, Any]]]:
        """Corporate actions from the fixture beside the quotes (`corporate-actions.json`: the live
        API's shape, `{kind: [rows]}`), kept to the symbols asked for. No fixture is no actions."""
        path = self._path.parent / "corporate-actions.json"
        if not path.is_file():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as e:
            raise ProviderError(f"static corporate actions unreadable ({path}): {e}") from e
        wanted = {s.upper() for s in symbols}
        out: dict[str, list[dict[str, Any]]] = {}
        for kind, rows in raw.items():
            if not isinstance(rows, list):
                continue  # a note or other metadata key
            kept = [r for r in rows if isinstance(r, dict) and str(r.get("symbol", "")).upper() in wanted]
            if kept:
                out[kind] = kept
        return out

    def get_splits_many(self, symbols: list[str], since: str) -> dict[str, list[tuple[str, float]]]:
        """The fixture closes are one continuous series: no splits."""
        return {}

    @staticmethod
    def _today() -> date:
        return clock.today()


def build_static_provider(quotes_path: Path, bars_path: Path | None = None) -> StaticQuoteProvider:
    return StaticQuoteProvider(quotes_path, bars_path)
