"""MCP server adapter (FastMCP) — the Claude-native surface. Thin wrapper over FinanceService.

Tools are namespaced `finance_*` so they coexist cleanly when toolkits eventually consolidate under
one harness MCP surface. READ-ONLY — observation tools only; no order/trade tool exists here.
"""

from __future__ import annotations

from typing import Any

from mcp.server.fastmcp import FastMCP

from harness import clock
from harness.finance.service import FinanceService
from harness.finance.watch import Section

mcp = FastMCP("harness-finance")


def _svc(feed: str = "iex") -> FinanceService:
    return FinanceService(feed=feed)


# Agent-facing news payloads are COMPACTED: a tool result has a size cap, and the full wire (every feed,
# every summary, every empty field) runs to megabytes. Summaries are trimmed, empty fields dropped, and
# every cut is reported (a `*_total` count + a note) so a caller knows there is more and how to narrow.
SUMMARY_CHARS = 240


def _compact(item: dict[str, Any], summary_chars: int = SUMMARY_CHARS) -> dict[str, Any]:
    out = {k: v for k, v in item.items() if v not in ("", None, [], {})}
    summary = out.get("summary")
    if isinstance(summary, str) and len(summary) > summary_chars:
        out["summary"] = summary[: summary_chars - 1].rstrip() + "…"
    out.pop("image_url", None)
    return out


@mcp.tool()
def finance_quote(symbols: list[str], feed: str = "iex") -> list[dict[str, Any]]:
    """Live quote(s) for one or more tickers — price + day change vs. previous close. A symbol the
    feed can't cover (mutual fund / OTC) comes back available=False with a note (never dropped).
    feed: 'iex' (free real-time) | 'sip' | 'delayed_sip'."""
    quotes = _svc(feed).quote([s.upper() for s in symbols])
    return [
        {**q.model_dump(), "day_change": q.day_change, "day_change_pct": q.day_change_pct}
        for q in quotes
    ]


@mcp.tool()
def finance_market(feed: str = "iex", trend: int = 0) -> dict[str, Any]:
    """Bird's-eye, point-in-time market read — indices + breadth, the 11 SPDR sectors, semis, and
    Mag7 dispersion (one Alpaca snapshots call). Returns grouped quotes (indices/sectors/semis/
    megacap), leaders/laggards, and deterministic breadth facts (sectors advancing/declining,
    equal-weight−cap gap = RSP−SPY, Mag7 avg/spread, semis avg). The breadth is FACTS, not a
    risk-on/off verdict — that interpretation is the agent's 'take'. Once the regular session is over
    (after the bell, overnight, pre-market, weekends) every row is that session's OFFICIAL CLOSE
    against the close before it, and `price_basis` reads "close YYYY-MM-DD"; it is "" while the
    session is live. `trend=N` adds to each index and semiconductor row a `trend`: its last N daily
    closes and its distance from its highest close of the past year. READ-ONLY."""
    return _svc(feed).market(trend=max(0, min(int(trend), 252))).model_dump()


@mcp.tool()
def finance_moves(
    symbols: list[str], start: str, end: str | None = None, groups: dict[str, list[str]] | None = None,
    feed: str = "delayed_sip",
) -> dict[str, Any]:
    """Close-to-close moves for several names on each session after `start` (YYYY-MM-DD, the base close)
    through `end`, plus each one's cumulative and optional group means ({'buyers': ['AAA', 'BBB']}).
    Split-adjusted SIP bars; an OTC name the exchange feed lacks comes from Yahoo daily bars, a session
    with no trade left None. Arithmetic only."""
    from datetime import date as _date

    return _svc(feed).moves(
        [s.upper() for s in symbols], _date.fromisoformat(start),
        _date.fromisoformat(end) if end else clock.today(),
        groups={k: [m.upper() for m in v] for k, v in (groups or {}).items()} or None,
    ).model_dump()


@mcp.tool()
def finance_crashdays(
    symbol: str, threshold: float = -7.0, since: str = "2016-01-01", cluster_days: int = 0,
    feed: str = "delayed_sip",
) -> dict[str, Any]:
    """A symbol's sessions at or below `threshold`% since `since`, each with the drawdown from the prior
    high, forward returns at +5/+20/+60/+120/+250 sessions (None = not reached yet) and the lowest close in
    the next 60. `cluster_days` folds nearby events into episodes. A base rate; the mechanism behind each
    day is research, not this verb's job."""
    from datetime import date as _date

    return _svc(feed).crashdays(symbol.upper(), threshold, _date.fromisoformat(since),
                                cluster_days=cluster_days).model_dump()


