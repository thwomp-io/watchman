"""The console every verb prints through: Rich for a person, plain text for a program.

Rich's `print_json` parses the document, highlights every token and wraps it, which is what a reader at
a terminal wants. Down a pipe the colors are dropped again, so the work only costs time: three
quarters of a second on a 600 KB answer. Away from a terminal this writes the same characters at once.
"""

from __future__ import annotations

import json
from typing import Any

from rich.console import Console


class VerbConsole(Console):
    """`Console`, with a direct `print_json` when the output is not a terminal."""

    def print_json(self, json_text: str | None = None, *, data: Any = None, **kwargs: Any) -> None:  # type: ignore[override]
        if self.is_terminal or kwargs:
            super().print_json(json_text, data=data, **kwargs)
            return
        document = data if json_text is None else json.loads(json_text)
        self.file.write(json.dumps(document, indent=2, ensure_ascii=False) + "\n")
