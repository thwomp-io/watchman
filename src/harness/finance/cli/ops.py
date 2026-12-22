"""Standing-agent and surface verbs of `hn finance`: pulse (+ its bus publish), watch, the resting
orders, the gates board, the trap map, viz, the MCP server.

Commands are registered on the `finance` app in `harness.finance.cli` (that file fixes the
order `hn finance --help` lists them in)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

import typer
from rich.markup import escape
from rich.table import Table

from harness import clock
from harness.errors import HarnessError
from harness.finance.cli.common import console, finance_service, money_short, signed
from harness.finance.config.settings import get_settings
from harness.finance.watch import Section
from harness.jobs import Job, log_line, publish_note, unattended
from harness.viz import KNOWN_TYPES, VizError, render_diagram

if TYPE_CHECKING:
    from harness.finance.pulse import OpenOrderStatus, PulseReport


PULSE_JOB = Job(id="finance.pulse", lane="finance", label="Market pulse", log="pulse.log")


def _publish_to_bus(rep: PulseReport) -> str:
    """Publish pulse flags to the harness bus — the durable human-event layer the
    tray app delivers from. Returns a 'N published, M dup' note for the run log: the forensic
    proof events reached the bus (next time delivery is questioned, the audit answers).

    Publishes BOTH the act/watch flags AND the info-severity single-name catalyst wire — the
    latter feeds the Inbox WIRE band, so it must publish even on a flag-quiet run
    (fresh catalysts exist without a threshold flag). Never kills the standing run — a bus failure
    degrades to an ERROR note in the log (graceful-degradation rule; one dead layer is a note)."""
    _news = rep.digest.fresh_news if rep.digest else []
    catalysts = [it for it in _news if it.symbol and it.source != "sec.gov"]
    filtered = list(rep.digest.filtered_news) if rep.digest else []
    if rep.quiet and not catalysts and not filtered and not rep.notices:
        return ""
    link_note = ""
    if catalysts:
        # Google News links → the publisher's article (cached, capped). Only catalysts NEW to the
        # bus spend the cap — the watch re-hands many already-published ones, which the bus dedupes
        # anyway; the junk is never resolved.
        try:
            from harness.bus.service import BusService
            from harness.finance.catalysts import resolve_links
            from harness.finance.events import catalyst_key

            bus = BusService()
            try:
                known = bus.existing_keys([catalyst_key(it) for it in catalysts])
            finally:
                bus.close()
            fresh = [it for it in catalysts if catalyst_key(it) not in known]
            done, link_note = resolve_links(fresh)
            by_id = {id(a): b for a, b in zip(fresh, done, strict=True)}
            catalysts = [by_id.get(id(it), it) for it in catalysts]
        except Exception as e:  # noqa: BLE001 — resolution is a nicety; publishing must go on
            link_note = f"links ERROR: {e}"
    try:
        from harness.finance.events import events_from_catalysts, events_from_pulse
        from harness.finance.research import resolve_research_dir

        # symbol → vault-relative research dir, existence-checked (no dead deep-links). The Inbox
        # renders payload.ref as a "go to →" jump to the stock's newest report.
        tracker = get_settings().tracker_path
        ref_dirs: dict[str, str] = {}
        flagged = {f.symbol for f in [*rep.flags, *rep.notices]}
        for sym in flagged | {it.symbol for it in catalysts}:
            d = resolve_research_dir(sym, tracker, set())
            if d.is_dir():
                ref_dirs[sym] = str(d.relative_to(tracker))

        drafts = events_from_pulse(rep, ref_dirs) + events_from_catalysts(catalysts + filtered, ref_dirs)
    except Exception as e:  # noqa: BLE001 — standing loop must survive a failure to build the events
        return f"bus ERROR: {e}"
    note = publish_note(drafts)
    if not note.startswith("bus ERROR"):
        note += f" ({len(catalysts)} catalyst, {len(filtered)} filtered)"
    return f"{note} · {link_note}" if link_note else note


def _pulse_notify(rep: PulseReport, bus_note: str = "") -> None:
    """Standing-agent side effects: run-log always; osascript notification on NEW
    flags only.

    ⚠️ DEPRECATED TRANSPORT: the osascript banner is transient + posts under an
    unauthorized identity, and pulse-flags.json duplicates dedup the bus now owns — both retire
    once the console is the verified human transport. Until then this stays as the
    fallback so delivery never regresses below today's (imperfect) baseline."""
    import json
    import subprocess

    from harness.bus.store import harness_state_dir

    state_dir = harness_state_dir()  # HARNESS_STATE_DIR-sealed (a sandbox pulse never writes the real log)
    state_dir.mkdir(parents=True, exist_ok=True)
    flag_state = state_dir / "pulse-flags.json"

    today = clock.today().isoformat()
    seen: dict[str, list[str]] = {}
    if flag_state.exists():
        try:
            seen = json.loads(flag_state.read_text())
        except json.JSONDecodeError:
            seen = {}
    seen_today = set(seen.get(today, []))

    if rep.quiet:
        line = "quiet"
        if rep.notices:  # logged and published, never a banner
            line += f" · {len(rep.notices)} bank notice(s): " + ", ".join(n.symbol for n in rep.notices)
            if bus_note:
                line += f" [{bus_note}]"
    else:
        keys = [f"{f.kind}:{f.symbol}" for f in rep.flags]
        fresh = [f for f, k in zip(rep.flags, keys, strict=True) if k not in seen_today]
        msgs = "; ".join(f.message for f in rep.flags)
        line = f"{len(rep.flags)} flag(s) ({len(fresh)} new): {msgs}"
        if bus_note:
            line += f" [{bus_note}]"
        if fresh:
            title = f"hn pulse — {len(fresh)} new flag(s)"
            body = "; ".join(f.message for f in fresh)[:180].replace('"', "'")
            script = f'display notification "{body}" with title "{title}" sound name "Glass"'
            subprocess.run(
                ["osascript", "-e", script], check=False, capture_output=True, timeout=10
            )
        flag_state.write_text(json.dumps({today: sorted(seen_today | set(keys))}))
    log_line(PULSE_JOB, line)


