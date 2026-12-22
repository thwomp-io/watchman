"""Shared data shapes (pydantic) used across the provider, corpus, service, and adapters."""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, Field, computed_field


class Quote(BaseModel):
    """A point-in-time read for one symbol, derived from an Alpaca snapshot.

    `available=False` means the provider returned nothing usable (e.g. an OTC ticker not on the
    IEX feed, or a mutual fund) — surfaced explicitly, never silently dropped.
    """

    symbol: str
    available: bool = True
    price: float | None = None  # latest trade price
    prev_close: float | None = None  # previous daily close
    day_open: float | None = None
    day_high: float | None = None
    day_low: float | None = None
    volume: int | None = None
    as_of: str | None = None  # latest-trade timestamp (ISO)
    feed: str = "iex"
    note: str = ""

    # computed_field → these SERIALIZE (model_dump/JSON), so the dashboard's Indexes table can show the
    # day move (the `columns` widget selects it; otherwise it's a property buried past the column cap).
    @computed_field  # type: ignore[prop-decorator]
    @property
    def day_change(self) -> float | None:
        if self.price is None or self.prev_close is None:
            return None
        return round(self.price - self.prev_close, 2)

    @computed_field  # type: ignore[prop-decorator]
    @property
    def day_change_pct(self) -> float | None:
        if self.price is None or self.prev_close in (None, 0):
            return None
        assert self.prev_close is not None
        return round((self.price - self.prev_close) / self.prev_close * 100.0, 2)


class Bar(BaseModel):
    """A single OHLCV bar — the chart-able unit."""

    t: str  # bar timestamp (ISO date/datetime)
    o: float
    h: float
    low: float = Field(alias="l")
    c: float
    v: int

    model_config = {"populate_by_name": True}


class History(BaseModel):
    symbol: str
    timeframe: str
    bars: list[Bar] = Field(default_factory=list)


class SupportLevel(BaseModel):
    """A clustered swing-low level (see `harness.finance.levels`) — an observation of past
    price behavior, never a prediction."""

    level: float
    touches: int
    last_touch: str  # ISO date of the most recent swing low in the cluster
    distance_pct: float  # signed % from last close (negative = below price)
    # "support" = at/below the last close; "overhead" = a swing-low cluster price has since broken
    # below (former support, now above the market) — never shown as support.
    kind: str = "support"


class BarsReport(BaseModel):
    """`hn finance bars --json`: daily bars + the clustered levels — the price chart's input."""

    symbol: str
    days: int
    last_close: float | None  # None only when there are no bars (see notes)
    as_of: str | None  # ISO date of the last bar
    sessions: int
    levels: list[SupportLevel]
    bars: list[Bar]  # serialized by alias: t/o/h/l/c/v
    notes: list[str] = Field(default_factory=list)  # why a report is empty (the keyless demo)


class TrapRung(BaseModel):
    """One resting GTC order on a symbol's ladder (the trap-map). A read of the
    portfolio.yaml `open_orders:` ledger joined to the live tape — the harness never places or
    cancels anything (read-only, as ever)."""

    side: str  # buy | sell
    qty: float
    limit: float
    value: float  # qty × limit — what the rung commits if it fills
    distance_pct: float | None = None  # % move to fill (pulse's formula); None = unquotable
    expires: str = ""
    note: str = ""


class SymbolLadder(BaseModel):
    """One symbol's vertical price ladder: live price + resting rungs + support shelves.
    `lo`/`hi` bound the price axis so every rung, shelf, and the live price render in-frame."""

    symbol: str
    price: float | None = None  # None = honestly unquotable — rungs still render
    prev_close: float | None = None
    day_change_pct: float | None = None
    rungs: list[TrapRung] = Field(default_factory=list)
    supports: list[SupportLevel] = Field(default_factory=list)
    lo: float
    hi: float


class TrapMap(BaseModel):
    """The whole GTC slate as ladders — the deterministic source for the ladder viz (the
    strategy surface: which knives the resting rungs are positioned to catch)."""

    as_of: str
    symbols: list[SymbolLadder] = Field(default_factory=list)
    committed: float = 0.0  # Σ buy-rung value — cash committed by the resting buy rungs
    notes: list[str] = Field(default_factory=list)


class Position(BaseModel):
    """A held position: corpus figures (shares/cost) joined to a live quote where quotable."""

    symbol: str
    name: str = ""
    account: str = ""  # which brokerage holds it (broker-a | broker-b | ...)
    asset_type: str = ""  # stock | etf | mutual_fund | cash
    shares: float = 0.0
    avg_cost: float = 0.0
    cost_basis: float = 0.0
    quotable: bool = True
    valuation: str = "live"  # live | last_known | static
    as_of: str = ""  # staleness marker for last_known / static valuations
    price: float | None = None
    market_value: float | None = None
    unrealized_gl: float | None = None
    unrealized_gl_pct: float | None = None
    day_change_pct: float | None = None
    day_gl: float | None = None
    note: str = ""


class SessionClose(BaseModel):
    """A symbol's official close for one regular session (the price a closed session is valued at)."""

    symbol: str
    close: float
    prior_close: float | None = None  # the session before it, when the same snapshot carries it
    session: str  # ISO date of the regular session
    source: str  # "delayed_sip" (the consolidated official close) | "iex" (IEX's last regular trade)


