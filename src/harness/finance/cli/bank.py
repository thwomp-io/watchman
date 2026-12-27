"""`hn finance bank`: upkeep of the projections bank. `check` asks EDGAR which banked companies
have reported; `queue` lists the entries a report has overtaken, the ones to refresh next;
`propose` and `apply` replace an entry from a research file; `rule` and `sector` set those two facts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

import typer
from rich.table import Table

from harness import clock
from harness.errors import HarnessError
from harness.finance.cli.common import console, finance_service

if TYPE_CHECKING:
    from harness.finance.bank_edit import Proposal
    from harness.finance.projections import ProjectionParams

bank_app = typer.Typer(no_args_is_help=True, help="The projections bank: what needs a refresh.")


def _params() -> list[ProjectionParams]:
    import yaml

    from harness.finance.config.settings import get_settings
    from harness.finance.projections import ProjectionError, load_params

    path = get_settings().projections_path
    if path is None:
        raise HarnessError(
            "no projections bank found",
            hint="expected finance/reference/projection-params.yaml in the tracker corpus",
        )
    try:
        return load_params(path)
    except (OSError, ProjectionError, yaml.YAMLError) as e:
        raise HarnessError(f"projection registry unreadable ({path}): {e}") from e


def _held() -> list[str]:
    from harness.finance.bank import held_symbols

    try:
        return held_symbols(finance_service().reader.read_portfolio().holdings)
    except Exception:  # noqa: BLE001 — the queue lists without the held flag rather than fail
        return []


@bank_app.command("check")
def check(
    symbols: list[str] = typer.Argument(None, help="Only these symbols (default: the whole bank)"),
    force: bool = typer.Option(False, "--force", help="Look again even if looked at in the last few hours"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Ask EDGAR for each banked company's newest earnings release and store the answer.

    One request per name that is due (not looked at in the last four hours), paced. It also fetches
    a year of daily closes per name (at most once in twenty hours) for the true 52-week range, the
    bars-rule band and the split check. The standing pulse does the same on its own schedule, so
    this is for a first run, a name just added, or a look right now. The Projections tab,
    `projections` and `bank queue` read what is stored here."""
    from harness.finance.bank import check_bank, check_ranges

    params = _params()
    _, counts = check_bank(params, force=force, only=symbols or None)
    try:
        _, ranges = check_ranges(params, finance_service(), force=force, only=symbols or None)
    except Exception as e:  # noqa: BLE001 — no market-data key: the filings half still stands
        console.print(f"[yellow]52-week ranges not fetched: {e}[/yellow]")
        ranges = {"checked": 0, "failed": 0, "waiting": 0}
    if as_json:
        console.print_json(json.dumps({"filings": counts, "ranges": ranges}))
        return
    console.print(f"filings: checked {counts['checked']} name(s), {counts['failed']} failed")
    console.print(f"52-week ranges and splits: fetched {ranges['checked']} name(s), "
                  f"{ranges['failed']} with no bars")
    if counts["failed"] or ranges["failed"]:
        console.print("[yellow]  a failed name keeps its last answer and is asked again next time[/yellow]")


@bank_app.command("queue")
def queue(
    as_json: bool = typer.Option(False, "--json"),
    refresh: bool = typer.Option(False, "--refresh", help="Run `bank check` first"),
) -> None:
    """The refresh queue: entries whose company has reported since the entry's as_of, oldest filing first.

    Overtaken = an earnings release filed after as_of: an 8-K with item 2.02, or for a foreign
    filer a 6-K reporting on a fiscal quarter end. An entry re-anchored after the filing leaves the
    queue by itself. Entries that could not be checked are listed with the reason. Reads the
    stored lookups; no network without --refresh."""
    from harness.finance.bank import BankFilings, build_queue, check_bank

    params = _params()
    state = check_bank(params)[0] if refresh else BankFilings.load()
    out = build_queue(params, state, _held())
    if as_json:
        console.print_json(json.dumps(out))
        return
    sm = out["summary"]
    if not out["queue"]:
        console.print(f"[green]the queue is empty[/green] — {sm['banked']} banked, none overtaken")
    else:
        t = Table(title=f"REFRESH QUEUE · {sm['overtaken']} of {sm['banked']} overtaken "
                        f"({sm['held_overtaken']} held)")
        for col in ("", "Held", "Entry as of", "Filed", "Form"):
            t.add_column(col, no_wrap=True)
        for col in ("Accession", "Research"):  # the long ones wrap rather than truncate
            t.add_column(col, overflow="fold")
        for r in out["queue"]:
            t.add_row(r["symbol"], "H" if r["held"] else "", r["as_of"], r["filed"], r["form"],
                      r["accession"], r["research_dir"])
        console.print(t)
    if out["unchecked"]:
        console.print(f"[dim]  {sm['unchecked']} unchecked:[/dim]")
        for u in out["unchecked"]:
            console.print(f"[dim]    {u['symbol']}: {u['reason']}[/dim]")


