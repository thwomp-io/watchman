"""osv-scanner.toml accepts a Pillow advisory because this package never uses ImageMath. Delete this
file together with that entry once a fixed Pillow is locked."""

from __future__ import annotations

from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"


def test_imagemath_is_never_used() -> None:
    users = [p.name for p in SRC.rglob("*.py") if "ImageMath" in p.read_text(encoding="utf-8")]
    assert users == []