def pulse(
    as_json: bool = typer.Option(False, "--json", help="Machine output for the scheduled agent"),
    no_mark_seen: bool = typer.Option(False, "--no-mark-seen", help="Don't consume the news seen-cache"),
    notify: bool = typer.Option(
        False, "--notify",
        help="Standing-agent mode (launchd): macOS notification when flags exist; silent when quiet; "
        "appends one line to ~/.local/state/harness/pulse.log either way",
    ),
) -> None:
    """Market pulse: watch digest + open-GTC trap distances + DETERMINISTIC flags
    (day-move / trap-proximity / print-soon; thresholds in portfolio.yaml `pulse:`). Quiet days say
    quiet — the cron consumer notifies on flags only."""
    # In timer mode a run that cannot work reaches the run log and the bus, then exits non-zero.
    with unattended(PULSE_JOB, report=notify):
        rep = finance_service().pulse(mark_seen=not no_mark_seen)
        bus_note = _publish_to_bus(rep) if notify else ""
        if not bus_note.startswith("bus ERROR"):
            rep.reported()
        if notify:
            _pulse_notify(rep, bus_note=bus_note)
    if as_json:
        console.print_json(rep.model_dump_json(exclude={"digest"}))
        return

    console.print(f"\npulse · {rep.as_of}")
    if rep.quiet:
        console.print(
            "[green]QUIET — no flags. Holdings calm; traps not in range; no print imminent.[/green]"
        )
    else:
        console.print(f"[bold red]{len(rep.flags)} FLAG(S):[/bold red]")
        for f in rep.flags:
            console.print(f"  [red]•[/red] [{f.kind}] {f.message}")
    if rep.orders:
        console.print(_orders_table(rep.orders))
    for nt in rep.notices:
        console.print(f"[dim]  · {nt.message}[/dim]")
    if rep.digest and rep.digest.fresh_news:
        n = len(rep.digest.fresh_news)
        console.print(f"[dim]  {n} fresh headline(s) since last pulse — `hn finance watch` for detail[/dim]")


