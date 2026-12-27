"""`hn house`: home values, the mortgage rate, what sold and what it would cost, for one search area.

`view` is the House tab's feed and reads only what is stored; `refresh` is the one command that
downloads. The other reading verbs print one part of the view each."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import typer
from rich.table import Table

from harness._cli import ReportingGroup
from harness.console_out import VerbConsole
from harness.errors import HarnessError
from harness.house import config, store
from harness.jobs import Job

app = typer.Typer(cls=ReportingGroup, no_args_is_help=True,
                  help="What a home costs, where values are moving, and what sold in your area.")
console = VerbConsole()
JOB = Job(id="house.refresh", lane="house", label="House data", log="house-refresh.log")

_JSON = typer.Option(False, "--json", help="Emit the part as JSON")


def _view() -> Any:
    from harness.house import view

    return view.build(config.load())


def _emit(data: Any) -> None:
    # not print_json: this is half a megabyte, and re-indenting it takes longer than building it
    sys.stdout.write(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n")


def _said(status: Any) -> str:
    bits = [f"fetched {status.fetched}" if status.fetched else ""]
    if status.error:
        bits.append(f"[red]{status.error}[/red]")
    return " · ".join(b for b in bits if b) or "not fetched yet (`hn house refresh`)"


@app.command("view")
def view_cmd(as_json: bool = typer.Option(False, "--json", help="Emit the House tab's contract")) -> None:
    """Everything the House tab shows: values by zip, the market, the rate, sales, listings and money.

    Reads what `hn house refresh` stored, the ledger, and the settings; it downloads nothing. Each part
    carries its own status, so one that failed shows its last good figures and the reason."""
    from harness.house.view import HouseView

    try:
        v = _view()
    except HarnessError as e:
        if not as_json:
            raise
        v = HouseView(available=False, reason=str(e), hint=e.hint or "")  # the tab says why and stays up
    if as_json:
        _emit(v.model_dump(mode="json"))
        return
    for name, status, line in (
        ("Values", v.values_status, f"{len(v.zips)} zips, {v.values_month}"),
        ("Rate", v.rate_status, f"{v.rate}% on {v.rate_date}" if v.rate else ""),
        ("Sales", v.sales_status,
         f"{len(v.sales)} since {v.sales_since} ({', '.join(v.sales_counties) or 'none'})"),
        ("Money", v.money_status, f"${v.money.usable:,} usable" if v.money else ""),
        ("Listings", v.listings_status, f"{len(v.listings)} homes"),
    ):
        console.print(f"[bold]{name}[/bold]: {line} [dim]{_said(status)}[/dim]")


@app.command("values")
def values(as_json: bool = _JSON) -> None:
    """The typical single-family home's value by zip and its change over a year, and the metro's market."""
    v = _view()
    if as_json:
        _emit({"status": v.values_status.model_dump(), "month": v.values_month,
               "zips": [z.model_dump(exclude={"geometry"}) for z in v.zips],
               "market": [m.model_dump() for m in v.market]})
        return
    t = Table(title=f"Typical home value, {v.values_month}")
    for c in ("Zip", "City", "Value", "In a year"):
        t.add_column(c, justify="right" if c in ("Value", "In a year") else "left")
    for z in sorted(v.zips, key=lambda z: z.value):
        t.add_row(z.zip, z.city, f"${z.value:,}", "—" if z.year_change is None else f"{z.year_change:+.1%}")
    console.print(t)
    for m in v.market:
        shown = f"{m.months[-1][1]:,.0f}" if m.format == "count" else f"{m.months[-1][1]:.1%}"
        console.print(f"{m.label}: {shown} ({m.months[-1][0]})")
    console.print(f"[dim]{_said(v.values_status)} · Zillow[/dim]")


@app.command("rate")
def rate(as_json: bool = _JSON) -> None:
    """The average 30-year fixed mortgage rate, and the payment it has meant on the area's typical home."""
    v = _view()
    if as_json:
        _emit({"status": v.rate_status.model_dump(), "rate": v.rate, "date": v.rate_date,
               "payments": [p.model_dump() for p in v.payments]})
        return
    console.print(f"{v.rate}% ({v.rate_date}, Freddie Mac)" if v.rate else "no rate stored")
    if v.payments:
        p = v.payments[-1]
        console.print(f"typical home ${p.value:,}: ${p.payment:,} a month, 20% down ({p.month})")
    console.print(f"[dim]{_said(v.rate_status)}[/dim]")