@mcp.tool()
def finance_correlate(
    symbols: list[str] | None = None, held: bool = False, limit: int = 20, days: int = 120,
    factor: list[str] | None = None, feed: str = "iex",
) -> dict[str, Any]:
    """Daily-return Pearson correlation across names — the 'is this a real diversifier?' facts:
    the matrix, annualized vol, and with `factor` (an equal-weight basket) each name's corr + beta
    to it plus the first name's divergence days. `held=True` uses the book (quotable holdings,
    largest cost basis first, up to `limit`) instead of `symbols`. Facts only; the reading is the
    agent's. READ-ONLY."""
    svc = _svc(feed)
    syms = svc.held_symbols()[:limit] if held else [s.upper() for s in symbols or []]
    fac = [s.upper() for s in factor] if factor else None
    return svc.correlate(syms, days=days, factor=fac).model_dump()


@mcp.tool()
def finance_fed() -> dict[str, Any]:
    """Latest FOMC decision from federalreserve.gov (keyless, Fed-direct): statement text +
    target-rate range + vote + the SEP/dot-plot LINK (not parsed — eyeball the dots). Lets a
    post-FOMC market read be confirmed rather than tape-inferred. The hawkish/dovish interpretation
    is the agent's; this surfaces the primary-source facts. READ-ONLY."""
    return _svc().fed().model_dump()


@mcp.tool()
def finance_history(
    symbol: str, start: str, end: str | None = None, timeframe: str = "1Day", feed: str = "iex"
) -> list[dict[str, Any]]:
    """Historical OHLCV bars (chart-able data) for a symbol. Dates YYYY-MM-DD; timeframe e.g.
    1Day/1Hour/1Week."""
    bars = _svc(feed).history(symbol.upper(), start=start, end=end, timeframe=timeframe)
    return [b.model_dump(by_alias=True) for b in bars]


@mcp.tool()
def finance_session(
    symbols: list[str], date: str | None = None, bar: str = "15Min", feed: str = "delayed_sip"
) -> list[dict[str, Any]]:
    """One regular session's intraday shape per symbol (09:30-16:00 ET; times ET): open, high/low with
    the ET start of the bar each printed in, close (the official close once the session is over, else
    the latest, labeled in close_basis), close vs low/high %, the last-15/30-min move %, last-15-min
    volume as a multiple of the session's average 15 minutes, and the closing auction (the listing
    exchange's closing print: size + price). `state`: complete | partial | not open | no data. `bars`
    holds the regular-session bars (t = ET start). date YYYY-MM-DD (default: the current session);
    bar 5Min | 15Min; delayed_sip = SIP volume. Shape and volume only — prices can't say who bought."""
    import datetime as _dt

    day = _dt.date.fromisoformat(date) if date else None
    minutes = 5 if bar == "5Min" else 15
    return [s.model_dump() for s in _svc(feed).session_shapes(symbols, day=day, minutes=minutes)]


@mcp.tool()
def finance_positions(feed: str = "iex") -> dict[str, Any]:
    """The full asset table across brokerages — live quotes where possible, last-known NAV for mutual
    funds, static balances for retirement/cash. Each row carries a `valuation` basis
    (live | last_known | static) + `as_of`. Returns a `net_worth` total + live/last-known/static
    breakdown. For a non-intraday fund's direction use finance_fund_proxy; for the by-account rollup use
    finance_networth. READ-ONLY observation, not a recommendation."""
    return _svc(feed).positions().model_dump()


@mcp.tool()
def finance_networth() -> dict[str, Any]:
    """Full-picture net worth across institutions (live brokerage + last-known mutual-fund NAV +
    static retirement/cash balances), grouped by account with per-group valuation basis + as-of.
    Static / last-known balances are manually synced — stale until refreshed from a current broker
    screenshot (do that at the start of finance work). Excludes assets not in the corpus (e.g. real
    estate, vehicles). READ-ONLY observation, not a recommendation."""
    return _svc().networth().model_dump()


@mcp.tool()
def finance_fund_proxy(feed: str = "iex") -> dict[str, Any]:
    """Estimate a mutual fund's end-of-day direction from a live proxy basket (a fund that doesn't
    price intraday). The fund + its proxies come from the `fund_proxy:` config block. Returns
    per-symbol moves + an equal-weight mean + which proxies were unavailable on the feed. Rough
    directional sign/magnitude ONLY (a cap-weighted fund won't match an equal-weight basket) — not a
    NAV prediction."""
    return _svc(feed).fund_proxy().model_dump()