def _orders_table(orders: list[OpenOrderStatus]) -> Table:
    table = Table(title="Open orders (the GTC ledger)")
    for col in ("Side", "Symbol", "Qty", "Limit", "Price", "Distance", "Expires"):
        table.add_column(col)
    for o in orders:
        table.add_row(
            o.side.upper(), o.symbol, f"{o.qty:g}", f"${o.limit:,.2f}",
            f"${o.price:,.2f}" if o.price is not None else "—",
            f"{o.distance_pct:+.1f}%" if o.distance_pct is not None else "—",
            o.expires or "—",
        )
    return table


def orders(
    as_json: bool = typer.Option(False, "--json", help="Machine output: {as_of, orders}"),
) -> None:
    """Resting orders against the live price: how far each is from filling.

    Reads the `open_orders:` ledger in portfolio.yaml and costs one quote request, so it suits a
    dashboard widget; `pulse` reports the same rows as part of its full pass. Read-only: the harness
    never places or cancels an order."""
    resting = finance_service().open_orders()
    if as_json:
        console.print_json(json.dumps({
            "as_of": clock.today().isoformat(),
            "orders": [o.model_dump() for o in resting],
        }))
        return
    if not resting:
        console.print("[dim]no resting orders[/dim]")
        return
    console.print(_orders_table(resting))


def watch(
    no_mark: bool = typer.Option(
        False, "--no-mark", help="Don't mark headlines as seen (peek without consuming the delta)"
    ),
    limit: int = typer.Option(4, "--limit", help="Headlines pulled per symbol before delta filter"),
    no_ticker_news: bool = typer.Option(
        False, "--no-ticker-news",
        help="Skip the per-held-stock Google News search (single-name catalyst breadth) for a faster run",
    ),
    only: list[Section] = typer.Option(
        [], "--only",
        help="Build just this section (repeatable). A widget that shows one section asks for it "
        "alone: `--only moves` reads positions and nothing else.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Raw JSON digest"),
) -> None:
    """One-shot standing-watch digest: day moves, the watchlist, rebalance-band drift, the
    wash-sale window, days-to-print, and only-new headlines (seen-cache delta).

    Read-only observation.
    """
    d = finance_service().watch(
        mark_seen=not no_mark, news_limit=limit, ticker_news=not no_ticker_news, only=only or None
    )
    if as_json:
        console.print_json(d.model_dump_json())
        return

    console.print(f"[bold]watch · {d.as_of}[/bold]")
    if d.day_moves:
        console.print("\n[bold]day moves[/bold]")
        for p in d.day_moves:
            arrow = "▲" if (p.day_change_pct or 0) >= 0 else "▼"
            console.print(
                f"  {p.symbol:<6} {arrow} {signed(p.day_change_pct)}   "
                f"{signed(p.day_gl, money=True)}  [dim]@ ${p.price:,.2f}[/dim]"
            )
    if d.watchlist_moves:
        console.print("\n[bold]watchlist[/bold] [dim](non-held — graduated research candidates)[/dim]")
        for m in d.watchlist_moves:
            if m.available and m.price is not None:
                arrow = "▲" if (m.day_change_pct or 0) >= 0 else "▼"
                console.print(
                    f"  {m.symbol:<6} {arrow} {signed(m.day_change_pct)}  [dim]@ ${m.price:,.2f}"
                    f"{' · ' + m.note if m.note else ''}[/dim]"
                )
            else:
                console.print(
                    f"  {m.symbol:<6} [dim]— no IEX feed (OTC/ADR or fund) · news-covered below"
                    f"{' · ' + m.note if m.note else ''}[/dim]"
                )
    if d.drift:
        console.print("\n[bold]rebalance bands[/bold] [dim](from portfolio.yaml)[/dim]")
        for f in d.drift:
            color = "yellow" if f.status != "in-band" else "green"
            console.print(
                f"  {f.symbol:<6} {f.pct_of_account:.1f}% of account  "
                f"band {f.band_min:.0f}–{f.band_max:.0f}%  [{color}]{f.status}[/{color}]"
            )
    if d.wash_sale:
        w = d.wash_sale
        color = "red" if w.today_poisoned else "green"
        state = "POISONED" if w.today_poisoned else "clean"
        console.print(f"\n[bold]Wash-sale window[/bold]  [{color}]{state}[/{color}] — {w.reason}")
        window_end = w.next_clean_end or "open-ended (no later known vest)"
        console.print(f"  next clean window: {w.next_clean_start} → {window_end}")
        if w.harvestable_loss is not None and w.harvestable_loss < 0:
            verb = "harvestable now" if not w.today_poisoned else "harvestable when clean"
            console.print(
                f"  [yellow]TLH inventory: {money_short(w.harvestable_loss)} across "
                f"{w.harvestable_shares:,.0f} sh ({verb})[/yellow]"
            )
        console.print(f"  [dim]{w.note}[/dim]")
    if d.prints:
        console.print("\n[bold]days to print[/bold]")
        for pc in d.prints:
            days = (f"{pc.days_out}d out" if pc.days_out is not None else "?").ljust(8)
            if pc.days_out is not None and pc.days_out <= 3:  # print-soon = caution
                days = f"[yellow]{days}[/yellow]"
            console.print(f"  {pc.symbol:<6} {days} [dim]{pc.estimate}[/dim]")
    if not only or Section.NEWS in only:
        console.print(f"\n[bold]fresh headlines[/bold] ({len(d.fresh_news)} new since last watch)")
        for h in d.fresh_news:
            console.print(f"  {h.symbol:<6} {h.published or '—':<17} {h.title}", markup=False)
    for n in d.notes:
        console.print(f"[dim]  • {n}[/dim]")