class PortfolioSnapshot(BaseModel):
    """Read-only portfolio view: live-quoted where possible, last-known / static otherwise. Never a
    recommendation — an observation surface for the assistant."""

    positions: list[Position] = Field(default_factory=list)
    quoted_market_value: float = 0.0  # sum of live-quoted positions only
    quoted_cost_basis: float = 0.0
    quoted_unrealized_gl: float = 0.0
    quoted_day_gl: float = 0.0
    # full-picture totals (live + last-known + static):
    live_value: float = 0.0
    last_known_value: float = 0.0
    static_value: float = 0.0
    net_worth: float = 0.0
    # what the live-quoted positions are priced at: "live" (the latest trade) during the regular session,
    # "close YYYY-MM-DD" (that session's official close) once it is over, so after-hours prints stay out
    price_basis: str = "live"
    notes: list[str] = Field(default_factory=list)


class NetWorthGroup(BaseModel):
    """One account/institution's contribution to net worth."""

    account: str
    value: float = 0.0
    valuation: str = ""  # live | last_known | static | mixed
    as_of: str = ""


class NetWorth(BaseModel):
    """The full-picture net-worth rollup — every tracked account in one read.

    Aggregates everything in the corpus: live-quoted brokerage + last-known mutual-fund NAV +
    static retirement/cash balances. Honest about staleness (per-group `as_of` + valuation basis).
    """

    groups: list[NetWorthGroup] = Field(default_factory=list)
    total: float = 0.0
    live_value: float = 0.0
    last_known_value: float = 0.0
    static_value: float = 0.0
    price_basis: str = "live"  # see PortfolioSnapshot.price_basis
    notes: list[str] = Field(default_factory=list)


class ProxyComponent(BaseModel):
    symbol: str
    available: bool = True
    price: float | None = None
    prev_close: float | None = None
    move_pct: float | None = None
    weight: float | None = None  # the name's % of the FUND (N-PORT), when the basket is weighted
    # quote lane: "alpaca" (IEX exchange feed) / "yahoo" (OTC ADR via the v8
    # client) / "flat" (the cash-sweep component — 0% by definition) / "fill" (an exposure ETF standing in
    # for the roster names the basket can't quote). None = legacy/alpaca.
    source: str | None = None
    # what was priced: "close YYYY-MM-DD" (the official close after the bell), "last trade", or for an
    # OTC name the bar it was read from. Empty when unavailable.
    basis: str = ""
    reason: str = ""  # why it's unavailable, when it is
    exposure: str = ""  # a fill's exposure (TW, CN…)
    fills_for: list[str] = Field(default_factory=list)  # what a fill's weight is made of


class ProxyEstimate(BaseModel):
    """A rough directional EOD estimate for a non-intraday-priced mutual fund from live proxies."""

    fund: str
    components: list[ProxyComponent] = Field(default_factory=list)
    estimate_pct: float | None = None  # weighted mean when the basket carries weights, else equal-weight
    available_count: int = 0
    missing: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    weighted: bool = False  # True = cap-weighted basket; False = legacy equal-weight
    coverage_pct: float | None = None  # sum of basket weights = % of the FUND the basket represents
    live_coverage_pct: float | None = None  # weights of the names that actually quoted this run
    # The same with the exposure fills counted: what the estimate actually stands on. None = no fills.
    filled_coverage_pct: float | None = None
    # Which US session the day % measures (finance.sessions): "live" = today's regular session;
    # "pre-open"/"closed" = the last completed session + thin off-hours ticks — say so on the read.
    session_state: str | None = None
    session_date: str | None = None


class DayGLRow(BaseModel):
    """One sleeve of the full-book day-G/L decomposition."""

    label: str
    kind: str  # "exact" (live quotes, a synced NAV) | "est" (proxy-estimated) | "flat" (static by definition)
    basis: str = ""  # for a fund row: "nav" (the published NAV for the session) | "proxy" (the estimate)
    value: float = 0.0  # the sleeve's market value
    day_gl: float | None = None  # $ move on the day (None = flat/no estimate)
    day_pct: float | None = None
    detail: str = ""


class SessionBar(BaseModel):
    """One regular-session bar, its start time in ET (HH:MM)."""

    t: str
    o: float
    h: float
    low: float
    c: float
    v: int


class SessionShape(BaseModel):
    """`hn finance session SYM`: one regular session's intraday shape (09:30-16:00 ET, ET bar times)."""

    symbol: str
    session: str  # ISO date
    state: str  # "complete" | "partial" (still trading) | "not open" | "no data"
    bar: str  # bar size, e.g. "15Min"
    feed: str = ""
    open: float | None = None
    high: float | None = None
    high_bar: str | None = None  # ET start of the bar the high printed in
    low: float | None = None
    low_bar: str | None = None
    close: float | None = None
    close_basis: str = ""  # "official close" | "last bar close" | "latest (HH:MM ET)"
    close_vs_low_pct: float | None = None
    close_vs_high_pct: float | None = None
    last15_pct: float | None = None  # the close vs the price 15 minutes before the newest bar's end
    last30_pct: float | None = None
    volume: int = 0  # regular-session volume
    avg_15min_volume: float | None = None
    last15_volume: int = 0
    last15_rel_volume: float | None = None  # last-15-min volume as a multiple of the average 15 min
    auction_volume: int | None = None  # the closing cross (the listing exchange's closing print)
    auction_price: float | None = None
    bars: list[SessionBar] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class AuctionPrint(BaseModel):
    """The closing cross: the listing exchange's closing print (trade condition "6")."""

    symbol: str
    price: float
    size: int
    exchange: str = ""


