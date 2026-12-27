"""Whose stock an employee can sell: which companies trade, by the name people call them.

Two sources, both read from disk when a page draws:

- **The listed names**: every active US stock by company name, from the quote provider's asset list, kept
  in the cache directory. `refresh_listed` fetches it when it is a week old, on each openings scan and
  ladder refresh, so a company that lists (or stops trading) is right at the next one with no edit here.
- **The bundled SEC filer list**, when there is no kept list yet (no key, a demo).

Neither knows that Google files as Alphabet or that LinkedIn pays in Microsoft stock: `FILES_AS` and
`PAID_IN` do. Keys are names as `norm` writes them.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from harness import clock
from harness.errors import ProviderError
from harness.paths import cache_file

FILES_AS = {
    "alaska-airlines": "ALK",
    "amd": "AMD",
    "bank-of-america": "BAC",
    "costco-wholesale": "COST",
    "elastic": "ESTC",
    "google": "GOOGL",
    "instacart": "CART",
    "meta": "META",
    "t-mobile": "TMUS",
}

PAID_IN = {  # company → (parent, the parent's ticker)
    "github": ("Microsoft", "MSFT"),
    "linkedin": ("Microsoft", "MSFT"),
    "playstation": ("Sony", "SONY"),
    "slack": ("Salesforce", "CRM"),
    "twitch": ("Amazon", "AMZN"),
}

REFRESH_DAYS = 7
_SUFFIX = {
    "co", "company", "corp", "corporation", "global", "group", "holding", "holdings", "inc",
    "incorporated", "limited", "llc", "ltd", "nv", "pbc", "plc", "sa", "technologies", "technology", "the",
}
# Where a security's name stops being the company's: "Anthropic, PBC Class A Common Stock".
_SHARE = re.compile(
    r"\s+(?:Class [A-Z]\b|Common (?:Stock|Shares?)|Ordinary Shares?|American Depositary).*$", re.I
)
_NOT_A_COMPANY = re.compile(r"\b(?:ETF|ETN|Fund|Trust|Warrants?|Rights?|Units?|Preferred|Notes?)\b", re.I)


def norm(name: str) -> str:
    words = re.sub(r"[^a-z0-9]+", " ", name.lower().replace("n.v.", "nv")).split()
    return "-".join(w for w in words if w not in _SUFFIX)


def _path() -> Path:
    return cache_file("listed-companies.json")


def names_from_assets(assets: list[dict[str, Any]]) -> dict[str, str]:
    """Company name → ticker. Funds and derivatives are left out: several carry a private company's name."""
    out: dict[str, str] = {}
    for a in assets:
        full, symbol = str(a.get("name") or ""), str(a.get("symbol") or "")
        if a.get("status") != "active" or a.get("exchange") == "OTC" or _NOT_A_COMPANY.search(full):
            continue
        key = norm(_SHARE.sub("", full))
        if key and symbol and (key not in out or len(symbol) < len(out[key])):
            out[key] = symbol
    return out


def _kept() -> dict[str, Any] | None:
    try:
        raw = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return raw if isinstance(raw, dict) and raw.get("names") and raw.get("symbols") else None


def refresh_listed() -> str | None:
    """Fetch the list when it is missing or a week old. Returns why it could not, else None; the last
    copy then stays in use."""
    from harness.finance.config.settings import get_settings
    from harness.finance.providers.alpaca_provider import AlpacaProvider

    now = clock.real_now(UTC)
    kept = _kept()
    if kept and (now - datetime.fromisoformat(str(kept["fetched_at"]))).days < REFRESH_DAYS:
        return None
    s = get_settings()
    try:
        assets = AlpacaProvider(s.alpaca_api_key_id, s.alpaca_api_secret_key).list_assets()
    except ProviderError as e:
        return str(e)
    names = names_from_assets(assets)
    symbols = sorted({str(a.get("symbol")) for a in assets if a.get("status") == "active"})
    if len(names) < 1000:
        return f"the stock list came back with only {len(names)} companies"
    p = _path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    kept = {"fetched_at": now.isoformat(), "names": names, "symbols": symbols}
    tmp.write_text(json.dumps(kept), encoding="utf-8")
    tmp.replace(p)
    return None


def _filers() -> dict[str, str]:
    import harness.finance as fin

    try:
        raw = json.loads(
            (Path(fin.__file__).parent / "config" / "company_tickers.json").read_text(encoding="utf-8")
        )
    except (OSError, ValueError):
        return {}
    out: dict[str, str] = {}
    for entry in raw.values():
        key = norm(str(entry.get("title", "")))
        if key and key not in out:  # first listing wins (the primary class)
            out[key] = str(entry.get("ticker", ""))
    return out


def listed_tickers() -> dict[str, str]:
    """Company name → ticker, for the companies that trade today."""
    kept = _kept()
    if kept is None:
        return {**_filers(), **FILES_AS}
    names = {str(k): str(v) for k, v in kept["names"].items()}
    trading = set(kept["symbols"])  # every share class: a company's name keeps only one
    # The filer list still names companies by the shorter name people use, but it keeps the delisted.
    older = {k: t for k, t in {**_filers(), **FILES_AS}.items() if t in trading}
    return {**names, **older}
