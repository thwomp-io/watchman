"""Which `hn` commands the console's door may start, and with which flags.

A dashboard names its commands in JSON, and a serve run with `--writes save_dashboard` lets a client
write that JSON. So the door does not trust the dashboard: whatever a widget, a surface or a live
visual names must be on the list of reading verbs here, and may not carry a flag that turns a read into
a write. Producers (the standing agents' own verbs, which publish and commit) are a separate short list,
reached only through the registry, which no door command writes.

Short options are refused whole, so a flag has one spelling to check. Adding a widget over a new verb
means adding the verb here; `tests/test_console_verbs.py` fails when a packaged dashboard names one that
is missing, or when a listed verb grows an option that looks like a write and is not refused.
"""

from __future__ import annotations

from harness.console.errors import CommandError

READ_VERBS: dict[str, frozenset[str]] = {
    "finance": frozenset({
        "allocation", "bars", "calendar", "compare", "concentration", "conditions", "correlate",
        "crashdays", "daygl", "defensive", "dividends", "exposure", "fed", "fund-proxy", "fundamentals",
        "gates", "gauges", "global", "history", "holdings", "holdings-view", "ledger-log", "market", "moves",
        "multiples",
        "networth", "news", "orders", "positions", "projections", "quote", "risk", "scorecards", "screen",
        "session", "shorts", "symbols", "trap-map", "unwind", "watch", "wire",
    }),
    "career": frozenset({
        "applications", "campaign", "comp", "families", "industries", "openings", "pool", "roles",
        "shortlist",
    }),
    "travel": frozenset({
        "air", "bank", "banks", "calendar", "country", "decision", "destination", "destinations", "events",
        "fares", "ferry", "fx", "holidays", "landscape", "nudge", "options", "prefs", "pulse", "quakes",
        "reference", "schedule", "seasonal", "sun", "traffic", "trip-conditions", "trips", "typical",
        "upcoming", "weather",
    }),
    "house": frozenset({"area", "listings", "money", "rate", "sales", "values", "view"}),
    "bus": frozenset({"list", "stats", "watchmen"}),
    "beads": frozenset({"board"}),
}

# Reading verbs that are also groups: a subcommand (`wire read URL`) is a different command.
GROUPS = frozenset({("finance", "wire")})

# Flags that write a file, publish, commit, act on a site, spend a paced refresh, or point the read at
# another directory.
WRITE_FLAGS = frozenset({
    "--commit", "--confirm", "--dest", "--force", "--from-survey", "--log", "--notify", "--out", "--pack",
    "--rebuild", "--refresh", "--refresh-stale", "--report", "--submit", "--write", "--write-yaml", "--yes",
})

PRODUCER_VERBS: dict[str, frozenset[str]] = {
    "finance": frozenset({"pulse"}),
    "travel": frozenset({"pulse"}),
    "career": frozenset({"comp"}),
}


def engine_args(cmd: str, args: list[str]) -> list[str]:
    """The arguments after `hn`. The only two spellings are `hn …` and `uv run hn …`: anything between
    `run` and `hn` would be uv's to execute."""
    if cmd == "hn":
        return args
    if cmd == "uv" and args[:2] == ["run", "hn"]:
        return args[2:]
    raise CommandError(f"command not allowlisted: {cmd} {' '.join(args[:2])}")


def _private_verbs() -> dict[str, frozenset[str]]:
    """Verbs the private extension package offers the console (its `CONSOLE_VERBS`). Imported here
    because the CLI imports the lanes, not the door."""
    from harness.cli import PRIVATE_CONSOLE_VERBS

    return PRIVATE_CONSOLE_VERBS


def _named(args: list[str]) -> tuple[str, str]:
    lane = args[0] if args else ""
    verb = args[1] if len(args) > 1 else ""
    return lane, verb


def check_read(cmd: str, args: list[str]) -> None:
    """Refuse anything that is not a listed reading verb without a write flag."""
    words = engine_args(cmd, args)
    lane, verb = _named(words)
    listed = READ_VERBS.get(lane) or _private_verbs().get(lane)
    if listed is None:
        raise CommandError(f"lane not allowlisted: {lane or '(none)'}")
    if verb not in listed:
        raise CommandError(f"verb not allowlisted for the console: hn {lane} {verb}".rstrip())
    if (lane, verb) in GROUPS and len(words) > 2 and not words[2].startswith("-"):
        raise CommandError(f"verb not allowlisted for the console: hn {lane} {verb} {words[2]}")
    for arg in words[2:]:
        if arg.startswith("-") and not arg.startswith("--"):
            raise CommandError(f"hn {lane} {verb}: use the long form of {arg[:2]} in a dashboard")
        if arg.split("=", 1)[0] in WRITE_FLAGS:
            raise CommandError(f"hn {lane} {verb}: {arg.split('=', 1)[0]} is not allowed from the console")


def check_producer(cmd: str, args: list[str]) -> None:
    lane, verb = _named(engine_args(cmd, args))
    if verb not in PRODUCER_VERBS.get(lane, frozenset()):
        raise CommandError(f"not a producer verb: hn {lane} {verb}".rstrip())


def check_dashboard(dashboard: dict[str, object]) -> None:
    """Every command a dashboard names, checked before it is saved, so the refusal comes at the edit."""
    widgets = dashboard.get("widgets") or []
    for widget in widgets if isinstance(widgets, list) else []:
        source = widget.get("source") if isinstance(widget, dict) else None
        if isinstance(source, dict) and source.get("type") == "command":
            args = source.get("args") or []
            if not isinstance(args, list):
                raise CommandError(f"widget {widget.get('id')}: args must be a list")
            try:
                check_read(str(source.get("cmd", "")), [str(a) for a in args])
            except CommandError as exc:
                raise CommandError(f"widget {widget.get('id')}: {exc}") from exc
