"""The bird's-eye market basket + overview assembly (hn finance market).

A point-in-time market-regime read — index breadth, the 11 SPDR sectors, semis, and Mag7 dispersion;
the deterministic data side of the watchman's MARKET dashboard. The basket here is MARKET STRUCTURE
(a standard SPDR sector map), reference data baked into the tool — distinct from
the user's personal holdings/watchlist (user-state, in portfolio.yaml; surfaced by `watch`). `build_overview`
is a PURE function over a list of Quotes (no network), so it's unit-testable with fixtures and the
gather→compute stays model-free (determinism doctrine).
"""

from __future__ import annotations

from harness.finance.models import (
    MarketBreadth,
    MarketMover,
    MarketOverview,
    MarketPair,
    MarketQuote,
    MarketTrend,
    Quote,
)

# Market structure — (symbol, display label). Fixed reference facts, not user preferences.
INDICES: list[tuple[str, str]] = [
    ("SPY", "S&P 500"),
    ("QQQ", "Nasdaq 100"),
    ("DIA", "Dow 30"),
    ("IWM", "Russell 2000"),
    ("RSP", "S&P 500 (equal-wt)"),
]
SECTORS: list[tuple[str, str]] = [
    ("XLK", "Technology"),
    ("XLC", "Comm services"),
    ("XLY", "Consumer disc."),
    ("XLP", "Consumer staples"),
    ("XLE", "Energy"),
    ("XLF", "Financials"),
    ("XLV", "Health care"),
    ("XLI", "Industrials"),
    ("XLB", "Materials"),
    ("XLRE", "Real estate"),
    ("XLU", "Utilities"),
]
SEMIS: list[tuple[str, str]] = [
    ("SMH", "Semis (VanEck)"),
    ("SOXX", "Semis (iShares)"),
]
MEGACAP: list[tuple[str, str]] = [
    ("AAPL", "Apple"),
    ("MSFT", "Microsoft"),
    ("GOOGL", "Alphabet"),
    ("AMZN", "Amazon"),
    ("NVDA", "Nvidia"),
    ("META", "Meta"),
    ("TSLA", "Tesla"),
]
# Credit-stress rail: equity tells alone miss the layer where a financing-cycle
# stress shows FIRST. HYG vs IEF (same-duration-ish risk-free leg) gives a deterministic day-scale
# spread-widening proxy; LQD locates whether stress is HY-specific or credit-wide. All plain-ETF
# Alpaca symbols — no new data lane.
CREDIT: list[tuple[str, str]] = [
    ("HYG", "High-yield credit"),
    ("LQD", "IG credit"),
    ("IEF", "Treasuries 7-10y"),
    ("KRE", "Regional banks"),  # where a financing-cycle stress shows in EQUITY first
]
# Rates rail: the Treasury curve priced as ETFs — intraday, from the same
# Alpaca snapshots call, no new data lane. SHY (1-3y, the policy-expectations end) vs TLT (20+y,
# the term-premium end) gives a day-scale steepening/flattening proxy; TIP vs IEF (same duration
# class, inflation-linked vs nominal) gives the breakeven-inflation DIRECTION. The cash-curve
# LEVELS (the 2-year, 2s10s) live on `hn finance global` — this rail is the intraday tape.
RATES: list[tuple[str, str]] = [
    ("SHY", "Treasuries 1-3y"),
    ("IEF", "Treasuries 7-10y"),
    ("TLT", "Treasuries 20+y"),
    ("TIP", "TIPS (inflation-linked)"),
]

_GROUPS: list[tuple[str, list[tuple[str, str]]]] = [
    ("indices", INDICES),
    ("sectors", SECTORS),
    ("semis", SEMIS),
    ("megacap", MEGACAP),
    ("credit", CREDIT),
    ("rates", RATES),
]


def all_symbols() -> list[str]:
    """Every basket symbol, de-duplicated, order-preserving — one snapshots call covers them all."""
    seen: dict[str, None] = {}
    for _key, members in _GROUPS:
        for sym, _label in members:
            seen.setdefault(sym, None)
    return list(seen)


