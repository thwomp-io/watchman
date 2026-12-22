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
    """The defensive view: what each defensive name is, and how it has behaved.

    Leads with one table grouped by kind of business, from the user config's
    `finance.global_settings.defensive` (`roster`, `screened_out`, `target_pct`; optionally
    `records`, `sleeves`, `history_start`, `stress_year`, `earnings_since`, `rules`, `sessions`,
    `pass_line`). Per
    name: the record's earnings line, debt / EBITDA and dividend cover (`records` is a path in the
    corpus to a YAML file the user writes from filings; a name without one reads "not read yet");
    the worst fall since `history_start` (default 2018-01-01) and the worst fall inside
    `stress_year` (default 2022; peak and trough both in that year), from daily closes, with a
    record's `history_from` moving the start past a spin-off; today's multiple on the record's own
    earnings basis beside its own range, taken on the last daily close (outside regular hours, the
    official close); and the held weight. Above it, each sleeve's held weight against its own target
    (`sleeves`: a list of {key, label, target_pct, symbols}; a record names its sleeve, `symbols`
    adds names without one, such as a fund). No score and no ranking.

    The bad-day tests follow as a final check: a day-set is every session in the window on which a
    rule's symbol closed at or below its threshold, and a name's number is its average move on those
    sessions, judged pass or fail only when it is more than two standard errors from zero ("no clear
    move" inside that band). Also correlation to the first rule's symbol, volatility, distance from
    the window's high, and the projections bank's 12-month low corner and forward multiple. Price
    returns only."""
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
        extra = bl.view_settings(cfg)
        svc = finance_service(feed)
        view = bl.build_view(
            svc, roster, rules,
            sessions=sessions or int(cfg.get("sessions") or bl.DEFAULT_SESSIONS),
            pass_line=pass_line if pass_line is not None else float(cfg.get("pass_line") or 0.0),
            end=last, industries=bl.industry_lookup(svc), records=extra["records"],
            sleeves=extra["sleeves"], history_start=extra["history_start"],
            stress_year=extra["stress_year"], earnings_since=extra["earnings_since"],
        )
        if extra["warnings"]:
            view.setdefault("warnings", []).extend(extra["warnings"])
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
    _render_criteria(view)
    _render_bad_days(view)


_TONE = {"good": "green", "watch": "yellow", "bad": "red", "neutral": "dim"}


def _toned(reading: dict[str, Any] | None, text: str | None = None) -> str:
    if not reading:
        return "—"
    color = _TONE.get(reading.get("tone") or "neutral", "")
    return f"[{color}]{text if text is not None else reading.get('text') or '—'}[/{color}]"


def _cover_text(cover: dict[str, Any] | None) -> str | None:
    if not cover:
        return None
    if cover.get("pct") is None:
        return str(cover.get("text") or "—")
    return f"{cover['pct']:.0f}%" + (f", {cover['text']}" if cover.get("text") else "")


def _render_criteria(view: dict[str, Any]) -> None:
    hist = view.get("history") or {}
    start, year = (hist.get("start") or "")[:4], hist.get("stress_year")
    since = hist.get("earnings_since") or start
    console.print("\n[bold]DEFENSIVE NAMES[/bold]")
    for s in view.get("sleeves") or []:
        target = "" if s["target_pct"] is None else f" · target {s['target_pct']:g}%"
        held = f" ({', '.join(s['held'])})" if s["held"] else ""
        console.print(f"  {s['held_weight_pct']:.1f}% held{target}  [dim]{s['label']}{held}[/dim]",
                      highlight=False)
    t = Table(pad_edge=False)
    for col, just in (("", "left"), (f"Earnings since {since}", "left"), ("Debt/EBITDA", "right"),
                      ("Div / FCF", "right"), (f"Fall since {start}", "right"), (f"Fall {year}", "right"),
                      ("Multiple · own range", "left"), ("Held", "right")):
        t.add_column(col, justify=just, no_wrap=col != f"Earnings since {since}")  # type: ignore[arg-type]
    rows = {r["symbol"]: r for r in view["rows"]}
    for g in view.get("groups") or [{"kind": "", "symbols": list(rows)}]:
        t.add_section()
        if g["kind"]:
            t.add_row(f"[dim]{g['kind']}[/dim]")
        for sym in g["symbols"]:
            r = rows[sym]
            rec, falls, m = r.get("record"), r.get("falls") or {}, r.get("multiple")
            name = sym + (" ⊘" if r["screened_out"] else "")
            if rec:
                debt = rec.get("net_debt_ebitda")
                cover = rec.get("dividend_cover")
                cover_text = _cover_text(cover)
                cells = [_toned(rec.get("earnings")),
                         "—" if debt is None else ("net cash" if debt < 0 else f"{debt:.1f}x"),
                         _toned(cover, cover_text)]
            else:
                cells = ["[dim italic]not read yet[/dim italic]", "", ""]
            short = "*" if falls.get("short_history") else ""
            since = "—" if falls.get("since_pct") is None else f"{falls['since_pct']:.0f}%{short}"
            in_year = "—" if falls.get("year_pct") is None else f"{falls['year_pct']:.0f}%"
            mult = "—" if not m else (f"{m['now']:g}x · {m['low']:g}–{m['high']:g}x" if m["low"] is not None
                                      else f"{m['now']:g}x")
            held = "—" if r["held_weight_pct"] is None else f"{r['held_weight_pct']:.1f}%"
            t.add_row(name, *cells, since, in_year, mult, held)
    console.print(t)
    for r in view["rows"]:
        falls = r.get("falls") or {}
        if falls.get("from_why"):
            console.print(f"[dim]  {r['symbol']}: prices from {falls['from']} ({falls['from_why']})[/dim]")
        elif falls.get("short_history"):
            console.print(f"[dim]  {r['symbol']}*: prices only from {falls['from']}[/dim]")
    recs = view.get("records") or {}
    read = f"company figures read {recs['as_of']}" if recs.get("as_of") else "no company records configured"
    console.print(f"[dim]  {read}; price history through {hist.get('through') or '—'}[/dim]")
    for w in view.get("warnings", []):
        console.print(f"[yellow]  {w}[/yellow]")


def _render_bad_days(view: dict[str, Any]) -> None:
    w = view["window"]
    console.print(f"\n[bold]FINAL CHECK: BAD DAYS[/bold] · {w['sessions']} sessions {w['start']} → "
                  f"{w['end']} · pass = average move ≥ {view['pass_line']:g}%, judged when clear of "
                  "the noise")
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
            verdict = tst.get("verdict")
            mark = {"pass": "[green]✓[/green]", "fail": "[red]✗[/red]", "no clear move": "[dim]~[/dim]"}.get(
                verdict or "", "")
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
    g = s["weight_by_grade"]
    console.print(f"  Of {s['held_weight_pct']:.1f}% held: [green]{g['strong']:.1f}% passes every clear "
                  f"test[/green] ({', '.join(s['passing']) or 'none'}) · "
                  f"[yellow]{g['mixed']:.1f}% fails one[/yellow] · "
                  f"[red]{g['weak']:.1f}% fails two or more[/red]", highlight=False)
    for row in view["rows"]:
        if row["available"] and row["data_note"]:
            console.print(f"[yellow]  {row['symbol']}: {row['data_note']}[/yellow]")
    console.print(f"[dim]  ~ no clear move (inside two standard errors of zero) · Corr = correlation of "
                  f"daily moves to {view['corr_to']} · ⊘ screened out · * the bank entry predates the "
                  "company's latest report[/dim]")
    for n in view["notes"]:
        console.print(f"[dim]  {n}[/dim]")