@mcp.tool()
def finance_daygl(feed: str = "iex", after_hours: bool = False) -> dict[str, Any]:
    """Full-book intraday day G/L in one number, decomposed by valuation basis: live-quoted
    positions EXACT (cross-brokerage) + non-intraday funds ESTIMATED via the fund-proxy day% ×
    last-known NAV value + static balances flat by definition. The est sleeve is directional
    (partial proxy coverage — see est_coverage_pct); NAV truth arrives at the EOD sync. `positions`
    lists every priced position's dollars for the day (largest loss first) and `groups` sums them by
    the reader's configured exposure groups and defensive roster.
    `after_hours=True` (outside the regular session only): the quoted sleeve at its latest
    extended-hours trades vs the last regular close, per row + total — a thin-print estimate of the
    next open, not a forecast; rows with no extended-hours trade are excluded and listed. READ-ONLY
    observation, not a recommendation."""
    if after_hours:
        return _svc(feed).after_hours().model_dump()
    return _svc(feed).daygl().model_dump()


@mcp.tool()
def finance_resolve_cik(symbol: str) -> dict[str, Any]:
    """Resolve a ticker → SEC CIK (the permanent filer ID every EDGAR call needs) via the bundled
    company_tickers.json. Returns found/cik/title/source. A miss (found=False) means the symbol isn't
    a US XBRL filer (ETFs/mutual funds/ADRs) or is unknown — pass cik= to finance_fundamentals."""
    return _svc().resolve_cik(symbol.upper()).model_dump()


@mcp.tool()
def finance_fundamentals(symbol: str, cik: str | None = None, recent: int = 6) -> dict[str, Any]:
    """Reported GAAP/XBRL financials for a US SEC filer from EDGAR (keyless) — revenue, net income,
    operating income, gross profit, R&D, per fiscal period (quarter + annual), newest-first. Figures
    LAG real-time (newest = most recent 10-Q/10-K filing). A concept with no facts wasn't reported
    under the us-gaap tags tried (XBRL varies by issuer). `cik` overrides the ticker→CIK map for
    symbols it can't resolve. READ-ONLY observation — surfaces the numbers; the judgment is the user's."""
    return _svc().fundamentals(symbol.upper(), cik=cik, recent=recent).model_dump()


@mcp.tool()
def finance_filing(
    symbol: str,
    form: str = "8-K",
    cik: str | None = None,
    accession: str | None = None,
    doc: str | None = None,
    list_only: bool = False,
) -> dict[str, Any]:
    """Fetch + READ a filing's content from the EDGAR Archives — the earnings-print reader.
    Defaults to the newest 8-K's EX-99 press-release exhibit (headline numbers, guidance, KPI
    tables — on EDGAR within minutes of a print). `list_only` returns the filing's document
    inventory without content; `accession`/`doc` re-aim at older filings / specific exhibits.
    Requires HARNESS_SEC_CONTACT in the env (SEC fair-access UA; fails loud when unset).
    Honest boundary: call transcripts + un-filed IR slides are not SEC documents. READ-ONLY."""
    return (
        _svc()
        .filing(symbol.upper(), form=form, cik=cik, accession=accession, doc=doc, list_only=list_only)
        .model_dump()
    )


@mcp.tool()
def finance_multiples(
    symbol: str, cik: str | None = None, recent: int = 8, source: str = "auto"
) -> dict[str, Any]:
    """Valuation multiples for a company: EV/EBITDA, P/E, P/S (and PEG on the FMP path). `source`:
    "auto" (default) uses FMP's pre-computed TTM ratios when a key is set, else EDGAR; "fmp" or
    "edgar" forces one. Only the **edgar** path returns the full auditable component breakdown —
    shares, price, market_cap, total debt, cash, enterprise_value, operating income, D&A, EBITDA, net
    income, revenue (TTM), each traced to its XBRL tag and basis — so ask for `source="edgar"` when
    a figure needs checking against the filing. GAAP-honest on both: unprofitable returns the STRING
    "N/M"; a concept that is not reported returns "unavailable" with the missing piece named, never
    a made-up figure. Only the price is live; reported figures lag to the newest 10-Q/10-K. `cik`
    overrides the ticker→CIK map. Read-only: it surfaces the math; the judgment is the user's."""
    return _svc().multiples(symbol.upper(), cik=cik, recent=recent, source=source).model_dump()


@mcp.tool()
def finance_compare(symbols: list[str], recent: int = 8) -> dict[str, Any]:
    """Side-by-side valuation + live price + values-screen for a pick-set (2+ US SEC filers) — the
    deterministic data behind the Compare tab. Composes a batch quote (price + day move) + per-symbol
    EDGAR multiples (P/S, P/E, EV/EBITDA + market cap; graceful on a failed resolve) + the corpus
    values-screen (clean/excluded). Multiples keep the honesty strings ("N/M" unprofitable,
    "unavailable" un-tagged); a per-row note flags a failed resolve or the mega-cap P/S sanity-guard
    (the Q4-in-10-K TTM mis-tag). Reported figures LAG (newest 10-Q/10-K); only price/day move are live.
    The interpretive comparison (which wins, why) is the agent's separate written artifact, not this.
    READ-ONLY observation — surfaces the side-by-side; the judgment is the user's."""
    return _svc().compare([s.upper() for s in symbols], recent=recent).model_dump()