def gates(
    horizon: int = typer.Option(30, "--horizon", help="Days ahead to include"),
    feed: str = typer.Option("iex", "--feed"),
    as_json: bool = typer.Option(
        False, "--json", help="Emit the gates contract — the Plans-tab board's source"
    ),
) -> None:
    """The plan gates — upcoming held-name prints + macro-calendar events + the concentrated
    holding's RSU vests inside the horizon, imminent-first. The fast structured twin of pulse's
    print_soon/macro_soon flags (no quotes, no wire): the Plans tab's countdown board reads
    this; the terminal render is the same calendar at a glance. Confirmed print dates say so;
    estimates are labeled (est)."""
    board = finance_service(feed).gates(horizon_days=horizon)

    if as_json:
        console.print_json(board.model_dump_json())
        return

    if not board.gates:
        console.print(f"[dim]no gates inside {board.horizon_days}d — clear runway[/dim]")
        return
    t = Table(title=f"Plan gates — next {board.horizon_days}d (as of {board.as_of})")
    t.add_column("in", justify="right")
    t.add_column("date")
    t.add_column("kind")
    t.add_column("gate")
    for g in board.gates:
        when = "TODAY" if g.days == 0 else f"{g.days}d"
        mark = "" if g.confirmed or g.label.endswith("(est)") else " [dim](est)[/dim]"
        t.add_row(when, g.date or "—", g.kind, f"{g.label}{mark}")
    console.print(t)
    for n in board.notes:
        console.print(f"[dim]  • {n}[/dim]")


