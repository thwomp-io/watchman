"""The crypto rows of the global read: the tape that trades on a Saturday.

Index futures, Asia, Europe and oil are all shut from Friday evening to Sunday evening (US time).
Crypto is the one risk market still printing, so a weekend read needs it with honest windows: the
change over the last 24 hours and the last 7 days, measured from the clock, since a crypto "day" has
no close.

Source: the market-data provider's crypto API (needs the provider's key; the rest of the global
read is keyless). Price is the midpoint of the latest quote. The 24-hour and 7-day references are
the venue's hourly closes at or before those moments. The venue is thin, so an hour can have no
bar: the newest bar at or before the mark is used and its age is carried, and a reference more than
`MAX_REFERENCE_GAP` behind its mark is not used at all.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from harness import clock
from harness.finance.config.settings import Settings, get_settings
from harness.finance.providers.base import ProviderError
from harness.settings import overlay_get

DEFAULT_PAIRS: tuple[tuple[str, str], ...] = (
    ("BTC/USD", "Bitcoin"), ("ETH/USD", "Ether"), ("SOL/USD", "Solana"),
)
CRYPTO_SECTION = "crypto"  # the global read's section name for these rows
SOURCE = "alpaca · quote mid"
STALE_QUOTE = timedelta(minutes=15)  # a quote older than this is marked stale
MAX_REFERENCE_GAP = timedelta(hours=6)  # the newest hourly bar may sit this far behind its mark


@dataclass
class CryptoRow:
    symbol: str  # the pair, "BTC/USD"
    name: str
    price: float | None  # midpoint of the latest quote
    change_24h_pct: float | None
    change_7d_pct: float | None
    as_of: str  # the quote's time, ISO UTC ("" when there is no quote)
    stale: bool  # the quote is older than STALE_QUOTE
    source: str = SOURCE


def configured_pairs(settings: Settings | None = None) -> list[tuple[str, str]]:
    """The pairs to show: the overlay's `finance.global_settings.global.crypto` list of
    `{symbol, name}` (or bare symbols), else the defaults."""
    raw = overlay_get("finance", "global", "crypto", default=None, settings=settings)
    if not isinstance(raw, list) or not raw:
        return list(DEFAULT_PAIRS)
    pairs = []
    for item in raw:
        if isinstance(item, dict) and item.get("symbol"):
            sym = str(item["symbol"]).upper()
            pairs.append((sym, str(item.get("name") or sym)))
        elif isinstance(item, str) and item.strip():
            pairs.append((item.strip().upper(), item.strip().upper()))
    return pairs or list(DEFAULT_PAIRS)


def reference_close(bars: list[tuple[datetime, float]], mark: datetime) -> float | None:
    """The close of the newest hourly bar that had finished by `mark` (a bar stamped 13:00 closes at
    14:00), or None when that bar is more than MAX_REFERENCE_GAP behind the mark."""
    hour = timedelta(hours=1)
    done = [(start + hour, close) for start, close in bars if start + hour <= mark]
    if not done:
        return None
    closed_at, close = max(done, key=lambda pair: pair[0])
    return close if mark - closed_at <= MAX_REFERENCE_GAP else None


def _pct(price: float | None, ref: float | None) -> float | None:
    return round((price / ref - 1) * 100, 2) if price is not None and ref else None


def build_rows(
    pairs: list[tuple[str, str]], snapshots: dict[str, dict[str, Any]],
    hourly: dict[str, list[tuple[datetime, float]]], now: datetime,
) -> list[CryptoRow]:
    """Rows from raw snapshots and hourly closes (pure). A pair the venue did not return is omitted."""
    rows = []
    for sym, name in pairs:
        quote = (snapshots.get(sym) or {}).get("latestQuote") or {}
        bid, ask = quote.get("bp"), quote.get("ap")
        if not bid or not ask:
            continue
        price = round((float(bid) + float(ask)) / 2, 2)
        raw_time = str(quote.get("t") or "")
        stamp = datetime.fromisoformat(raw_time.replace("Z", "+00:00")) if raw_time else None
        bars = hourly.get(sym) or []
        rows.append(CryptoRow(
            symbol=sym, name=name, price=price,
            change_24h_pct=_pct(price, reference_close(bars, now - timedelta(hours=24))),
            change_7d_pct=_pct(price, reference_close(bars, now - timedelta(days=7))),
            as_of=stamp.astimezone(UTC).isoformat(timespec="seconds") if stamp else "",
            stale=stamp is None or now - stamp > STALE_QUOTE,
        ))
    return rows


def fetch_rows(settings: Settings | None = None) -> tuple[list[CryptoRow], str]:
    """The crypto rows and a note ("" when all is well). Never raises: with no provider key, under a
    pinned clock, or on a provider error the rows are empty and the note says why."""
    settings = settings or get_settings()
    from harness.finance import global_fixture

    sample = global_fixture.load()
    if sample is not None:  # a pack's made-up rows for its own moment
        return global_fixture.crypto(sample), ""
    if clock.pinned() is not None:
        return [], "crypto rows are a live read and are not shown under a pinned clock"
    if not settings.has_alpaca_keys:
        return [], "crypto rows need the market-data provider's key (ALPACA_API_KEY_ID / _SECRET_KEY)"
    from harness.finance.providers.alpaca_provider import build_alpaca_provider

    pairs = configured_pairs(settings)
    provider = build_alpaca_provider(settings.alpaca_api_key_id, settings.alpaca_api_secret_key)
    now = clock.now(UTC)
    symbols = [sym for sym, _ in pairs]
    try:
        snapshots = provider.get_crypto_snapshots(symbols)
        hourly = provider.get_crypto_hourly(symbols, now - timedelta(days=7) - MAX_REFERENCE_GAP)
    except ProviderError as exc:
        return [], f"crypto rows unavailable: {exc}"
    rows = build_rows(pairs, snapshots, hourly, now)
    missing = [sym for sym in symbols if sym not in {r.symbol for r in rows}]
    notes = []
    if missing:
        notes.append(f"no quote for {', '.join(missing)}")
    stale = [r.symbol for r in rows if r.stale]
    if stale:
        notes.append(f"quote older than {int(STALE_QUOTE.total_seconds() // 60)} min: {', '.join(stale)}")
    return rows, ("crypto: " + "; ".join(notes)) if notes else ""


def crypto_scalars(rows: list[CryptoRow]) -> dict[str, float]:
    """Flat keys for stat tiles: `btc_24h_pct`, `btc_7d_pct`, `btc_usd`, and so on per pair."""
    out: dict[str, float] = {}
    for r in rows:
        key = r.symbol.split("/")[0].lower()
        for suffix, value in (("usd", r.price), ("24h_pct", r.change_24h_pct), ("7d_pct", r.change_7d_pct)):
            if value is not None:
                out[f"{key}_{suffix}"] = value
    return out


def rows_payload(rows: list[CryptoRow]) -> list[dict[str, Any]]:
    return [asdict(r) for r in rows]