@app.command("sales")
def sales(
    max_price: float = typer.Option(None, "--max-price", help="Only sales at or under this"),
    min_sqft: int = typer.Option(0, "--min-sqft", help="Only houses at least this big"),
    min_lot: int = typer.Option(0, "--min-lot", help="Only lots at least this big, in square feet"),
    zip_code: str = typer.Option("", "--zip", help="Only this zip"),
    limit: int = typer.Option(20, "--limit", help="How many to print (JSON carries every match)"),
    as_json: bool = _JSON,
) -> None:
    """Single houses that sold in the area over the past year, newest first.

    Plain market sales only: one house with one unit, on a warranty deed, with no warning code from the
    county. The county's buyer and seller names are never read."""
    from statistics import median

    v = _view()
    rows = [dict(zip(v.sale_columns, r, strict=True)) for r in v.sales]
    rows = [r for r in rows if r["sqft"] >= min_sqft and r["lot"] >= min_lot
            and (max_price is None or r["price"] <= max_price) and (not zip_code or r["zip"] == zip_code)]
    if as_json:
        _emit({"status": v.sales_status.model_dump(), "counties": v.sales_counties, "since": v.sales_since,
               "sales": rows})
        return
    t = Table(title=f"{len(rows):,} sales since {v.sales_since}"
              + (f", median ${median(r['price'] for r in rows):,.0f}" if rows else ""))
    for c in ("Sold", "Address", "Zip", "Price", "House", "Lot"):
        t.add_column(c, justify="right" if c in ("Price", "House", "Lot") else "left")
    for r in rows[:limit]:
        t.add_row(r["date"], r["address"], r["zip"], f"${r['price']:,}", f"{r['sqft']:,}", f"{r['lot']:,}")
    console.print(t)
    missing = sorted({z.county for z in v.zips if not z.has_sales})
    if missing:
        console.print(f"[yellow]no sales source for {', '.join(missing)}[/yellow]")
    console.print(f"[dim]{_said(v.sales_status)}[/dim]")


@app.command("area")
def area(as_json: bool = _JSON) -> None:
    """The search area: its loop, and the zip shapes inside it."""
    v = _view()
    if as_json:
        _emit({"loop": v.loop, "note": v.loop_note,
               "zips": [z.model_dump(include={"zip", "city", "county", "geometry"}) for z in v.zips]})
        return
    console.print(f"{v.loop_note}: {len(v.zips)} zips")
    console.print(", ".join(f"{z.zip} {z.city}" for z in v.zips))


@app.command("money")
def money(as_json: bool = _JSON) -> None:
    """What could go toward a home: the accounts the settings name, less the reserves they hold back."""
    v = _view()
    if as_json:
        _emit({"status": v.money_status.model_dump(), "money": v.money.model_dump() if v.money else None})
        return
    if v.money is None:
        raise HarnessError(v.money_status.error, hint=config.HINT)
    m = v.money
    console.print(f"${m.usable:,} usable: ${m.free:,} cash and ${m.invested:,} invested")
    for label, amount in m.reserves:
        console.print(f"[dim]held back: ${amount:,} {label}[/dim]")
    console.print(f"[dim]priced at: {m.price_basis}[/dim]")


@app.command("listings")
def listings(as_json: bool = _JSON) -> None:
    """The homes for sale you have been sent, each beside the sales most like it."""
    v = _view()
    if as_json:
        _emit({"status": v.listings_status.model_dump(), "listings": [r.model_dump() for r in v.listings]})
        return
    if not v.listings_status.ok:
        raise HarnessError(v.listings_status.error)
    t = Table(title=f"{len(v.listings)} homes")
    for c in ("Home", "Asking", "House", "Lot", "First seen", "Similar sales"):
        t.add_column(c, justify="right" if c in ("Asking", "House", "Lot") else "left")
    for r in v.listings:
        like = (f"{r.similar} sales, median ${r.similar_median:,}" if r.similar_median
                else "too few to compare" if r.has_sales else "no sales source")
        t.add_row(f"{r.address}, {r.city} {r.zip}", f"${r.price:,}", f"{r.sqft:,}",
                  f"{r.lot:,}" if r.lot else "—",
                  r.first_seen, like)
    console.print(t)


