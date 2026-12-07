"""Dated corpus files whose names and headers come from the clock, never from memory.

A capture block's header says when it was written; a session report's name carries its date. Typed
by hand those drift by minutes or land on the wrong day. These writers build the name and the
header from the clock and leave the words to the caller:

- `append_capture`: add `## Block N — <title> (<day>; block written HH:MM TZ)` to a lane's capture
  file for today, creating the file with its frontmatter first. Block numbers continue from the
  file. A block written after midnight and before `LATE_UNTIL` continues yesterday's file, when
  that file exists and today's does not, and its header says "after midnight".
- `new_report`: create `<reports>/<date>-<lane>-<slug>.md` with frontmatter and a title.
- `append_report`: add `## Addendum N, <day> HH:MM TZ: <title>` to a lane's newest report.

Layout (overridable in `harness.yaml` under `corpus.global_settings`):

    captures: {dir: narratives/captures, lanes: {career: narratives/career/captures}}
    reports: reports/sessions

With nothing configured a lane's captures go to `narratives/<lane>/captures/` when that directory
exists, else `narratives/captures/`.

Every write stays inside the corpus: the directory must be a real directory under the root, a new
file is created exclusively, an append never follows a symlink, and nothing is ever overwritten or
rewritten. The body is appended as given. No git: committing is left to the caller.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path

from harness import clock
from harness.finance.sessions import tz_label
from harness.settings import overlay_get

LATE_UNTIL = time(4, 0)  # before this, a block may continue yesterday's capture file
MAX_BODY_BYTES = 256 * 1024
_LABEL = re.compile(r"^[a-z0-9][a-z0-9-]{0,39}$")
_BLOCK = re.compile(r"^## Block (\d+)\b", re.M)
_ADDENDUM = re.compile(r"^## Addendum (\d+)\b", re.M)


class StampError(ValueError):
    """A write that was refused, with the reason."""


@dataclass
class Stamped:
    path: str  # relative to the corpus root
    header: str  # the line the clock wrote ("" for a new report's title line is the H1)
    created: bool  # the file was created by this call
    number: int = 0  # the block or addendum number (0 for a new report)


def _label(value: str, what: str) -> str:
    v = value.strip().lower()
    if not _LABEL.match(v):
        raise StampError(f"{what} {value!r}: lowercase letters, digits and hyphens, at most 40")
    return v


def slug(title: str) -> str:
    words = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")
    return words[:60].rstrip("-") or "notes"


def _now(now: datetime | None) -> datetime:
    return (now or clock.now()).astimezone()


def _day(d: date) -> str:
    return f"{d:%a} {d.month}/{d.day}"


def _dir(root: Path, rel: Path, *, create: bool) -> Path:
    """`rel` under the corpus root as a real directory inside it (made when `create`)."""
    if rel.is_absolute() or ".." in rel.parts:
        raise StampError(f"{rel}: a directory inside the corpus, written relative to its root")
    target = root / rel
    if target.is_symlink():
        raise StampError(f"{rel} is a symlink; refusing to write through it")
    if not target.exists():
        if not create:
            raise StampError(f"{rel} does not exist in the corpus")
        target.mkdir(parents=True)
    if not target.is_dir() or not target.resolve(strict=True).is_relative_to(root):
        raise StampError(f"{rel} is not a directory inside the corpus")
    return target


def _root(tracker_path: Path) -> Path:
    if clock.pinned() is not None:
        raise StampError("the clock is pinned (a sample pack is loaded): nothing is written")
    try:
        return tracker_path.expanduser().resolve(strict=True)
    except OSError as exc:
        raise StampError(f"no corpus at {tracker_path}") from exc


def _body(body: str) -> str:
    text = body.replace("\r\n", "\n").strip()
    if len(text.encode("utf-8")) > MAX_BODY_BYTES:
        raise StampError(f"the body is over {MAX_BODY_BYTES // 1024} KB")
    return text


def _create(path: Path, text: str, rel: Path) -> None:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, 0o644)
    except FileExistsError as exc:
        raise StampError(f"{rel} already exists; nothing is overwritten") from exc
    except OSError as exc:
        raise StampError(f"could not create {rel}: {exc.strerror}") from exc
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)


def _append(path: Path, text: str, rel: Path) -> None:
    flags = os.O_WRONLY | os.O_APPEND | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags)
    except OSError as exc:
        raise StampError(f"could not append to {rel}: {exc.strerror}") from exc
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)


def _front(fields: list[tuple[str, str]], tags: list[str]) -> str:
    lines = ["---", *(f"{k}: {v}" for k, v in fields), "tags:", *(f"  - {t}" for t in tags), "---", ""]
    return "\n".join(lines) + "\n"


def _tags(first: list[str], more: list[str] | None) -> list[str]:
    out = list(first)
    for t in more or []:
        if t.strip() and (tag := _label(t, "tag")) not in out:
            out.append(tag)
    return out


def captures_dir(root: Path, lane: str) -> Path:
    """Where a lane's captures live, relative to the root: the overlay's choice, else
    `narratives/<lane>/captures` when it exists, else `narratives/captures`."""
    cfg = overlay_get("corpus", "captures", default=None)
    if isinstance(cfg, dict):
        lanes = cfg.get("lanes")
        if isinstance(lanes, dict) and lanes.get(lane):
            return Path(str(lanes[lane]))
        if cfg.get("dir"):
            return Path(str(cfg["dir"]))
    own = Path("narratives") / lane / "captures"
    return own if (root / own).is_dir() else Path("narratives") / "captures"


def reports_dir() -> Path:
    return Path(str(overlay_get("corpus", "reports", default="reports/sessions")))


def append_capture(
    lane: str, title: str, body: str = "", *, tracker_path: Path, name: str = "",
    when: str = "", tags: list[str] | None = None, new_file: bool = False, now: datetime | None = None,
) -> Stamped:
    """Add one clock-stamped block to the lane's capture file for today (see the module)."""
    lane = _label(lane, "lane")
    stem = _label(name, "name") if name.strip() else lane
    if not title.strip():
        raise StampError("a block needs a title")
    root = _root(tracker_path)
    stamp = _now(now)
    rel_dir = captures_dir(root, lane)
    folder = _dir(root, rel_dir, create=True)
    today = stamp.date()
    file_day = today
    todays = folder / f"{stem}-{today.isoformat()}.md"
    yesterdays = folder / f"{stem}-{(today - timedelta(days=1)).isoformat()}.md"
    late = stamp.time() < LATE_UNTIL and not new_file and not todays.exists() and yesterdays.is_file()
    if late:
        file_day = today - timedelta(days=1)
    target = folder / f"{stem}-{file_day.isoformat()}.md"
    rel = rel_dir / target.name
    created = not target.exists()
    number = 1
    if not created:
        if target.is_symlink() or not target.is_file():
            raise StampError(f"{rel} is not a regular file")
        numbers = [int(n) for n in _BLOCK.findall(target.read_text(encoding="utf-8"))]
        number = max(numbers, default=0) + 1
    bits = [_day(today) + (", after midnight" if late else ""), *([when.strip()] if when.strip() else [])]
    written = f"block written {stamp:%H:%M} {tz_label(stamp)}"
    header = f"## Block {number} — {title.strip()} ({', '.join(bits)}; {written})"
    text = _body(body)
    block = header + "\n" + (f"\n{text}\n" if text else "")
    if created:
        front = _front([("date", file_day.isoformat())], _tags([lane, "capture"], tags))
        heading = f"# {stem.replace('-', ' ').capitalize()} capture — {file_day.isoformat()}"
        _create(target, f"{front}{heading}\n\n{block}", rel)
    else:
        _append(target, "\n" + block, rel)
    return Stamped(path=str(rel), header=header, created=created, number=number)


