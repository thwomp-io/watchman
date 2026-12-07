"""`hn corpus new …`: dated corpus files whose names and headers come from the clock."""

from __future__ import annotations

import os
import sys
from pathlib import Path

import typer

from harness._cli import ReportingGroup
from harness.errors import HarnessError
from harness.settings import BaseToolkitSettings

app = typer.Typer(
    cls=ReportingGroup, no_args_is_help=True,
    help="The corpus's dated files: takes, capture blocks and session reports, stamped by the clock.",
)
new = typer.Typer(
    cls=ReportingGroup, no_args_is_help=True,
    help="Create a dated file, or append a dated block, with the name and header from the clock.",
)
app.add_typer(new, name="new")

_FILE = typer.Option(None, "--file", "-f", help="Markdown body (default: stdin when piped; none otherwise)")


def _read(file: Path | None) -> str:
    if file is not None:
        return file.read_text(encoding="utf-8")
    return "" if sys.stdin.isatty() else sys.stdin.read()


def _root() -> Path:
    return BaseToolkitSettings().tracker_path


@new.command()
def capture(
    lane: str = typer.Argument(..., help="The lane the capture belongs to, e.g. career"),
    title: str = typer.Option(..., "--title", "-t", help="What the block is about"),
    name: str = typer.Option("", "--name", help="File name stem when it is not the lane, e.g. career-meta"),
    when: str = typer.Option("", "--when", help='A note on when it happened, e.g. "the afternoon"'),
    tag: list[str] = typer.Option(None, "--tag", help="A tag for a newly created file (repeatable)"),
    new_file: bool = typer.Option(
        False, "--new-file", help="After midnight: start today's file, do not continue yesterday's"
    ),
    file: Path = _FILE,
) -> None:
    """Append `## Block N — <title> (<day>; block written HH:MM TZ)` to the lane's capture file for
    today, creating the file with frontmatter first. Block numbers continue from the file. Before
    04:00 a block continues yesterday's file when it exists and today's does not, marked "after
    midnight". The body is appended as given; nothing already in the file is touched. No git."""
    from harness.stamped import StampError, append_capture

    try:
        done = append_capture(lane, title, _read(file), tracker_path=_root(), name=name, when=when,
                              tags=list(tag or []), new_file=new_file)
    except StampError as exc:
        raise HarnessError(str(exc)) from exc
    typer.echo(done.path)
    typer.echo(f"  {'created; ' if done.created else ''}{done.header}", err=True)


@new.command()
def report(
    lane: str = typer.Argument(..., help="The lane writing the report, e.g. pm"),
    title: str = typer.Option(..., "--title", "-t", help="The report's (or the addendum's) title"),
    append: bool = typer.Option(False, "--append", help="Add an addendum to the lane's newest report"),
    to: str = typer.Option(
        "", "--to", help="With --append: the report to add to, by its title or a piece of its file name"),
    model: str = typer.Option("", "--model", help="Model id for a new report's frontmatter"),
    tag: list[str] = typer.Option(None, "--tag", help="A tag for a new report (repeatable)"),
    file: Path = _FILE,
) -> None:
    """Create `<reports>/<date>-<lane>-<slug>.md` with frontmatter and a title, or with `--append`
    add `## Addendum N, <day> HH:MM TZ: <title>` to the lane's newest report (the one written last;
    `--to` names another). With `--append`, `--title` is the addendum's title. Never overwrites. No git."""
    from harness.stamped import StampError, append_report, new_report

    try:
        if append:
            done = append_report(lane, title, _read(file), tracker_path=_root(), to=to)
        else:
            done = new_report(lane, title, _read(file), tracker_path=_root(), model=model,
                              tags=list(tag or []))
    except StampError as exc:
        raise HarnessError(str(exc)) from exc
    typer.echo(done.path)
    typer.echo(f"  {'created; ' if done.created else ''}{done.header}", err=True)


@new.command()
def take(
    session: str = typer.Option("", "--session", help="Session label, e.g. overnight-asia"),
    tag: list[str] = typer.Option(None, "--tag", help="A tag (repeatable)"),
    author: str = typer.Option("", "--author", help="Author label (default: $BEADS_ACTOR, else agent)"),
    file: Path = _FILE,
) -> None:
    """Create a market take named by the clock (`finance/market/takes/<date>-<HHMM>-take.md`). The
    same writer as `hn finance take-write`: the body is required, the writer owns the frontmatter."""
    from harness.finance.takes import TakeError, write_take

    try:
        done = write_take(_read(file), tracker_path=_root(), tags=list(tag or []), session=session,
                          author=author or os.environ.get("BEADS_ACTOR") or "agent")
    except TakeError as exc:
        raise HarnessError(str(exc)) from exc
    typer.echo(done.path)
    typer.echo(f"  created; {done.time}, author {done.author}", err=True)
