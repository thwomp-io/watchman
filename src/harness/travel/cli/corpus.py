"""Corpus-facing verbs: the parsed preferences digest, and D3 diagrams rendered into the vault."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import typer
from rich.table import Table

from harness import clock
from harness.errors import HarnessError, UsageError
from harness.travel.cli.common import console, travel_service
from harness.travel.config.settings import get_settings
from harness.travel.models import CityEvents
from harness.travel.viz import (
    VizError,
    embed_markdown,
    events_to_timeline,
    reference_to_calendar,
    render_diagram,
    render_map_annotate,
    weather_to_strip,
)


def prefs() -> None:
    """Print the parsed preferences digest (sanity-check the corpus read)."""
    d = travel_service("serpapi").read_preferences()
    console.print("[bold]Travel preferences digest[/bold]")
    console.print(f"  Avoided airlines : {', '.join(d.avoid_airline_names) or '(none found)'}")
    console.print(f"  Lodging bar      : {d.lodging_bar}")
    console.print(f"  Home airport pref: {d.home_airport_preferred}")


def viz(
    diagram: str = typer.Argument(..., help="Diagram type (timeline)"),
    dest: str = typer.Option(
        ...,
        "--dest",
        help="Vault path under travel/ — SVG written to {dest}/visuals/ "
        "(e.g. 'trips/2027-01-sample-trip' or 'viz-demo')",
    ),
    data_file: str | None = typer.Option(
        None, "--data", help="Render pre-built JSON directly (skips the events builder)"
    ),
    city: str | None = typer.Option(None, "--city", help="Events-timeline city (with --from/--to)"),
    trip: str | None = typer.Option(None, "--trip", help="Trip slug (for `map`: geocode its candidates)"),
    frm: str | None = typer.Option(None, "--from", help="YYYY-MM-DD"),
    to: str | None = typer.Option(None, "--to", help="YYYY-MM-DD"),
    category: str | None = typer.Option(
        None, "--category", help="Filter the events timeline: Sports / Music / 'Arts & Theatre'"
    ),
    name: str = typer.Option("timeline", "--name", help="Output file stem"),
    title: str | None = typer.Option(None, "--title"),
    subtitle: str | None = typer.Option(None, "--subtitle"),
    grid: bool = typer.Option(
        False, "--grid", help="map-annotate: overlay a 0.1 coordinate grid (read off pin fractions)"
    ),
    theme: str = typer.Option(
        "light", "--theme", help="Render theme: light (default) | instrument (the bus-app console palette)"
    ),
) -> None:
    """Render a D3 diagram into the corpus ({dest}/visuals/{name}.svg) + print the Obsidian embed.

    Data source: --data <json> (arbitrary, e.g. a built schedule); OR --city + --from/--to (a live
    events timeline, or weather-strip when diagram=weather-strip); OR --trip (for diagram=map:
    geocode the trip's candidates + arc from home).

    map-annotate: pass --data <spec.json> with an `image` (path under the tracker corpus) + fractional
    `pins`/`route`/`notes`. Render once with --grid to read off coordinates, then drop it for the final."""
    if data_file:
        data = json.loads(Path(data_file).read_text())
    elif trip and diagram == "map":
        try:
            data = travel_service("serpapi").map_data_for_trip(trip)
        except (FileNotFoundError, KeyError, ValueError) as e:
            raise HarnessError(f"could not build map for trip {trip!r}: {e}") from e
    elif diagram == "calendar" and frm and to:
        s, e_ = date.fromisoformat(frm), date.fromisoformat(to)
        ref = travel_service("serpapi").scan_reference(s, e_)
        data = reference_to_calendar(
            ref, start=s, end=e_,
            title=title or f"Travel calendar ({frm} → {to})",
            subtitle=subtitle or "long-weekends · centerpiece games · key dates — from the reference almanac",
        )
    elif city and frm and to and diagram == "weather-strip":
        fc = travel_service("serpapi").get_weather(city, date.fromisoformat(frm), date.fromisoformat(to))
        data = weather_to_strip(
            fc,
            title=title or f"{city} — weather ({frm} → {to})",
            subtitle=subtitle or "live forecast · °F hi/lo + precip chance",
        )
    elif city and frm and to:
        scans = travel_service("serpapi").scan_events(
            [city], date.fromisoformat(frm), date.fromisoformat(to), classification=category
        )
        ce = scans[0] if scans else CityEvents(city=city)
        data = events_to_timeline(
            ce,
            start=frm,
            end=to,
            title=title or f"{city} — what's on ({frm} → {to})",
            subtitle=subtitle,
        )
    else:
        raise UsageError("provide --data <json>, OR --city with --from/--to, OR --trip (for diagram=map)")

    out = get_settings().travel_corpus_path / dest / "visuals" / f"{name}.svg"
    try:
        if diagram == "map-annotate":
            # image paths in the spec resolve against the tracker corpus root (e.g. screenshots/…)
            written = render_map_annotate(
                data, out, image_base=get_settings().tracker_path, grid=grid
            )
        else:
            written = render_diagram(diagram, data, out, theme=theme)
    except VizError as e:
        raise HarnessError(str(e)) from e

    console.print(f"[green]✓[/green] wrote {written}")
    console.print("\n[bold]Obsidian embed[/bold] (paste into the doc):")
    console.print(embed_markdown(written), markup=False)  # markup=False: keep the [[...]] literal


def mcp() -> None:
    """Launch the MCP server (stdio)."""
    from harness.travel.mcp_server import main as mcp_main

    mcp_main()


def destinations(
    as_json: bool = typer.Option(False, "--json", help="The picker contract: every destination as an entry"),
) -> None:
    """Every destination in the corpus with what is on file for it: flight and lodging reports, food
    banks, the home-airport flag, best months, and the cheapest upcoming economy fare with its age.
    Read from the vault and the weights file; nothing is fetched."""
    from harness.travel import destinations as dest
    from harness.travel.ranking.weights import load_weights

    settings = get_settings()
    out = dest.index(settings.travel_corpus_path, settings.tracker_path, load_weights())
    if as_json:
        console.print_json(dest.DestinationIndex.model_validate(out).model_dump_json())
        return
    table = Table(pad_edge=False)
    for col in ("Destination", "Group", "Air", "Flights", "Lodging", "Food", "Cheapest economy"):
        table.add_column(col, no_wrap=True)
    for e in out["entries"]:
        c = e["cheapest"]
        fare = "—" if not c else f"${c['price']} {c['origin']} {c['depart']} ({c['age_days']}d old)"
        air = (e["airport"] + (" ✈ home" if e["home_direct"] else "")) or "—"
        counts = e["counts"]
        group = " / ".join(x for x in (e["region"], e["archetype"]) if x)
        have = [str(counts[k] or "—") for k in ("flights", "lodging", "food")]
        table.add_row(e["name"], group, air, *have, fare)
    console.print(table)
    console.print(f"[dim]{len(out['entries'])} destinations · prices are snapshots from dated reports[/dim]")


def destination(
    slug: str = typer.Argument("auto", help="A destination's slug (auto = the first of `destinations`)"),
    as_json: bool = typer.Option(False, "--json", help="The dossier contract"),
) -> None:
    """One destination's dossier: what the page says (trip shape, season, screens, lodging anchors) and
    everything researched for it: fares by travel window per origin (economy, nonstop economy, first),
    lodging by window with each property's nightly price and band, and its food banks. Every price
    carries the date it was researched and its age. Nothing is fetched."""
    from harness.travel import destinations as dest
    from harness.travel.ranking.weights import load_weights

    settings = get_settings()
    weights = load_weights()
    if slug == "auto":
        slug = dest.index(settings.travel_corpus_path, settings.tracker_path, weights)["default"] or ""
    out = dest.dossier(slug, settings.travel_corpus_path, settings.tracker_path, weights)
    if out is None:
        if as_json:
            console.print_json(json.dumps({"available": False, "reason": f"no destination named {slug!r}"}))
            return
        raise HarnessError(f"no destination named {slug!r}", hint="hn travel destinations lists them")
    if as_json:
        console.print_json(dest.DestinationDossier.model_validate(out).model_dump_json(by_alias=True))
        return
    console.print(f"\n[bold]{out['name']}[/bold]  [dim]{out['doc']}[/dim]")
    if out["trip_shape"]:
        console.print(out["trip_shape"])
    for w in out["fares"]:
        cells = [
            f"{o['origin']} ${o['economy']}" + (" nonstop" if o["economy_nonstop"] == o["economy"] else "")
            for o in w["origins"] if o["economy"] is not None
        ]
        mark = " (past)" if w["past"] else ""
        fares = " · ".join(cells) or "no fare returned"
        console.print(f"  ✈ {w['depart']} → {w['return'] or '—'}{mark}: {fares}"
                      f"  [dim]researched {w['researched']}, {w['age_days']}d ago[/dim]", highlight=False)
    for w in out["lodging"]:
        priced = [p for p in w["hotels"] if p["price_per_night"] is not None]
        lo = "no prices"
        if priced:
            lo = f"${priced[0]['price_per_night']}–${priced[-1]['price_per_night']}/night"
        console.print(f"  🛏 {w['check_in']} → {w['check_out']}: {len(w['hotels'])} properties, {lo}"
                      f"  [dim]researched {w['researched']}, {w['age_days']}d ago[/dim]", highlight=False)
    for f in out["food"]:
        console.print(f"  🍽 food bank {f['researched']}: {len(f['rows'])} places", highlight=False)


def sidecars(
    write: bool = typer.Option(False, "--write", help="Write them (default: list what would be written)"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Give every flights and lodging report its JSON sidecar. Reports written since sidecars exist
    already have one; this reads the older pages back from their own tables. A page that cannot be
    read is listed, never guessed at."""
    from harness.travel import reports

    out = reports.backfill(get_settings().travel_corpus_path, write=write)
    if as_json:
        console.print_json(json.dumps(out))
        return
    verb = "wrote" if write else "would write"
    console.print(f"{verb} {len(out['made'])} sidecar(s); {out['already']} report(s) already had one")
    for rel in out["unreadable"]:
        console.print(f"[yellow]  could not read {rel}[/yellow]")
    if out["made"] and not write:
        console.print("[dim]  --write to write them[/dim]")


def fares(
    as_json: bool = typer.Option(False, "--json", help="The fare matrix contract"),
) -> None:
    """The fare matrix: every researched route against every upcoming travel window, from the flights
    reports on file. A cell is the cheapest nonstop economy round trip (or the cheapest with stops when
    no nonstop was returned), with first class where it was pulled and the snapshot's age. Routes from
    the home airport lead. Nothing is fetched; an empty cell means no report for that window."""
    from harness.travel import destinations as dest
    from harness.travel.ranking.weights import load_weights

    settings = get_settings()
    out = dest.fare_matrix(settings.travel_corpus_path, settings.tracker_path, load_weights())
    if as_json:
        console.print_json(dest.FareMatrix.model_validate(out).model_dump_json(by_alias=True))
        return
    table = Table(pad_edge=False)
    table.add_column("Route", no_wrap=True)
    for w in out["windows"]:
        table.add_column(w["label"], justify="right", no_wrap=True)
    for r in out["rows"]:
        cells = []
        for w in out["windows"]:
            c = r["cells"].get(w["key"])
            if c is None:
                cells.append("—")
                continue
            text = f"${c['price']}" + ("" if c["nonstop"] else " 1-stop")
            cells.append(f"[bold]{text}[/bold]" if c["price"] == r["low"] else text)
        table.add_row(f"{r['origin']}→{r['dest_iata']} {' / '.join(r['names'])}", *cells)
    console.print(table)
    console.print("[dim]cheapest nonstop economy round trip per person; bold = the route's lowest; "
                  "snapshots, see each report for its date[/dim]")


def landscape(
    as_json: bool = typer.Option(False, "--json", help="The characteristics matrix (the `matrix` viz shape)"),
) -> None:
    """The destination landscape: every destination page as a row of the characteristics matrix, scored
    from the page's `characteristics` frontmatter or the hand-scored matrix file, else listed unscored.
    Reach carries the home-airport nonstop flag and the cheapest fare on file. Nothing is fetched."""
    from harness.travel.landscape import landscape as build
    from harness.travel.ranking.weights import load_weights

    settings = get_settings()
    out = build(settings.travel_corpus_path, settings.tracker_path, load_weights())
    if as_json:
        console.print_json(json.dumps(out))
        return
    console.print(f"[bold]{out['title']}[/bold]  [dim]{out['subtitle']}[/dim]")
    for r in out["rows"]:
        if r["unscored"]:
            console.print(f"  [yellow]unscored[/yellow]  {r['label']}  [dim]{r['group']}[/dim]")


def seasonal(
    days: int = typer.Option(90, "--days", help="How far ahead to list"),
    check: bool = typer.Option(False, "--check", help="List the file's problems; exit 1 if there are any"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Seasonal and free events from `reference/seasonal.json` (the ones no ticketing site lists): each
    shown day in the next `--days`, home ones and destination ones. A run of days shows on its opening
    day and each Saturday; a recurring event with last year's dates is carried over and marked to verify.
    The calendars and the destination dossiers read the same file."""
    from datetime import timedelta

    from harness.travel.seasonal import for_window, read_seasonal

    settings = get_settings()
    events, problems = read_seasonal(settings.travel_corpus_path)
    if check:
        for p in problems:
            console.print(f"[yellow]•[/yellow] {p}")
        console.print(f"{len(events)} events, {len(problems)} problems")
        if problems:
            raise typer.Exit(1)
        return
    today = clock.today()
    shown = for_window(events, today, today + timedelta(days=days))
    if as_json:
        console.print_json(json.dumps([d.model_dump(mode="json") for d in shown]))
        return
    for d in shown:
        where = "home" if d.event.home else (d.event.destination or "")
        flag = f"  [yellow]{d.verify}[/yellow]" if d.verify else ""
        console.print(f"  {d.date}  {d.label}  [dim]{d.event.place} · {where} · {d.event.cost}[/dim]{flag}")
    if not shown:
        console.print("[dim]nothing seasonal on file for the window[/dim]")
