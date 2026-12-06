"""The scheduled-job block: the run log, the publish note, the failure report and the wrapper.

Every test runs against a sealed state directory and bus database, so nothing reaches a real log
or a real Inbox."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import click
import pytest

from harness import jobs
from harness.bus.models import EventDraft
from harness.bus.service import BusService
from harness.errors import HarnessError

JOB = jobs.Job(id="demo.job", lane="demo", label="Demo job", log="demo.log")


@pytest.fixture(autouse=True)
def sealed(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("HARNESS_BUS_DB", str(tmp_path / "state" / "bus.db"))
    return tmp_path / "state"


def _events() -> list[dict[str, object]]:
    bus = BusService()
    try:
        return [e.model_dump() for e in bus.list_events(limit=50)]
    finally:
        bus.close()


def test_log_line_stamps_and_appends(sealed: Path) -> None:
    jobs.log_line(JOB, "quiet", now=datetime(2026, 12, 5, 6, 48))
    jobs.log_line(JOB, "2 flag(s)", now=datetime(2026, 12, 5, 7, 33))
    assert (sealed / "demo.log").read_text() == "2026-12-05 06:48 quiet\n2026-12-05 07:33 2 flag(s)\n"


def test_a_job_with_no_log_writes_none(sealed: Path) -> None:
    jobs.log_line(jobs.Job(id="x", lane="ops", label="X"), "anything")
    assert not sealed.exists() or not any(sealed.glob("*.log"))


def test_publish_note_counts_published_and_duplicates() -> None:
    draft = EventDraft(producer="demo.job", lane="demo", kind="k", subject="s", title="t")
    assert jobs.publish_note([draft]) == "bus: 1 published, 0 dup"
    assert jobs.publish_note([draft]) == "bus: 0 published, 1 dup"
    assert jobs.publish_note([]) == "bus: 0 published, 0 dup"


def test_publish_note_turns_a_bus_failure_into_the_note(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*a: object, **k: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(BusService, "publish_many", broken)
    draft = EventDraft(producer="demo.job", lane="demo", kind="k", title="t")
    assert jobs.publish_note([draft]) == "bus ERROR: disk full"


def test_report_failure_logs_and_pages_once_a_day(sealed: Path) -> None:
    day = date(2026, 12, 5)
    jobs.report_failure(JOB, "the source is down", day=day)
    jobs.report_failure(JOB, "the source is down", day=day)  # a later slot the same day
    events = [e for e in _events() if e["producer"] == "demo.job"]
    assert len(events) == 1
    assert events[0]["title"] == "Demo job did not run" and events[0]["severity"] == "warn"
    assert events[0]["kind"] == "run_failed" and events[0]["body"] == "the source is down"
    lines = (sealed / "demo.log").read_text().splitlines()
    assert len(lines) == 2 and all("FAILED: the source is down" in ln for ln in lines)


def test_report_failure_never_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(*a: object, **k: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(BusService, "publish_many", broken)
    jobs.report_failure(JOB, "reason")  # the bus is down too: still no exception


def test_unattended_reports_then_re_raises(sealed: Path) -> None:
    with pytest.raises(HarnessError), jobs.unattended(JOB, report=True, kind="custom", title="It broke"):
        raise HarnessError("no key", hint="Set the key.")
    event = next(e for e in _events() if e["producer"] == "demo.job")
    assert event["title"] == "It broke" and event["kind"] == "custom"
    assert event["body"] == "no key Set the key."  # the hint travels with the message


def test_unattended_reports_a_bug_too_and_names_a_messageless_one(sealed: Path) -> None:
    with pytest.raises(KeyError), jobs.unattended(JOB, report=True):
        raise KeyError
    assert next(e for e in _events() if e["producer"] == "demo.job")["body"] == "KeyError"


def test_unattended_without_report_stays_silent(sealed: Path) -> None:
    with pytest.raises(ValueError, match="x"), jobs.unattended(JOB, report=False):
        raise ValueError("x")
    assert not _events() and not (sealed / "demo.log").exists()


def test_a_deliberate_exit_is_not_a_failure(sealed: Path) -> None:
    with pytest.raises(click.exceptions.Exit), jobs.unattended(JOB, report=True):
        raise click.exceptions.Exit(0)
    assert not _events()