def _mean(vals: list[float]) -> float | None:
    return round(sum(vals) / len(vals), 2) if vals else None


def _to_market_quote(q: Quote | None, symbol: str, label: str, group: str) -> MarketQuote:
    if q is None:
        return MarketQuote(
            symbol=symbol, label=label, group=group, available=False, note="no quote returned"
        )
    return MarketQuote(
        symbol=symbol,
        label=label,
        group=group,
        available=q.available,
        price=q.price,
        prev_close=q.prev_close,
        day_change=q.day_change,
        day_change_pct=q.day_change_pct,
        note=q.note,
    )


def _pct(rows: list[MarketQuote], symbol: str) -> float | None:
    for r in rows:
        if r.symbol == symbol:
            return r.day_change_pct
    return None


TREND_LOOKBACK = 252  # sessions the high is searched over: about one year


def build_trend(closes: list[tuple[str, float]], price: float | None, keep: int) -> MarketTrend:
    """An instrument's recent closes and its distance from the highest close of the lookback.

    `closes` is (ISO date, close), oldest first; `price` is the current price (None = use the last
    close). The last `keep` closes are returned for a small line. The current price counts toward
    the high, so a new high reads 0.0, never a positive distance. Pure."""
    window = closes[-TREND_LOOKBACK:]
    if not window:
        return MarketTrend()
    now = price if price is not None else window[-1][1]
    high_date, high = max(window, key=lambda dc: dc[1])
    at_new_high = now >= high
    top = now if at_new_high else high
    return MarketTrend(
        closes=[round(c, 4) for _d, c in window[-max(keep, 2):]],
        lookback_sessions=len(window),
        high=round(top, 4),
        high_date=None if at_new_high else high_date,
        from_high_pct=round((now / top - 1.0) * 100.0, 2) if top else None,
    )


def build_pair(
    key: str,
    title: str,
    a: tuple[str, float | None],
    b: tuple[str, float | None],
    wording: tuple[str, str, str],
) -> MarketPair:
    """One comparison: leg A against leg B, the gap in points, and a sentence that names the leader.

    `wording` is (A ahead, A behind, level): each ends where the size of the gap goes, e.g.
    "long bonds beat short by". A missing leg leaves the gap and the sentence empty. Pure."""
    (a_label, a_pct), (b_label, b_pct) = a, b
    if a_pct is None or b_pct is None:
        return MarketPair(key=key, title=title, a_label=a_label, a_pct=a_pct, b_label=b_label, b_pct=b_pct)
    gap = round(a_pct - b_pct, 2)
    ahead, behind, level = wording
    sentence = level if gap == 0 else ahead if gap > 0 else behind
    return MarketPair(
        key=key, title=title, a_label=a_label, a_pct=a_pct, b_label=b_label, b_pct=b_pct,
        gap_pct=gap, sentence=sentence,
    )


