"""Every MCP tool against the CLI command of the same name: the two surfaces cannot drift unseen.

A tool and its command are written by hand, twice. Most differences are deliberate: an agent's
tool never writes, never renders, and names a parameter for a model to read. This test makes each
difference a decision. A parameter on one side and not the other must be in `DIFFERENCES` under one
of four reasons; a tool with no command of its name must be in `NO_COMMAND`. A new, unlisted
difference fails, and so does a listed one that no longer exists.

Reasons:
  write    a side effect (a file, a commit, a bus event, a seen-mark): the command only
  render   how the terminal or a dashboard shows it (`--feed`, a sort, a row limit): the command only
  renamed  the same input under another name or shape on the other side
  gap      a read the command offers and no tool does yet (debt, listed so it is visible)
"""

from __future__ import annotations

import asyncio
import importlib
from typing import Any

import pytest
from typer.main import get_command

LANES = {
    "finance": ("harness.finance.mcp_server", "harness.finance.cli"),
    "travel": ("harness.travel.mcp_server", "harness.travel.cli"),
    "career": ("harness.career.mcp_server", "harness.career.cli"),
    "places": ("harness.places.mcp_server", "harness.places.cli"),
    "bus": ("harness.bus.mcp_server", "harness.bus.cli"),
}
OUTPUT_ONLY = {"as_json", "json"}  # a tool always returns data

# tool -> {parameter: reason}. The parameter is named as it appears on the side that has it.
DIFFERENCES: dict[str, dict[str, str]] = {
    "finance_session": {"day": "renamed", "window": "render", "date": "renamed"},
    "finance_networth": {"log": "write"},
    "finance_daygl": {"feed": "renamed"},
    "finance_filing": {"list_docs": "renamed", "list_only": "renamed"},
    "finance_wire_read": {"match": "renamed", "max_chars": "render"},  # match: finance_wire_read_match
    "finance_watch": {"limit": "render", "no_mark": "renamed", "no_ticker_news": "renamed",
                      "mark_seen": "renamed", "news_limit": "renamed"},
    "finance_global": {"section": "renamed", "sections": "renamed"},
    "finance_take_write": {"author": "renamed", "file": "renamed", "tag": "renamed",
                           "body": "renamed", "tags": "renamed"},
    "finance_gauges": {"feed": "render"},
    "finance_projections": {"feed": "render"},
    "finance_defensive": {"feed": "render", "rule": "renamed", "sort": "render",
                          "rules": "renamed"},
    "finance_holdings": {"feed": "render"},
    "travel_schedule": {"no_weather": "renamed", "weather": "renamed"},
    "travel_options": {"check": "render"},  # the tool always returns `problems`
    "travel_calendar": {"frm": "renamed", "to": "renamed", "end_date": "renamed", "start_date": "renamed"},
    "openings": {"write": "write"},
    "comp": {"all_cached": "render", "commit": "write", "dry_run": "write", "lca": "gap",
             "limit": "write", "notify": "write", "pool": "write", "refresh_stale": "write",
             "report": "gap", "source": "render", "state": "gap", "title": "gap"},
    "pool": {"from_survey": "write", "single": "write", "write": "write"},
    "roles": {"board": "render", "limit": "render"},
    "campaign": {"mail_limit": "render"},
    "places_search": {"refresh": "renamed", "yes": "renamed", "spend": "renamed"},
    "places_show": {"yes": "renamed", "spend": "renamed"},
    "bus_list": {"unread": "renamed", "unread_only": "renamed"},
    "bus_ack": {"ack_all": "write", "lane": "write"},
    "bus_publish": {"key": "renamed", "idempotency_key": "renamed"},
}

# Tools shaped for an agent, with no single command of the same name (a different verb name, a
# narrower read of a wider command, or a helper only a model needs).
NO_COMMAND = {
    "finance_resolve_cik", "finance_wire", "finance_watch_peek", "finance_wire_read_match",
    "rank_destinations", "search_flights", "research_flights", "find_hotels", "explore_destinations",
    "serpapi_quota", "read_preferences", "fetch_destination_images", "make_contact_sheet",
    "find_events", "travel_active_decision", "find_trip_events", "find_reference", "list_trips",
    "get_weather", "get_air_quality", "find_food", "get_earthquakes", "fx_rates", "public_holidays",
    "sun_times", "country_facts", "get_traffic", "get_ferry", "read_trip", "make_diagram",
}
REASONS = {"write", "render", "renamed", "gap"}
Survey = tuple[dict[str, set[str]], set[str]]


def _commands(app: Any) -> dict[str, set[str]]:
    """Leaf command name (group path joined with `_`) -> its parameter names."""
    out: dict[str, set[str]] = {}

    def walk(cmd: Any, path: list[str]) -> None:
        subs = getattr(cmd, "commands", None)
        if subs:
            for name, sub in subs.items():
                walk(sub, [*path, name])
        else:
            out["_".join(path).replace("-", "_")] = {p.name for p in cmd.params}

    for name, sub in getattr(get_command(app), "commands", {}).items():
        walk(sub, [name])
    return out


def _survey() -> Survey:
    """({tool: parameters present on exactly one side}, {tools with no command of their name})."""
    differ: dict[str, set[str]] = {}
    orphans: set[str] = set()
    for lane, (mcp_mod, cli_mod) in LANES.items():
        tools = asyncio.run(importlib.import_module(mcp_mod).mcp.list_tools())
        commands = _commands(importlib.import_module(cli_mod).app)
        for tool in tools:
            name = tool.name.removeprefix(f"{lane}_")
            if name not in commands:
                orphans.add(tool.name)
                continue
            theirs = set((tool.input_schema.get("properties") or {}).keys())
            ours = commands[name] - OUTPUT_ONLY
            if ours ^ theirs:
                differ[tool.name] = ours ^ theirs
    return differ, orphans


@pytest.fixture(scope="module")
def survey() -> Survey:
    return _survey()


def test_every_parameter_difference_is_a_listed_decision(survey: Survey) -> None:
    differ, _ = survey
    listed = {tool: set(params) for tool, params in DIFFERENCES.items()}
    unlisted = {t: sorted(p - listed.get(t, set())) for t, p in differ.items() if p - listed.get(t, set())}
    assert not unlisted, f"a tool and its command differ with no stated reason: {unlisted}"
    stale = {t: sorted(p - differ.get(t, set())) for t, p in listed.items() if p - differ.get(t, set())}
    assert not stale, f"listed differences that no longer exist (remove them): {stale}"


def test_every_listed_reason_is_one_of_the_four() -> None:
    bad = {t: r for t, params in DIFFERENCES.items() for r in params.values() if r not in REASONS}
    assert not bad


def test_a_tool_with_no_command_is_a_listed_decision(survey: Survey) -> None:
    _, orphans = survey
    assert orphans - NO_COMMAND == set(), f"new tools with no command of their name: {orphans - NO_COMMAND}"
    assert NO_COMMAND - orphans == set(), f"listed, but a command now exists: {NO_COMMAND - orphans}"


def test_the_valuation_twin_can_choose_its_source() -> None:
    # the command could force the audited path and the tool could not; an agent checking a figure
    # against the filing needs it
    differ, _ = _survey()
    assert "finance_multiples" not in differ
