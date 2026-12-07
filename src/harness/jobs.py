"""The scheduled-job building block — what every unattended run needs, written once.

A verb that a timer fires declares a `Job` (its id, lane, label and run-log file) and gets:

- **`log_line`** — one timestamped line in the job's run log, the did-it-run audit.
- **`publish_note`** — publish drafts to the bus and return the note for that log line
  ("bus: N published, M dup"). A bus failure becomes the note, never an exception: one dead layer
  must not end a standing run.
- **`report_failure`** — the run itself could not work: one line in the log and one event on the
  bus for the day (a later run that fails the same way is a duplicate, not a second page).
- **`unattended`** — a context manager around the run. Any exception inside it, preflight
  included, is reported and re-raised, so the scheduler's exit code and the Inbox both say so.

Nothing here raises on its own account: reporting a failure must not become a second one. The bus
is the only human transport; a job adds no other.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING

import click

from harness import clock
from harness.errors import HarnessError

if TYPE_CHECKING:
    from harness.bus.models import EventDraft, Severity

FAILED = "FAILED: "  # a run-log line that starts with this records a run that did not do its work


@dataclass(frozen=True)
class Job:
    id: str  # the bus producer and the prefix of its failure key, e.g. "finance.pulse"
    lane: str
    label: str  # as a reader knows it; a failure reads "<label> did not run"
    log: str = ""  # the run-log file name under the state directory; empty for a job that keeps none

    @property
    def log_path(self) -> Path:
        from harness.bus.store import harness_state_dir

        return harness_state_dir() / self.log


def log_line(job: Job, text: str, *, now: datetime | None = None) -> None:
    """Append "YYYY-MM-DD HH:MM <text>" to the job's run log. Never raises."""
    if not job.log:
        return
    try:
        path = job.log_path
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as fh:
            fh.write(f"{(now or clock.real_now()).strftime('%Y-%m-%d %H:%M')} {text}\n")
    except OSError:
        pass


def publish_note(drafts: Sequence[EventDraft]) -> str:
    """Publish `drafts`; return "bus: N published, M dup", or "bus ERROR: …" when the bus failed."""
    try:
        from harness.bus.service import BusService

        results = BusService().publish_many(list(drafts))
        published = sum(1 for r in results if r.status == "published")
        return f"bus: {published} published, {len(results) - published} dup"
    except Exception as e:  # noqa: BLE001 — a standing run must survive any bus failure
        return f"bus ERROR: {e}"


def report_failure(
    job: Job,
    reason: str,
    *,
    kind: str = "run_failed",
    title: str | None = None,
    subject: str = "",
    severity: Severity = "warn",
    day: date | None = None,
) -> None:
    """The run could not do its work: one log line and one bus event for the day. Never raises."""
    day = day or clock.today()
    log_line(job, f"{FAILED}{reason[:300]}")
    try:
        from harness.bus.models import EventDraft
        from harness.bus.service import BusService

        BusService().publish_many([EventDraft(
            producer=job.id, lane=job.lane, kind=kind, subject=subject,
            title=title or f"{job.label} did not run", body=reason[:1000], severity=severity,
            payload={"as_of": day.isoformat()},
            idempotency_key=f"{job.id}:{kind}:{day.isoformat()}",
        )])
    except Exception:  # noqa: BLE001, S110 — reporting a failure must not become a second one
        pass


def describe(exc: BaseException) -> str:
    """An exception as a reader's sentence: the message and its hint, or the type when it has none."""
    text = str(exc) or type(exc).__name__
    hint = getattr(exc, "hint", None) if isinstance(exc, HarnessError) else None
    return f"{text} {hint}" if hint else text


@contextmanager
def unattended(job: Job, *, report: bool, **failure: object) -> Iterator[None]:
    """Run the body as a scheduled job. With `report`, any exception is reported through
    `report_failure` (extra keywords pass to it) and then re-raised. A deliberate exit is not a
    failure and passes through untouched."""
    try:
        yield
    except (click.exceptions.Exit, click.exceptions.Abort):
        raise
    except Exception as exc:
        if report:
            report_failure(job, describe(exc), **failure)  # type: ignore[arg-type]
        raise