def new_report(
    lane: str, title: str, body: str = "", *, tracker_path: Path, model: str = "",
    tags: list[str] | None = None, now: datetime | None = None,
) -> Stamped:
    """Create a session report named for today, the lane and the title."""
    lane = _label(lane, "lane")
    if not title.strip():
        raise StampError("a report needs a title")
    root = _root(tracker_path)
    stamp = _now(now)
    rel_dir = reports_dir()
    folder = _dir(root, rel_dir, create=True)
    day = stamp.date().isoformat()
    rel = rel_dir / f"{day}-{lane}-{slug(title)}.md"
    fields = [("date", day), ("time", f'"{stamp:%H:%M} {tz_label(stamp)}"'), ("lane", lane)]
    if model.strip():
        fields.append(("model", model.strip()))
    header = f"# {lane} {day}: {title.strip()}"
    text = _body(body)
    front = _front(fields, _tags([lane, "session-report"], tags))
    _create(folder / rel.name, f"{front}{header}\n" + (f"\n{text}\n" if text else ""), rel)
    return Stamped(path=str(rel), header=header, created=True)


_TIME = re.compile(r'^time:\s*"?(\d{1,2}):(\d{2})', re.M)


def _written(path: Path) -> tuple[str, str, str]:
    """When a report was written, for ordering: its file name's date, then the `time` in its
    frontmatter (a report with none sorts before the day's timed ones), then its name."""
    try:
        head = path.read_text(encoding="utf-8")[:600]
    except OSError:
        head = ""
    m = _TIME.search(head)
    return path.name[:10], f"{int(m.group(1)):02d}:{m.group(2)}" if m else "", path.name


def append_report(
    lane: str, title: str, body: str = "", *, tracker_path: Path, to: str = "",
    now: datetime | None = None,
) -> Stamped:
    """Add a clock-stamped addendum to one of the lane's reports: the one written last (by date,
    then the time in its frontmatter: two reports on one day are not ordered by their titles), or
    the one `to` names by its title or a piece of its file name. A `to` that matches none, or more
    than one, is refused with the reports there are."""
    lane = _label(lane, "lane")
    if not title.strip():
        raise StampError("an addendum needs a title")
    root = _root(tracker_path)
    stamp = _now(now)
    rel_dir = reports_dir()
    folder = _dir(root, rel_dir, create=False)
    mine = sorted((p for p in folder.glob(f"*-{lane}-*.md") if re.match(r"\d{4}-\d{2}-\d{2}-", p.name)),
                  key=_written)
    if not mine:
        raise StampError(f"no {lane} report in {rel_dir} to add to; create one first")
    target = mine[-1]
    if to.strip():
        want = {to.strip().lower(), slug(to)}
        hits = [p for p in mine if any(w and w in p.name.lower() for w in want)]
        if len(hits) != 1:
            recent = ", ".join(p.name for p in mine[-6:])
            found = f"no {lane} report matches" if not hits else f"{len(hits)} {lane} reports match"
            raise StampError(f"{found} {to!r}; the newest are: {recent}")
        target = hits[0]
    rel = rel_dir / target.name
    if target.is_symlink() or not target.is_file():
        raise StampError(f"{rel} is not a regular file")
    numbers = [int(n) for n in _ADDENDUM.findall(target.read_text(encoding="utf-8"))]
    number = max(numbers, default=0) + 1
    header = f"## Addendum {number}, {_day(stamp.date())} {stamp:%H:%M} {tz_label(stamp)}: {title.strip()}"
    text = _body(body)
    _append(target, "\n" + header + "\n" + (f"\n{text}\n" if text else ""), rel)
    return Stamped(path=str(rel), header=header, created=False, number=number)