# --- propose / apply --------------------------------------------------------------------------

_STASH = "bank-proposals.json"


def _stash_path() -> Path:
    from harness.bus.store import harness_state_dir

    return harness_state_dir() / _STASH


def _stash_load() -> dict[str, dict[str, str]]:
    try:
        data = json.loads(_stash_path().read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _stash_save(data: dict[str, dict[str, str]]) -> None:
    path = _stash_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=1))


def _checked(
    symbol: str, artifact: Path, ruling: str, basis_change: str,
) -> tuple[Proposal, ProjectionParams | None, Path]:
    """Read and check one proposal against the live bank. Returns (proposal, live entry, bank path)."""

    from harness.finance import bank_edit
    from harness.finance.bank import BankFilings, BankRanges
    from harness.finance.config.settings import get_settings

    settings = get_settings()
    path = settings.projections_path
    params = _params()
    assert path is not None  # _params raised otherwise
    sym = symbol.upper()
    if not artifact.is_file():
        raise HarnessError(f"no such file: {artifact}")
    try:
        prop = bank_edit.read_proposal(artifact.read_text(), sym, source=str(artifact))
    except bank_edit.ProposalError as e:
        raise HarnessError(f"{artifact.name}: {e}") from e
    live = next((p for p in params if p.symbol == sym), None)
    filed = BankFilings.load().names.get(sym)
    foreign = bool(filed and ((filed.results and filed.results.form == "6-K")
                              or "foreign filer" in filed.unchecked))
    rng = BankRanges.load().names.get(sym)
    bank_edit.check(
        prop, live, tracker=settings.tracker_path, today=clock.today(), foreign=foreign,
        price=rng.last_close if rng else None, ruling=ruling, basis_change=basis_change,
    )
    return prop, live, path


def _show(prop: Proposal, live: ProjectionParams | None) -> None:
    from harness.finance import bank_edit
    from harness.finance.bank import BankRanges

    if prop.params is not None:
        rows = bank_edit.diff(live, prop.params)
        what = "new entry" if live is None else "changes against the live entry"
        t = Table(title=f"{prop.symbol} · {what}")
        t.add_column("Field", no_wrap=True)
        t.add_column("Live", overflow="fold")
        t.add_column("Proposed", overflow="fold")
        for r in rows:
            t.add_row(r["field"], "—" if r["before"] is None else str(r["before"]),
                      "—" if r["after"] is None else str(r["after"]))
        if rows:
            console.print(t)
        else:
            console.print(f"{prop.symbol}: the proposal is identical to the live entry")
    rng = BankRanges.load().names.get(prop.symbol)
    if rng is not None and prop.params is not None and prop.params.fwd_eps > 0:
        eps, p = prop.params.fwd_eps, prop.params
        band = (f"{p.mult_low:g} / {p.mult_mid:g} / {p.mult_high:g}" if p.mult_low is not None
                else "computed (band_rule bars)")
        console.print(
            f"[dim]  52-week closes ${rng.low:,.2f} ({rng.low_date}) to ${rng.high:,.2f} ({rng.high_date}) = "
            f"{rng.low / eps:.1f}x to {rng.high / eps:.1f}x on the proposed fwd_eps; the proposed band is "
            f"{band}[/dim]", highlight=False)
    for pr in prop.problems:
        console.print(f"[red]✗ {pr.field}[/red]: {pr.message}", highlight=False)


_RULING = typer.Option("", "--ruling", help="The ruling that permits a changed screen_note (recorded)")
_BASIS = typer.Option("", "--basis-change", help="Why the EPS basis changes (recorded)")