class ExtendedTrade(BaseModel):
    """A symbol's latest trade, when it printed after a regular session's close (extended hours)."""

    symbol: str
    price: float
    t: str  # ISO timestamp of the trade (UTC)
    phase: str = ""  # post-market | overnight | pre-market (see sessions.print_phase)
    trade_date: str = ""  # the trade date the print carries: an evening print is the next day's
    source: str = "trade"  # trade | minute bar (the latest trade was a close re-report, not a print)


class AfterHoursRow(BaseModel):
    """One quoted holding: the latest extended-hours print against the last regular close."""

    symbol: str
    account: str
    shares: float
    close: float | None = None  # the last regular-session close
    price: float | None = None  # the latest extended-hours trade
    t: str | None = None  # that trade's ISO timestamp
    phase: str = ""  # which extended session the print is from: post-market | overnight | pre-market
    move: float | None = None  # (price - close) × shares
    move_pct: float | None = None
    note: str = ""  # why a row is left out of the total


class AfterHours(BaseModel):
    """`hn finance daygl --after-hours`: the quoted sleeve re-priced at extended-hours trades against
    the last regular close — the implied move into the next open. A thin-print estimate, not a forecast:
    extended-hours volume is a sliver of the session's, and the open can land anywhere."""

    session: str  # the regular session the closes are from (ISO date)
    rows: list[AfterHoursRow] = Field(default_factory=list)
    total_move: float = 0.0  # over the rows that have an extended-hours trade
    total_pct: float | None = None  # vs those rows' value at the close
    value_at_close: float = 0.0
    excluded: list[str] = Field(default_factory=list)  # quoted holdings with no extended-hours trade
    notes: list[str] = Field(default_factory=list)


class DayGLPosition(BaseModel):
    """One priced position's part of the day: the row behind a ranked day-move bar."""

    symbol: str
    name: str = ""
    account: str = ""
    kind: str = "exact"  # "exact" (a live quote, or a fund's published NAV) | "est" (a fund's proxy estimate)
    # what the move is measured from: "quote" (a live quote) | "nav" (the fund's published NAV for the
    # session, once synced) | "proxy" (the fund's proxy basket, before the sync)
    basis: str = "quote"
    market_value: float = 0.0
    day_gl: float = 0.0
    day_pct: float | None = None
    total_gl_pct: float | None = None  # unrealized gain against cost basis
    group: str = ""  # a DayGLGroup id


class DayGLGroup(BaseModel):
    """The day's dollars summed over a named set of positions."""

    id: str
    label: str
    day_gl: float = 0.0
    value: float = 0.0
    count: int = 0


class DayGL(BaseModel):
    """Full-book intraday day-G/L estimate: live quotes exact + fund NAV estimated via the proxy +
    statics flat by definition. An at-a-glance observation surface — the est sleeve reconciles at
    the EOD NAV sync; statics stay honest via manual balance updates from broker
    statements. Never a recommendation."""

    total_day_gl: float | None = None  # exact + est (None only if nothing priced at all)
    total_day_pct: float | None = None  # vs the implied prior-day total
    exact_day_gl: float = 0.0  # live-quoted sleeve (cross-brokerage)
    est_day_gl: float | None = None  # proxy-estimated fund sleeve ($); None = no proxy, or the NAV is in
    est_coverage_pct: float | None = None  # % of the fund the proxy basket represents
    # The fund sleeve's move on whichever basis applies: the published NAV once the session's NAV is
    # synced (`fund_basis` "nav"), else the proxy estimate ("proxy"); a tile reads these.
    fund_day_gl: float | None = None
    fund_basis: str | None = None
    fund_title: str = ""  # a caption naming the basis: "<FUND> sleeve (NAV <session>)" / "(proxy est)"
    flat_value: float = 0.0  # statics + no-estimate last-knowns (day move assumed 0)
    net_worth: float = 0.0
    quoted_positions: int = 0
    quote_gaps: list[str] = Field(default_factory=list)  # live holdings whose quote failed this run
    accounts: dict[str, float] = Field(default_factory=dict)  # exact sleeve day-G/L by account
    rows: list[DayGLRow] = Field(default_factory=list)
    # every priced position, largest loss first, and the same dollars summed by group
    positions: list[DayGLPosition] = Field(default_factory=list)
    groups: list[DayGLGroup] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ScreenResult(BaseModel):
    """Values-screen verdict for a symbol — corpus-driven, no network call."""

    symbol: str
    status: str  # "excluded" | "clean"
    category: str | None = None  # which exclude bucket, if excluded
    note: str = ""


class FundamentalFact(BaseModel):
    """One reported XBRL data point for a concept, from an SEC 10-Q/10-K filing."""

    value: float
    unit: str = "USD"
    fiscal_year: int | None = None
    fiscal_period: str | None = None  # Q1 | Q2 | Q3 | FY (issuer-reported)
    period_type: str = ""  # quarter | annual | instant (balance-sheet point-in-time)
    start: str | None = None
    end: str | None = None
    form: str = ""  # 10-Q | 10-K
    filed: str | None = None  # SEC filing date (latest filed wins on restatement)


