"""Bundled sample packs load OOTB — the clone-and-run guarantee.

These pin the promise that a fresh clone runs on the bundled sample packs with no configuration: each
pack's manifest is well-formed, every lane it declares has a data dir, and each lane's primary read
loads its fictional data. A broken sample pack fails here rather than in front of a reviewer.
"""

from __future__ import annotations

import datetime as dt
import json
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
    # the Career ▸ Pool + Ladders tabs read a persisted survey, cached ladders, the
    # modifier catalogue and the overlay's comp anchor — regenerate with scripts/gen_demo_comp.py.
    # Every pack ladder is FICTION and says so (`source: sample-pack`): a levels.fyi-sourced ladder
    # inside a pack would be real data on a demo board.
    assert any((pack / "career" / "pool").glob("*.json")), (
        f"{pack.name}: no career/pool/*.json — the Pool tab would be honest-empty"
    )
    ladders = list((pack / "career" / "comp").glob("*.json"))
    assert ladders, f"{pack.name}: no career/comp/*.json — the Ladders tab would be honest-empty"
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
    assert [(w["kind"], w.get("view")) for w in dash["widgets"]] == [("projections", "Growth"),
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