@app.command("add-listings")
def add_listings(
    file: Path = typer.Argument(..., help="One Redfin alert, saved whole (.eml), or its HTML; - reads stdin"),
    day: str = typer.Option("", "--date", help="The day it was sent, YYYY-MM-DD (default: the email's date)"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Read it and show the homes; keep nothing"),
) -> None:
    """Read the homes out of a listing email and add them to your listings history.

    A home is kept once per address, with the day it was first seen and every price since. An email this
    cannot read in full (a home with no address, price or size, or fewer homes than it says) is refused
    whole. Each home's photo is fetched once and kept beside the history; the email's own link to the listing
    is kept in the state directory, never in the corpus. Fields are read by their shape; nothing written in
    the email is followed. No git: commit the file yourself."""
    from datetime import date

    from harness.house import alerts
    from harness.house import listings as ls
    from harness.house.view import listings_path

    if store.in_pack():
        raise HarnessError("a sample pack's listings are not written")
    try:
        when = date.fromisoformat(day).isoformat() if day else ""
        raw = sys.stdin.buffer.read() if str(file) == "-" else file.read_bytes()
    except ValueError as e:
        raise HarnessError(f"--date must look like 2026-01-05 ({e})") from e
    except OSError as e:
        raise HarnessError(f"cannot read {file}: {e.strerror}") from e
    path = listings_path(config.load())
    if dry_run:
        html, subject, sent = alerts.read_email(raw)
        homes = ls.parse_alert(html, subject, when or sent)
        _, added, changed = ls.merge(ls.read(path), homes)
        got = alerts.Taken(homes=homes, added=added, changed=changed)
    else:
        got = alerts.take(raw, path, day=when)
    for r in got.homes:
        lot = f" on {r.lot:,}" if r.lot else ""
        console.print(f"{r.address}, {r.city} {r.zip}: ${r.price:,}, {r.sqft:,} sq ft{lot}",
                      highlight=False, markup=False)
    counts = f"{got.added} new, {got.changed} price change(s)"
    if dry_run:
        console.print(f"[dim]dry run: {counts}; nothing was kept[/dim]")
        return
    console.print(f"[green]✓ {counts}, {got.photos} photo(s)[/green] in {path} — uncommitted")
    if got.note:
        console.print(f"[yellow]{got.note}[/yellow]", highlight=False)


@app.command("refresh")
def refresh(
    only: list[str] = typer.Option(None, "--only", help="One part (area, values, rate, sales); repeatable"),
    force: bool = typer.Option(False, "--force", help="Fetch even what is not due"),
    scheduled: bool = typer.Option(False, "--scheduled", help="A timer's run: log it, report a failure"),
) -> None:
    """Fetch the parts that are due and store them. The only command here that downloads.

    Due: the mortgage rate and the date of the county's sales files daily, home values weekly, the zip
    shapes when the area changes. The county files are about 205 MB and are fetched only when they have been
    replaced; the copy is deleted once read. A part that fails keeps its last good figures and exits 1."""
    from harness.jobs import log_line, unattended

    names = tuple(only) if only else store.PARTS
    if bad := [n for n in names if n not in store.PARTS]:
        raise HarnessError(f"no part named {', '.join(bad)}", hint=" | ".join(store.PARTS))

    def run() -> None:
        did = store.refresh(config.load(), names, force=force)
        text = ", ".join(f"{k} {v}" for k, v in did.items())
        console.print(text, highlight=False, markup=False)
        if scheduled:
            log_line(JOB, text)
        if any(v.startswith("failed") for v in did.values()):
            raise HarnessError("some house data could not be fetched", hint="the last good figures stay up")

    if not scheduled:
        run()
        return
    with unattended(JOB, report=True):
        run()