class ConceptSeries(BaseModel):
    """A reported financial concept (e.g. Revenue) + its recent facts, newest-first.

    `tag` is the us-gaap XBRL tag that actually resolved (varies by issuer — e.g. CRM reports revenue
    under RevenueFromContractWithCustomerExcludingAssessedTax, not Revenues). Empty `facts` + a `note`
    means the concept wasn't reported under any tag we tried — surfaced, never fabricated."""

    label: str
    tag: str = ""
    facts: list[FundamentalFact] = Field(default_factory=list)
    note: str = ""


class CikLookup(BaseModel):
    """Ticker → SEC CIK resolution result (the first hop before any EDGAR data call)."""

    symbol: str
    cik: str | None = None
    title: str = ""
    found: bool = False
    source: str = ""  # "map" (bundled company_tickers.json) | "override" (--cik)


class Fundamentals(BaseModel):
    """Reported (GAAP/XBRL) financials for a holding, from SEC EDGAR — read-only.

    Reported figures LAG real-time: the newest point is the most recent 10-Q/10-K, not a live number.
    The assistant surfaces these; the user judges (e.g. 'did the quarterly subscription-revenue
    print confirm the thesis?')."""

    symbol: str
    cik: str | None = None
    entity_name: str = ""
    concepts: list[ConceptSeries] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class MultiplesComponent(BaseModel):
    """One underlying figure feeding a valuation multiple — surfaced so the math is auditable.

    `period` is the TTM-assembly basis: "4Q" (summed 4 most-recent discrete quarters), "annual"
    (most-recent 10-K fallback when <4 quarters exist), or "instant" (newest balance-sheet point).
    `tag` is the XBRL tag that actually resolved (varies by issuer). A `note` carries any honesty
    caveat (e.g. a quarter gap in the TTM window). Missing data = value None + a note, never a guess.
    """

    label: str
    value: float | None = None
    tag: str = ""
    period: str = ""  # 4Q | annual | instant | live
    note: str = ""
    period_date: str = ""  # the balance-sheet date an instant figure was built on (debt)


class Multiples(BaseModel):
    """Valuation multiples for a symbol, from SEC EDGAR (keyless) + a live Alpaca price — read-only.

    GAAP-honest: every multiple's numerator/denominator is surfaced as a `MultiplesComponent` so the
    arithmetic can be audited. The multiples themselves are `float | str` because the honest answer is
    sometimes a STRING, not a number:
    - "N/M" (not meaningful) when the denominator is ≤ 0 (unprofitable — EBITDA or net income
      negative); a huge/negative ratio would mislead, so we say N/M.
    - "unavailable" when a required component wasn't reported under any XBRL tag we tried (the missing
      piece is named in `notes`); we never fabricate a number.

    Reported figures LAG real-time (newest = most recent 10-Q/10-K); only the price is live.
    """

    symbol: str
    cik: str | None = None
    entity_name: str = ""
    # live price + derived market cap / EV
    price: float | None = None
    price_as_of: str | None = None
    market_cap: float | None = None
    enterprise_value: float | None = None
    # the auditable component breakdown (shares, debt, cash, op income, D&A, EBITDA, NI, revenue)
    components: list[MultiplesComponent] = Field(default_factory=list)
    # the multiples — float, or "N/M" / "unavailable" (honesty strings), never a misleading number
    ev_ebitda: float | str | None = None
    pe: float | str | None = None
    ps: float | str | None = None
    # PEG (price/earnings-to-growth). Populated on the FMP path (vendor-computed); the keyless EDGAR
    # path leaves it None (no forward-growth input). "N/M"/"unavailable" honesty strings carry through.
    peg: float | str | None = None
    # Where the multiples came from: "edgar" (auditable-from-XBRL, keyless — the default) or "fmp"
    # (Financial Modeling Prep PRE-COMPUTED TTM ratios — sidesteps the Q4-in-10-K assembly trap).
    source: str = "edgar"
    notes: list[str] = Field(default_factory=list)


class CompareRow(BaseModel):
    """One symbol's side-by-side line in a `compare` report — valuation + live price + screen status.

    Composed (not re-derived) from the existing surfaces: `multiples` (the valuation triplet + market
    cap, EDGAR + live price), `quote` (price + day move), and `screen` (the values verdict). The
    multiples stay `float | str | None` so the honesty strings carry through ("N/M" unprofitable,
    "unavailable" un-tagged) — never a fabricated number. A per-row `note` flags caveats (a failed
    EDGAR resolve, or the mega-cap P/S sanity-guard for the Q4-in-10-K TTM mis-tag)."""

    symbol: str
    entity_name: str = ""
    price: float | None = None
    day_change_pct: float | None = None
    market_cap: float | None = None
    ps: float | str | None = None
    pe: float | str | None = None
    ev_ebitda: float | str | None = None
    screen: str = ""  # "clean" | "excluded" | "" (unknown)
    screen_category: str | None = None
    # tracker-relative research dir (finance/research/.../SYM), existence-checked — "" if none yet.
    # The deep-link anchor: a compare card wikilinks the symbol to its profile; the bus-app nav Ref
    # resolves dir→newest doc at click time.
    research_dir: str = ""
    note: str = ""


