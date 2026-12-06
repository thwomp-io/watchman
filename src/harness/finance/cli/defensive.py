"""`hn finance defensive`: the defensive sleeve scored by how it behaved on bad days."""

from __future__ import annotations

import json
from typing import Any

import typer
from rich.table import Table

from harness.errors import HarnessError
from harness.finance.cli.common import console, finance_service, signed


def defensive(
    rule: list[str] = typer.Option(
        [], "--rule", "-r",
        help="A bad-day rule, key=SYMBOL:PCT (repeatable). Replaces the rule of that key or adds one. "
        "Defaults: ai=SOXX:-4 rates=TLT:-1 software=IGV:-3",
    ),
    sessions: int = typer.Option(0, "--sessions", help="Window in trading sessions (default 251, one year)"),
    pass_line: float = typer.Option(None, "--pass-line", help="A test passes at an average move of at "
                                    "least this percent (default 0)"),
    sort: str = typer.Option("low", "--sort", help="low (the bank's 12-month low corner) | tests (how many "
                             "passed) | a rule key | vol | corr | high | weight | symbol"),
    end: str = typer.Option(None, "--end", help="Last session of the window, YYYY-MM-DD (default: today)"),
    feed: str = typer.Option("delayed_sip", "--feed",
                             help="delayed_sip (consolidated closes, default) | iex"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """The defensive view: what protected the book on its bad days, and what that protection costs.

    Scores the defensive roster (the user config's `finance.global_settings.defensive`: `roster`,
    `screened_out`, `target_pct`, optionally `rules`, `sessions`, `pass_line`) from daily closes. A
    day-set is every session in the window on which a rule's symbol closed at or below its
    threshold. Per name: the average close-to-close move on each day-set with pass or fail, the
    correlation to the first rule's symbol, annualized volatility, the distance from the window's
    high close, the projections bank's 12-month low corner and forward multiple when the name is
    banked, and the held weight. Each name also carries a profile: the company's name, and the
    one-line description and tags its roster entry gives (`{symbol, name, about, tags}` in place of
    a bare symbol); a name with no tags shows the SEC's industry label. The sleeve line gives the
    roster's held weight, the part of it that passes every test, and the target. Price returns
    only. No forecast and no ranking by upside."""
    import datetime as dt

    from harness.finance import defensive as bl
    from harness.settings import overlay_get

    cfg = overlay_get("finance", "defensive")
    try:
        roster = bl.roster_from_config(cfg)
        cfg = cfg if isinstance(cfg, dict) else {}
        base = bl.rules_from_config(cfg.get("rules"))
        known = {**{r.key: r for r in bl.DEFAULT_RULES}, **{r.key: r for r in base}}
        rules = bl.merge_rules(base, [bl.parse_rule(r, known) for r in rule])
        last = dt.date.fromisoformat(end) if end else None
        svc = finance_service(feed)
        view = bl.build_view(
            svc, roster, rules,
            sessions=sessions or int(cfg.get("sessions") or bl.DEFAULT_SESSIONS),
            pass_line=pass_line if pass_line is not None else float(cfg.get("pass_line") or 0.0),
            end=last, industries=bl.industry_lookup(svc),
        )
    except bl.DefensiveError as e:
        hint = ("add finance.global_settings.defensive to harness.yaml: roster: [SYM, …], "
                "screened_out: [SYM, …], target_pct: N") if "roster" in str(e) else None
        if as_json and ("roster" in str(e) or "no bars for the factor" in str(e)):
            # a tab on an install with no roster, or with no market-data key, says why and stays up
            console.print_json(json.dumps({"available": False, "reason": str(e), "hint": hint or "",
                                           "rows": [], "rules": []}))
            return
        raise HarnessError(str(e), hint=hint) from e
    except ValueError as e:
        raise HarnessError(f"--end must look like 2026-11-20 ({e})") from e
    view["rows"] = _sorted(view["rows"], sort, [r["key"] for r in view["rules"]])
    view["sort"] = sort
    if as_json:
        console.print_json(json.dumps(view))
        return
    _render(view)


def _sorted(rows: list[dict[str, Any]], sort: str, rule_keys: list[str]) -> list[dict[str, Any]]:
    """Screen-clear names first, then the screened-out group; within each, by the chosen column with
    blanks last. The low corner, a rule's average, the distance from the high and the weight sort
    best-first (highest); volatility and correlation lowest-first."""
    def value(r: dict[str, Any]) -> float | None:
        got: Any
        if sort == "low":
            got = (r.get("bank") or {}).get("low_12mo_pct")
        elif sort in rule_keys:
            got = (r.get("tests") or {}).get(sort, {}).get("avg_pct")
        else:
            got = {"vol": r.get("vol_pct"), "corr": r.get("corr"), "high": r.get("from_high_pct"),
                   "weight": r.get("held_weight_pct"), "tests": r.get("tests_passed")}.get(sort)
        return None if got is None else float(got)

    columns = ("low", "tests", "vol", "corr", "high", "weight", *rule_keys)
    if sort != "symbol" and sort not in columns:
        raise HarnessError(f"--sort {sort}: not a column",
                           hint=" | ".join((*columns, "symbol")))
    ascending = sort in ("vol", "corr")

    def key(r: dict[str, Any]) -> tuple[bool, bool, float, str]:
        v = None if sort == "symbol" else value(r)
        return (bool(r.get("screened_out")), v is None, 0.0 if v is None else (v if ascending else -v),
                r["symbol"])

    return sorted(rows, key=key)


def _render(view: dict[str, Any]) -> None:
    w = view["window"]
    console.print(f"\n[bold]DEFENSIVE VIEW[/bold] · {w['sessions']} sessions {w['start']} → {w['end']} · "
                  f"pass = average move ≥ {view['pass_line']:g}%")
    for r in view["rules"]:
        judged = "" if r["test"] else " (shown, not a test)"
        console.print(f"  {r['label']}: {r['rule']} · {r['days']} days{judged}", highlight=False)
    t = Table(pad_edge=False)
    t.add_column("", no_wrap=True)
    for r in view["rules"]:
        t.add_column(r["label"].removesuffix(" days"), justify="right", no_wrap=True)
    for col in ("All", "Corr", "Vol", "Off high", "12m low", "Fwd x", "Held"):
        t.add_column(col, justify="right", no_wrap=True)
    marked = False
    for row in view["rows"]:
        if row["screened_out"] and not marked:
            t.add_section()
            marked = True
        name = row["symbol"] + (" ⊘" if row["screened_out"] else "")
        if not row["available"]:
            t.add_row(name, *["—"] * len(view["rules"]), f"[yellow]{row['data_note']}[/yellow]")
            continue
        cells = []
        for r in view["rules"]:
            tst = row["tests"][r["key"]]
            mark = "" if tst["pass"] is None else ("[green]✓[/green]" if tst["pass"] else "[red]✗[/red]")
            cells.append("—" if tst["avg_pct"] is None else f"{signed(tst['avg_pct'])}{mark}")
        bank = row["bank"] or {}
        low = bank.get("low_12mo_pct")
        stale = "*" if bank.get("overtaken") else ""
        color = {"strong": "green", "mixed": "yellow", "weak": "red"}.get(row["grade"] or "", "")
        score = ("—" if row["tests_passed"] is None
                 else f"[{color}]{row['tests_passed']}/{row['tests_total']}[/{color}]")
        t.add_row(
            f"[{color}]{name}[/{color}]" if color else name, *cells, score,
            "—" if row["corr"] is None else f"{row['corr']:+.2f}",
            "—" if row["vol_pct"] is None else f"{row['vol_pct']:.0f}%",
            "—" if row["from_high_pct"] is None else f"{row['from_high_pct']:+.1f}%",
            "—" if low is None else f"{low:+.1f}%{stale}",
            "—" if bank.get("fwd_multiple") is None else f"{bank['fwd_multiple']:g}",
            "—" if row["held_weight_pct"] is None else f"{row['held_weight_pct']:.1f}%",
        )
    console.print(t)
    s = view["sleeve"]
    target = "" if s["target_pct"] is None else f" against a target of {s['target_pct']:g}%"
    g = s["weight_by_grade"]
    console.print(f"  Sleeve: {s['held_weight_pct']:.1f}% held{target} · [green]{g['strong']:.1f}% passes "
                  f"every test[/green] ({', '.join(s['passing']) or 'none'}) · [yellow]{g['mixed']:.1f}% "
                  f"fails one[/yellow] · [red]{g['weak']:.1f}% fails two or more[/red]", highlight=False)
    for row in view["rows"]:
        if row["available"] and row["data_note"]:
            console.print(f"[yellow]  {row['symbol']}: {row['data_note']}[/yellow]")
    console.print(f"[dim]  Corr = correlation of daily moves to {view['corr_to']} · ⊘ screened out · "
                  "* the bank entry predates the company's latest report[/dim]")
    for n in [*view["notes"], *view.get("warnings", [])]:
        console.print(f"[dim]  {n}[/dim]")