@mcp.tool()
def finance_news(symbols: list[str] | None = None, limit: int = 5) -> list[dict[str, Any]]:
    """Keyless news scan for portfolio symbols (default: the corpus's stocks + ETFs): wire
    headlines (Yahoo per-ticker RSS) + a recent-SEC-filings rail (8-K = material event;
    10-Q/10-K = the real prints). READ-ONLY observation — the 'what hit this position today?'
    layer; per-feed errors are surfaced on the result, never as empty."""
    return [sn.model_dump() for sn in _svc().news(symbols=symbols, limit=limit)]


@mcp.tool()
def finance_wire(
    source: str | None = None, limit: int = 40, per_feed: int = 8, since: str = ""
) -> dict[str, Any]:
    """Broad-market news WIRE — config/feeds.yaml headlines (the configured feeds.yaml sources — market wires
    + geopolitics feeds + thesis-topic searches) aggregated NEWEST-FIRST across sources. The
    'what's the market narrative today?' layer for a market take. Distinct from finance_news
    (per-ticker Yahoo) and finance_watch (which dedupes the same feeds via the seen-cache): the wire
    is NEVER seen-filtered, so a repeat call sees the same items. READ-ONLY; per-feed failures land
    in `notes`, never a silent empty. `source` filters to one feed by substring of its name.

    `limit` caps the NEWEST items across all feeds (default 40); `per_feed` is how many each feed
    contributes before the cut. Items are compacted (summaries trimmed, empty fields dropped);
    `items_total` + a note report what the cap left out — narrow with `source` or read a story's
    body with finance_wire_read_match. `since` (an ISO time, no offset = local, or `last-take`) keeps
    only newer items; `since` and `skipped_older` report the cut. Every `published` is UTC (`timezone`)."""
    cut = None
    if since:
        from harness.finance.config.settings import get_settings
        from harness.finance.providers.base import ProviderError
        from harness.finance.wire_window import parse_since

        try:
            cut = parse_since(since, get_settings().tracker_path)
        except ValueError as exc:
            raise ProviderError(str(exc)) from exc
    data = _svc().wire(source=source, limit=max(1, per_feed), since=cut).model_dump()
    items = data.get("items") or []
    data["items_total"] = len(items)
    data["items"] = [_compact(it) for it in items[: max(1, limit)]]
    if len(items) > len(data["items"]):
        data.setdefault("notes", []).append(
            f"showing the newest {len(data['items'])} of {len(items)} items — narrow with source=")
    return data


@mcp.tool()
def finance_wire_read(url: str, grep: str | None = None) -> dict[str, Any]:
    """Read ONE article's body behind a wire headline (keyless), or a PDF's text (a regulator's deck, a
    filing exhibit: method 'pdf', `pages` one string per page). Extraction order for HTML: the publisher's
    JSON-LD articleBody → <article> paragraphs → page paragraphs → the dek. Google News links (the
    AP/Reuters/Bloomberg lanes) resolve to the publisher first. Returns title/site/published/body/
    method/words/partial/notes; a paywall is labeled partial, and a bot wall (401/403) raises with
    the reason — the wire's headline + dek is then the reachable read. `grep` adds `grep`: every
    match as {page, text}, found across line breaks. READ-ONLY."""
    from dataclasses import asdict

    from harness.finance.providers.article_provider import grep_article, read_article

    art = read_article(url)
    out = asdict(art)
    if grep:
        out["grep"] = [{"page": p, "text": t} for p, t in grep_article(art, grep)]
    return out


@mcp.tool()
def finance_research(symbol: str, months: int = 6, threshold: float = 3.0) -> str:
    """Event-anchored deep-dive for a symbol: ~N months of bars -> big-move days -> date-windowed
    headlines per move-day + per month + material filings + next-print estimate. Writes the
    catch-up artifact to finance/research/{SYM}/ and returns its path — read the artifact and
    synthesize the narrative arc for the user (the tool gathers; the agent narrates). Slow (~30s,
    self-paced keyless calls)."""
    from harness.finance.config.settings import get_settings
    from harness.finance.research import write_research_report

    bundle, bars = _svc().research(symbol.upper(), months=months, threshold=threshold)
    held = {h.symbol for h in _svc().reader.read_portfolio().holdings}
    out = write_research_report(bundle, bars, get_settings().tracker_path, held_symbols=held)
    return str(out)


