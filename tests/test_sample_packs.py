"""Bundled sample packs load OOTB — the clone-and-run guarantee.

These pin the promise that a fresh clone runs on the bundled sample packs with no configuration: each
pack's manifest is well-formed, every lane it declares has a data dir, and each lane's primary read
loads its fictional data. A broken sample pack fails here rather than in front of a reviewer.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

PACKS = Path(__file__).resolve().parents[1] / "samples" / "packs"


def _all_packs() -> list[Path]:
    return sorted(p for p in PACKS.iterdir() if (p / "pack.yaml").exists())


@pytest.mark.parametrize("pack", _all_packs(), ids=lambda p: p.name)
def test_pack_manifest_lanes_have_data_dirs(pack: Path) -> None:
    manifest = yaml.safe_load((pack / "pack.yaml").read_text())
    lanes = manifest.get("lanes") or []
    assert lanes, f"{pack.name}: no lanes declared"
    for lane in lanes:
        assert (pack / lane).is_dir(), f"{pack.name}: declares lane '{lane}' but {lane}/ is missing"
    assert isinstance(manifest.get("default", False), bool)


def test_exactly_one_bundled_default() -> None:
    # A fresh clone loads exactly one default pack OOTB; more than one is ambiguous, none breaks OOTB.
    defaults = [p.name for p in _all_packs() if yaml.safe_load((p / "pack.yaml").read_text()).get("default")]
    assert defaults == ["demo-investor"]


@pytest.mark.parametrize("pack", _all_packs(), ids=lambda p: p.name)
def test_bundled_packs_are_complete_personas(pack: Path) -> None:
    # The persona principle: a bundled pack ships EVERY lane so loading it swaps the whole console
    # (an unprovided lane would fall back to the user's real corpus and leak it).
    lanes = set(yaml.safe_load((pack / "pack.yaml").read_text()).get("lanes") or [])
    assert lanes == {"finance", "career", "travel"}, f"{pack.name}: not a complete persona"


@pytest.mark.parametrize("name", ["demo-investor", "demo-growth", "early-retiree", "college-grad"])
def test_finance_pack_portfolio_loads(name: str) -> None:
    from harness.finance.corpus.reader import CorpusReader

    seed = CorpusReader(portfolio_path=PACKS / name / "finance" / "portfolio.yaml").read_portfolio()
    assert len(seed.holdings) >= 3
    # the net-worth trend reads this logged file — ship one per persona so the trend isn't real data
    assert (PACKS / name / "finance" / "networth-history.json").is_file()


@pytest.mark.parametrize("name", ["demo-investor", "demo-growth", "early-retiree", "college-grad"])
def test_finance_pack_ships_offline_quotes(name: str) -> None:
    # the keyless clone-and-run path renders finance from a static-quote fixture (no Alpaca keys), so
    # every finance pack ships quotes.json covering its share-priced holdings + the whole-market basket
    # (so both the Core finance tab AND the Market tab render offline). Regen: scripts/gen_demo_quotes.py.
    fin = PACKS / name / "finance"
    quotes = json.loads((fin / "quotes.json").read_text())
    pf = yaml.safe_load((fin / "portfolio.yaml").read_text())
    for h in pf.get("holdings") or []:
        if h.get("shares") is not None:
            assert h["symbol"].upper() in quotes, f"{name}: holding {h['symbol']} not in quotes.json"
    assert {"SPY", "XLK", "NVDA"} <= set(quotes), f"{name}: market basket missing from quotes.json"


@pytest.mark.parametrize("name", ["demo-investor", "demo-growth", "early-retiree", "college-grad"])
def test_career_pack_watchlist_pipeline_and_scan_load(name: str) -> None:
    from harness.career.applications import load_applications
    from harness.career.watchlist import load_watchlist

    career = PACKS / name / "career"
    wl = load_watchlist(Path("/unused"), root=career)
    assert len(wl.companies) >= 1
    pipe = load_applications(Path("/unused"), root=career)
    assert len(pipe.applications) >= 1
    # a .md discoveries report (for the openings-scan doc_series) AND its JSON twin (for shortlist)
    disc = career / "discoveries"
    assert any(disc.glob("*-openings.md")) and any(disc.glob("*-openings.json"))


@pytest.mark.parametrize(
    "name,home",
    [
        ("demo-investor", "Minneapolis, MN"),
        ("demo-growth", "Denver, CO"),
        ("early-retiree", "Scottsdale, AZ"),
        ("college-grad", "Austin, TX"),
    ],
)
def test_travel_pack_weights_and_trips_load(name: str, home: str) -> None:
    from harness.travel.config.settings import Settings as TravelSettings
    from harness.travel.corpus.reader import CorpusReader
    from harness.travel.ranking.weights import load_weights

    pack = PACKS / name
    weights = load_weights(pack / "travel" / "weights.yaml")
    assert weights.conditions.home == home
    # explicit settings + weights -> no dependency on the global WEIGHTS_PACK env
    reader = CorpusReader(settings=TravelSettings(weights_pack=pack), weights=weights)
    trips = reader.scan_trips()
    assert len(trips) >= 2


# Every compiled-default dashboard lane (dash.rs `compiled_defaults`). A loaded pack FULLY overrides
# the console, so it must ship the WHOLE tab-set — a missing tab would inherit the compiled
# default's symbols. Regenerated by the `emit_pack_dashboards` tool (bus-app/src-tauri dash.rs).
CONSOLE_LANES = (
    "backlog",
    "finance",
    "finance-prints",
    "finance-projections",
    "finance-holdings",
    "travel",
    "travel-landscape",
    "travel-conditions",
    "travel-calendar",
    "travel-calendar-big",
    "travel-visits",
    "travel-destinations",
    "market",
    "news",
    "plans",
    "tickets",
    "compare",
    "career",
    "career-pool",
    "career-ladders",
)
# Lanes that USED to be compiled defaults and were retired — a stale pack file here would resurrect a
# dead tab under that persona (the concentration-unwind tab was retired;
# the `finance unwind` verb stays).
RETIRED_LANES = ("unwind",)


@pytest.mark.parametrize("pack", _all_packs(), ids=lambda p: p.name)
def test_pack_ships_the_full_console(pack: Path) -> None:
    # v2 (pack-described dashboards): a pack ships its own dashboards/<lane>.json so loading it FULLY
    # overrides the console tab-set. Without it, the pack inherits the compiled default's chart
    # symbols and drops sub-tabs. Every persona ships ALL tabs.
    for lane in CONSOLE_LANES:
        f = pack / "dashboards" / f"{lane}.json"
        assert f.is_file(), f"{pack.name}: missing dashboards/{lane}.json (would inherit real defaults)"
        d = json.loads(f.read_text())
        assert d.get("lane") and d.get("widgets"), f"{pack.name}: dashboards/{lane}.json malformed"
    for lane in RETIRED_LANES:
        assert not (pack / "dashboards" / f"{lane}.json").exists(), (
            f"{pack.name}: dashboards/{lane}.json is a retired tab — delete it (re-run emit_pack_dashboards)"
        )


@pytest.mark.parametrize("pack", _all_packs(), ids=lambda p: p.name)
def test_pack_provides_every_dashboard_read_source(pack: Path) -> None:
    # The completeness contract: every File/command source the curated dashboards read must resolve to
    # pack data, else the panel goes empty under that pack (the company-profiles + key-dates gaps caught
    # during pack QA). Pin the categories the dashboards consume so a missing stub fails here, not in a demo.
    assert (pack / "finance" / "networth-history.json").is_file()  # net-worth trend (File source)
    # the Market tab's take panel (doc_series) — at least one market take so it isn't an empty "No takes"
    assert any((pack / "finance" / "market" / "takes").glob("*.md")), (
        f"{pack.name}: no finance/market/takes/*.md — the Market-tab take panel would be empty"
    )
    # the Tickets-tab ticket panel (doc_series over finance/execution/)
    assert any((pack / "finance" / "execution").glob("*.md")), (
        f"{pack.name}: no finance/execution/*.md — the Tickets-tab ticket panel would be empty"
    )
    # the Compare-tab narrative panel (doc_series over finance/research/compares/)
    assert any((pack / "finance" / "research" / "compares").glob("*.md")), (
        f"{pack.name}: no finance/research/compares/*.md — the Compare-tab panel would be empty"
    )
    # the Hiring-Map deep-links jump to per-company profiles
    assert any((pack / "career" / "companies").glob("*.md")), (
        f"{pack.name}: no career/companies/*.md — Hiring-Map deep-links would be dead"
    )
    # the Career ▸ Pool + Pay tabs read a persisted survey, cached ladders, the
    # modifier catalogue and the overlay's comp anchor — regenerate with scripts/gen_demo_comp.py.
    # Every pack ladder is FICTION and says so (`source: sample-pack`): a levels.fyi-sourced ladder
    # inside a pack would be real data on a demo board.
    assert any((pack / "career" / "pool").glob("*.json")), (
        f"{pack.name}: no career/pool/*.json — the Pool tab would be honest-empty"
    )
    ladders = list((pack / "career" / "comp").glob("*.json"))
    assert ladders, f"{pack.name}: no career/comp/*.json — the Pay tab would be honest-empty"
    for lf in ladders:
        for entry in json.loads(lf.read_text())["ladders"].values():
            assert entry.get("source") == "sample-pack", f"{pack.name}/{lf.name}: not marked sample-pack"
            attribution = entry.get("attribution", "").lower().replace("not from levels.fyi", "")
            assert "levels.fyi" not in attribution, (
                f"{pack.name}/{lf.name}: a pack ladder must not claim levels.fyi attribution"
            )
    assert (pack / "career" / "reference" / "pool-enchants.yaml").is_file(), (
        f"{pack.name}: no career/reference/pool-enchants.yaml — the pool verb refuses without a catalogue"
    )
    overlay = yaml.safe_load((pack / "config" / "harness.yaml").read_text()) or {}
    anchor = ((overlay.get("career") or {}).get("global_settings") or {}).get("comp_anchor") or {}
    assert int(anchor.get("anchor_tc") or 0) > 0, (
        f"{pack.name}: config/harness.yaml lacks career.comp_anchor.anchor_tc — the pool needs an anchor"
    )
    # the key-dates panel reads the travel reference almanac
    assert any((pack / "travel" / "reference").glob("*.md")), (
        f"{pack.name}: no travel/reference/*.md — the key-dates panel would be empty"
    )
    # the Ops ▸ Backlog tab + the Beads board viz read the beads export; ticket docs make the
    # board rows' "open ↗" links + the tile quick-look land somewhere (pre-generated — a bundled
    # install is read-only, so the sync can't create them at first render)
    assert (pack / ".beads" / "issues.jsonl").is_file(), (
        f"{pack.name}: no .beads/issues.jsonl — the Backlog tab + Beads board would be calm-empty"
    )
    assert any((pack / "ops" / "beads").glob("*.md")), (
        f"{pack.name}: no ops/beads/*.md ticket docs — board links + tile quick-looks would 404"
    )
    # the demo fixture must carry the anchor line so its dates stay eternally fresh
    first = (pack / ".beads" / "issues.jsonl").read_text().splitlines()[0]
    assert json.loads(first).get("anchor_date"), (
        f"{pack.name}: beads fixture missing the anchor_date meta line (would age out of the demo)"
    )
    # the Finance ▸ Prints / Projections / Holdings tabs read the two agent-authored registries
    # (pack-overridable: `finance/print-scorecards.yaml` + `finance/projection-params.yaml`); absent,
    # the tabs render an honest empty — which a demo persona must never do
    assert (pack / "finance" / "print-scorecards.yaml").is_file(), (
        f"{pack.name}: no finance/print-scorecards.yaml — the Prints tab would be empty"
    )
    assert (pack / "finance" / "projection-params.yaml").is_file(), (
        f"{pack.name}: no finance/projection-params.yaml — Projections + Holdings would appraise nothing"
    )
    # the Finance ▸ Plans tab's event-plan panel (doc_series over finance/plans/)
    assert any((pack / "finance" / "plans").glob("*.md")), (
        f"{pack.name}: no finance/plans/*.md — the Plans-tab event-plan panel would be empty"
    )
    # the Travel ▸ Landscape tab: the destination-characteristics matrix (File viz) + its how-to-read doc
    assert (pack / "travel" / "destinations" / "_meta" / "meta-ranking.json").is_file(), (
        f"{pack.name}: no travel/destinations/_meta/meta-ranking.json — the Landscape matrix would be empty"
    )
    assert any((pack / "travel" / "destinations" / "_meta").glob("*.md")), (
        f"{pack.name}: no travel/destinations/_meta/*.md — the Landscape doc panel would be empty"
    )
    # the Travel ▸ Visits tab (`trips --kind visit`) needs at least one hosting-visit doc, flat or
    # folder-note; the bank tiles (`travel bank`) show an honest empty without a bank file
    visits = pack / "travel" / "visits"
    assert any(visits.glob("*.md")) or any(visits.glob("*/*.md")), (
        f"{pack.name}: no travel/visits/ doc — the Visits tab would be empty"
    )
    # the Planning tab's candidate radar (`travel decision`) resolves the soonest live trip whose
    # FOLDER-NOTE carries visuals/compare-data.json — a flat trip doc can't carry one, so the widget
    # renders an honest-empty radar under that persona
    assert any((pack / "travel" / "trips").glob("*/visuals/compare-data.json")), (
        f"{pack.name}: no travel/trips/<slug>/visuals/compare-data.json — the Planning radar would be empty"
    )


def test_a_pack_carries_a_visit_bank() -> None:
    """The Visits bank tiles need one persona with a folder-note visit and its banks, so the sealed
    console run renders real tiles rather than only the empty state."""
    banks = [
        p for p in PACKS.glob("*/travel/visits/*/")
        if (p / "schedule.json").is_file() and (p / "restaurants.json").is_file()
    ]
    assert banks, "no sample pack carries travel/visits/<slug>/{schedule,restaurants}.json"


# ————— the Defensive view on sample data —————

FINANCE_PACKS = sorted(p.name for p in PACKS.iterdir() if (p / "finance" / "quotes.json").is_file())


@pytest.mark.parametrize("name", FINANCE_PACKS)
def test_the_defensive_view_scores_every_pack_offline_in_all_three_grades(name: str) -> None:
    """Every finance pack must be able to demo the Projections tab's Defensive view: a roster in its
    overlay, fixture closes for the roster and the three default factor symbols, and a spread of
    grades so the view shows what it is for."""
    from harness.finance import defensive as bl
    from harness.finance.providers.static_provider import StaticQuoteProvider
    from harness.finance.service import FinanceService

    pack = PACKS / name
    overlay = yaml.safe_load((pack / "config" / "harness.yaml").read_text())
    roster = bl.roster_from_config(overlay["finance"]["global_settings"]["defensive"])
    assert roster.screened_out and roster.target_pct, f"{name}: needs a screened-out name and a target"
    provider = StaticQuoteProvider(pack / "finance" / "quotes.json", pack / "finance" / "bars.json")
    svc = FinanceService.__new__(FinanceService)
    svc._provider = lambda: provider  # type: ignore[method-assign]
    end = dt.date(2026, 6, 30)
    wanted = [*roster.symbols, *(r.symbol for r in bl.DEFAULT_RULES)]
    table = svc.moves(wanted, end - dt.timedelta(days=392), end)
    keep = slice(len(table.sessions) - bl.DEFAULT_SESSIONS, None)
    board = bl.score(table.sessions[keep], {r.symbol: r.moves[keep] for r in table.rows}, roster.symbols,
                     bl.DEFAULT_RULES)
    assert board["window"]["sessions"] == bl.DEFAULT_SESSIONS
    assert all(r["days"] >= 10 for r in board["rules"]), f"{name}: a rule with too few bad days"
    assert all(r["available"] and not r["data_note"] for r in board["rows"]), f"{name}: a name lacks bars"
    assert {r["grade"] for r in board["rows"]} == set(bl.GRADES), f"{name}: the view should show every grade"


@pytest.mark.parametrize("name", FINANCE_PACKS)
def test_pack_bars_end_on_the_static_quote_and_its_dashboard_carries_both_views(name: str) -> None:
    pack = PACKS / name
    quotes = json.loads((pack / "finance" / "quotes.json").read_text())
    closes = json.loads((pack / "finance" / "bars.json").read_text())["closes"]
    for sym, q in quotes.items():
        q = q if isinstance(q, dict) else {"price": q}
        assert closes[sym][-1] == pytest.approx(q["price"]), f"{name}: {sym}'s last close is not its quote"
        if q.get("prev_close"):
            assert closes[sym][-2] == pytest.approx(q["prev_close"]), f"{name}: {sym}'s day move disagrees"
    dash = json.loads((pack / "dashboards" / "finance-projections.json").read_text())
    assert [(w["kind"], w.get("view")) for w in dash["widgets"]] == [("projections", "All names"),
                                                                    ("defensive", "Defensive")]


def test_the_committed_pack_bars_are_what_the_generator_writes() -> None:
    import subprocess
    import sys

    script = PACKS.parent.parent / "scripts" / "gen_sample_bars.py"
    done = subprocess.run([sys.executable, str(script), "--check"], capture_output=True, text=True,
                          check=False)
    assert done.returncode == 0, done.stderr


def test_the_committed_pack_destinations_are_what_the_generator_writes() -> None:
    import subprocess
    import sys

    script = PACKS.parent.parent / "scripts" / "gen_sample_destinations.py"
    done = subprocess.run([sys.executable, str(script), "--check"], capture_output=True, text=True,
                          check=False)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("pack", _all_packs(), ids=lambda p: p.name)
def test_pack_destinations_fill_the_destinations_tab(pack: Path) -> None:
    """Every pack shows the Destinations tab with research on it: fares, lodging with band labels, a
    food bank, and one page with nothing researched (the honest-empty dossier)."""
    from datetime import date

    from harness.travel import destinations as dest
    from harness.travel.ranking.weights import load_weights

    weights = load_weights(pack / "travel" / "weights.yaml")
    stamp = json.loads((pack / "travel" / "destinations" / "_generated.json").read_text())["today"]
    today = date.fromisoformat(stamp)
    index = dest.index(pack / "travel", pack, weights, today)
    assert len(index["entries"]) == len(weights.destination_airports) >= 5
    researched = [e for e in index["entries"] if e["counts"]["flights"]]
    assert len(researched) >= 4 and all(e["cheapest"] and e["cheapest"]["age_days"] <= 7 for e in researched)
    assert any(sum(e["counts"].values()) == 0 for e in index["entries"])
    full = dest.dossier(index["default"], pack / "travel", pack, weights, today)
    assert full is not None and full["fares"] and not full["fares"][0]["past"]
    bands = {p["band"] for stay in full["lodging"] for p in stay["hotels"]}
    assert {"in-band", "splurge"} <= bands
    labels = {r["label"] for r in full["food"][0]["rows"]} if full["food"] else set()
    assert labels >= {"institution", "solid", "verify"}


def test_committed_weather_matches_a_fresh_generation() -> None:
    script = PACKS.parent.parent / "scripts" / "gen_sample_weather.py"
    cmd = [sys.executable, str(script), "--check"]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize("pack", sorted(p.name for p in PACKS.iterdir() if (p / "pack.yaml").is_file()))
def test_a_packs_conditions_come_from_its_fixture_and_match_its_report(
    pack: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Under the pack's pinned clock the conditions read is offline, and the flags it raises are the
    ones the pack's written report lists for the same morning."""
    from harness import clock
    from harness.packs import pin_clock
    from harness.travel.config.settings import get_settings
    from harness.travel.providers import get_weather_provider
    from harness.travel.providers.static_weather_provider import StaticWeatherProvider
    from harness.travel.service import TravelService

    root = PACKS / pack
    monkeypatch.setenv("WEIGHTS_PACK", str(root))
    monkeypatch.setenv(clock.ENV, "")
    pin_clock(root)
    get_settings.cache_clear()
    try:
        assert isinstance(get_weather_provider(), StaticWeatherProvider)
        rep = TravelService().conditions_pulse()
    finally:
        get_settings.cache_clear()
    today = clock.today()
    report = (root / "travel" / "conditions" / "reports" / f"{today.isoformat()}.md").read_text()
    stated = int(re.search(r"^flags: (\d+)$", report, re.M).group(1))  # type: ignore[union-attr]
    assert len(rep.flags) == stated, [f.kind for f in rep.flags]
    assert rep.now is not None and rep.outdoor is not None
    # the fixture's days start on the pack's moment, whatever the real date is
    assert [d.date for d in TravelService().get_weather("anywhere", today, today).days] == [today.isoformat()]