def conditions(
    as_of: str = typer.Option(
        "", "--as-of",
        help="Score on closes through this date (YYYY-MM-DD); default the last completed session",
    ),
    feed: str = typer.Option("iex", "--feed"),
    as_json: bool = typer.Option(False, "--json", help="Emit the conditions contract"),
) -> None:
    """The conditions board: each measured line the plan watches, scored on completed closes.

    Declared in `harness.yaml` (`finance.global_settings.conditions`): a series (a symbol, a ratio
    `A/B`, `curve:30y`, `global:BZ=F`), a daily or weekly close, below or above a line (a number, or
    the series' own close on a date), and how many closes in a row. Prints the value, the line, met
    or not, the distance, the run of closes, and the date the answer last changed. A row marked by
    hand shows its source and date. Nothing here recommends or acts."""
    from harness.finance.reads import conditions_payload

    board = conditions_payload(as_of or None, feed)
    if as_json:
        console.print_json(json.dumps(board))
        return
    rows = board["conditions"]
    if not rows:
        where = "finance.global_settings.conditions in harness.yaml"
        console.print(f"[dim]No conditions configured ({where}).[/dim]")
        return
    t = Table(title=f"Conditions — closes through {board['as_of']}")
    for col, just in (("", "left"), ("condition", "left"), ("value", "right"), ("line", "right"),
                      ("distance", "right"), ("run", "right"), ("since", "left")):
        t.add_column(col, justify=just)  # type: ignore[arg-type]
    for r in rows:
        state = "[bold yellow]MET[/bold yellow]" if r["met"] else "[dim]no[/dim]"
        if r["met"] is None:
            state = "[dim]?[/dim]"
        if r["kind"] == "marked":
            who = f"{r['source']} · {r['marked_date']}" if r["marked_date"] else r["source"]
            t.add_row(state, r["label"], "—", "—", "—", "—", f"[dim]marked: {who}[/dim]")
            continue
        if r["problem"]:
            t.add_row(state, r["label"], "—", "—", "—", "—", f"[red]{r['problem']}[/red]")
            continue
        side = "<" if r["when"] == "below" else ">"
        where = f"{r['value']:,.4g}  [dim]{r['close']} {r['value_date'][5:]}[/dim]"
        dist = f"{r['distance']:+,.4g}"
        if r["distance_pct"] is not None:
            dist += f" ({r['distance_pct']:+.2f}%)"
        run = f"{r['streak']} of {r['streak_needed']}" if r["streak_needed"] > 1 else str(r["streak"])
        since = r["last_flip"] or f"before {r['history_from']}"
        if r["so_far"] is not None:
            since += f"  [dim]· week so far {r['so_far']:,.4g} ({r['so_far_date'][5:]})[/dim]"
        name = f"{r['label']}  [dim]{r['series']} {side}[/dim]"
        t.add_row(state, name, where, f"{r['line']:,.4g}", dist, run, since)
    console.print(t)
    s = board["summary"]
    console.print(f"[dim]  {s['met']} met · {s['not_met']} not met · {s['unscored']} not scored. "
                  f"{board['notes'][0]}[/dim]")


def exposure(
    feed: str = typer.Option("iex", "--feed"),
    as_json: bool = typer.Option(False, "--json", help="Emit the exposure contract"),
) -> None:
    """Exposure groups: how much of an account sits in a named set of holdings.

    Declared in `harness.yaml` (`finance.global_settings.exposure.groups`): an id, a label, the
    symbols, and optionally funds to look through, each with the fraction of the fund that counts
    and the date of that number. Prints each group's dollars and share of the account, held directly
    and again with the funds' fractions counted, each member's share, and a mark on a fraction that
    has gone stale. Observation only."""
    from harness.finance.reads import exposure_payload

    board = exposure_payload(feed)
    if as_json:
        console.print_json(json.dumps(board))
        return
    if not board["groups"]:
        where = "finance.global_settings.exposure.groups in harness.yaml"
        console.print(f"[dim]No exposure groups configured ({where}).[/dim]")
        return
    for g in board["groups"]:
        head = f"{g['label']} — {g['direct_pct']:.1f}% of {g['account']}" if g["direct_pct"] is not None \
            else f"{g['label']} — no account value"
        if g["funds"] and g["total_pct"] is not None:
            head += f" · {g['total_pct']:.1f}% with fund look-through"
        t = Table(title=head)
        for col, just in (("holding", "left"), ("value", "right"), ("% of account", "right"),
                          ("% of group", "right"), ("", "left")):
            t.add_column(col, justify=just)  # type: ignore[arg-type]
        for m in g["members"]:
            if m["value"] is None:
                t.add_row(m["symbol"], "—", "—", "—", "[dim]not held[/dim]")
                continue
            tag = f"[dim]{m['valuation']} {m['as_of']}[/dim]" if m["valuation"] != "live" else ""
            t.add_row(m["symbol"], f"${m['value']:,.0f}", f"{m['pct_of_account']:.1f}%",
                      f"{m['pct_of_group']:.1f}%", tag)
        t.add_row("[bold]directly held[/bold]", f"[bold]${g['direct_value']:,.0f}[/bold]",
                  f"[bold]{g['direct_pct']:.1f}%[/bold]" if g["direct_pct"] is not None else "—", "", "")
        for f in g["funds"]:
            what = f"{f['fraction']:.0%} of {f['fund']}"
            when = f"fraction as of {f['fraction_as_of'] or 'no date'}"
            tag = f"[yellow]{when} · STALE[/yellow]" if f["stale"] else f"[dim]{when}[/dim]"
            if f["value"] is None:
                t.add_row(what, "—", "—", "", "[dim]fund not held[/dim]")
            else:
                t.add_row(what, f"${f['value']:,.0f}", f"{f['pct_of_account']:.1f}%", "", tag)
        if g["funds"]:
            t.add_row("[bold]with look-through[/bold]", f"[bold]${g['total_value']:,.0f}[/bold]",
                      f"[bold]{g['total_pct']:.1f}%[/bold]" if g["total_pct"] is not None else "—", "", "")
        console.print(t)
        console.print(f"[dim]  account {g['account'] or '—'}: ${g['account_value']:,.0f}[/dim]")
        for n in g["notes"]:
            console.print(f"[yellow]  ⚠ {n}[/yellow]")
    console.print(f"[dim]  {board['notes'][0]}[/dim]")


