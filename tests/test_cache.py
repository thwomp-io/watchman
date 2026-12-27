"""The cache building blocks: plain JSON files, the state-file base and the response cache.

The key pin matters most: the response cache's file names are a hash of the request parameters, so
a change to the formula would orphan every stored response and spend quota to refill them."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from harness.cache import ResponseCache, StateFile, is_fresh, read_json, write_json


def test_read_json_defaults_on_missing_malformed_or_foreign_shape(tmp_path: Path) -> None:
    p = tmp_path / "c.json"
    assert read_json(p, {}) == {}
    p.write_text("{not json")
    assert read_json(p, {"d": 1}) == {"d": 1}
    p.write_text("[1, 2]")
    assert read_json(p, {}) == {} and read_json(p, []) == [1, 2]


def test_write_json_is_atomic_bounded_and_makes_its_folder(tmp_path: Path) -> None:
    p = tmp_path / "deep" / "c.json"
    write_json(p, {str(i): i for i in range(10)}, keep_last=3)
    assert read_json(p, {}) == {"7": 7, "8": 8, "9": 9}  # the newest three, insertion order
    write_json(p, list(range(10)), keep_last=2)
    assert read_json(p, []) == [8, 9]
    assert [f.name for f in p.parent.iterdir()] == ["c.json"]  # no temp file left behind


def test_is_fresh(tmp_path: Path) -> None:
    p = tmp_path / "f"
    assert not is_fresh(p, 60)
    p.write_text("x")
    assert is_fresh(p, 60)
    old = time.time() - 120
    os.utime(p, (old, old))
    assert not is_fresh(p, 60)


class _Counter(StateFile):
    filename = "counter.json"
    n: int = 0


def test_state_file_round_trips_and_an_unreadable_file_is_a_fresh_model(tmp_path: Path) -> None:
    p = tmp_path / "counter.json"
    assert _Counter.load(p).n == 0
    _Counter(n=4).save(p)
    assert _Counter.load(p).n == 4
    p.write_text('{"n": "many"}')  # not this shape
    assert _Counter.load(p).n == 0


def test_response_cache_key_is_pinned() -> None:
    params = {"engine": "google_maps", "q": "restaurants in Springfield", "hl": "en"}
    assert ResponseCache.key(params) == ResponseCache.key(dict(reversed(list(params.items()))))
    assert ResponseCache.key(params) == "beefed6955ffd33ec3ae8c79b9bf107bff273b8e"


def test_response_cache_serves_fresh_entries_and_counts_them(tmp_path: Path) -> None:
    cache, calls = ResponseCache(tmp_path / "r", ttl_s=60), []

    def source(p: dict[str, object]) -> dict[str, object]:
        calls.append(p)
        return {"n": len(calls)}

    params = {"q": "a"}
    assert not cache.has_fresh(params)
    assert cache.fetch(params, source) == ({"n": 1}, False)
    assert cache.has_fresh(params) and cache.hits == 0  # asking spends and counts nothing
    assert cache.fetch(params, source) == ({"n": 1}, True) and cache.hits == 1
    assert cache.fetch(params, source, refresh=True) == ({"n": 2}, False)
    old = time.time() - 120
    os.utime(cache.path(params), (old, old))
    assert cache.fetch(params, source) == ({"n": 3}, False)  # expired by age
    assert len(calls) == 3


def test_response_cache_can_decline_to_keep_a_response(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path / "r", ttl_s=60)
    raw, from_cache = cache.fetch({"q": "a"}, lambda p: {"error": "quota"}, keep=lambda r: not r.get("error"))
    assert raw == {"error": "quota"} and not from_cache and not cache.has_fresh({"q": "a"})


def test_response_cache_entries_skip_unreadable_files(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path / "r", ttl_s=60)
    assert list(cache.entries()) == []  # no folder yet
    cache.fetch({"q": "a"}, lambda p: {"ok": 1})
    (cache.directory / "zz-broken.json").write_text("{nope")
    assert list(cache.entries()) == [{"ok": 1}]


def test_a_source_that_raises_stores_nothing(tmp_path: Path) -> None:
    cache = ResponseCache(tmp_path / "r", ttl_s=60)

    def boom(p: dict[str, object]) -> dict[str, object]:
        raise RuntimeError("down")

    with pytest.raises(RuntimeError):
        cache.fetch({"q": "a"}, boom)
    assert not cache.has_fresh({"q": "a"})


def test_prune_removes_only_this_caches_expired_files(tmp_path: Path) -> None:
    import os

    cache = ResponseCache(tmp_path / "c", 100)
    for n in (1, 2):
        cache.fetch({"n": n}, lambda p: p)
    os.utime(cache.path({"n": 1}), (0, 0))
    (tmp_path / "c" / "notes.txt").write_text("not ours")
    cache.prune()
    assert not cache.has_fresh({"n": 1}) and cache.has_fresh({"n": 2})
    assert sorted(p.suffix for p in (tmp_path / "c").iterdir()) == [".json", ".txt"]