class CompareReport(BaseModel):
    """Side-by-side comparison of a selected pick-set (the deterministic half of the Compare tab).

    Symbols-as-rows so ONE JSON contract serves both consumers: the CLI side-by-side table AND the
    dashboard readout-table (which renders a list of row objects). The agent-written narrative
    (the *why* / the verdict) lives in a separate doc-series the dashboard browses — no model in the
    render loop. READ-ONLY."""

    rows: list[CompareRow] = Field(default_factory=list)
    as_of: str | None = None
    notes: list[str] = Field(default_factory=list)


class NewsItem(BaseModel):
    """One wire headline (Yahoo per-ticker RSS, or a feeds.yaml broad-wire source)."""

    symbol: str
    title: str
    url: str = ""
    source: str = ""  # link domain — Yahoo's feed doesn't carry a clean per-item source field
    published: str = ""  # "YYYY-MM-DD HH:MM" UTC-ish, or the raw pubDate if unparseable
    summary: str = ""  # RSS body: <content:encoded> else <description>, raw as-published (may be
    #                    HTML — capture generously, consumer curates at render); "" when the feed is
    #                    headline-only (most market feeds). Powers the News-tab reader pane.
    # — the following two are populated by `wire` only (broad-market feeds), for the News-tab v2 chips +
    #   relevance filter; they stay empty on the per-ticker `news` path.
    category: str = ""  # the feed's bucket — "markets" | "geopolitics" | "thesis" (from feeds.yaml)
    holdings_hit: list[str] = Field(default_factory=list)  # held/watchlist symbols named in the title
    #                    (deterministic match vs name/aliases/cashtag) — the "is the wire talking about
    #                    MY book?" signal that drives the reader's relevance badge + "my book" filter.
    # — what the feed itself ships beyond the headline (absent → ""; most market feeds are bare):
    image_url: str = ""  # media:content / media:thumbnail / an image <enclosure>
    author: str = ""  # dc:creator / <author>
    tags: list[str] = Field(default_factory=list)  # the item's own <category> tags
    publisher: str = ""  # the outlet — Google News's <source>, else "" (the link's domain stands in)
    publisher_url: str = ""  # the outlet's home page (Google News <source url>)
    resolved_url: str = ""  # a Google News link resolved to the publisher's article ("" = unresolved)
    filtered: str = ""  # the catalyst junk rule this item matched ("" = real news)


class Filing(BaseModel):
    """One recent SEC filing (data.sec.gov submissions) — the primary-source events rail."""

    form: str  # 8-K = material event; 10-Q/10-K = the real prints
    filed: str  # YYYY-MM-DD
    url: str = ""


class SymbolNews(BaseModel):
    """News scan result for one symbol — partial failures stay loud, never false-empty."""

    symbol: str
    headlines: list[NewsItem] = Field(default_factory=list)
    filings: list[Filing] = Field(default_factory=list)
    headline_error: str | None = None
    filings_note: str | None = None  # "no CIK (fund/ETF)" honesty, or a fetch error


class FilingRef(BaseModel):
    """One filing reference from the submissions JSON — enough to address its archive directory.

    Distinct from `Filing` (the news rail's display row): a ref carries the accession number,
    which is the key every Archives fetch needs. The news rail deliberately doesn't."""

    form: str
    filed: str  # YYYY-MM-DD
    accession: str  # dashed form as EDGAR reports it (0000000000-26-000000)
    primary_doc: str = ""  # the filing's primary document filename (often the 8-K body, not the exhibit)


class FilingReadout(BaseModel):
    """A filing's readable content — the earnings-print reader.

    The 80/20 of a print is the 8-K's EX-99 press-release exhibit (headline numbers, guidance,
    the KPI tables); this model carries the fetched document converted to terminal-readable text
    plus enough metadata to cite it. `documents` lists everything in the filing's archive dir so
    a reader can re-aim at a specific exhibit (--doc) when the default pick is wrong."""

    symbol: str
    cik: str
    form: str
    filed: str
    accession: str
    doc: str = ""  # the document actually fetched ("" in list-only mode)
    url: str = ""  # the fetched document's full Archives URL (citable)
    documents: list[str] = Field(default_factory=list)  # every filename in the filing directory
    doc_types: dict[str, str] = Field(default_factory=dict)  # filename → SEC type (EX-99.1, 8-K…)
    #                    from the filing's SGML header — the authoritative exhibit map (empty when
    #                    the header didn't parse; the filename backstop picked instead).
    text: str = ""  # the document converted to plain text ("" in list-only mode)
    notes: list[str] = Field(default_factory=list)


class WireDigest(BaseModel):
    """Broad-market news wire — the `feeds.yaml` source feeds (the configured market wires
    + geopolitics feeds + thesis-topic searches) aggregated NEWEST-FIRST
    across sources. The `wire` verb's contract.

    Deliberately distinct from the other two news surfaces: `news` is per-ticker (Yahoo RSS keyed on
    a symbol — 'what hit AAPL?'), and `watch`/`pulse` fold the same broad feeds into their
    fresh-headlines rail but DEDUPE them through the seen-cache (the standing-watch delta). `wire` is
    NEVER seen-filtered — it returns the full wire on every run — so a `market take` reads the whole
    market narrative each time instead of only what's new-since-last-watch. Per-feed failures land in
    `notes` (graceful degradation; one dead feed is never a dead run), never as a silent empty."""

    items: list[NewsItem] = Field(default_factory=list)  # newest-first across all sources
    timezone: str = "UTC"  # the zone every item's `published` is in
    since: str = ""  # set when the read was cut to items newer than a moment (UTC, the items' form)
    skipped_older: int = 0  # how many items that cut left out
    sources_read: list[str] = Field(default_factory=list)  # feed names fetched OK (transparency)
    notes: list[str] = Field(default_factory=list)  # per-feed failures + filter misses


