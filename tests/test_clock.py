"""The one clock: the machine's by default, one instant when pinned, and what pins it."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from harness import clock, packs
from harness.console import scenario

PIN = "2026-12-04T12:30:00-05:00"


@pytest.fixture(autouse=True)
def _unpinned(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv(clock.ENV, raising=False)
    clock.use(None)
    yield
    clock.use(None)


def test_unpinned_clock_is_the_machines() -> None:
    before = datetime.now(UTC)
    assert clock.pinned() is None
    assert before <= clock.now(UTC) <= datetime.now(UTC)
    assert clock.now().tzinfo is None
    assert clock.today() in {before.astimezone().date(), datetime.now().date()}


def test_env_pins_every_reading_to_the_pins_own_wall_time(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(clock.ENV, PIN)
    assert clock.now(UTC) == datetime(2026, 12, 4, 17, 30, tzinfo=UTC)
    # naive and today() are the wall time at the pin's offset, whatever zone this machine is in
    assert clock.now() == datetime(2026, 12, 4, 12, 30)
    assert clock.today() == date(2026, 12, 4)
    tokyo = timezone(timedelta(hours=9))
    assert clock.now(tokyo).date() == date(2026, 12, 5)
    assert clock.now() == clock.now()  # it does not tick


def test_real_now_ignores_the_pin(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(clock.ENV, PIN)
    assert abs((clock.real_now(UTC) - datetime.now(UTC)).total_seconds()) < 5


def test_an_unreadable_pin_is_an_error_not_today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(clock.ENV, "next tuesday")
    with pytest.raises(ValueError, match="HARNESS_NOW"):
        clock.today()


def test_a_registered_source_is_asked_on_every_call_and_env_wins(monkeypatch: pytest.MonkeyPatch) -> None:
    answers = iter([clock.parse(PIN), None])
    clock.use(lambda: next(answers))
    assert clock.today() == date(2026, 12, 4)
    assert clock.pinned() is None  # the source's second answer: unpinned again, no restart
    clock.use(lambda: clock.parse(PIN))
    monkeypatch.setenv(clock.ENV, "2030-01-01T00:00:00+00:00")
    assert clock.today() == date(2030, 1, 1)


def _pack(tmp_path: Path, as_of: str | None) -> Path:
    pack = tmp_path / "packs" / "p"
    pack.mkdir(parents=True)
    (pack / "pack.yaml").write_text("name: p\n" + (f'as_of: "{as_of}"\n' if as_of else ""))
    return pack


def test_loading_a_pack_pins_the_clock_to_its_moment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    pack = _pack(tmp_path, PIN)
    assert packs.pack_as_of(pack) == PIN
    monkeypatch.setenv(clock.ENV, "")
    packs.pin_clock(pack)
    assert clock.today() == date(2026, 12, 4)
    # a caller's own pin is kept
    monkeypatch.setenv(clock.ENV, "2030-01-01T00:00:00+00:00")
    packs.pin_clock(pack)
    assert clock.today() == date(2030, 1, 1)


def test_a_pack_with_no_moment_leaves_the_clock_alone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pack = _pack(tmp_path, None)
    monkeypatch.setenv(clock.ENV, "")
    packs.pin_clock(pack)
    assert packs.pack_as_of(pack) is None and clock.pinned() is None


def test_a_mistyped_moment_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="as_of"):
        packs.pack_as_of(_pack(tmp_path, "December 4th"))


def test_the_console_pins_spawns_and_itself_only_under_a_sample_pack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    pack = _pack(tmp_path, PIN)
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setattr(scenario, "active_pack", lambda: pack)
    # a personal pack (not under the bundled dir) blends with the real corpus: the real clock
    monkeypatch.setenv("HARNESS_PACKS_DIR", str(tmp_path / "elsewhere"))
    assert scenario.pinned_instant() is None
    assert clock.ENV not in scenario.spawn_env({})
    # the same pack as a bundled sample: spawns and the door's own clock follow its moment
    monkeypatch.setenv("HARNESS_PACKS_DIR", str(tmp_path / "packs"))
    assert scenario.spawn_env({})[clock.ENV] == PIN
    clock.use(scenario.pinned_instant)
    assert clock.today() == date(2026, 12, 4)


def test_every_bundled_pack_states_one_shared_moment() -> None:
    moments = {p.name: packs.pack_as_of(Path(p.path)) for p in packs.discover_bundled_packs()}
    assert moments and all(moments.values()), moments
    assert len(set(moments.values())) == 1, moments  # a persona switch must not jump the date


def test_a_pinned_clock_estimates_prints_from_the_packs_own_scored_prints(tmp_path: Path) -> None:
    from harness.finance.scorecards import next_print_from_cards

    cards = Path(next(p.path for p in packs.discover_bundled_packs() if p.name == "demo-investor"))
    path = cards / "finance" / "print-scorecards.yaml"
    today = date(2026, 8, 24)
    # AAPL last printed 2026-07-30: one quarter on; a print due today stays today, never a quarter out
    assert next_print_from_cards(path, "AAPL", today) == date(2026, 10, 29)
    assert next_print_from_cards(path, "AAPL", date(2026, 10, 29)) == date(2026, 10, 29)
    assert next_print_from_cards(path, "ZZZZ", today) is None
    assert next_print_from_cards(tmp_path / "absent.yaml", "AAPL", today) is None
