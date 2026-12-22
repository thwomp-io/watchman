"""`hn finance shorts`: FINRA short interest and daily short-sale volume, per name and per group."""

from __future__ import annotations

import json
from typing import Any

import typer
from rich.table import Table

from harness.errors import HarnessError
from harness.finance.cli.common import console, finance_service


def shorts(
    symbols: list[str] = typer.Argument(None, help="Tickers, e.g. AAA BBB (optional with --groups)"),
    since: str = typer.Option(None, "--since", help="Also the change from the last settlement on or before "
                              "this date, YYYY-MM-DD"),
    days: int = typer.Option(5, "--days", help="Trading days of short-sale volume (0 to skip, at most 20)"),
    groups: str = typer.Option("", "--groups", help="Group medians: 'growth=AAA,BBB;value=CCC,DDD' "
                               "(members not listed are fetched too)"),
    refresh: bool = typer.Option(False, "--refresh", help="Ask FINRA again instead of the stored answers"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Short interest and short-sale volume from FINRA: are shorts adding or covering?

    Per name: the newest settlement's short shares, the change from the prior settlement and
    (with --since) from the last settlement on or before that date, days to cover, short interest
    as a percent of shares outstanding (the company's cover count from EDGAR), FINRA's publication
    date for that settlement, and the history in the range. The figure is reported twice a month
    and published about a week after settlement; the header says how old it is and when the next
    one lands, from FINRA's own schedule. A split FINRA flags blanks the change across it rather
    than reading as a jump in shorting; days to cover of 1.00 is FINRA's floor ("1 day or less").
    Plus the last --days of daily short-sale volume as a share of total volume, which includes
    market makers' short sales and is not short interest. --groups adds each group's medians. A
    name FINRA does not carry reads "not reported". Keyless; requests are paced and stored."""
    import datetime as dt

    from harness.finance import shorts as sh
    from harness.finance.cli.market import _parse_groups

    if not symbols and not groups:
        raise HarnessError("name some tickers or --groups",
                           hint="hn finance shorts AAA BBB --since 2026-09-30")
    if getattr(finance_service()._provider(), "name", "") == "static":
        # sample data makes no request; FINRA has no offline answer in the packs
        reason = "short interest is not part of the sample data"
        if as_json:
            console.print_json(json.dumps({"available": False, "reason": reason, "symbols": []}))
            return
        raise HarnessError(reason)
    try:
        start = dt.date.fromisoformat(since) if since else None
        grp = _parse_groups(groups) if groups else None
        view = sh.build_view(symbols or [], since=start, days=days, groups=grp, refresh=refresh)
    except ValueError as e:
        raise HarnessError(str(e), hint="--since looks like 2026-09-30; --groups like 'a=X,Y;b=Z'") from e
    if as_json:
        console.print_json(json.dumps(view))
        return
    _render(view)


def _shares(v: float | None) -> str:
    if v is None:
        return "—"
    return f"{v / 1e6:,.1f}M" if v >= 1e6 else f"{v:,.0f}"


def _chg(v: float | None, note: str = "") -> str:
    if v is None:
        return "[dim]split[/dim]" if "split" in note else "—"
    color = "red" if v > 0 else "green" if v < 0 else ""  # more shares short is red
    return f"[{color}]{v:+.1f}%[/{color}]" if color else f"{v:+.1f}%"


def _render(view: dict[str, Any]) -> None:
    s = view["schedule"]
    pub = (f", published {s['published']}" if s["published"]
           else ", publication date not on FINRA's schedule page")
    nxt = (f" · next: {s['next_settlement']} settlement, published {s['next_publication']}"
           if s["next_settlement"] else "")
    console.print(f"\n[bold]SHORT INTEREST[/bold] · newest settlement {s['latest_settlement'] or '—'}"
                  f"{pub} ({s['age_days'] if s['age_days'] is not None else '?'} days old){nxt}",
                  highlight=False)
    since = view.get("since")
    t = Table(pad_edge=False)
    cols = ["", "Short shares", "vs prior"] + ([f"vs {since}"] if since else []) + \
        ["Days to cover", "% of shares", "Short vol %"]
    for i, c in enumerate(cols):
        t.add_column(c, justify="left" if i == 0 else "right", no_wrap=True)
    for v in view["symbols"]:
        if not v["available"]:
            t.add_row(v["symbol"], *["[yellow]—[/yellow]"] * (len(cols) - 1))
            continue
        lt, sn, sp = v["latest"], v["since"] or {}, v["short_pct_shares"] or {}
        cells = [v["symbol"], _shares(lt["short_shares"]), _chg(lt["change_pct"], lt["change_note"])]
        if since:
            cells.append(_chg(sn.get("change_pct"), sn.get("note") or ""))
        cells += [lt["days_to_cover_text"] or "—",
                  "—" if sp.get("pct") is None else f"{sp['pct']:.1f}%",
                  "—" if v["volume"]["avg_pct"] is None else f"{v['volume']['avg_pct']:.1f}%"]
        t.add_row(*cells)
    console.print(t)
    if view["groups"]:
        g = Table(title="Group medians", pad_edge=False)
        for i, c in enumerate(["", "Counted", "vs prior"] + ([f"vs {since}"] if since else [])
                              + ["Days to cover", "% of shares", "Short vol %"]):
            g.add_column(c, justify="left" if i == 0 else "right", no_wrap=True)
        for row in view["groups"]:
            cells = [row["name"], f"{row['counted']}/{len(row['members'])}", _chg(row["median_change_pct"])]
            if since:
                cells.append(_chg(row["median_since_pct"]))
            dtc, pct, vol = (row["median_days_to_cover"], row["median_short_pct_shares"],
                             row["median_volume_pct"])
            cells += ["—" if dtc is None else f"{dtc:.2f}", "—" if pct is None else f"{pct:.1f}%",
                      "—" if vol is None else f"{vol:.1f}%"]
            g.add_row(*cells)
        console.print(g)
    for v in view["symbols"]:
        if not v["available"]:
            console.print(f"[yellow]  {v['symbol']}: {v['reason']}[/yellow]")
            continue
        # a note is printed when it explains a blank cell; the share count's provenance is not one
        sn, sp = v["since"] or {}, v["short_pct_shares"] or {}
        notes = [v["latest"]["change_note"] if v["latest"]["change_pct"] is None else "",
                 sn.get("note") if sn and sn.get("change_pct") is None else "",
                 sp.get("note") if sp.get("pct") is None else ""]
        why = "; ".join(n for n in notes if n)
        if why:
            console.print(f"[dim]  {v['symbol']}: {why}[/dim]")
    days = [d["date"] for d in (view["symbols"][0]["volume"]["days"] if view["symbols"] else [])]
    if days:
        console.print(f"[dim]  Short vol %: the average over {days[-1]} → {days[0]}; "
                      "includes market-making, not short interest[/dim]")
    for w in view["warnings"]:
        console.print(f"[yellow]  {w}[/yellow]")
    for n in view["notes"]:
        console.print(f"[dim]  {n}[/dim]")