@pytest.mark.parametrize("pack", sorted(p.name for p in PACKS.iterdir() if (p / "pack.yaml").is_file()))
def test_a_packs_conditions_all_score_from_its_fixture_closes(
    pack: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Plans tab's Conditions table: every mock condition scores offline, some met and some not."""
    from harness import clock
    from harness.finance.config.settings import get_settings
    from harness.finance.reads import conditions_payload
    from harness.packs import pin_clock

    root = PACKS / pack
    monkeypatch.setenv("WEIGHTS_PACK", str(root))
    monkeypatch.setenv("ALPACA_API_KEY_ID", "")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "")
    monkeypatch.setenv(clock.ENV, "")
    pin_clock(root)
    get_settings.cache_clear()
    try:
        board = conditions_payload()
    finally:
        get_settings.cache_clear()
    assert board["as_of"] == "2026-08-21"  # the pack's moment is a Monday midday: Friday is the last close
    assert board["summary"]["unscored"] == 0 and board["summary"]["total"] >= 5
    assert board["summary"]["met"] >= 2 and board["summary"]["not_met"] >= 2
    assert {"state", "condition", "value", "line", "distance", "run", "since"} == set(board["rows"][0])
    widgets = json.loads((root / "dashboards" / "plans.json").read_text())["widgets"]
    table = next(w for w in widgets if w["id"] == "conditions")
    assert table["value_path"] == "rows" and set(table["columns"]) == set(board["rows"][0])