class PrintCountdown(BaseModel):
    """Days-to-print for one filer — confirmed announcement when available, cadence estimate else."""

    symbol: str
    estimate: str  # "= YYYY-MM-DD (confirmed · nasdaq)" | "≈ YYYY-MM-DD (est. from filing cadence)"
    days_out: int | None = None  # negative = date already passed (cadence drifted / stale cache)
    confirmed: bool = False  # True = announcement-sourced (nasdaq analyst API), not cadence-derived


class GateItem(BaseModel):
    """One upcoming binary on the plan's calendar — a held-name print, a macro event, or an RSU
    vest of the concentrated holding (a vest re-arms the wash window + fires the
    sell-at-vest pattern, so it ranks on the same countdown).

    The structured twin of what pulse's print_soon/macro_soon flags carry as prose: the
    gates board renders these as countdown bars, so every
    field a bar needs is first-class here instead of parsed out of a message string."""

    kind: str  # "print" | "macro" | "vest"
    symbol: str | None = None  # prints + vests carry the symbol; macro rows carry label alone
    label: str  # the display line ("ACME Q2 print AC" / the macro_events label)
    date: str | None = None  # ISO date when known; None = unresolvable estimate
    days: int | None = None  # days out from today (0 = today); None mirrors date
    confirmed: bool = False  # prints: announcement-sourced vs cadence-estimated; macro: always True


class GatesBoard(BaseModel):
    """The plan-gates contract — upcoming prints + macro events inside the horizon, sorted
    imminent-first. `gates` is the viz sniff signature (disjoint from every other shape)."""

    as_of: str
    horizon_days: int
    gates: list[GateItem] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class EarningsDate(BaseModel):
    """Next earnings date from the Nasdaq analyst API (Zacks-fed). `confirmed=False` means the
    date is Zacks' algorithm-derived estimate — the provider parses the distinction out of the
    endpoint's own prose so a consumer never dresses an estimate up as an announcement."""

    symbol: str
    report_date: date
    confirmed: bool


class ConsensusPT(BaseModel):
    """Sell-side consensus price target + rating mix (Nasdaq analyst API) — the diffable snapshot
    behind the ratings-change wire. Same information-not-verdict caveat as AnalystRatings."""

    symbol: str
    mean: float
    low: float | None = None
    high: float | None = None
    buy: int = 0
    hold: int = 0
    sell: int = 0


class AnalystRatings(BaseModel):
    """Sell-side analyst consensus (Yahoo quoteSummary `financialData`). INFORMATION, not a verdict —
    sell-side targets skew bullish, herd, and lag price (~1/3 hit at 12mo). Read the *consensus* +
    the *range* + the analyst count; never bet on a single target."""

    symbol: str
    current_price: float | None = None
    target_mean: float | None = None
    target_high: float | None = None
    target_low: float | None = None
    target_median: float | None = None
    recommendation_key: str = ""  # strong_buy | buy | hold | sell | strong_sell
    recommendation_mean: float | None = None  # 1.0 = strong buy ... 5.0 = strong sell
    num_analysts: int | None = None
    upside_pct: float | None = None  # (target_mean - current_price) / current_price * 100
    source: str = "yahoo"


class MarketTrend(BaseModel):
    """Where an instrument sits against its own recent past: its last daily closes (oldest first) and
    its distance from the highest close of the lookback. Close-based throughout, so the line, the
    high and the distance are the same kind of number."""

    closes: list[float] = Field(default_factory=list)
    lookback_sessions: int = 0  # sessions the high was searched over
    high: float | None = None  # the highest close in the lookback (the current price counts)
    high_date: str | None = None  # ISO date of that close; None when the high is the current price
    from_high_pct: float | None = None  # current price vs `high`; 0.0 at the high, negative below


class MarketQuote(BaseModel):
    """One instrument in the bird's-eye market basket — a Quote flattened with its display label and
    group (indices | sectors | semis | megacap). `day_change`/`day_change_pct` are materialized (not
    computed properties) so the dashboard plucks them directly from the JSON."""

    symbol: str
    label: str = ""
    group: str = ""
    available: bool = True
    price: float | None = None
    prev_close: float | None = None
    day_change: float | None = None
    day_change_pct: float | None = None
    note: str = ""
    trend: MarketTrend | None = None  # only when the read asked for it (`market --trend N`)


class MarketMover(BaseModel):
    """A leader/laggard entry — the biggest movers across sectors/semis/mega-caps."""

    symbol: str
    label: str = ""
    group: str = ""
    day_change_pct: float | None = None