@mcp.tool()
def finance_watch(
    mark_seen: bool = True, news_limit: int = 4, only: list[str] | None = None
) -> dict[str, Any]:
    """One-shot standing-watch digest: live day moves + rebalance-band drift
    (against the bands in portfolio.yaml) + the wash-sale window (known vests only)
    + days-to-print estimates + ONLY-new headlines via the local seen-cache. READ-ONLY observation;
    set mark_seen=False to peek without consuming the news delta. `only` builds just the named
    sections (moves, watchlist, drift, wash-sale, prints, news): `["moves"]` reads positions and
    nothing else."""
    sections = [Section(name) for name in only] if only else None
    return _svc().watch(mark_seen=mark_seen, news_limit=news_limit, only=sections).model_dump()


@mcp.tool()
def finance_orders() -> list[dict[str, Any]]:
    """The resting orders in the portfolio's `open_orders:` ledger against the live price: side,
    qty, limit, price, and `distance_pct` (smaller is closer to filling). One quote request.
    READ-ONLY: nothing is placed or cancelled."""
    return [o.model_dump() for o in _svc().open_orders()]


@mcp.tool()
def finance_watch_peek(news_limit: int = 4, max_news: int = 60) -> dict[str, Any]:
    """The standing-watch digest WITHOUT consuming the news delta (finance_watch with mark_seen fixed
    off — the market-take read of the book: day moves, bands, wash window, days-to-print, fresh
    headlines). A separate tool so a read-only agent can be granted it without the seen-cache write.
    `fresh_news` is the newest `max_news` items, compacted; `filtered_news` keeps symbol, title and
    the filter reason; `fresh_news_total` / `filtered_news_total` + a note report the cut."""
    data = _svc().watch(mark_seen=False, news_limit=news_limit).model_dump()
    fresh = sorted(data.get("fresh_news") or [], key=lambda it: it.get("published") or "", reverse=True)
    data["fresh_news_total"] = len(fresh)
    data["fresh_news"] = [_compact(it) for it in fresh[: max(0, max_news)]]
    filtered = data.get("filtered_news") or []
    data["filtered_news_total"] = len(filtered)
    data["filtered_news"] = [{k: it.get(k) for k in ("symbol", "title", "filtered") if it.get(k)}
                             for it in filtered]
    if len(fresh) > len(data["fresh_news"]):
        data.setdefault("notes", []).append(
            f"fresh_news: the newest {len(data['fresh_news'])} of {len(fresh)} — "
            "finance_news(symbols=[…]) reads one name's headlines")
    return data


@mcp.tool()
def finance_global(sections: list[str] | None = None) -> dict[str, Any]:
    """Follow-the-sun board — index futures (each row names its contract), rates + the Treasury cash
    curve, Asia/Europe, oil, metals, FX; each row says LIVE or CLOSED <session>. The overnight read
    the US tape can't show. `crypto` rows (price, 24h and 7d change) trade around the clock, weekends
    included. `venues` is the exchange calendar's word on each covered market: its phase (closed,
    pre, core, lunch, post, overnight), when that ends, the next open, and flags for a holiday or a
    changed close today or on the next trading day; `venues_uncovered` names the markets it does not
    know. `fed_path` (with the rates rail) is the move fed funds futures price at each of the next
    three FOMC meetings: `label` ("hike 25bp: 94%"), `move_bp`, the rate before and after, the
    contracts used, and `rate_now` to check against the target range. `sections` narrows
    (futures/rates/asia/europe/oil/metals/fx/crypto). READ-ONLY."""
    from harness.finance.reads import global_payload

    return global_payload(sections)


@mcp.tool()
def finance_conditions(as_of: str = "", feed: str = "iex") -> dict[str, Any]:
    """The conditions board: each measured line the plan watches (a symbol, a ratio, a Treasury
    yield or spread, a futures close; daily or weekly; below or above; N closes in a row), scored on
    completed closes: value, line, met, distance, the run of closes and the date the answer last
    changed. Rows marked by hand show their source and date. `as_of` (YYYY-MM-DD) scores an earlier
    close. Configured in harness.yaml. Never a recommendation. READ-ONLY."""
    from harness.finance.reads import conditions_payload

    return conditions_payload(as_of or None, feed)


@mcp.tool()
def finance_exposure(feed: str = "iex") -> dict[str, Any]:
    """Exposure groups: each configured group of holdings (harness.yaml) with its dollars and share
    of its account, held directly and again with a stated fraction of each look-through fund counted
    in; each member's share; a stale mark on an old fraction. The "how much of the account is in
    this theme" number, computed. Observation only. READ-ONLY."""
    from harness.finance.reads import exposure_payload

    return exposure_payload(feed)