def dividends(
    days: int = typer.Option(45, "--days", help="How far ahead to list ex-dates"),
    feed: str = typer.Option("iex", "--feed"),
    as_json: bool = typer.Option(False, "--json", help="Emit the dividends contract"),
) -> None:
    """Dividends on held and ordered names: ex-date, pay date, rate, the shares that earn it and the
    cash to expect, for the last 60 days and the next `--days`.

    Expected cash counts the shares held before the ex-date. A resting buy placed before an ex-date
    is named with the amount a broker that adjusts for dividends takes off its limit. Splits and name
    changes on held, ordered or banked names are flagged. Use it to explain a small cash residual or
    a limit that moved overnight. Observation only."""
    from harness.finance.reads import dividends_payload

    board = dividends_payload(days, feed)
    if as_json:
        console.print_json(json.dumps(board))
        return
    rows = board["dividends"]
    if not rows and not board["actions"]:
        console.print("[dim]No dividends, splits or name changes in the window.[/dim]")
        return
    t = Table(title=f"Dividends — as of {board['as_of']} (last 60 days, next {days})")
    for col, just in (("", "left"), ("ex-date", "left"), ("pay date", "left"), ("rate", "right"),
                      ("shares", "right"), ("cash", "right"), ("", "left")):
        t.add_column(col, justify=just)  # type: ignore[arg-type]
    for d in rows:
        state = {"upcoming": f"[yellow]ex in {d['days_to_ex']}d[/yellow]",
                 "ex": f"pays in {d['days_to_pay']}d", "paid": "[dim]paid[/dim]"}[d["status"]]
        marks = [m for m, on in (("special", d["special"]), ("approx: foreign", d["foreign"])) if on]
        t.add_row(d["symbol"], d["ex_date"], d["pay_date"] or "—", f"{d['rate']:g}", f"{d['shares']:g}",
                  f"${d['expected_cash']:,.2f}", " · ".join([state, *marks]))
    console.print(t)
    for d in rows:
        for note in (d["order_note"], d["shares_note"]):
            if note:
                console.print(f"[yellow]  {d['symbol']} (ex {d['ex_date']}): {escape(note)}[/yellow]")
    if board["by_pay_month"]:
        months = " · ".join(f"{m} ${v:,.2f}" for m, v in sorted(board["by_pay_month"].items()))
        console.print(f"  expected by pay month: {months}")
    for a in board["actions"]:
        console.print(f"[bold yellow]  ⚠ {a['kind'].replace('_', ' ')}: {a['symbol']} on {a['date']} "
                      f"({escape(a['detail'])})[/bold yellow]")
    for n in board["notes"]:
        console.print(f"[dim]  {n}[/dim]")


