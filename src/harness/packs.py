"""Weight-pack CLI plumbing — a trailing `--pack` on every lane verb.

A weight pack is a portable, swappable scenario bundle a user maintains + an app loads; each lane it
provides drives its reads from `<pack>/<lane>/…` (the loader resolution lives in
`harness.settings.BaseToolkitSettings.pack_file` + each lane's settings). This module is the *CLI
face* of that: rather than a front-loaded global (`hn --pack X finance networth`), a lane group built
on `PackGroup` accepts the pack at the natural END of the command, keeping the noun-verb phrase
contiguous:

    hn finance networth --pack samples/packs/demo-investor

The mechanism: Click binds a trailing option to the *leaf* command, so `--pack` must be a parameter
of each verb. `PackGroup` injects it into every verb at command-resolution time — one definition, no
per-verb signature noise — and an eager callback sets `WEIGHTS_PACK` (the env var the lane Settings
read) before the verb body runs.

The option is declared once with the public `typer.Option` on a stub command and lifted out of the
compiled Click command (`typer.main.get_command`), so Typer constructs its own parameter class. Typer
vendors Click and changes that class's constructor between releases; a hand-built one broke when it
did, and a plain `click.Option` resolves against a context it doesn't match.
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from functools import cache
from pathlib import Path
from typing import Annotated, Any

import typer
import yaml
from typer.core import TyperOption

from harness import clock
from harness._cli import ReportingGroup
from harness.yamlio import load_yaml


def _activate_pack(ctx: Any, param: Any, value: Any) -> Any:
    """Eager option callback: point the lanes at the chosen pack for this invocation.

    Sets `WEIGHTS_PACK` (the env var pydantic-settings reads) so `--pack` is just the CLI face of
    that env var — one resolution path, not a parallel one. Each lane's `get_settings()` is
    lru_cached; a fresh `hn` process hasn't populated those yet (the verb body is the first call),
    but we clear them anyway so the flag is correct even if an import-time / in-process prior call
    already cached a no-pack Settings (tests, repeated invocations, the MCP server).

    A non-existent path is a loud error rather than a silent fall-back to the real corpus — a typo'd
    `--pack` should never quietly run against your default data.
    """
    if value is None:
        return value
    pack = Path(value).expanduser()
    if not pack.is_dir():
        raise typer.BadParameter(f"weight pack not found (not a directory): {pack}", param=param)
    os.environ["WEIGHTS_PACK"] = str(pack.resolve())
    pin_clock(pack)
    # Lazy imports: these lanes' packages import this module, so importing them at module top would
    # risk an import cycle. At callback time (runtime) the cycle is long resolved.
    from harness.career.config import get_settings as career_settings
    from harness.finance.config.settings import get_settings as finance_settings
    from harness.travel.config.settings import get_settings as travel_settings

    for getter in (finance_settings, travel_settings, career_settings):
        getter.cache_clear()
    return value


@cache
def _pack_option() -> TyperOption:
    """The injected `--pack` option. `expose_value=False` because the verb functions don't declare a
    `pack` parameter — the side effect (setting the env) is the whole job. One instance serves every
    verb: a Click parameter holds no per-invocation state."""
    stub = typer.Typer()

    @stub.command()
    def _stub(
        pack: Annotated[
            str | None,
            typer.Option(
                "--pack",
                expose_value=False,
                is_eager=True,
                callback=_activate_pack,
                help="Load a weight pack (a portable scenario bundle): the lanes it provides drive "
                "their reads from <pack>/<lane>/…. Equivalent to setting WEIGHTS_PACK.",
            ),
        ] = None,
    ) -> None: ...

    option = next(p for p in typer.main.get_command(stub).params if p.name == "pack")
    assert isinstance(option, TyperOption)
    return option


class PackGroup(ReportingGroup):
    """A lane group whose every verb accepts a trailing `--pack <dir>`.

    Set as the `cls` of a lane's `typer.Typer(...)`. At command-resolution time it appends the
    `--pack` option to each leaf verb (idempotently — Click caches command instances), so the pack
    is selectable at the natural end of the command rather than as a front-loaded global.
    """

    def get_command(self, ctx: Any, name: str) -> Any:
        cmd = super().get_command(ctx, name)
        if cmd is not None and not any(p.name == "pack" for p in cmd.params):
            cmd.params.append(_pack_option())
        return cmd


# --- a pack's moment --------------------------------------------------------------------------------
# A pack whose data is made up describes one moment: its orders are open as of that day, its next
# trip is ahead of it. `as_of` in pack.yaml states that moment, and loading the pack pins the clock
# to it (harness/clock.py), so the pack reads the same on any day it is opened.


def pack_as_of(pack: Path) -> str | None:
    """The pack's stated moment (`as_of` in pack.yaml, an ISO instant with an offset), or None. A
    value that does not parse is a loud error: a mistyped moment must not fall back to today."""
    try:
        manifest = load_yaml((pack / "pack.yaml").read_text()) or {}
    except (OSError, yaml.YAMLError):
        return None
    raw = manifest.get("as_of") if isinstance(manifest, dict) else None
    if raw in (None, ""):
        return None
    try:
        return clock.parse(str(raw)).isoformat()
    except ValueError as exc:
        raise ValueError(f"{pack / 'pack.yaml'}: as_of {raw!r} is not an ISO instant") from exc


def pin_clock(pack: Path) -> None:
    """Pin this process's clock to the pack's moment, unless the caller already pinned it."""
    stamp = pack_as_of(pack)
    if stamp and not os.environ.get(clock.ENV, "").strip():
        os.environ[clock.ENV] = stamp


# --- pack discovery (the CLI face of "what packs ship?") ------------------------------------------
# `--pack` above LOADS a pack (any dir); this half DISCOVERS the bundled samples. A user's own pack
# lives wherever they keep it and is loaded by path — the bundled samples are just the shipped
# starting points (the public clone-and-run scenarios).


@dataclass
class BundledPack:
    name: str  # dir name (what you pass to --pack)
    title: str  # human title from pack.yaml
    path: str  # absolute dir path
    lanes: list[str]  # lanes the pack provides data for
    default: bool  # the OOTB default a fresh install loads


def bundled_packs_dir() -> Path:
    """Where the bundled sample packs live: HARNESS_PACKS_DIR (set by the container image, whose wheel
    install carries no repo), else `<repo>/samples/packs` resolved from this file, so an editable
    install finds them regardless of CWD."""
    env = os.environ.get("HARNESS_PACKS_DIR", "").strip()
    if env:
        return Path(env).expanduser()
    return Path(__file__).resolve().parents[2] / "samples" / "packs"


def discover_bundled_packs() -> list[BundledPack]:
    """The bundled sample packs (dirs holding a `pack.yaml`), sorted by name. Reads each manifest for
    title/lanes/default — a malformed manifest is skipped, never crashes the listing."""
    root = bundled_packs_dir()
    out: list[BundledPack] = []
    for d in sorted(p for p in root.iterdir() if p.is_dir()) if root.is_dir() else []:
        manifest = d / "pack.yaml"
        if not manifest.is_file():
            continue
        try:
            m = load_yaml(manifest.read_text()) or {}
        except yaml.YAMLError:
            continue
        out.append(BundledPack(
            name=d.name,
            title=str(m.get("title", d.name)),
            path=str(d),
            lanes=list(m.get("lanes") or []),
            default=bool(m.get("default", False)),
        ))
    return out


packs_app = typer.Typer(
    cls=ReportingGroup,
    no_args_is_help=True,
    help="Weight packs — portable scenario bundles. `list` shows the bundled samples; load ANY pack "
    "dir with `--pack <dir>` on a lane verb (or set WEIGHTS_PACK). The watchman app loads them too.",
)


@packs_app.command("list")
def list_packs_cmd(
    json_out: bool = typer.Option(False, "--json", help="emit JSON instead of a table"),
) -> None:
    """List the bundled sample weight packs (the shipped scenarios)."""
    packs = discover_bundled_packs()
    if json_out:
        typer.echo(json.dumps([asdict(p) for p in packs], indent=2))
        return
    if not packs:
        typer.echo(f"no bundled packs found under {bundled_packs_dir()}")
        return
    for p in packs:
        tag = "  [default]" if p.default else ""
        typer.echo(f"{p.name}{tag} — {p.title}")
        typer.echo(f"    lanes: {', '.join(p.lanes) or '(none)'}")
        typer.echo(f"    load:  hn <lane> <verb> --pack {p.path}")