@mcp.tool()
def finance_dividends(days: int = 45, feed: str = "iex") -> dict[str, Any]:
    """Dividends on held and ordered names for the last 60 days and the next `days`: ex-date, pay
    date, rate, the shares held before the ex-date and the cash to expect, totals by pay month, what
    an ex-date takes off a resting buy limit, and any split or name change on a held, ordered or
    banked name. The first place to look for a small cash residual or a limit that moved overnight.
    A foreign issuer's rate is approximate. READ-ONLY."""
    from harness.finance.reads import dividends_payload

    return dividends_payload(days, feed)


@mcp.tool()
def finance_calendar(
    days: int = 7, show_all: bool = False, refresh: bool = False, start: str = "",
) -> dict[str, Any]:
    """The macro release calendar from primary sources: releases with actual/consensus/previous once
    printed, FOMC decisions + minutes, Fed speakers, Treasury auctions, US market holidays, and the
    days Tokyo, Seoul, Hong Kong, London, Frankfurt or Paris is closed or keeps different hours
    (family "Venue holiday"; Taipei, Shanghai, Sydney and Mumbai are not covered). `start`
    (YYYY-MM-DD) begins the window on another day. A printed
    number carries `actual_source` when it was read from the publishing agency (bls, bea, census);
    "not published" means the agency left that figure out. High tier by default; `show_all` for
    every release. Use it for any date/time claim — never a remembered date. READ-ONLY."""
    from harness.finance.reads import calendar_payload

    return calendar_payload(days, show_all=show_all, refresh=refresh, start=start or None)


@mcp.tool()
def finance_text(
    ref: str = "", grep: str = "", agency: str = "", since: str = "", until: str = "",
    congress: int = 0, version: str = "", max_chars: int = 6000, refresh: bool = False,
) -> dict[str, Any]:
    """Read an official text from the source (the US Government Publishing Office, keyless): `ref` is
    a Federal Register citation ("91 FR 74970") or document number ("2026-23529"), a bill by number
    ("hr 1", "S. 100"; `congress` for an earlier one, `version` "enr" for the enrolled text), or a
    public law ("PL 119-21"). Returns numbered `passages` with `page` and `section`; with `grep`,
    only the `matches`. With `agency` (bis, ferc, ustr, treasury, ...) and `since`, lists that
    agency's Federal Register `documents` instead. A bill by popular name is not supported. Quote
    the text with its passage, page and section. READ-ONLY."""
    from harness.finance.reads import official_text_payload

    return official_text_payload(ref, grep=grep, agency=agency, since=since, until=until,
                                 congress=congress, version=version, max_chars=max_chars, refresh=refresh)


@mcp.tool()
def finance_wire_read_match(match: str, max_chars: int = 6000) -> dict[str, Any]:
    """Read the article BODY behind the newest wire headline containing `match` (case-insensitive
    words from the headline). Only articles already on the configured feeds are reachable — it takes
    no URL. A paywall is labeled partial; a bot wall raises with the reason (the headline + dek is
    then the reachable read — never infer the body). READ-ONLY."""
    from harness.finance.reads import wire_read_match

    return wire_read_match(match, max_chars=max_chars)


@mcp.tool()
def finance_take_write(body: str, session: str = "", tags: list[str] | None = None) -> dict[str, Any]:
    """WRITE one new market take to finance/market/takes/<date>-<HHMM>-take.md (local time now).
    Send the markdown BODY only (start with an H1 — one is added if missing); the writer adds the
    frontmatter (date, time, `session` label such as overnight-asia, `tags`, and the author, which
    the host sets). Create-only: an existing file is never overwritten — a second take in the same
    minute is refused. No git: the file is left uncommitted for you to review. Returns the path."""
    import os

    from harness.finance.config.settings import get_settings
    from harness.finance.takes import announce, write_take

    author = os.environ.get("HARNESS_TAKE_AUTHOR") or os.environ.get("BEADS_ACTOR") or "agent"
    written = write_take(body, tracker_path=get_settings().tracker_path, author=author,
                         session=session, tags=tags)
    out: dict[str, Any] = {"path": written.path, "author": written.author, "date": written.date,
                           "time": written.time, "bytes": written.bytes, "committed": False}
    note = announce(written)
    if note:
        out["notes"] = [note]
    return out


