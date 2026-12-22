"""The door's command list, from the attacker's side (a client holding the token on a serve that allows
dashboard saves) and against the real CLI and every shipped dashboard."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import click
import pytest
import typer
from starlette.testclient import TestClient

from harness.bus.server import create_app
from harness.cli import app
from harness.console import api, verbs
from harness.console.errors import CommandError
from harness.packs import bundled_packs_dir

AUTH = {"Authorization": "Bearer t"}
DEFAULTS = Path(api.__file__).parent / "defaults"


@pytest.fixture
def spawned(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    monkeypatch.setenv("HARNESS_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("HARNESS_BUS_DB", str(tmp_path / "state" / "bus.db"))
    seen: list[list[str]] = []

    def record(cmd: str, args: list[str], cwd: str, label: str) -> str:
        seen.append([cmd, *args])
        return "{}"

    monkeypatch.setattr(api, "_execute_json_command", record)
    api._spawn_cache.clear()
    return seen


@pytest.fixture
def client(spawned: list[list[str]]) -> TestClient:
    routes = api.console_routes("t", frozenset({"save_dashboard", "run_producer"}))
    return TestClient(create_app(token="t", extra_routes=routes))


def _board(cmd: str, args: list[str]) -> dict[str, Any]:
    source = {"type": "command", "cmd": cmd, "args": args}
    return {"lane": "mine", "widgets": [{"id": "w", "title": "T", "source": source}]}


ATTACKS = [
    ("hn", ["bus", "purge", "--before", "2099-01-01"]),
    ("hn", ["career", "apply", "some-packet", "--submit", "--confirm"]),
    ("hn", ["finance", "log-fill", "ACME"]),
    ("hn", ["finance", "networth", "--log"]),
    ("hn", ["finance", "allocation", "--write", "--dest=/tmp/x"]),
    ("hn", ["finance", "wire", "read", "http://127.0.0.1/"]),
    ("hn", ["travel", "pulse", "--report=/tmp/x"]),
    ("hn", ["mail", "send"]),
    ("hn", ["travel", "events", "-r"]),
    ("hn", ["finance"]),
    ("uv", ["run", "python", "-c", "print(1)", "hn", "finance", "market"]),
    ("uv", ["run", "--with", "evil", "hn", "finance", "market"]),
    ("sh", ["-c", "hn finance market"]),
]


@pytest.mark.parametrize(("cmd", "args"), ATTACKS)
def test_a_writing_widget_is_refused_when_saved_and_when_run(
    client: TestClient, spawned: list[list[str]], tmp_path: Path, cmd: str, args: list[str]
) -> None:
    saved = client.post("/api/invoke/save_dashboard", headers=AUTH, json={"dashboard": _board(cmd, args)})
    assert saved.status_code == 400
    # and if the file got there another way, running it is refused too
    boards = tmp_path / "config" / "dashboards"
    boards.mkdir(parents=True, exist_ok=True)
    (boards / "mine.json").write_text(json.dumps(_board(cmd, args)))
    ran = client.post("/api/invoke/run_widget", headers=AUTH, json={"lane": "mine", "id": "w"})
    assert ran.status_code == 400 and spawned == []


def test_a_reading_widget_saves_and_runs(client: TestClient, spawned: list[list[str]]) -> None:
    board = _board("uv", ["run", "hn", "finance", "market", "--json"])
    assert client.post("/api/invoke/save_dashboard", headers=AUTH, json={"dashboard": board}).is_success
    assert client.post("/api/invoke/run_widget", headers=AUTH, json={"lane": "mine", "id": "w"}).is_success
    assert spawned == [["uv", "run", "hn", "finance", "market", "--json"]]


def test_a_registry_entry_that_is_not_a_producer_does_not_run(client: TestClient, tmp_path: Path) -> None:
    registry = {"producers": [{"id": "p", "label": "P", "cmd": "hn", "args": ["bus", "purge"]}]}
    (tmp_path / "config").mkdir(exist_ok=True)
    (tmp_path / "config" / "bus-app.json").write_text(json.dumps(registry))
    r = client.post("/api/invoke/run_producer", headers=AUTH, json={"id": "p"})
    assert r.status_code == 400 and "not a producer verb" in r.json()["error"]


# ————— the lists against the real CLI and the shipped files ——————————————————————————————————————


def _commands(node: Any) -> Iterator[tuple[str, list[str]]]:
    if isinstance(node, dict):
        if "cmd" in node and isinstance(node.get("args"), list):
            yield str(node["cmd"]), [str(a) for a in node["args"]]
        for value in node.values():
            yield from _commands(value)
    elif isinstance(node, list):
        for value in node:
            yield from _commands(value)


def test_every_shipped_widget_surface_and_producer_is_allowed() -> None:
    registry = json.loads((DEFAULTS / "registry.json").read_text())
    producers = registry.pop("producers")
    boards = [*(DEFAULTS / "dashboards").glob("*.json"), *bundled_packs_dir().glob("*/dashboards/*.json")]
    assert len(boards) > 20
    for source in (registry, *(json.loads(p.read_text()) for p in boards)):
        for cmd, args in _commands(source):
            verbs.check_read(cmd, args)
    for cmd, args in _commands(producers):
        verbs.check_producer(cmd, args)


# Options with a write-like name that only read.
HARMLESS = {"--report-date"}
WRITEISH = ("write", "commit", "notify", "submit", "confirm", "force", "yes", "out", "dest", "save", "push",
            "refresh", "rebuild", "log", "report", "delete", "apply", "publish")


def test_every_listed_verb_exists_and_its_writing_options_are_refused() -> None:
    root = typer.main.get_command(app)
    ctx = click.Context(root)
    for lane, names in verbs.READ_VERBS.items():
        group: Any = root.get_command(ctx, lane)  # type: ignore[attr-defined]
        for name in names:
            command = group.get_command(click.Context(group), name)
            assert command is not None, f"hn {lane} {name} does not exist"
            for param in command.params:
                for opt in getattr(param, "opts", []):
                    words = set(opt.removeprefix("--").split("-"))
                    if opt.startswith("--") and words & set(WRITEISH) and opt not in HARMLESS:
                        assert opt in verbs.WRITE_FLAGS, f"hn {lane} {name} {opt}: refuse or call harmless"


def test_a_private_lane_offers_only_the_verbs_it_names(monkeypatch: pytest.MonkeyPatch) -> None:
    from harness import cli

    monkeypatch.setitem(cli.PRIVATE_CONSOLE_VERBS, "bespoke", frozenset({"list"}))
    verbs.check_read("uv", ["run", "hn", "bespoke", "list", "--json"])
    with pytest.raises(CommandError, match="verb not allowlisted"):
        verbs.check_read("hn", ["bespoke", "destroy"])
    with pytest.raises(CommandError, match="lane not allowlisted"):
        verbs.check_read("hn", ["stranger", "list"])
