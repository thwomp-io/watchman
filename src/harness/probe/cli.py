"""`hn probe`: fetch the configured URLs, record what happened, and report on the record."""

from __future__ import annotations

from datetime import timedelta

import typer

from harness._cli import ReportingGroup
from harness.console_out import VerbConsole
from harness.errors import HarnessError
from harness.jobs import Job, unattended

app = typer.Typer(
    cls=ReportingGroup,
    add_completion=False,
    no_args_is_help=True,
    help="Availability and latency of the HTTP services this install runs: probe them on a timer, "
    "then read the percentages and percentiles.",
)
console = VerbConsole()


def _say(text: str) -> None:
    """One plain line: no markup, no highlighting, and never wrapped (a log or a pipe reads it)."""
    console.print(text, highlight=False, markup=False, soft_wrap=True)

_NO_TARGETS = "Add a `targets` list under probe.global_settings in harness.yaml: each entry a name and a url."


# Fires every minute and keeps its results in its own store, so it has no run log: a run that
# cannot work is one bus event for the day.
PROBE_JOB = Job(id="probe", lane="ops", label="The probe")


def _fmt(value: float | None, unit: str = "") -> str:
    return "—" if value is None else f"{value:g}{unit}"


@app.command()
def run(
    force: bool = typer.Option(False, "--force", help="Probe every target now, due or not"),
    notify: bool = typer.Option(
        False, "--notify", help="If the run itself cannot work, say so on the bus (once a day)"
    ),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Probe each target that is due, once, and record the result.

    Meant for a timer that fires every minute: a target with a longer interval is skipped until
    its time. A failed fetch is a recorded result, not a failed run."""
    from harness.probe import core
    from harness.settings import overlay_get

    with unattended(PROBE_JOB, report=notify, kind="probe-broken", title="The probe cannot run"):
        targets = core.load_targets(overlay_get("probe", "targets"))
        if not targets:
            raise HarnessError("no probe targets are configured", hint=_NO_TARGETS)
        keep = overlay_get("probe", "keep_days", default=core.DEFAULT_KEEP_DAYS)
        results = core.run(
            targets, force=force, keep_days=keep if isinstance(keep, int) else core.DEFAULT_KEEP_DAYS
        )
    if as_json:
        console.print_json(data=[r.model_dump() for r in results])
        return
    for r in results:
        state = "ok " if r.ok else f"FAIL {r.error}"
        _say(
            f"{r.target:<24} {state:<14} {r.status or '—':>3}  ttfb {_fmt(r.ttfb_ms, 'ms'):>9}  "
            f"total {_fmt(r.total_ms, 'ms'):>9}  {r.bytes:>9,} B  http/{r.http_version or '—'} "
            f"{r.encoding or 'identity'}" + (f"  [{r.marked}]" if r.marked else ""),
        )
    if not results:
        _say("nothing due")


@app.command()
def mark(
    label: str = typer.Argument(..., help="What is about to happen, in a word (deploy, drill)"),
    minutes: float = typer.Option(3.0, "--minutes", help="How long the window lasts from now"),
) -> None:
    """Announce an interruption starting now, so the report counts its probes apart from outages."""
    from harness.probe import core

    row = core.mark(label, minutes)
    _say(f"marked {row.label}: {row.start} to {row.end}")


@app.command()
def report(
    days: float = typer.Option(7.0, "--days", help="How far back the window reaches"),
    daily: bool = typer.Option(False, "--daily", help="Also print one line per target per day"),
    as_json: bool = typer.Option(False, "--json"),
) -> None:
    """Availability and first-byte percentiles per target over the window, and every failure.

    Availability counts probes outside announced windows (`hn probe mark`); those inside are
    listed beside it. Percentiles are over the fetches that succeeded. Days are UTC."""
    from harness.probe import core

    found = core.report(since=core.now_utc() - timedelta(days=days))
    if as_json:
        console.print_json(found.model_dump_json())
        return
    if not found.targets:
        _say("no probes recorded in the window")
        return

    def line(s: core.Stats) -> str:
        cert = f"  cert {s.cert_days:g}d" if s.cert_days is not None else ""
        announced = f"  announced {s.announced_failed}/{s.announced} failed" if s.announced else ""
        return (
            f"{s.target:<24} {_fmt(s.availability, '%'):>8}  {s.failed}/{s.probes} failed  "
            f"ttfb p50 {_fmt(s.ttfb_p50)} p95 {_fmt(s.ttfb_p95)} p99 {_fmt(s.ttfb_p99)} ms  "
            f"total p50 {_fmt(s.total_p50)} p95 {_fmt(s.total_p95)} ms  {s.bytes:,} B  "
            f"http/{s.http_version or '—'} {s.encoding or 'identity'}{cert}{announced}"
        )

    _say(f"probe · {found.since} to {found.until}")
    for s in found.targets:
        _say(line(s))
    if daily:
        day = ""
        for s in found.days:
            if s.window != day:
                day = s.window
                _say(f"\n{day}")
            _say("  " + line(s))
    if found.marks:
        _say("\nannounced windows")
        for m in found.marks:
            _say(f"  {m.start} to {m.end}  {m.label}")
    if found.failures:
        _say(f"\nfailures ({len(found.failures)})")
        for r in found.failures[-50:]:
            where = f"  [{r.marked}]" if r.marked else ""
            _say(f"  {r.ts}  {r.target:<24} {r.error}{where}")
        if len(found.failures) > 50:
            _say(f"  … the newest 50 of {len(found.failures)}; --json has them all")