@mcp.tool()
def finance_gauges(symbol: str, event: str = "") -> dict[str, Any]:
    """Options-positioning gauges for one underlying — the broker-card read as data: put/call ratio
    (session volume + an open-interest ratio when the contracts roster is reachable), IV30 (median
    near-the-money implied vol, 20-45d contracts within ±10% of spot), HV30 (trailing realized vol,
    31 closes, sample std, annualized), and the IV−HV spread with a braced/neutral/complacent label (±8-pt
    thresholds). SENTIMENT THERMOMETERS, never advice — heavy puts can be fear or longs buying
    insurance; the tape can't distinguish, so the interpretation stays the agent's. Honest
    boundaries in `notes`: indicative (free) options feed; IV missing on illiquid strikes (coverage
    reported); short interest is not in this read: finance_shorts (FINRA) carries it.
    `event` (YYYY-MM-DD) adds `event_move`: the at-the-money straddle on the first expiry on or after
    that date as a percent of the price, with the strike, both mids and the quote width. It is what
    the market has priced for the whole window, a yardstick for a reaction, never a forecast.
    READ-ONLY."""
    from datetime import date

    try:
        when = date.fromisoformat(event) if event else None
    except ValueError as exc:
        from harness.finance.providers.base import ProviderError

        raise ProviderError(f"event {event!r}: a date as YYYY-MM-DD") from exc
    return _svc().gauges(symbol.upper(), when).model_dump()


@mcp.tool()
def finance_projections() -> dict[str, Any]:
    """Scenario-grid projections for every name in the agent-authored params registry
    (finance/reference/projection-params.yaml): per-horizon (6/12/24/36mo) price + return bands
    from forward-EPS × growth-band × multiple-band arithmetic against the live quote (ref_price
    fallback, source named). Horizons beyond 1y are sketch-tier; entries older than ~a quarter
    flag stale. SCENARIOS to reason against, never forecasts — the bands were authored at
    research time by the agent (or you). READ-ONLY."""
    from harness.finance.config.settings import get_settings
    from harness.finance.projections import build_contract, load_params

    path = get_settings().projections_path
    if path is None:
        return {"projections": [], "summary": {"total": 0, "held": 0, "stale": 0, "overtaken": 0}}
    params = load_params(path)
    quotes: dict[str, float] = {}
    try:
        for q in _svc().quote([p.symbol for p in params]):
            if q.available and q.price is not None:
                quotes[q.symbol] = q.price
    except Exception:  # noqa: BLE001 — degrade to ref prices, never a dead tool
        pass
    holdings = {
        h.symbol: float(h.avg_cost)
        for h in _svc().reader.read_portfolio().holdings
        if h.avg_cost
    }
    from harness.finance.bank import BankFilings, BankRanges

    return build_contract(params, quotes, holdings, filings=BankFilings.load().names,
                          ranges=BankRanges.load().names)


@mcp.tool()
def finance_bank_queue(refresh: bool = False) -> dict[str, Any]:
    """The projections bank's refresh queue: every entry whose company has filed an earnings
    release since the entry's as_of (8-K item 2.02; for a foreign filer a 6-K reporting on a fiscal
    quarter end), oldest filing first, with held flag, filing date, accession and the research
    directory, plus the entries that could not be checked and why. Reads the stored lookups (the
    standing pulse and `hn finance bank check` refresh them) with no network; `refresh=True` runs
    that check first (filing lookups, and the stored lookups are updated). Changes no bank entry."""
    from harness.finance.bank import BankFilings, build_queue, check_bank
    from harness.finance.config.settings import get_settings
    from harness.finance.projections import load_params

    path = get_settings().projections_path
    params = load_params(path) if path is not None else []
    from harness.finance.bank import held_symbols

    state = check_bank(params)[0] if refresh else BankFilings.load()
    return build_queue(params, state, held_symbols(_svc().reader.read_portfolio().holdings))


@mcp.tool()
def finance_shorts(symbols: list[str], since: str | None = None, days: int = 5,
                   groups: dict[str, list[str]] | None = None, refresh: bool = False) -> dict[str, Any]:
    """FINRA short interest and daily short-sale volume per symbol: are shorts adding or covering?
    Per symbol: the newest settlement's short shares, change vs the prior settlement and (with
    `since`, YYYY-MM-DD) vs the last settlement on or before that date, days to cover (1.00 is
    FINRA's floor, read "1 day or less"), short interest as a percent of shares outstanding (EDGAR
    cover count; blank with the reason when missing or predating a split), FINRA's publication date,
    the history in the range, and the last `days` of short-sale volume as a share of total volume
    (includes market making; not short interest). `schedule` gives the newest settlement's age and
    the next publication date from FINRA's own schedule. A split FINRA flags blanks the change across
    it. `groups` ({name: [symbols]}) adds group medians. A symbol FINRA does not carry is "not
    reported". Keyless, paced, stored; `refresh` asks FINRA again. READ-ONLY."""
    from datetime import date as _date

    from harness.finance import shorts as sh

    if getattr(_svc()._provider(), "name", "") == "static":
        return {"available": False, "reason": "short interest is not part of the sample data", "symbols": []}
    return sh.build_view(symbols, since=_date.fromisoformat(since) if since else None, days=days,
                         groups=groups, refresh=refresh)