@pytest.mark.parametrize("pack", sorted(p.name for p in PACKS.iterdir() if (p / "pack.yaml").is_file()))
def test_a_packs_exposure_group_is_all_held_and_feeds_its_table(
    pack: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harness import clock
    from harness.finance.config.settings import get_settings
    from harness.finance.reads import exposure_payload
    from harness.packs import pin_clock

    root = PACKS / pack
    monkeypatch.setenv("WEIGHTS_PACK", str(root))
    monkeypatch.setenv("ALPACA_API_KEY_ID", "")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "")
    monkeypatch.setenv(clock.ENV, "")
    pin_clock(root)
    get_settings.cache_clear()
    try:
        board = exposure_payload()
    finally:
        get_settings.cache_clear()
    (group,) = board["groups"]
    assert all(m["value"] for m in group["members"]) and all(f["value"] for f in group["funds"])
    assert 0 < group["direct_pct"] < group["total_pct"] < 100
    widgets = json.loads((root / "dashboards" / "finance-holdings.json").read_text())["widgets"]
    table = next(w for w in widgets if w["id"] == "exposure")
    assert table["value_path"] == "rows" and set(table["columns"]) == set(board["rows"][0])


def test_the_committed_pack_fundamentals_are_what_the_generator_writes() -> None:
    import subprocess
    import sys

    script = PACKS.parent.parent / "scripts" / "gen_sample_fundamentals.py"
    done = subprocess.run([sys.executable, str(script), "--check"], capture_output=True, text=True,
                          check=False)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.parametrize("pack", sorted(p.name for p in PACKS.iterdir() if (p / "pack.yaml").is_file()))
