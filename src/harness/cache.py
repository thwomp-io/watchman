"""The cache building blocks — every on-disk cache and state file is one of three shapes.

A lane picks the shape and supplies only what is its own (the file name, the time to live, what a
record holds); reading, writing, expiry and failure handling live here once:

- **`read_json` / `write_json`** — a plain JSON file. A missing, unreadable or malformed file reads
  as the caller's default (a cache that cannot be read is an empty cache, never an error), and a
  write replaces the file atomically so a reader never sees half of one. `keep_last` bounds a
  mapping that only grows.
- **`StateFile`** — a pydantic model persisted as one JSON file under the cache directory, for state
  with a shape worth validating.
- **`ResponseCache`** — a directory of raw provider responses, one file per request, keyed by a hash
  of the request parameters and expired by file age. `fetch` is the whole pattern: serve a fresh
  entry at zero cost, otherwise call the source and keep what it returned.

Everything resolves under `harness.paths.cache_file`, so a sealed or sandboxed run never touches
the operator's real cache.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, ClassVar, Self

from pydantic import BaseModel

from harness.paths import cache_file


def read_json[T](path: Path, default: T) -> T:
    """The file's JSON, or `default` when it is missing, unreadable, not JSON, or not the same
    container type as `default` (a list where a mapping was expected is a foreign file)."""
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return default
    return data if isinstance(data, type(default)) else default


def write_json(path: Path, data: Any, *, keep_last: int | None = None) -> None:
    """Write `data` as JSON, replacing the file atomically. `keep_last` keeps only the newest N
    entries of a mapping (insertion order) or a list, so a cache that only grows stays bounded."""
    if keep_last is not None:
        if isinstance(data, dict):
            data = dict(list(data.items())[-keep_last:])
        elif isinstance(data, list):
            data = data[-keep_last:]
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)


def is_fresh(path: Path, ttl_s: float) -> bool:
    """Was `path` written within the last `ttl_s` seconds? A missing file is not fresh."""
    try:
        return (time.time() - path.stat().st_mtime) < ttl_s
    except OSError:
        return False


class StateFile(BaseModel):
    """A model persisted as one JSON file under the cache directory."""

    filename: ClassVar[str]

    @classmethod
    def load(cls, path: Path | None = None) -> Self:
        path = path or cache_file(cls.filename)
        try:
            return cls.model_validate(json.loads(path.read_text()))
        except (OSError, ValueError):  # missing, unreadable, not JSON, or not this shape
            return cls()

    def save(self, path: Path | None = None) -> None:
        path = path or cache_file(self.filename)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(self.model_dump_json())


class ResponseCache:
    """Raw provider responses on disk: one JSON file per request, keyed by the request parameters,
    fresh for `ttl_s` seconds after it was written. `hits` counts the requests served from disk."""

    def __init__(self, directory: Path, ttl_s: float) -> None:
        self.directory = directory
        self.ttl_s = ttl_s
        self.hits = 0

    @staticmethod
    def key(params: dict[str, Any]) -> str:
        return hashlib.sha1(json.dumps(params, sort_keys=True).encode()).hexdigest()

    def path(self, params: dict[str, Any]) -> Path:
        return self.directory / f"{self.key(params)}.json"

    def has_fresh(self, params: dict[str, Any]) -> bool:
        """Would `params` be served from disk? Spends nothing and counts nothing."""
        return is_fresh(self.path(params), self.ttl_s)

    def fetch(
        self,
        params: dict[str, Any],
        source: Callable[[dict[str, Any]], dict[str, Any]],
        *,
        refresh: bool = False,
        keep: Callable[[dict[str, Any]], bool] | None = None,
    ) -> tuple[dict[str, Any], bool]:
        """(response, from_cache). A fresh entry is served from disk; otherwise `source(params)` is
        called and its response kept. `refresh` skips the disk read. `keep` can decline to store a
        response (an error payload), which is still returned."""
        path = self.path(params)
        if not refresh and is_fresh(path, self.ttl_s):
            self.hits += 1
            return json.loads(path.read_text()), True
        raw = source(params)
        if keep is None or keep(raw):
            self.directory.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(raw))
        return raw, False

    def prune(self) -> None:
        """Delete this cache's own files that are past their time. For a cache whose keys carry dates,
        which would otherwise grow by a day's worth every day."""
        for path in self.directory.glob("*.json"):
            if not is_fresh(path, self.ttl_s):
                path.unlink(missing_ok=True)

    def entries(self) -> Iterator[Any]:
        """Every stored response, any age, in file-name order; an unreadable file is skipped."""
        if not self.directory.is_dir():
            return
        for path in sorted(self.directory.glob("*.json")):
            try:
                yield json.loads(path.read_text())
            except (OSError, ValueError):
                continue