@mcp.tool()
def finance_defensive(rules: list[str] | None = None, sessions: int = 0,
                    pass_line: float | None = None, end: str | None = None) -> dict[str, Any]:
    """The defensive view: what each configured defensive name is, and how it has behaved.
    Leads with one table grouped by kind of business: per name the user's record (earnings line,
    debt / EBITDA, dividend cover; from the `records` file the config names, "not read yet"
    without one), the worst fall since `history_start` (default 2018-01-01) and inside
    `stress_year` (default 2022, peak and trough both in it) from daily closes, today's multiple on
    the record's earnings basis against its own range (on the last daily close, the official close
    outside regular hours), and held weight; plus `sleeves`, each sleeve's held weight against its
    own target, and `groups`, the table's order. The bad-day tests follow as a final check: a
    day-set is every session in the window on which a rule's symbol closed at or below its threshold
    (defaults ai=SOXX:-4, rates=TLT:-1, software=IGV:-3 over 251 sessions; pass `rules` as
    key=SYMBOL:PCT strings to replace or add); a name's average move on it is judged pass or fail
    only when more than two standard errors from zero (verdict "no clear move" otherwise), with
    correlation to the first rule's symbol, volatility, distance from the window's high, and the
    projections bank's 12-month low corner and forward multiple when banked. Each row carries a
    profile (company name, the roster entry's description and tags, or the SEC industry label).
    Price returns only; no forecast. READ-ONLY."""
    from datetime import date as _date

    from harness.finance import defensive as bl
    from harness.finance.service import FinanceService
    from harness.settings import overlay_get

    cfg = overlay_get("finance", "defensive")
    roster = bl.roster_from_config(cfg)
    cfg = cfg if isinstance(cfg, dict) else {}
    base = bl.rules_from_config(cfg.get("rules"))
    known = {**{r.key: r for r in bl.DEFAULT_RULES}, **{r.key: r for r in base}}
    merged = bl.merge_rules(base, [bl.parse_rule(r, known) for r in rules or []])
    extra = bl.view_settings(cfg)
    svc = FinanceService(feed="delayed_sip")
    view = bl.build_view(
        svc, roster, merged,
        sessions=sessions or int(cfg.get("sessions") or bl.DEFAULT_SESSIONS),
        pass_line=pass_line if pass_line is not None else float(cfg.get("pass_line") or 0.0),
        end=_date.fromisoformat(end) if end else None,  # the window's last session; default today
        industries=bl.industry_lookup(svc), records=extra["records"], sleeves=extra["sleeves"],
        history_start=extra["history_start"], stress_year=extra["stress_year"],
        earnings_since=extra["earnings_since"],
    )
    if extra["warnings"]:
        view.setdefault("warnings", []).extend(extra["warnings"])
    return view


@mcp.tool()
def finance_holdings() -> dict[str, Any]:
    """Holdings appraisal — the held book through the projections lens (the inventory to
    finance_projections' shop): every held instrument valued from the positions snapshot and
    appraised against the params registry — item_level (the modeled 12-month mid-scenario return %,
    rarity-tiered as finance_projections scores it) from the live price + entry_item_level
    from the average cost ("how good was the buy, against the current model"), entry_edge the
    delta the entry banked. Unappraised names (no registry entry / fund structures) render with
    the reason named. Present-knowledge lens (params re-anchor per print), never a verdict.
    READ-ONLY."""
    from harness.finance.config.settings import get_settings
    from harness.finance.holdings import build_holdings_contract
    from harness.finance.projections import load_params

    path = get_settings().projections_path
    params = load_params(path) if path is not None else []
    snap = _svc().positions()
    rows = [
        {
            "symbol": pos.symbol,
            "name": pos.name,
            "account": pos.account,
            "valuation": pos.valuation,
            "shares": pos.shares,
            "avg_cost": pos.avg_cost,
            "cost_basis": pos.cost_basis,
            "price": pos.price,
            "market_value": pos.market_value,
        }
        for pos in snap.positions
        if pos.valuation in ("live", "last_known") and pos.shares > 0
    ]
    from harness.finance.bank import BankRanges
    from harness.finance.projections import resolve_all

    return build_holdings_contract(resolve_all(params, BankRanges.load().names), rows)


@mcp.tool()
def finance_screen(symbol: str) -> dict[str, Any]:
    """Check a ticker against the configured values screen (corpus-only, no network). Returns
    excluded (+category) or clean."""
    return _svc().screen(symbol).model_dump()


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