def trap_map(
    days: int = typer.Option(90, "--days", help="Price-history lookback for the support shelves"),
    feed: str = typer.Option("iex", "--feed"),
    as_json: bool = typer.Option(
        False, "--json", help="Emit the ladder contract — the dashboard/viz source"
    ),
) -> None:
    """The trap-map (the GTC slate as price ladders): per symbol, the live price + every resting
    rung (distance-to-fill, committed value) + bars-derived support shelves.

    The strategy surface for the staged-entry discipline — which knives the resting rungs are
    positioned to catch. Read-only observation of the portfolio.yaml `open_orders:` ledger; the
    harness never places or cancels an order.
    """
    tm = finance_service(feed).trap_map(days=days)

    if as_json:
        console.print_json(tm.model_dump_json())
        return

    if not tm.symbols:
        console.print("[dim]no resting orders — the slate is empty[/dim]")
        return
    console.print(
        f"\n[bold]TRAP MAP[/bold] — {len(tm.symbols)} laddered symbol(s), "
        f"[bold]{money_short(tm.committed)}[/bold] committed by resting buys · as of {tm.as_of}\n"
    )
    for lad in tm.symbols:
        head = f"[bold]{lad.symbol}[/bold]"
        if lad.price is not None:
            head += f" @ ${lad.price:,.2f}  {signed(lad.day_change_pct)}"
        else:
            head += "  [dim](unquotable — rungs shown without distance)[/dim]"
        console.print(head)
        t = Table(show_header=True)
        for col in ("Rung", "Qty", "Limit", "Value", "To fill", "Expires", "Note"):
            t.add_column(col)
        for r in lad.rungs:
            dist = f"{r.distance_pct:+.1f}%" if r.distance_pct is not None else "—"
            t.add_row(
                r.side.upper(), f"{r.qty:g}", f"${r.limit:,.2f}", money_short(r.value),
                dist, r.expires or "—", r.note or "",
            )
        console.print(t)
        if lad.supports:
            shelves = " · ".join(
                f"${s.level:,.2f} (×{s.touches})" for s in lad.supports[:4]
            )
            console.print(f"  [dim]support shelves: {shelves}[/dim]")
        console.print()
    for n in tm.notes:
        console.print(f"[dim]  • {n}[/dim]")


def viz(
    diagram: str = typer.Argument(..., help="Diagram type: pie | treemap | sankey (+ all travel types)"),
    dest: str = typer.Option(
        ...,
        "--dest",
        help="Vault path under tracker/ — SVG written to {dest}/visuals/ "
        "(e.g. 'finance/plans/concentration-unwind')",
    ),
    data_file: str = typer.Option(..., "--data", help="Path to the diagram's JSON data"),
    name: str = typer.Option(..., "--name", help="Output file stem"),
    theme: str = typer.Option(
        "light", "--theme", help="Render theme: light (default) | instrument (the bus-app console palette)"
    ),
) -> None:
    """Render a D3 diagram into the finance corpus ({dest}/visuals/{name}.svg) + print the embed.

    Reuses the shared render engine — finance-coded types (pie/treemap/sankey) plus every travel type.
    Read-only artifact; nothing here trades.
    """
    if diagram not in KNOWN_TYPES:
        raise HarnessError(f"unknown diagram type {diagram!r}; known: {', '.join(KNOWN_TYPES)}")
    try:
        data = json.loads(Path(data_file).read_text())
    except (OSError, ValueError) as e:
        raise HarnessError(f"could not read --data {data_file!r}: {e}") from e
    tracker = get_settings().tracker_path
    out = tracker / dest / "visuals" / f"{name}.svg"
    try:
        written = render_diagram(diagram, data, out, theme=theme)
    except VizError as e:
        raise HarnessError(str(e)) from e
    rel = written.resolve().relative_to(tracker.resolve())
    console.print(f"wrote {written}")
    console.print("\nObsidian embed (paste into the doc):")
    # markup=False: Rich otherwise parses [[...]] as markup and mangles the embed (caught by the
    # career-lane test; travel's viz already had this right — keep the wikilink literal).
    console.print(f"![[{rel.as_posix()}|640]]", markup=False)


def mcp() -> None:
    """Launch the MCP server (stdio)."""
    from harness.finance.mcp_server import main as mcp_main

    mcp_main()
