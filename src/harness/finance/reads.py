"""JSON reads shared by a CLI verb's `--json` and its MCP twin — one payload shape, two skins.

Each function is the deterministic gather behind a market-take step: the follow-the-sun board
(`global`), the macro calendar (`calendar`), and the article behind a wire headline matched by text
(`wire read --match`). Interpretation stays with the agent.
"""

from __future__ import annotations

import datetime as _dt
from dataclasses import asdict
from typing import Any

from harness import clock
from harness.errors import ProviderError


def global_payload(sections: list[str] | None = None) -> dict[str, Any]:
    """`hn finance global --json`: index futures, rates + the Treasury cash curve, Asia/Europe, oil,
    metals, FX. A Treasury outage is a note, never a failed read; unknown sections raise."""
    from harness.finance.crypto import CRYPTO_SECTION, crypto_scalars, fetch_rows, rows_payload
    from harness.finance.providers.global_provider import (
        GLOBAL_RAILS,
        rail_scalars,
        rail_sessions,
        resolve_rails,
    )
    from harness.finance.providers.treasury_provider import curve_scalars, fetch_yield_curve
    from harness.finance.venue_calendar import UNCOVERED

    valid = [*GLOBAL_RAILS, CRYPTO_SECTION]
    bad = [s for s in (sections or []) if s not in valid]
    if bad:
        raise ProviderError(f"unknown section(s): {', '.join(bad)} (valid: {', '.join(valid)})")
    crypto_rows, crypto_note = fetch_rows() if not sections or CRYPTO_SECTION in sections else ([], "")
    rail_sections = [s for s in (sections or []) if s != CRYPTO_SECTION]
    if sections and not rail_sections:  # crypto alone: no Yahoo or Treasury request
        return {
            "as_of": clock.now(_dt.UTC).isoformat(), "scalars": crypto_scalars(crypto_rows),
            "sessions": {}, "rails": {}, "venues": [], "venues_uncovered": [], "curve": None,
            "fed_path": None,
            "crypto": rows_payload(crypto_rows),
            "notes": [crypto_note] if crypto_note else [],
        }
    sections = rail_sections or None
    resolved = resolve_rails(sections or None)
    curve, curve_note = None, ""
    if not sections or "rates" in sections:
        try:
            curve = fetch_yield_curve()
        except ProviderError as e:
            curve_note = f"treasury curve unavailable: {e}"
    scalars = rail_scalars(resolved.rails)
    if curve is not None:
        scalars.update(curve_scalars(curve))
    path = None
    if not sections or "rates" in sections:
        from harness.finance.fed_path import fed_path, path_scalars

        path = fed_path()
        scalars.update(path_scalars(path))
    scalars.update(crypto_scalars(crypto_rows))
    return {
        "as_of": clock.now(_dt.UTC).isoformat(),
        "scalars": scalars,
        "sessions": rail_sessions(resolved.rails),
        "rails": {sec: [asdict(q) for q in cards] for sec, cards in resolved.rails.items()},
        "venues": resolved.venues,
        "venues_uncovered": list(UNCOVERED) if resolved.venues else [],
        "curve": curve.model_dump() if curve is not None else None,
        "fed_path": path.payload() if path is not None else None,
        "crypto": rows_payload(crypto_rows),
        "notes": resolved.notes + [n for n in (curve_note, crypto_note) if n],
    }


def conditions_payload(as_of: str | None = None, feed: str = "iex") -> dict[str, Any]:
    """`hn finance conditions --json`: every configured condition scored on completed closes through
    `as_of` (default: the latest session whose close has printed)."""
    from datetime import date

    from harness.finance import conditions as cx
    from harness.finance.service import FinanceService
    from harness.settings import overlay_get

    try:
        configured = cx.conditions_from_config(overlay_get("finance", "conditions", default=None))
        day = date.fromisoformat(as_of) if as_of else cx.last_completed_session()
    except ValueError as exc:  # a bad entry or a bad date: the reader's to fix, said plainly
        raise ProviderError(str(exc)) from exc
    svc = FinanceService(feed=feed)
    return cx.payload(cx.evaluate(configured, cx.live_sources(svc), day), day)


def exposure_payload(feed: str = "iex") -> dict[str, Any]:
    """`hn finance exposure --json`: each configured group's dollars and share of its account, held
    directly and with each fund's stated fraction counted in."""
    from harness.finance import exposure as ex
    from harness.finance.service import FinanceService
    from harness.settings import overlay_get

    try:
        groups, stale_days = ex.groups_from_config(overlay_get("finance", "exposure", default=None))
    except ValueError as exc:
        raise ProviderError(str(exc)) from exc
    today = clock.today()
    positions = FinanceService(feed=feed).positions().positions if groups else []
    return ex.payload([ex.compute(g, positions, today, stale_days) for g in groups], today)


