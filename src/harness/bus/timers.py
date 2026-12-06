"""The timers roll-up — one watch-floor entry for every scheduled job the operator names.

A standing agent reports its own failures on the bus. Two failures cannot be self-reported, because
the job never starts: the scheduler has stopped starting it (launchd records a start that failed and
does not try again), or the job is installed but not loaded. Both are silent until someone looks.
This module looks: it asks the scheduler for the facts and folds them into one `AgentHealth`, red
when a job is in either state.

A job whose last run exited non-zero is listed in the detail and does not turn the entry red: that
run could speak, and its own report is on the bus.

Opt-in and model-free. `watchmen.timers` in the overlay lists label fragments to watch (a job
matches when its label contains one). Without the key there is no entry. `watchmen.timers_sample`
supplies canned facts instead of reading the scheduler, so a sample pack can show the entry.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from pydantic import BaseModel

from harness.paths import launch_agents_dir

REFUSED = "spawn failed"  # launchd's job state after a start it could not perform


class TimerFact(BaseModel):
    """What the scheduler knows about one job."""

    label: str
    loaded: bool = True
    state: str = ""  # the scheduler's own word: "running", "exited", "spawn failed", …
    last_exit: int | None = None


def _matches(label: str, fragments: list[str]) -> bool:
    return any(f and f in label for f in fragments)


_JOB_STATE = re.compile(r"^\s*job state = (.+)$", re.M)
_STATE = re.compile(r"^\s*state = (.+)$", re.M)
_LAST_EXIT = re.compile(r"^\s*last exit code = (-?\d+)", re.M)


def parse_print(label: str, text: str) -> TimerFact:
    """One job's `launchctl print` output as a fact. `job state` is the precise field; the first
    `state` line is the fallback on a system that prints no job state."""
    job_state = _JOB_STATE.search(text)
    state = job_state or _STATE.search(text)
    last = _LAST_EXIT.search(text)
    return TimerFact(
        label=label, state=state.group(1).strip() if state else "",
        last_exit=int(last.group(1)) if last else None,
    )


def read_launchd(fragments: list[str], agents_dir: Path | None = None) -> list[TimerFact]:
    """Every matching job that is loaded, plus every matching plist that is installed and not
    loaded. Empty off macOS or when the scheduler cannot be read: no facts, no entry."""
    if sys.platform != "darwin" or not fragments:
        return []
    domain = f"gui/{os.getuid()}"
    try:
        listing = subprocess.run(
            ["launchctl", "list"], capture_output=True, text=True, timeout=10, check=False
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    loaded = sorted({
        parts[2] for line in listing.splitlines()[1:]
        if len(parts := line.split("\t")) == 3 and _matches(parts[2], fragments)
        and not parts[2].startswith("application.")  # a running app, not a job
    })
    facts: list[TimerFact] = []
    for label in loaded:
        try:
            text = subprocess.run(
                ["launchctl", "print", f"{domain}/{label}"],
                capture_output=True, text=True, timeout=10, check=False,
            ).stdout
        except (OSError, subprocess.SubprocessError):
            text = ""
        facts.append(parse_print(label, text))
    agents_dir = agents_dir or launch_agents_dir()
    for plist in sorted(agents_dir.glob("*.plist")) if agents_dir.is_dir() else []:
        label = _plist_label(plist)
        if label and label not in loaded and _matches(label, fragments):
            facts.append(TimerFact(label=label, loaded=False, state="not loaded"))
    return facts


def _plist_label(plist: Path) -> str:
    """A job file's Label, read with the system's own tool: it accepts files the strict XML parser
    rejects (a comment holding a double hyphen), and launchd loads those files too."""
    try:
        out = subprocess.run(
            ["plutil", "-extract", "Label", "raw", "-o", "-", str(plist)],
            capture_output=True, text=True, timeout=10, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return out.stdout.strip() if out.returncode == 0 else ""


def problem(fact: TimerFact) -> str | None:
    """Why this job cannot run, or None. Only the failures a job cannot report for itself."""
    if not fact.loaded:
        return "installed but not loaded"
    if fact.state == REFUSED:
        return "the scheduler stopped starting it"
    return None


def note(fact: TimerFact) -> str | None:
    """A detail worth showing that is not this entry's alarm: a last run that exited non-zero."""
    if fact.loaded and fact.state not in ("running", REFUSED) and fact.last_exit not in (None, 0):
        return f"last run exited {fact.last_exit}"
    return None


def short(label: str) -> str:
    """The label's last dotted part: enough to tell jobs apart on a chip."""
    return label.rsplit(".", 1)[-1]


def configured_facts() -> list[TimerFact] | None:
    """The facts to show, or None when the operator has not asked for the entry."""
    from harness.settings import overlay_get

    sample = overlay_get("watchmen", "timers_sample")
    if isinstance(sample, list):
        return [TimerFact.model_validate(row) for row in sample if isinstance(row, dict)]
    fragments = overlay_get("watchmen", "timers")
    if not isinstance(fragments, list) or not fragments:
        return None
    return read_launchd([str(f) for f in fragments])