@bank_app.command("propose")
def propose(
    symbol: str = typer.Argument(..., help="The banked symbol the proposal is for"),
    source: Path = typer.Option(..., "--from", help="The research file holding the proposed entry"),
    ruling: str = _RULING,
    basis_change: str = _BASIS,
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Check a proposed bank entry and show what it would change. Writes nothing to the bank.

    Reads the first fenced yaml block under a "Proposed bank entry" heading in the file. Checks:
    the registry's own validation (required fields, ascending bands); as_of not older than the live
    entry's; the provenance file exists; screen_note identical to the live entry's unless --ruling
    names the ruling; the EPS basis (GAAP or adjusted) unchanged unless --basis-change says why; the
    price over fwd_eps inside the band; and for a foreign filer a stated currency, with a rate, its
    source and its date (within a week of as_of) when that currency is not USD. Each failed check
    names its field and exits 1. A clean proposal is remembered for `bank apply SYM`."""
    import hashlib

    from harness.finance import bank_edit

    prop, live, _ = _checked(symbol, source, ruling, basis_change)
    if not prop.problems:
        stash = _stash_load()
        stash[prop.symbol] = {
            "artifact": str(source.resolve()), "ruling": ruling, "basis_change": basis_change,
            "sha256": hashlib.sha256(source.read_bytes()).hexdigest(),
        }
        _stash_save(stash)
    if as_json:
        console.print_json(json.dumps({
            "symbol": prop.symbol, "ok": not prop.problems, "new_name": live is None,
            "changes": bank_edit.diff(live, prop.params) if prop.params else [],
            "problems": [{"field": p.field, "message": p.message} for p in prop.problems],
        }, default=str))
    else:
        _show(prop, live)
        if not prop.problems:
            console.print(f"[green]✓ clean[/green] — `hn finance bank apply {prop.symbol}` writes it")
    if prop.problems:
        raise typer.Exit(1)


@bank_app.command("apply")
def apply(
    symbol: str = typer.Argument(..., help="The banked symbol to write"),
    source: Path = typer.Option(None, "--from", help="The research file (default: the one last proposed)"),
    ruling: str = _RULING,
    basis_change: str = _BASIS,
    dry_run: bool = typer.Option(False, "--dry-run", help="Check and show; write nothing"),
) -> None:
    """Write a checked proposal into the projections bank.

    Runs every `bank propose` check again against the bank as it is now, then replaces the symbol's
    block (a new name is appended), keeping the block's comment lines. The file is re-read through
    the registry's loader and the entry compared with the proposal; on any failure the original
    file is put back. The entry before and after is recorded in the ledger history
    (`hn finance ledger-log --kind bank_edits`). No git: commit the bank yourself."""
    import hashlib

    from harness.finance import bank_edit
    from harness.finance.config.settings import get_settings
    from harness.finance.ledger_log import BankEditRow, Ledger

    sym = symbol.upper()
    stash = _stash_load()
    if source is None:
        kept = stash.get(sym)
        if kept is None:
            raise HarnessError(f"nothing proposed for {sym}",
                               hint=f"hn finance bank propose {sym} --from <artifact.md>")
        source = Path(kept["artifact"])
        ruling, basis_change = ruling or kept.get("ruling", ""), basis_change or kept.get("basis_change", "")
        if not source.is_file() or hashlib.sha256(source.read_bytes()).hexdigest() != kept.get("sha256"):
            raise HarnessError(f"{source.name} changed since it was proposed",
                               hint=f"hn finance bank propose {sym} --from {source}")
    prop, live, path = _checked(sym, source, ruling, basis_change)
    _show(prop, live)
    if prop.problems:
        raise HarnessError(f"{sym}: {len(prop.problems)} problem(s); nothing was written")
    try:
        done = bank_edit.apply(path, prop, dry_run=dry_run)
    except bank_edit.ProposalError as e:
        raise HarnessError(str(e)) from e
    if dry_run:
        console.print(f"[dim]dry run: {len(done.changes)} field(s) would change; nothing was written[/dim]")
        return
    now = clock.now().astimezone()
    try:
        artifact = str(source.resolve().relative_to(get_settings().tracker_path.resolve()))
    except ValueError:
        artifact = str(source)
    moved = ", ".join(f"{c['field']} {c['before']} → {c['after']}" for c in done.changes
                      if c["field"] not in ("notes", "eps_basis", "provenance"))
    text = (f"{sym} bank entry {'added' if done.new_name else 're-anchored'} from {artifact}"
            + (f": {moved}" if moved else ""))
    reason = "; ".join(x for x in (ruling and f"ruling: {ruling}",
                                   basis_change and f"basis change: {basis_change}") if x)
    Ledger.for_portfolio(get_settings().portfolio_path).add(BankEditRow(
        ts=now.isoformat(timespec="minutes"), date=now.date().isoformat(), text=text, symbol=sym,
        artifact=artifact, ruling=reason, before=done.before or {}, after=done.after,
    ))
    stash.pop(sym, None)
    _stash_save(stash)
    console.print(f"[green]✓ wrote {sym}[/green] to {path} ({len(done.changes)} field(s), "
                  f"{len(done.kept_comments)} comment line(s) kept) — uncommitted")


def _record(symbol: str, text: str, ruling: str, before: dict[str, Any], after: dict[str, Any]) -> None:
    from harness.finance.config.settings import get_settings
    from harness.finance.ledger_log import BankEditRow, Ledger

    now = clock.now().astimezone()
    Ledger.for_portfolio(get_settings().portfolio_path).add(BankEditRow(
        ts=now.isoformat(timespec="minutes"), date=now.date().isoformat(), text=text, symbol=symbol,
        ruling=ruling, before=before, after=after,
    ))


def _set(symbols: list[str], name: str, value: Any, *, dry_run: bool, ruling: str = "") -> None:
    from harness.finance import bank_edit
    from harness.finance.config.settings import get_settings

    _params()  # a missing or unreadable bank says so in one way
    path = get_settings().projections_path
    assert path is not None
    try:
        edits = bank_edit.set_field(path, symbols, name, value, dry_run=dry_run)
    except bank_edit.ProposalError as e:
        raise HarnessError(str(e)) from e
    for edit in edits:
        said = f"{edit.symbol}: {name} {edit.before[name] or 'none'} → {edit.after[name] or 'none'}"
        console.print(said, highlight=False, markup=False)
        if not dry_run:
            _record(edit.symbol, said, ruling, edit.before, edit.after)
    if dry_run:
        console.print(f"[dim]dry run: {len(edits)} entr{'y' if len(edits) == 1 else 'ies'} would change; "
                      "nothing was written[/dim]")
    else:
        console.print(f"[green]✓ {len(edits)} changed[/green] in {path}"
                      + (" — uncommitted" if edits else ""))


@bank_app.command("rule")
def rule(
    symbol: str = typer.Argument(..., help="The banked symbol the ruling is about"),
    kind: str = typer.Argument(None, help="declined | no-new-money | waiting"),
    quote: str = typer.Option("", "--quote", help="The owner's words, short"),
    source: str = typer.Option("", "--source", help="Where the ruling is recorded (a path in the corpus)"),
    date: str = typer.Option("", "--date", help="When it was made, YYYY-MM-DD (default: today)"),
    clear: bool = typer.Option(False, "--clear", help="Take the ruling off"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show the change; write nothing"),
) -> None:
    """Record the owner's ruling on a banked name, or take it off (--clear).

    declined: the tile leaves the targets for its own greyed group and the rarity counts.
    no-new-money and waiting: the tile stays where it is, with a chip. This is not the values screen
    (`screen_note`), which a proposal carries. A refresh keeps the ruling. The change is recorded in
    the ledger history. No git: commit the bank yourself."""
    from harness.finance.projections import ProjectionError, parse_ruling

    if clear == bool(kind):
        raise HarnessError("give a kind (declined | no-new-money | waiting), or --clear")
    if clear:
        _set([symbol], "ruling", None, dry_run=dry_run, ruling="cleared")
        return
    try:
        ruling = parse_ruling({"kind": kind, "date": date or clock.today().isoformat(), "quote": quote,
                               "source": source}, symbol.upper())
    except ProjectionError as e:
        raise HarnessError(str(e)) from e
    _set([symbol], "ruling", ruling.to_dict(), dry_run=dry_run, ruling=quote)


@bank_app.command("sector")
def sector(
    name: str = typer.Argument(..., help="The sector, as the tab should show it, e.g. Utilities"),
    symbols: list[str] = typer.Argument(..., help="The banked symbols in it"),
    dry_run: bool = typer.Option(False, "--dry-run", help="Show the change; write nothing"),
) -> None:
    """Put banked names in a sector, which the Projections tab can group by.

    A refresh keeps the sector. The change is recorded in the ledger history. No git: commit the bank
    yourself."""
    from harness.finance.projections import ProjectionError, parse_sector

    try:
        text = parse_sector(name)
    except ProjectionError as e:
        raise HarnessError(str(e)) from e
    _set(symbols, "sector", text, dry_run=dry_run)