def test_a_packs_compare_tab_reads_its_fundamentals_file_and_asks_nothing(
    pack: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pack's own Compare tab carries its multiples offline: reported figures from the pack's
    file, prices from its quotes, and no request to the filings host."""
    from harness import clock
    from harness.finance.config.settings import get_settings
    from harness.finance.providers import edgar_provider
    from harness.finance.service import FinanceService
    from harness.packs import pin_clock

    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"a pack with a fundamentals file asked the network: {args}")

    root = PACKS / pack
    widgets = json.loads((root / "dashboards" / "compare.json").read_text())["widgets"]
    table = next(w for w in widgets if w["kind"] == "table")
    args = table["source"]["args"]
    picks = [a for a in args[args.index("compare") + 1:] if not a.startswith("-")]
    monkeypatch.setenv("WEIGHTS_PACK", str(root))
    monkeypatch.setenv("TRACKER_PATH", str(root))
    monkeypatch.setenv("ALPACA_API_KEY_ID", "")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "")
    monkeypatch.setenv("FMP_API_KEY", "")
    monkeypatch.setenv(clock.ENV, "")
    monkeypatch.setattr(edgar_provider, "get_with_retry", no_network)
    pin_clock(root)
    get_settings.cache_clear()
    try:
        assert isinstance(edgar_provider.build_edgar_provider(), edgar_provider.StaticEdgarProvider)
        report = FinanceService().compare(picks)
    finally:
        get_settings.cache_clear()
    rows = {r.symbol: r for r in report.rows}
    filers = [r for r in rows.values() if r.market_cap is not None]  # a fund on the tab files no reports
    assert len(filers) >= 2 and all(r.price for r in rows.values())
    assert all(isinstance(r.ps, float) and isinstance(r.pe, float) for r in filers), [r.note for r in filers]
    # every filer but a bank has an operating line, so its EV/EBITDA is a number
    assert all(isinstance(r.ev_ebitda, float) for r in filers if r.symbol != "JPM")
    if "JPM" in rows:
        assert rows["JPM"].ev_ebitda == "unavailable"
    if "AAPL" in rows:
        # Apple's made-up year: 410 of revenue and 100 of net income on 15.0 billion shares at 229.80
        # (the ratios are reported to two decimals)
        assert rows["AAPL"].market_cap == pytest.approx(229.8 * 15.0e9)
        assert rows["AAPL"].ps == pytest.approx(229.8 * 15.0 / 410.0, abs=0.006)
        assert rows["AAPL"].pe == pytest.approx(229.8 * 15.0 / 100.0, abs=0.006)
        assert rows["AAPL"].ev_ebitda == pytest.approx((229.8 * 15.0 + 95.0 - 30.0) / 137.0, abs=0.006)
    assert report.notes[0] == edgar_provider.SAMPLE_FIGURES_NOTE
    assert set(table["columns"]) <= set(report.rows[0].model_dump())


def test_a_filer_the_fundamentals_file_does_not_hold_reads_as_not_reported(tmp_path: Path) -> None:
    from harness.finance.providers.edgar_provider import StaticEdgarProvider

    provider = StaticEdgarProvider(PACKS / "demo-investor" / "finance" / "fundamentals.json", recent=16)
    facts, entity, tag = provider.concept_facts("CIK0000320193"[3:], ("NetIncomeLoss",), include_ytd=True)
    assert entity == "Apple Inc." and tag == "NetIncomeLoss"
    assert [f.period_type for f in facts].count("quarter") == 5 and facts[0].end == "2026-06-30"
    assert provider.concept_facts("0000000001", ("NetIncomeLoss",)) == ([], "", "")
    assert provider.concept_facts("0000320193", ("GrossProfit",)) == ([], "", "")  # a tag it lacks
    empty = StaticEdgarProvider(tmp_path / "missing.json")
    assert empty.concept_facts("0000320193", ("NetIncomeLoss",)) == ([], "", "")


def test_committed_events_match_a_fresh_generation() -> None:
    script = PACKS.parent.parent / "scripts" / "gen_sample_events.py"
    cmd = [sys.executable, str(script), "--check"]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize("pack", sorted(p.name for p in PACKS.iterdir() if (p / "pack.yaml").is_file()))
def test_a_packs_whats_on_list_comes_from_its_fixture_with_no_key(
    pack: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Calendar tab's what's-on widget: under the pack's pinned clock the events read needs no
    key, asks no network, and every event is upcoming and in the pack's own home city."""
    from datetime import timedelta

    from harness import clock
    from harness.packs import pin_clock
    from harness.travel import events as events_mod
    from harness.travel.config.settings import get_settings
    from harness.travel.providers.static_event_provider import StaticEventProvider
    from harness.travel.service import TravelService

    def no_geocode(*args: object, **kwargs: object) -> None:
        raise AssertionError("a pack with an events file geocoded a place")

    root = PACKS / pack
    monkeypatch.setenv("WEIGHTS_PACK", str(root))
    monkeypatch.setenv("TICKETMASTER_KEY", "")
    monkeypatch.setenv(clock.ENV, "")
    monkeypatch.setattr(events_mod, "geocode", no_geocode)
    pin_clock(root)
    get_settings.cache_clear()
    try:
        svc = TravelService()
        today = clock.today()
        assert isinstance(events_mod.get_event_provider(), StaticEventProvider)
        home = svc.weights.conditions.home
        (scan,) = svc.scan_events([home], today, today + timedelta(days=45), radius_mi=25)
    finally:
        get_settings.cache_clear()
    assert len(scan.events) >= 10
    assert all(today.isoformat() <= e.local_date and e.city == home for e in scan.events)
    # the fixture has one football game: a centerpiece for the personas whose weights tier that league
    tiered = "NFL" in svc.weights.events.centerpiece_subgenres
    assert any(svc.event_tier(e) == "centerpiece" for e in scan.events) == tiered
    # the widget asks for exactly this read
    widgets = json.loads((root / "dashboards" / "travel-calendar.json").read_text())["widgets"]
    assert "events" in next(w for w in widgets if w["id"] == "whatson")["source"]["args"]


def test_committed_global_reads_match_a_fresh_generation() -> None:
    script = PACKS.parent.parent / "scripts" / "gen_sample_global.py"
    cmd = [sys.executable, str(script), "--check"]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


@pytest.mark.parametrize("pack", sorted(p.name for p in PACKS.iterdir() if (p / "pack.yaml").is_file()))
def test_a_packs_global_tab_reads_its_file_and_asks_nothing(
    pack: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Global tab's widgets: every part of the global read comes from the pack's file under its
    pinned clock (quotes, sessions, curve, fed path, crypto), with no request and no key."""
    from harness import clock
    from harness.finance.config.settings import get_settings
    from harness.finance.providers import global_provider, treasury_provider
    from harness.finance.reads import global_payload
    from harness.packs import pin_clock

    def no_network(*args: object, **kwargs: object) -> None:
        raise AssertionError(f"a pack with a global file asked the network: {args}")

    root = PACKS / pack
    monkeypatch.setenv("WEIGHTS_PACK", str(root))
    monkeypatch.setenv("ALPACA_API_KEY_ID", "")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "")
    monkeypatch.setenv(clock.ENV, "")
    monkeypatch.setattr(global_provider, "fetch_global_quotes", no_network)
    monkeypatch.setattr(treasury_provider, "fetch_curve_days", no_network)
    pin_clock(root)
    get_settings.cache_clear()
    try:
        whole = global_payload()
        some = global_payload(["rates"])
        strip = global_payload(["oil", "metals", "fx", "crypto"])
    finally:
        get_settings.cache_clear()
    assert set(whole["rails"]) == {"futures", "rates", "asia", "europe", "oil", "metals", "fx"}
    quotes = [q for rows in whole["rails"].values() for q in rows]
    assert all(q["price"] and q["change_pct"] is not None for q in quotes)
    # a market that has closed for the day says so, and one that is trading is live
    assert {q["live"] for q in whole["rails"]["asia"]} == {False}
    assert all(q["live"] for q in whole["rails"]["oil"])
    # the sessions rows sit around the pack's moment: the next open is ahead of it
    now = clock.parse(json.loads(json.dumps(whole["as_of"])))
    opens = [clock.parse(v["next_open"]) for v in whole["venues"] if v["next_open"]]
    assert len(whole["venues"]) == 9 and opens and all(o > now for o in opens)
    assert len(whole["curve"]["rows"]) == 5 and len(whole["fed_path"]["meetings"]) == 3
    assert len(whole["crypto"]) == 3 and whole["scalars"]["fed_next_move_bp"] < 0
    assert whole["notes"][0].startswith("Sample data")
    # a section read carries only its own part
    assert set(some["rails"]) == {"rates"} and [v["market"] for v in some["venues"]] == ["SIFMA"]
    assert some["curve"] and some["fed_path"] and not some["crypto"]
    assert set(strip["rails"]) == {"oil", "metals", "fx"}
    assert len(strip["crypto"]) == 3 and not strip["venues"]
    # the tab asks for exactly these reads, and its widget kinds are the ones the console draws
    widgets = json.loads((root / "dashboards" / "global.json").read_text())["widgets"]
    assert [w["kind"] for w in widgets] == ["ticker", "sessions", "railboard", "rates", "railstrip"]
    tickers = next(w for w in widgets if w["kind"] == "ticker")["tickers"]
    known = {q["symbol"] for rows in whole["rails"].values() for q in rows}
    assert set(tickers) <= known


def test_the_committed_house_files_match_a_fresh_generation() -> None:
    script = PACKS.parent.parent / "scripts" / "gen_sample_house.py"
    cmd = [sys.executable, str(script), "--check"]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    assert res.returncode == 0, res.stderr


def test_the_packs_house_tab_is_whole_and_asks_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    """The House tab over the invented town: every panel has something in it, and no request is made."""
    import httpx

    from harness.finance.config.settings import get_settings
    from harness.house import config, view

    def refuse(*a: object, **k: object) -> None:
        raise AssertionError("the sample House tab reached the network")

    monkeypatch.setenv("WEIGHTS_PACK", str(PACKS / "demo-investor"))
    monkeypatch.setenv("ALPACA_API_KEY_ID", "")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "")
    get_settings.cache_clear()
    for verb in ("get", "head", "post", "stream"):
        monkeypatch.setattr(httpx, verb, refuse)
    try:
        v = view.build(config.load(), today=dt.date(2026, 8, 24))
    finally:
        get_settings.cache_clear()
    assert len(v.zips) > 20 and {z.has_sales for z in v.zips} == {True, False}
    assert len(v.sales) > 400 and v.rate and len(v.payments) > 100 and len(v.market) == 4
    assert v.money is not None, v.money_status.error
    assert v.money.usable > 0
    assert len(v.listings) == 6 and any(r.similar_median for r in v.listings)
    assert any(r.was for r in v.listings)  # a price cut to show
    assert any(r.open_day and r.open_day > "2026-08-24" for r in v.listings)
    assert any(r.lot is None for r in v.listings)
    assert all(r.photo and (PACKS / "demo-investor" / r.photo).is_file() and not r.link for r in v.listings)


@pytest.mark.parametrize("pack", sorted(p.name for p in PACKS.iterdir() if (p / "pack.yaml").is_file()))
def test_a_packs_holdings_tab_is_whole_and_reads_no_ledger(
    pack: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harness import clock
    from harness.finance import ledger_log
    from harness.finance.config.settings import get_settings
    from harness.finance.reads import holdings_view_payload
    from harness.packs import pin_clock

    def not_this_machines(*args: object) -> None:
        raise AssertionError("a pack read the machine's own ledger")

    root = PACKS / pack
    monkeypatch.setenv("WEIGHTS_PACK", str(root))
    monkeypatch.setenv("ALPACA_API_KEY_ID", "")
    monkeypatch.setenv("ALPACA_API_SECRET_KEY", "")
    monkeypatch.setenv(clock.ENV, "")
    monkeypatch.setattr(ledger_log.Ledger, "for_portfolio", not_this_machines)
    pin_clock(root)
    get_settings.cache_clear()
    try:
        view = holdings_view_payload()
    finally:
        get_settings.cache_clear()
    assert not view["warnings"] and not view["risk_error"]
    assert all(lane["count"] for lane in view["lanes"] if lane["id"] != "decide")
    assert all(p["job"] and p["day_pct"] is not None and p["risk_pct"] is not None for p in view["positions"])
    assert any(p["added"] for p in view["positions"])
    assert view["fall"]["account_pct"] < 0 and view["moves"] and len(view["checks"]) >= 3
    for ref in [m["ref"] for m in view["moves"]] + [p["source"] for p in view["positions"] if p["source"]]:
        assert (root / ref).is_file(), ref
