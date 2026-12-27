"""Suite-wide fixtures."""

from __future__ import annotations

from collections.abc import Iterator

import pytest

from harness import clock


@pytest.fixture(autouse=True)
def _no_exchange_calendar(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test asks the market-data provider for an exchange calendar: with a key in the shell a
    global read would otherwise reach the network. A test that wants one passes its own provider."""
    from harness.finance import venue_calendar

    monkeypatch.setattr(venue_calendar, "_build_provider", lambda: None)


@pytest.fixture(autouse=True)
def _own_cache(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """No test reads or writes this machine's cache: a kept answer would hide a request from the test
    that expects one, and a fixture's answer would reach the real console."""
    monkeypatch.setenv("HARNESS_CACHE_DIR", str(tmp_path_factory.mktemp("cache")))


@pytest.fixture(autouse=True)
def _real_clock(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Every test starts on the machine's clock. Loading a sample pack pins the process's clock
    (`HARNESS_NOW`), and a pin left behind would date every later test in the run."""
    monkeypatch.delenv(clock.ENV, raising=False)
    clock.use(None)
    yield
    clock.use(None)
    # monkeypatch restores the variable's absence even when the test's own code set it
    monkeypatch.delenv(clock.ENV, raising=False)
