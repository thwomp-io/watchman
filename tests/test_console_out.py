"""The verbs' console: a program gets the same JSON a reader does, without the highlighter."""

from __future__ import annotations

import io
import json

import pytest
from rich.console import Console

from harness.console_out import VerbConsole


@pytest.mark.parametrize("doc", [
    {"a": [1, 2.5, None, True], "u": "≈ é \"q\" \n [bold]x[/bold]", "n": {}, "l": [], "long": "word " * 60},
    [], "x", 1e-7,
])
def test_piped_json_is_character_for_character_what_rich_writes(doc: object) -> None:
    ours, rich = io.StringIO(), io.StringIO()
    VerbConsole(file=ours, width=80).print_json(json.dumps(doc))
    Console(file=rich, width=80).print_json(json.dumps(doc))
    assert ours.getvalue() == rich.getvalue()


def test_a_terminal_still_gets_colors() -> None:
    out = io.StringIO()
    VerbConsole(file=out, force_terminal=True, color_system="standard", no_color=False).print_json("[1]")
    assert "\x1b[" in out.getvalue()