class MarketBreadth(BaseModel):
    """Deterministic breadth FACTS — never a risk-on/off verdict (that judgment is the agent's
    narrative, written into finance/market/take.md). `equal_weight_minus_cap_pct` (RSP − SPY) is the
    headline tell: positive = the average stock beats the mega-cap-weighted index (broadening);
    negative = a narrow, mega-cap-led tape."""

    sectors_advancing: int = 0
    sectors_declining: int = 0
    spy_pct: float | None = None  # SPY% — cap-weighted S&P (the "broad/headline" tape)
    rsp_pct: float | None = None  # RSP% — equal-weighted S&P (the "average" stock)
    equal_weight_minus_cap_pct: float | None = None  # RSP% − SPY%
    megacap_avg_pct: float | None = None
    megacap_spread_pct: float | None = None  # max − min across the Mag7 (dispersion)
    semis_avg_pct: float | None = None
    hyg_pct: float | None = None  # HYG% — high-yield credit's day move
    credit_hy_minus_tsy_pct: float | None = None  # HYG% − IEF% — day-scale spread-widening proxy:
    # negative = credit underperforming duration (spreads widening / risk-off in credit); a FACT,
    # never a verdict — same doctrine as the equity breadth tells above.
    kre_pct: float | None = None  # regional banks' day move — the equity face of financing stress
    tsy_long_minus_short_pct: float | None = None  # TLT% − SHY% — intraday curve-shape proxy: negative
    # = the long end selling harder than the front (a bear steepener in ETF terms); positive = the
    # long end bid (flattening/bull-steepening depends on the front — read with the cash curve)
    tip_minus_ief_pct: float | None = None  # TIP% − IEF% — breakeven-inflation DIRECTION: positive =
    # inflation-linked outperforming nominals (breakevens widening), negative = narrowing


class MarketPair(BaseModel):
    """Two legs of the tape set side by side, with the gap between them stated in words: the facts
    behind "what kind of day was it" (who led, by how much), never a verdict on what it means.
    `gap_pct` is leg A minus leg B in percentage points; `sentence` names the leader and follows
    the sign, so a reader of the JSON and a widget drawing it say the same thing."""

    key: str
    title: str
    a_label: str
    a_pct: float | None = None
    b_label: str
    b_pct: float | None = None
    gap_pct: float | None = None
    sentence: str = ""


class MarketOverview(BaseModel):
    """Bird's-eye, point-in-time market read: indices + breadth + sector rotation + semis + mega-cap
    dispersion. A pure deterministic gather (one Alpaca snapshots call) + computed facts — the
    interpretive 'take' is a separate agent artifact (finance/market/take.md), so the dashboard never
    depends on a live model call."""

    indices: list[MarketQuote] = Field(default_factory=list)
    sectors: list[MarketQuote] = Field(default_factory=list)
    semis: list[MarketQuote] = Field(default_factory=list)
    megacap: list[MarketQuote] = Field(default_factory=list)
    credit: list[MarketQuote] = Field(default_factory=list)  # HYG/LQD/IEF/KRE — the credit-stress rail
    rates: list[MarketQuote] = Field(default_factory=list)  # SHY/IEF/TLT/TIP — the curve as ETFs
    leaders: list[MarketMover] = Field(default_factory=list)
    laggards: list[MarketMover] = Field(default_factory=list)
    breadth: MarketBreadth = Field(default_factory=MarketBreadth)
    pairs: list[MarketPair] = Field(default_factory=list)  # the internals, leg against leg
    as_of: str | None = None
    # "" while the regular session is live (rows are the latest trade); "close 2026-11-13" once it
    # is over (rows are that session's official close)
    price_basis: str = ""
    notes: list[str] = Field(default_factory=list)


class FomcDecision(BaseModel):
    """The latest FOMC decision, from federalreserve.gov (keyless, Fed-direct). The STATEMENT —
    decision + policy language + target-rate range + vote. The SEP/dot-plot is a separate item we
    LINK but don't parse (PDF/HTML projection table, no clean API). The hawkish/dovish read is the
    agent's job; this surfaces the primary-source facts so the market take is CONFIRMED, not inferred."""

    title: str = ""
    released: str = ""  # pubDate (UTC)
    statement_url: str = ""
    statement_text: str = ""
    target_rate: str = ""  # e.g. "3-1/2 to 3-3/4 percent" (parsed from the statement)
    vote: str = ""  # e.g. "12-0"
    sep_url: str = ""  # economic-projections / dot-plot link, if a SEP meeting
    notes: list[str] = Field(default_factory=list)


class DivergenceDay(BaseModel):
    """A day the focal name's return diverged most from the factor basket — the 'what moved on its
    own' evidence. Sign-coded gap (focal − factor): positive = focal up while the factor lagged."""

    date: str
    focal: str
    focal_ret_pct: float
    factor_ret_pct: float  # equal-weight factor return that day
    gap_pct: float  # focal − factor (the independence on the day)
    members: dict[str, float] = Field(default_factory=dict)  # each factor member's return %, that day


class CorrelationReport(BaseModel):
    """Daily-return correlation across holdings — the 'is this name a real diversifier?' hard-data
    surface. Deterministic FACTS (Pearson correlations / beta / dispersion); the interpretation is the
    agent's narrative, never computed here (the market.build_overview doctrine)."""

    symbols: list[str] = Field(default_factory=list)  # the first is the focal name
    days: int = 0  # the calendar lookback requested
    n_obs: int = 0  # aligned trading days (return observations) actually used
    start: str = ""
    end: str = ""
    matrix: list[list[float]] = Field(default_factory=list)  # symbols × symbols Pearson correlation
    vol_annual: dict[str, float] = Field(default_factory=dict)  # per-symbol annualized vol % (×√252)
    factor: list[str] | None = None  # the equal-weight factor basket (e.g. an AI-names basket), if requested
    factor_corr: dict[str, float] | None = None  # sym → correlation to the factor
    factor_beta: dict[str, float] | None = None  # sym → beta to the factor (cov/var)
    divergence_days: list[DivergenceDay] | None = None  # focal vs factor, biggest-gap days
    notes: list[str] = Field(default_factory=list)