def build_overview(quotes: list[Quote]) -> MarketOverview:
    """Assemble the grouped overview + deterministic breadth facts from a flat list of Quotes.

    Pure: no network, no model. Same input → same output (deterministic by design)."""
    by_sym = {q.symbol.upper(): q for q in quotes}
    grouped: dict[str, list[MarketQuote]] = {
        key: [_to_market_quote(by_sym.get(sym), sym, label, key) for sym, label in members]
        for key, members in _GROUPS
    }
    indices, sectors, semis, megacap, credit, rates = (
        grouped["indices"],
        grouped["sectors"],
        grouped["semis"],
        grouped["megacap"],
        grouped["credit"],
        grouped["rates"],
    )

    # --- breadth facts ---
    sectors_adv = sum(1 for r in sectors if r.day_change_pct is not None and r.day_change_pct > 0)
    sectors_dec = sum(1 for r in sectors if r.day_change_pct is not None and r.day_change_pct < 0)
    spy, rsp = _pct(indices, "SPY"), _pct(indices, "RSP")
    ew_minus_cap = round(rsp - spy, 2) if (spy is not None and rsp is not None) else None
    mc_pcts = [r.day_change_pct for r in megacap if r.day_change_pct is not None]
    semis_pcts = [r.day_change_pct for r in semis if r.day_change_pct is not None]
    hyg, ief = _pct(credit, "HYG"), _pct(credit, "IEF")
    hy_minus_tsy = round(hyg - ief, 2) if (hyg is not None and ief is not None) else None
    shy, tlt, tip = _pct(rates, "SHY"), _pct(rates, "TLT"), _pct(rates, "TIP")
    ief_r = _pct(rates, "IEF")
    long_minus_short = round(tlt - shy, 2) if (tlt is not None and shy is not None) else None
    tip_minus_ief = round(tip - ief_r, 2) if (tip is not None and ief_r is not None) else None
    breadth = MarketBreadth(
        sectors_advancing=sectors_adv,
        sectors_declining=sectors_dec,
        spy_pct=spy,
        rsp_pct=rsp,
        equal_weight_minus_cap_pct=ew_minus_cap,
        megacap_avg_pct=_mean(mc_pcts),
        megacap_spread_pct=round(max(mc_pcts) - min(mc_pcts), 2) if mc_pcts else None,
        semis_avg_pct=_mean(semis_pcts),
        hyg_pct=hyg,
        credit_hy_minus_tsy_pct=hy_minus_tsy,
        kre_pct=_pct(credit, "KRE"),
        tsy_long_minus_short_pct=long_minus_short,
        tip_minus_ief_pct=tip_minus_ief,
    )

    # --- the internals as pairs: each states who led and by how much, in the reader's words ---
    mc_avg, semis_avg = _mean(mc_pcts), _mean(semis_pcts)
    pairs = [
        build_pair(
            "breadth", "Cap-weighted vs equal-weight", ("S&P 500", spy), ("Equal-wt", rsp),
            ("the index beat the average stock by", "the average stock beat the index by",
             "the index and the average stock moved together"),
        ),
        build_pair(
            "leadership", "Mega-caps vs semis", ("Mag7 avg", mc_avg), ("Semis avg", semis_avg),
            ("semis trailed the mega-caps by", "semis beat the mega-caps by",
             "semis and the mega-caps moved together"),
        ),
        build_pair(
            "duration", "Long bonds vs short", ("TLT 20+y", tlt), ("SHY 1-3y", shy),
            ("long bonds beat short by", "long bonds trailed short by",
             "long and short bonds moved together"),
        ),
        build_pair(
            "breakevens", "Inflation-linked vs nominal", ("TIP", tip), ("IEF 7-10y", ief_r),
            ("TIPS beat nominals by", "TIPS trailed nominals by", "TIPS and nominals moved together"),
        ),
        build_pair(
            "credit", "Junk vs Treasuries", ("HYG", hyg), ("IEF 7-10y", ief),
            ("junk beat Treasuries by", "junk trailed Treasuries by",
             "junk and Treasuries moved together"),
        ),
    ]

    # --- movers: rotation universe (sectors + semis + mega-caps; not the broad indices, and not
    #     credit/rates — sub-1% ETF drifts would pollute the rotation ranks without meaning rotation) ---
    pool = [r for r in (sectors + semis + megacap) if r.day_change_pct is not None]
    ranked = sorted(pool, key=lambda r: r.day_change_pct or 0.0, reverse=True)

    def _mover(r: MarketQuote) -> MarketMover:
        return MarketMover(
            symbol=r.symbol, label=r.label, group=r.group, day_change_pct=r.day_change_pct
        )

    leaders = [_mover(r) for r in ranked[:5]]
    laggards = [_mover(r) for r in list(reversed(ranked))[:5]]

    as_of = next((q.as_of for q in quotes if q.available and q.as_of), None)
    unavailable = [
        r.symbol for rows in grouped.values() for r in rows if not r.available
    ]
    notes: list[str] = []
    if unavailable:
        notes.append("no feed for: " + ", ".join(unavailable))

    return MarketOverview(
        indices=indices,
        sectors=sectors,
        semis=semis,
        megacap=megacap,
        credit=credit,
        rates=rates,
        leaders=leaders,
        laggards=laggards,
        breadth=breadth,
        pairs=pairs,
        as_of=as_of,
        notes=notes,
    )