def dividends_payload(days: int = 45, feed: str = "iex") -> dict[str, Any]:
    """`hn finance dividends --json`: dividends around today on held and ordered names, the cash each
    should bring, what an ex-date does to a resting buy, and any split or name change."""
    from datetime import date, timedelta

    from harness.finance import dividends as dv
    from harness.finance.config.settings import get_settings
    from harness.finance.ledger_log import FillRow, Ledger
    from harness.finance.projections import load_params
    from harness.finance.service import FinanceService

    svc = FinanceService(feed=feed)
    seed = svc.reader.read_portfolio()
    settings = get_settings()
    holdings: dict[str, float] = {}
    for h in seed.holdings:
        if h.asset_type in {"stock", "etf"} and h.shares:
            holdings[h.symbol.upper()] = holdings.get(h.symbol.upper(), 0.0) + float(h.shares)
    ordered = {str(o.symbol).upper() for o in seed.open_orders}
    banked: set[str] = set()
    try:  # splits and name changes are flagged for banked names too
        if settings.projections_path is not None:
            banked = {str(e.symbol).upper() for e in load_params(settings.projections_path)}
    except Exception:  # noqa: BLE001 — the bank is a courtesy here; an unreadable one flags nothing
        banked = set()
    today = clock.today()
    buys: dict[str, list[tuple[date, float]]] = {}
    try:
        ledger = Ledger.for_portfolio(settings.portfolio_path)
        since = today - timedelta(days=dv.LOOKBACK_DAYS + 30)
        for row in ledger.rows(kinds=("fills",), since=since):
            if isinstance(row, FillRow) and row.date:
                buys.setdefault(row.symbol.upper(), []).append((date.fromisoformat(row.date), row.qty))
    except Exception:  # noqa: BLE001 — no history store (a pack, a fresh corpus): today's shares stand
        buys = {}
    symbols = sorted(set(holdings) | ordered | banked)
    actions = svc.corporate_actions(
        symbols, today - timedelta(days=dv.LOOKBACK_DAYS + 30), today + timedelta(days=days + dv.PAY_LAG_DAYS)
    ) if symbols else {}
    mine = set(holdings) | ordered
    actions["cash_dividends"] = [r for r in actions.get("cash_dividends") or []
                                 if str(r.get("symbol", "")).upper() in mine]
    return dv.payload(dv.build(actions, holdings, buys, list(seed.open_orders), today, days))


def calendar_shown(event: Any, show_all: bool) -> bool:
    """Is a calendar row in the default view: the high tier, the auctions, and venue closures."""
    from harness.finance.venue_calendar import EVENT_FAMILY

    return show_all or event.tier == "high" or event.source == "treasury" or event.family == EVENT_FAMILY


def calendar_start(start: str | None) -> Any:
    """`--from` as a date (None = today); a value that is not YYYY-MM-DD is the reader's to fix."""
    from datetime import date

    if not start:
        return None
    try:
        return date.fromisoformat(start)
    except ValueError as exc:
        raise ProviderError(f"--from wants a date as YYYY-MM-DD, got {start!r}") from exc


def calendar_payload(
    days: int = 14, show_all: bool = False, refresh: bool = False, start: str | None = None,
) -> dict[str, Any]:
    """`hn finance calendar --json`: releases (actual/consensus once printed), FOMC, auctions,
    market holidays, venue closures. `start` (YYYY-MM-DD) begins the window on another day."""
    from harness.finance.calendar import build_calendar

    cal = build_calendar(days, today=calendar_start(start), refresh=refresh)
    events = [e for e in cal.events if calendar_shown(e, show_all)]
    return {"start": cal.start, "days": cal.days, "notes": cal.notes,
            "events": [{**asdict(e), "label": e.label} for e in events]}


def official_text_payload(
    ref: str = "", *, grep: str = "", agency: str = "", since: str = "", until: str = "",
    congress: int = 0, version: str = "", max_chars: int = 6000, refresh: bool = False,
) -> dict[str, Any]:
    """`hn finance text --json`: an official text as numbered passages (or only those containing
    `grep`), or with `agency` an agency's Federal Register documents since a date."""
    from datetime import date, timedelta

    from harness.finance.providers import official_text_provider as otp

    if agency:
        try:
            start = date.fromisoformat(since) if since else clock.today() - timedelta(days=30)
            end = date.fromisoformat(until) if until else None
        except ValueError as exc:
            raise ProviderError("--since and --until want dates as YYYY-MM-DD") from exc
        rows = otp.list_documents(agency, start, end)
        return {"agency": agency, "since": start.isoformat(), "until": until or None, "documents": rows}
    if not ref.strip():
        raise ProviderError("name a text to read", hint="A citation (91 FR 74970), a bill (hr 1), a public "
                            "law (PL 119-21), or --agency bis --since DATE to list an agency's documents.")
    doc = otp.read_text(otp.parse_reference(ref, congress=congress or None, version=version),
                        refresh=refresh)
    if grep:
        from dataclasses import asdict

        hits = otp.grep_text(doc, grep)
        return {"label": doc.label, "source_url": doc.source_url, "heading": doc.heading,
                "words": doc.words, "grep": grep, "matches": [asdict(p) for p in hits]}
    return doc.payload(max_chars=max_chars)


def wire_read_match(match: str, max_chars: int = 6000) -> dict[str, Any]:
    """The body behind the NEWEST wire headline containing `match` — the article must already be on the
    configured feeds, so this reaches no URL the caller supplies (unlike reading an arbitrary link)."""
    from harness.finance.providers.article_provider import read_with_mirror
    from harness.finance.service import FinanceService

    needle = match.strip().lower()
    if not needle:
        raise ProviderError("match text is empty")
    hits = [it for it in FinanceService().wire(limit=8).items if needle in it.title.lower() and it.url]
    if not hits:
        raise ProviderError(f"no wire headline contains {match!r} (the wire keeps each feed's 8 newest)")
    art = asdict(read_with_mirror(hits[0].url, hits[0].title))
    if max_chars and isinstance(art.get("body"), str) and len(art["body"]) > max_chars:
        art["body"] = art["body"][:max_chars]
        art["truncated"] = True
    return {"matched": {"source": hits[0].source, "published": hits[0].published, "title": hits[0].title},
            "also": [{"source": h.source, "published": h.published, "title": h.title} for h in hits[1:4]],
            "article": art}