class EventMove(BaseModel):
    """What the option chain prices for the stretch from now to the first expiry on or after an
    event: the at-the-money straddle as a percent of the price. A perception line, never a signal."""

    event: str  # the event date asked about
    expiry: str  # the first expiry on or after it
    days_to_expiry: int
    strike: float
    call_mid: float
    put_mid: float
    straddle: float  # call mid + put mid
    implied_pct: float  # straddle / spot × 100
    width: float  # call spread + put spread, in dollars: how soft the figure is
    width_pct: float  # that width as a percent of the straddle
    other_strike: float | None = None  # the neighbouring strike passed over for a wider quote
    notes: list[str] = Field(default_factory=list)


class OptionGauges(BaseModel):
    """Options-positioning gauges for one underlying — put/call ratio + IV30 vs HV30 spread
    (`hn finance gauges`). SENTIMENT THERMOMETERS, never advice: they characterize who
    is on the other side of the trade (hedged holders vs pressing bears vs nobody-watching), they do
    not generate entries. Deterministic facts computed in `harness.finance.gauges`; the
    interpretation is the agent's narrative (the market.build_overview doctrine). Flat scalars by
    design — `--json` feeds dashboard tiles directly."""

    symbol: str
    spot: float | None = None  # underlying price (latest trade via the stock snapshot)
    chain_session: str | None = None  # the option session the volumes are from (newest dailyBar date)
    n_contracts: int = 0  # snapshots returned for the whole chain
    n_calls: int = 0
    n_puts: int = 0
    call_volume: int = 0  # session volume summed across calls (dailyBar.v)
    put_volume: int = 0
    pc_ratio_volume: float | None = None  # put/call by session volume; None on a zero-volume side
    call_oi: int | None = None  # open interest summed across calls (trading-API contracts roster)
    put_oi: int | None = None
    pc_ratio_oi: float | None = None  # put/call by open interest (only when OI is reachable)
    oi_available: bool = False
    oi_as_of: str | None = None  # exchange-reported OI date (lags the tape ~1 day)
    iv30: float | None = None  # median implied vol %, 20-45d contracts within ±10% of spot
    iv30_n: int = 0  # contracts the IV30 median used
    iv30_low_confidence: bool = False  # fewer than 4 contracts in the window
    iv_reported: int = 0  # chain contracts carrying a non-null IV (illiquid strikes come back IV-less)
    hv30: float | None = None  # trailing realized vol % (31 closes → 30 log returns, sample std, ×√252)
    hv30_returns: int = 0
    iv_hv_spread: float | None = None  # IV30 − HV30, points
    spread_read: str | None = None  # braced / neutral / complacent (±8-point thresholds) — a gauge label
    event_move: EventMove | None = None  # set when an event date was asked about
    notes: list[str] = Field(default_factory=list)


class MoveRow(BaseModel):
    """One name's move on each session of a window (aligned to MovesTable.sessions), and its cumulative."""

    symbol: str
    # "alpaca" (exchange, split-adjusted SIP bars) | "yahoo" (an OTC name's daily bars)
    source: str = "alpaca"
    moves: list[float | None] = Field(default_factory=list)  # None = no close that session
    cumulative: float | None = None  # from the last close on or before the window's start
    reason: str = ""  # why it's blank, when it is
    # The last close in the window and its session: a daily bar's close, so outside regular hours it
    # is the official close, never an overnight print.
    last_close: float | None = None
    last_date: str | None = None


class MoveGroup(BaseModel):
    """The plain mean of a group's members, per session and for the cumulative."""

    name: str
    members: list[str] = Field(default_factory=list)
    moves: list[float | None] = Field(default_factory=list)
    cumulative: float | None = None
    counted: int = 0  # members with a cumulative


class MovesTable(BaseModel):
    """Close-to-close moves for several names over a window (`hn finance moves`)."""

    start: str  # the base date: moves are measured from the last close on or before it
    end: str
    sessions: list[str] = Field(default_factory=list)
    rows: list[MoveRow] = Field(default_factory=list)
    groups: list[MoveGroup] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class CrashDay(BaseModel):
    """One session at or below the threshold, and what followed it."""

    date: str
    move_pct: float
    off_high_pct: float | None = None  # vs the highest close before it
    forward: dict[str, float | None] = Field(default_factory=dict)  # sessions ahead -> %; None = not reached
    worst_low_pct: float | None = None  # the lowest close in the next low_window sessions; None = not reached
    index: int = Field(default=0, exclude=True)
    episode_start: str | None = None  # with --cluster-days: the episode this day stands for
    episode_end: str | None = None
    episode_days: int = 1
    episode_last_index: int = Field(default=0, exclude=True)


class CrashDays(BaseModel):
    """A symbol's worst days and their aftermath (`hn finance crashdays`)."""

    symbol: str
    threshold: float
    since: str
    through: str = ""  # the last close in the data
    horizons: list[int] = Field(default_factory=list)
    low_window: int = 60
    count: int = 0
    rows: list[CrashDay] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
