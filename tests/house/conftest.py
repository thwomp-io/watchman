"""House tests run on fixtures: a sealed cache and corpus, an invented area, and no network."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from harness.house.config import HouseConfig

LOOP = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]


@pytest.fixture(autouse=True)
def sealed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    for name, folder in (
        ("TRACKER_PATH", "corpus"),
        ("HARNESS_CACHE_DIR", "cache"),
        ("HARNESS_STATE_DIR", "state"),
    ):
        (tmp_path / folder).mkdir()
        monkeypatch.setenv(name, str(tmp_path / folder))
    monkeypatch.setenv("HARNESS_BUS_DB", str(tmp_path / "state" / "bus.db"))
    monkeypatch.delenv("WEIGHTS_PACK", raising=False)

    def refuse(*a: object, **k: object) -> None:
        raise AssertionError("a house test reached the network")

    for verb in ("get", "head", "post", "stream"):
        monkeypatch.setattr(httpx, verb, refuse)


@pytest.fixture
def cfg() -> HouseConfig:
    return HouseConfig.model_validate(
        {
            "area": {"loop": LOOP, "note": "a square"},
            "metro": "Testville, ZZ",
            "money": {
                "accounts": ["broker", "bank"],
                "reserves": [{"label": "a floor", "amount": 100}],
                "paycheck_week": 300,
                "living_month": 1000,
                "rent_month": 500,
                "lumps": [{"month": 2, "amount": 50}],
            },
        }
    )
