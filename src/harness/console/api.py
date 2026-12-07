"""The web-console RPC door — `POST /api/invoke/{cmd}` mirroring the Tauri shell's commands.rs.

Why an RPC route per command instead of resource routes: the frontend's single door (`api.ts` →
`transport.ts`) speaks in commands.rs command names, so the most literal server mirror is one
dispatch table keyed by the same names — a new command is one `api.ts` wrapper + one row here,
never a bespoke route shape, which keeps two-backend parity drift structurally hard. Each handler
returns EXACTLY the type its Rust twin returns (strings stay strings — `run_widget`/`read_doc`
results are JSON-encoded strings, matching `invoke()`'s `Result<String>`), so the webview cannot
tell the backends apart.

Gating (the door is read-only by design):
- READ commands are mirrored (bus reads, config/dashboards/surfaces listings, the vault four,
  widget/surface runs — spawns of allowlisted read-only `hn` verbs are reads in effect).
- `ack_events` is allowed: it is the SAME write capability the shipped `/api/bus/ack` route
  already carries (bus writes ride the already-shipped routes) — door-aliased, not a new
  write class.
- `pocket_send` / `pocket_stop` / `pocket_reset` drop a prompt or a request flag into the pocket
  runner's spool directory — never the transcript, never a process. The runner (its own unit, its
  own seal) is the only thing that acts on them; the door stays unable to run an agent.
- `set_active_pack` / `run_producer` are WRITE-GATED (403) — packs are the native console's
  scenario-switcher, producers are the standing agents' job.
- `list_viz` / `read_viz` are mirrored (the viz.rs discover/sniff port);
  `list_packs`/`get_active_pack` answer honestly empty (the web console serves the real corpus).

Security model (inherits the bus server's): bearer token on every call (the caller mounts these
routes into `create_app()`, one server / one token / one bind); the tailnet is the perimeter.
Spawns are DOUBLY constrained: the client passes only (lane, id) — commands come from the
operator-owned config, exactly like commands.rs — and a belt-and-braces allowlist rejects any
resolved command that isn't the `hn` engine on a known lane.

⚠ Demo-seal caveat: these read paths serve the REAL corpus and
config; the demo-pack seal (TRACKER_PATH/WEIGHTS_PACK/state redirects) is NOT yet applied here.
That is acceptable while `--console` is an operator-run opt-in on the operator's own node, and it
is exactly the "does the seal cover this read path?" check to revisit if that posture ever
changes.
"""

from __future__ import annotations

import base64
import json
import re
import sqlite3
import subprocess
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future
from datetime import timedelta
from pathlib import Path
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from harness import __version__, clock
from harness.bus.service import BusService
from harness.console import dashboards, scenario
from harness.paths import augmented_path
from harness.settings import BaseToolkitSettings

# ————— roots + shared config reads ————————————————————————————————————————————————————————————

# Lanes the spawn allowlist accepts — the read-only engine surface the dashboards/surfaces use.
ALLOWED_LANES = {"finance", "career", "travel", "bus", "beads"}
# Mirrors commands.rs VAULT_SKIP/VAULT_MAX_DEPTH/IMG_EXT — keep in sync (the native app, the served
# console and the webview must list the same files).
VAULT_SKIP = {"node_modules", "__pycache__", "target", "dist", "screenshots", "tmp"}
VAULT_MAX_DEPTH = 8
IMG_MIME = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "gif": "image/gif",
    "webp": "image/webp", "avif": "image/avif", "svg": "image/svg+xml",
}
MAX_IMAGE_BYTES = 16 * 1024 * 1024


from harness.console.errors import CommandError, from_stderr  # noqa: E402 — re-exported: handlers raise it


def _vault_root() -> Path:
    # The corpus root (env TRACKER_PATH → the default), resolved per request; while a bundled sample
    # pack is active the pack itself is the root (the demo seal: nothing real can be browsed).
    return scenario.vault_root(BaseToolkitSettings().tracker_path.expanduser())


def _config_dir() -> Path:
    return scenario.config_dir()


def _app_config() -> dict[str, Any]:
    """The native console's registry — bus-app.json (producers/surfaces/live_viz/active_pack),
    read-only. THE FILENAME IS bus-app.json, not config.json — config.rs `config_path()` is the
    source of truth (a guessed name once rendered every surface empty until caught). Absent file →
    empty config: the API still works on a machine that never ran the Tauri app."""
    return scenario.registry()


# ————— containment guard (the commands.rs resolve_vault_path port — tests ride along) ——————————


def resolve_vault_path(path: str) -> Path:
    """Resolve a vault-relative path to a real path GUARANTEED inside the vault. The port of
    commands.rs's guard: canonicalize (resolving symlinks + `..`), then require the result to stay
    under the canonicalized vault root. Every read path flows through here — a new read is a
    one-liner over this guard, never a fresh hand-rolled check."""
    # A personal pack that provides this path's lane serves it from the pack (lane blending).
    base, rel = scenario.pack_base(path) or (_vault_root(), path)
    try:
        canon = (base / rel).resolve(strict=True)
        vault_canon = base.resolve(strict=True)
    except OSError as exc:
        raise CommandError(f"{path}: {exc}") from exc
    if not canon.is_relative_to(vault_canon):
        raise CommandError("path escapes the vault")
    return canon


# The text types the door will hand out. Defense-in-depth over the containment guard (which only
# proves "inside the vault"): the console lists .md + images, so an arbitrary-extension read was
# reachable only by hand-crafted request — .git/config, .beads/*.jsonl, a stray .env — with the
# bearer token as the only barrier. Images have their own guarded path (read_image); anything
# else needs a deliberate addition here. Mirrored in commands.rs read_vault_file — keep both
# extension lists in sync.
READABLE_EXT = frozenset({"md", "txt", "json", "yaml", "yml", "csv"})


def _check_readable(path: str) -> None:
    """Refuse hidden components (`.git`, `.beads`, `.obsidian`, dotfiles) and non-text types
    BEFORE touching the filesystem — same rules the native app applies."""
    parts = [seg for seg in path.replace("\\", "/").split("/") if seg not in ("", ".")]
    if any(seg.startswith(".") and seg != ".." for seg in parts):
        raise CommandError(f"{path}: hidden paths are not readable")
    ext = parts[-1].rsplit(".", 1)[-1].lower() if parts and "." in parts[-1] else ""
    if ext not in READABLE_EXT:
        raise CommandError(f"{path}: not a readable text type ({'.' + ext if ext else 'no extension'})")


def _read_vault_file(path: str) -> str:
    _check_readable(path)
    try:
        return resolve_vault_path(path).read_text()
    except OSError as exc:
        raise CommandError(f"{path}: {exc}") from exc


# ————— spawn allowlist + helpers (the run_json_command port) ———————————————————————————————————


def _validate_tool(cmd: str, args: list[str]) -> None:
    """Belt-and-braces over config trust: the only spawnable tool is the `hn` engine (bare or via
    `uv run`), on an allowlisted lane. Config is operator-owned (same trust model as commands.rs),
    but a server should still refuse to become a generic command runner."""
    if cmd == "hn":
        tool_args = args
    elif cmd == "uv" and args[:1] == ["run"] and "hn" in args:
        tool_args = args[args.index("hn") + 1 :]
    else:
        raise CommandError(f"command not allowlisted: {cmd} {' '.join(args[:2])}")
    lane = tool_args[0] if tool_args else ""
    if lane not in ALLOWED_LANES and lane not in _private_lanes():
        raise CommandError(f"lane not allowlisted: {lane or '(none)'}")


def _private_lanes() -> list[str]:
    """Lanes mounted by the private extension seam (`harness.cli.PRIVATE_LANES`) are trusted by
    construction — the operator's own branch put them there — so the door accepts their spawns
    without the public allowlist naming them. Lazy import: cli imports the lanes, not the door."""
    from harness.cli import PRIVATE_LANES

    return PRIVATE_LANES


_TODAY_RE = re.compile(r"\{today(?:\+(\d+))?\}")


def _substitute_dates(args: list[str]) -> list[str]:
    # {today}/{today+N} arg tokens (surfaces need live dates a static config can't express) —
    # mirrors commands.rs substitute_dates.
    def sub(m: re.Match[str]) -> str:
        return (clock.today() + timedelta(days=int(m.group(1) or 0))).isoformat()

    return [_TODAY_RE.sub(sub, a) for a in args]


# ————— the spawn cache — cold dashboard load was minutes, not seconds ——————————
# Three cooperating layers over the same key (the RESOLVED spawn tuple):
#   1. in-flight dedupe — concurrent identical calls share ONE subprocess (a dashboard fans out
#      the same CLI command from several widgets; the server twin of the webview promise-dedupe)
#   2. short-TTL result cache — repeat loads (a second tab, the phone, a poll tick) serve warm
#      results without a spawn; TTL is deliberately shorter than the fastest widget cadence
#      (the 10-minute market refresh), so staleness is bounded well inside what the native
#      console already shows
#   3. both are process-local + size-bounded — a serve restart clears them by construction
_CACHE_TTL_S = 120.0
_CACHE_MAX = 256
_spawn_gate = threading.Lock()
_spawn_cache: dict[tuple[str, ...], tuple[float, str]] = {}
_inflight: dict[tuple[str, ...], Future[str]] = {}


def _cached_spawn(key: tuple[str, ...], execute: Callable[[], str]) -> str:
    now = time.monotonic()
    with _spawn_gate:
        hit = _spawn_cache.get(key)
        if hit and hit[0] > now:
            return hit[1]
        fut = _inflight.get(key)
        if fut is None:
            fut = Future()
            _inflight[key] = fut
            owner = True
        else:
            owner = False
    if not owner:
        return fut.result(timeout=180)  # ride the owner's spawn
    try:
        result = execute()
        with _spawn_gate:
            if len(_spawn_cache) >= _CACHE_MAX:
                _spawn_cache.clear()  # crude but sufficient: the set re-warms in one dashboard load
            _spawn_cache[key] = (time.monotonic() + _CACHE_TTL_S, result)
        fut.set_result(result)
        return result
    except BaseException as exc:  # errors propagate to every rider, never cached
        fut.set_exception(exc)
        raise
    finally:
        with _spawn_gate:
            _inflight.pop(key, None)


def _active_pack() -> str:
    """The registry's active pack, resolved once per call — feeds BOTH the spawn env and the cache
    key, so a pack switch can never serve the prior scenario's cached panels."""
    pack = scenario.active_pack()
    return str(pack) if pack else ""


def _spawn_key(cmd: str, args: list[str], cwd: str) -> tuple[str, ...]:
    # The pack is part of the identity of a spawn: the same command under a different WEIGHTS_PACK
    # is a different read (without it, a pack switch would serve up to one cache TTL of the
    # previous pack's data).
    return (cmd, *args, cwd, f"pack={_active_pack()}")


def _run_json_command(cmd: str, args: list[str], cwd: str, label: str) -> str:
    """Spawn a registered read-only command and return its validated JSON stdout — the shared
    engine behind surfaces and command-widgets, now cached + deduped. A registered
    command MUST emit JSON; config errors surface loudly, never as blank panels."""
    _validate_tool(cmd, args)
    args = _substitute_dates(args)
    key = _spawn_key(cmd, args, cwd)
    return _cached_spawn(key, lambda: _execute_json_command(cmd, args, cwd, label))


def _execute_json_command(cmd: str, args: list[str], cwd: str, label: str) -> str:
    import os

    # Spawn-cost cut: `uv run hn …` pays uv's project resolution on EVERY spawn; a resolvable `hn`
    # console-script runs the same code directly. shutil.which (not a hardcoded ~/.local/bin path)
    # so it holds in every context: an editable install on a dev machine AND the container image,
    # where hn lives in the venv on PATH and uv doesn't exist at runtime AT ALL — there the rewrite
    # isn't an optimization, it's what makes uv-configured widgets work. Absent → as configured.
    import shutil

    env = dict(os.environ)
    # The augmented_path() port (commands.rs): launchd starts processes with a minimal PATH
    # (/usr/bin:/bin:…, no /opt/homebrew/bin or ~/.local/bin), so a bare `uv` spawn would fail.
    # Fix in the spawn helper, NEVER the plist (autostart managers rewrite plists; the env belongs
    # to code).
    env["PATH"] = augmented_path(env.get("PATH", ""))
    # Resolved on the AUGMENTED path so `hn` is the installed tool (the same one the server runs),
    # not a `uv run hn` fallback in the source checkout.
    hn = shutil.which("hn", path=env["PATH"])
    if cmd == "uv" and args[:1] == ["run"] and "hn" in args and hn:
        cmd, args = hn, args[args.index("hn") + 1 :]
    # The active scenario: a pack shapes every read, and a bundled sample pack seals corpus,
    # state, bus and cache so nothing real on this machine can render.
    env = scenario.spawn_env(env)
    # Ask a harness command for its failure as fields (kind, message, hint), not as prose to parse.
    env["HARNESS_ERROR_FORMAT"] = "json"
    # A configured cwd that doesn't exist here (a dashboard authored on another machine) runs from
    # the server's own cwd: the `hn` rewrite above makes the cwd irrelevant to what runs.
    run_dir = Path(cwd).expanduser() if cwd else None
    if run_dir is not None and not run_dir.is_dir():
        run_dir = None
    try:
        out = subprocess.run(  # noqa: S603 — allowlisted above; config is operator-owned
            [cmd, *args],
            cwd=run_dir,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
    except FileNotFoundError as exc:
        raise CommandError(f"{cmd} failed to start: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise CommandError(f"{label} timed out") from exc
    if out.returncode != 0:
        raise from_stderr(label, out.returncode, out.stderr)
    trimmed = out.stdout.strip()
    try:
        json.loads(trimmed)
    except json.JSONDecodeError as exc:
        raise CommandError(f"{label} did not emit valid JSON: {exc}") from exc
    return trimmed


# ————— per-command handlers (each returns its Rust twin's exact result type) ———————————————————


def _event_wire(e: Any) -> dict[str, Any]:
    # The webview contract carries the payload as the `payload_json` STRING (the Rust bus::Event
    # shape; remote.rs does the same mapping when the native app reads a served bus).
    d: dict[str, Any] = e.model_dump()
    d["payload_json"] = json.dumps(d.pop("payload"))
    return d


def _h_list_events(args: dict[str, Any]) -> list[dict[str, Any]]:
    svc = BusService(scenario.bus_db())
    try:
        events = svc.list_events(
            unread_only=bool(args.get("unreadOnly", False)),
            lane=args.get("lane") or None,
            kind=args.get("kind") or None,
            # Same ceiling as the bus route (`/api/bus/events` caps at 500): the door mirrors the
            # native command, but a browser-side caller must not be able to pull the whole store.
            limit=min(int(args.get("limit") or 100), MAX_EVENTS_LIMIT),
        )
        return [_event_wire(e) for e in events]
    finally:
        svc.close()


def _h_ack_events(args: dict[str, Any]) -> int:
    ids = args.get("ids")
    if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
        raise CommandError('"ids" must be a list of integers')
    svc = BusService(scenario.bus_db())
    try:
        return svc.ack(ids)
    finally:
        svc.close()


def _h_unread_count(_: dict[str, Any]) -> int:
    svc = BusService(scenario.bus_db())
    try:
        return svc.unread_count()
    finally:
        svc.close()


def _h_distinct_meta(_: dict[str, Any]) -> dict[str, list[str]]:
    # Mirror of bus::distinct_meta (Rust queries SQL directly; BusService has no twin yet).
    with sqlite3.connect(scenario.bus_db()) as conn:
        lanes = [r[0] for r in conn.execute("SELECT DISTINCT lane FROM events ORDER BY lane")]
        kinds = [r[0] for r in conn.execute("SELECT DISTINCT kind FROM events ORDER BY kind")]
    return {"lanes": lanes, "kinds": kinds}


def _h_app_version(_: dict[str, Any]) -> str:
    # The SERVER's version (harness), not a Tauri bundle's — the amber footer renders it; honest
    # about which binary answered.
    return __version__


def _h_get_config(_: dict[str, Any]) -> dict[str, Any]:
    # Contract-mirrors the Rust get_config (the Settings panel's read model). Served flavor:
    # mode "served" (this console IS the remote end — there is no bus_url to configure here),
    # writes gated (WRITE_GATED below), token never in any payload.
    cfg = _app_config()
    db = str(scenario.bus_db())
    return {
        "db_path": db,
        "bus_source": f"served: {db}",
        "producers": cfg.get("producers", []),
        "mode": "served",
        "bus_url": None,
        "bus_token_set": False,
        "active_pack": cfg.get("active_pack"),
        "tracker_path": str(_vault_root()),
        "surfaces": cfg.get("surfaces", []),
        "live_viz": cfg.get("live_viz", []),
        "config_path": None,  # the host's file path is not the served client's business
        "writes": sorted(_serve_writes),
        "demo": _demo_mode(),
        # the moment a loaded sample pack describes: the console shows it as now (None = the real clock)
        "pinned_now": pin.isoformat() if (pin := scenario.pinned_instant()) else None,
    }


def _demo_mode() -> bool:
    import os

    return os.environ.get("HARNESS_CONSOLE_DEMO", "").strip() == "1"


def _h_get_user_overlay(_: dict[str, Any]) -> dict[str, Any]:
    # The Settings panel's Personal tabs: the RESOLVED user overlay as RAW TEXT —
    # the webview parses (one js-yaml parser client-side, no server-side reshaping to drift).
    # Read-only by construction; the file is the interface.
    from harness.settings import _PACKAGED_OVERLAY, overlay_path

    path = overlay_path()
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        text = ""
    return {
        "text": text,
        "source": "packaged template" if path == _PACKAGED_OVERLAY else "user overlay",
        # host filesystem paths stay the host's business (the get_config convention)
        "path": None,
    }


def _h_list_surfaces(_: dict[str, Any]) -> list[dict[str, Any]]:
    surfaces = _app_config().get("surfaces", [])
    return surfaces if isinstance(surfaces, list) else []


def _h_run_surface(args: dict[str, Any]) -> str:
    sid = str(args.get("id") or "")
    surface = next((s for s in _h_list_surfaces({}) if s.get("id") == sid), None)
    if surface is None:
        raise CommandError(f"unknown surface: {sid}")
    return _run_json_command(
        str(surface.get("cmd", "")),
        [str(a) for a in surface.get("args", [])],
        str(surface.get("cwd", "")),
        str(surface.get("label", sid)),
    )


def _dashboards() -> list[dict[str, Any]]:
    # The active scenario's tab set: a pack's own dashboards, else the operator's dir with the
    # packaged defaults seeded for any missing lane (a fresh machine gets the full console).
    return dashboards.load_all_for(scenario.active_pack(), _config_dir() / "dashboards")


def _h_list_dashboards(_: dict[str, Any]) -> list[dict[str, Any]]:
    return _dashboards()


def _h_list_portfolio_symbols(_: dict[str, Any]) -> list[str]:
    """The quotable portfolio symbols (`symbols_from: portfolio`) — in-process
    via the corpus reader (no spawn; the served console runs
    beside the corpus). Must return a bare list, mirroring the native command's Vec<String>
    (the webview falls back silently otherwise)."""
    from harness.finance.corpus.reader import CorpusReader

    seed = CorpusReader().read_portfolio()
    basis: dict[str, float] = {}
    for h in seed.holdings:
        if h.quotable:
            basis[h.symbol] = basis.get(h.symbol, 0.0) + (h.cost_basis or 0.0)
    return sorted(basis, key=lambda s: -basis[s])


_PARAM_TICKER = re.compile(r"[A-Z][A-Z0-9.\-]{0,9}")
_PARAM_NUMBER = re.compile(r"-?\d{1,4}(\.\d{1,2})?")
_PARAM_INT = re.compile(r"\d{1,4}")


def _param_value(name: str, spec: dict[str, Any], given: object) -> str:
    """One widget parameter as the text to substitute: the client's value if it gave one, else the
    config's default, checked against the declared type. Each type is a closed grammar with no
    space, quote, slash or leading dash-letter in it, so a value cannot become a flag or a path."""
    raw = spec.get("default") if given is None else given
    if isinstance(raw, bool) or not isinstance(raw, (str, int, float)):
        raise CommandError(f"parameter {name}: not a plain value")
    text = str(raw)
    kind = spec.get("type")
    if kind == "ticker":
        if not _PARAM_TICKER.fullmatch(text):
            raise CommandError(f"parameter {name}: {text[:20]!r} fails the ticker grammar")
        return text
    if kind in ("number", "int"):
        if not (_PARAM_INT if kind == "int" else _PARAM_NUMBER).fullmatch(text):
            raise CommandError(f"parameter {name}: {text[:20]!r} is not a plain {kind}")
        lo, hi = spec.get("min"), spec.get("max")
        if not isinstance(lo, (int, float)) or not isinstance(hi, (int, float)):
            raise CommandError(f"parameter {name}: the widget config must declare min and max")
        if not lo <= float(text) <= hi:
            raise CommandError(f"parameter {name}: {text} is outside {lo:g} to {hi:g}")
        return text
    raise CommandError(f"parameter {name}: unknown type {kind!r} in the widget config")


def _substitute_params(raw_args: list[str], declared: object, given: object) -> list[str]:
    """Fill `{name}` placeholders in a widget's command from its declared `params`.

    The widget CONFIG declares each parameter (`type`: ticker | number | int, a `default`, and for
    the numeric types `min` and `max`); the client may supply values only for declared names, and
    every value is checked against its declaration before it is placed. A placeholder is only
    filled inside an argument that begins with `--` (as in `--rule=ai={ai_symbol}:{ai_pct}`), so a
    negative number never stands alone where a flag could."""
    if given is not None and not isinstance(given, dict):
        raise CommandError("params must be an object")
    given = given or {}
    if not isinstance(declared, dict) or not declared:
        if given:
            raise CommandError("this widget takes no parameters")
        return raw_args
    unknown = sorted(set(given) - set(declared))
    if unknown:
        raise CommandError(f"parameter not declared by the widget: {', '.join(str(u)[:20] for u in unknown)}")
    values = {}
    for name, spec in declared.items():
        if not re.fullmatch(r"[a-z][a-z0-9_]{0,23}", str(name)) or not isinstance(spec, dict):
            raise CommandError(f"parameter {str(name)[:20]!r}: bad declaration in the widget config")
        values[name] = _param_value(name, spec, given.get(name))
    out = []
    for arg in raw_args:
        used = [n for n in values if "{" + n + "}" in arg]
        if used and not arg.startswith("--"):
            raise CommandError(f"parameter {used[0]}: its placeholder must sit inside a --flag=… argument")
        for n in used:
            arg = arg.replace("{" + n + "}", values[n])
        out.append(arg)
    return out


def _h_run_widget(args: dict[str, Any]) -> str:
    lane, wid = str(args.get("lane") or ""), str(args.get("id") or "")
    symbol = args.get("symbol")
    widget = next(
        (
            w
            for d in _dashboards()
            if d.get("lane") == lane
            for w in d.get("widgets", [])
            if w.get("id") == wid
        ),
        None,
    )
    if widget is None:
        raise CommandError(f"unknown widget: {lane}/{wid}")
    # Parameterized widgets: the symbol must be one the CONFIG declares — the client selects from
    # a closed list, it never injects arguments (the commands.rs rule, ported). Widgets that opt
    # into a DYNAMIC list (`symbols_from: portfolio`) can't enumerate it in config,
    # so they get a closed GRAMMAR instead: a strict ticker regex that is injection-safe for the
    # {symbol} substitution (no flags/spaces/paths can pass) while admitting whatever the
    # portfolio currently holds. Static widgets keep the exact closed-list rule.
    sym: str | None = None
    if symbol is not None:
        symbol = str(symbol)
        if widget.get("symbols_from") in ("visit", "trip", "company", "destination"):
            # a trip/visit picker or a company pick: a slug, lowercase words and dashes — injection-safe for
            # the {symbol} substitution (no flags, spaces or paths); the verb rejects unknown ones
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", symbol):
                raise CommandError(f"selection {symbol} fails the slug grammar")
        elif widget.get("symbols_from"):
            if not re.fullmatch(r"[A-Z][A-Z0-9.\-]{0,9}", symbol):
                raise CommandError(f"symbol {symbol} fails the ticker grammar")
        elif symbol not in (widget.get("symbols") or []):
            raise CommandError(f"symbol {symbol} not in widget config")
        sym = symbol
    source = widget.get("source") or {}
    kind = source.get("type")
    if kind == "command":
        raw_args = [str(a) for a in source.get("args", [])]
        if sym is not None:
            raw_args = [a.replace("{symbol}", sym) for a in raw_args]
        raw_args = _substitute_params(raw_args, widget.get("params"), args.get("params"))
        return _run_json_command(
            str(source.get("cmd", "")), raw_args, str(source.get("cwd", "")),
            str(widget.get("title", wid)),
        )
    if kind == "file":
        return _read_vault_file(str(source.get("path", "")))
    raise CommandError("bus sources resolve webview-side")


def _h_list_vault_docs(_: dict[str, Any]) -> list[dict[str, Any]]:
    vault = _vault_root()
    out: list[dict[str, Any]] = []

    def walk(d: Path, depth: int) -> None:
        if depth > VAULT_MAX_DEPTH:
            return
        try:
            entries = sorted(d.iterdir())
        except OSError:
            return
        for p in entries:
            # never follow symlinks (a symlink can point outside the vault; a listed-but-
            # unreadable entry is worse than absent — the commands.rs rule)
            if p.is_symlink():
                continue
            name = p.name
            if p.is_dir():
                if not name.startswith(".") and name not in VAULT_SKIP:
                    walk(p, depth + 1)
                continue
            ext = p.suffix.lower().lstrip(".")
            is_md, is_img = ext == "md", ext in IMG_MIME
            if not is_md and not is_img:
                continue
            rel = str(p.relative_to(vault))
            title = _h1_title(p) if is_md else name
            out.append(
                {
                    "path": rel,
                    "area": rel.split("/", 1)[0],
                    "dir": str(p.parent.relative_to(vault)) if p.parent != vault else "",
                    "name": p.stem,
                    "title": title,
                    "kind": "doc" if is_md else "image",
                }
            )

    walk(vault, 0)
    out.sort(key=lambda d: d["path"])
    return out


def _h1_title(p: Path) -> str:
    try:
        for line in p.read_text().splitlines():
            if line.startswith("# ") and line[2:].strip():
                return line[2:].strip()
    except OSError:
        pass
    return p.stem


def _h_read_doc(args: dict[str, Any]) -> str:
    return _read_vault_file(str(args.get("path") or ""))


def _h_list_vault_dir(args: dict[str, Any]) -> list[dict[str, Any]]:
    rel = str(args.get("path") or "")
    try:
        d = resolve_vault_path(rel)
    except CommandError:
        return []  # missing dir is empty, not an error (fresh machine before the first take)
    if not d.is_dir():
        return []
    base = rel.rstrip("/")
    out = [
        {"path": f"{base}/{p.name}", "name": p.stem, "title": _h1_title(p)}
        for p in d.iterdir()
        if not p.is_symlink() and p.suffix.lower() == ".md"
    ]
    out.sort(key=lambda x: x["name"], reverse=True)  # newest-first on timestamped names
    return out


def _h_read_image(args: dict[str, Any]) -> str:
    path = str(args.get("path") or "")
    canon = resolve_vault_path(path)
    mime = IMG_MIME.get(canon.suffix.lower().lstrip("."))
    if mime is None:
        raise CommandError(f"unsupported image type: {canon.suffix or '?'}")
    data = canon.read_bytes()
    if len(data) > MAX_IMAGE_BYTES:
        raise CommandError(f"image too large ({len(data)} bytes)")
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


# ————— viz mirrors (the viz.rs discover/sniff port) ————————————————————————————————————————————

# Mirrors viz.rs SKIP_DIRS/MAX_DEPTH — keep in sync (the native app and the served console must
# discover the same visuals).
VIZ_SKIP = {".git", ".obsidian", ".beads", "node_modules", "tmp", "screenshots"}
VIZ_MAX_DEPTH = 7
VIZ_SUPPORTED = {
    "sankey", "treemap", "pies", "line", "matrix", "compare", "schedule", "food-bank",
    "scatter", "rank-bar", "vest-timeline", "ladder", "bead-tree", "calendar", "calendar-big",
}


def _sniff(v: Any) -> str:
    """The viz.rs shape-sniffer, ported rule-for-rule (most-specific signatures first — the
    documented sniff-order discipline; a reorder here re-introduces the radial→line mis-sniff)."""
    if not isinstance(v, dict):
        return "unknown"
    if "windows" in v and "vests" in v:
        return "vest-timeline"
    if isinstance(v.get("days"), list) and "from" in v and "to" in v:
        # per-day buckets + window bounds (days alone would collide with forecasts);
        # variant="big" routes to the one-month wall-board twin — same shape, one emitter
        return "calendar-big" if v.get("variant") == "big" else "calendar"
    symbols = v.get("symbols")
    if isinstance(symbols, list) and symbols and isinstance(symbols[0], dict) and "rungs" in symbols[0]:
        return "ladder"
    if isinstance(v.get("beads"), list) and isinstance(v.get("edges"), list):
        return "bead-tree"
    nodes = v.get("nodes")
    if nodes is not None and "links" in v:
        return "sankey"
    if isinstance(nodes, list) and nodes and all(isinstance(n, dict) and "value" in n for n in nodes):
        return "treemap"
    if "pies" in v:
        return "pies"
    if "restaurants" in v:
        return "food-bank"
    if "dayStart" in v and ("items" in v or "availability" in v):
        return "schedule"
    if "axes" in v and "candidates" in v:
        return "compare"
    if "axes" in v and "rows" in v:
        return "matrix"
    rows = v.get("rows")
    if isinstance(rows, list) and rows and isinstance(rows[0], dict) and "parts" in rows[0]:
        return "rank-bar"
    if "rings" in v and "points" in v:
        return "radial"
    pts = v.get("points")
    if (
        isinstance(pts, list)
        and pts
        and isinstance(pts[0], dict)
        and isinstance(pts[0].get("x"), int | float)
        and "group" in pts[0]
    ):
        return "scatter"
    if "points" in v or "series" in v:
        return "line"
    return "unknown"


# Visit/trip schedules are LIVE entries discovered from the corpus (no config): one per
# travel/{visits,trips}/<slug>/schedule.json, newest first, rendered by the Visits tab's themed
# schedule component from the built `hn travel schedule --json` payload. Mirrored in commands.rs.
_SCHEDULE_SCOPES = (("visits", "visit"), ("trips", "trip"))
_SCHEDULE_ENTRY = re.compile(r"live:schedule/(visit|trip)/([a-z0-9][a-z0-9-]{0,79})")


def _schedule_entries(vault: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for folder, scope in _SCHEDULE_SCOPES:
        root = vault / "travel" / folder
        if not root.is_dir():
            continue
        for d in sorted((c for c in root.iterdir() if (c / "schedule.json").is_file()), reverse=True):
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,79}", d.name):
                continue
            try:
                raw = json.loads((d / "schedule.json").read_text())
            except (OSError, json.JSONDecodeError):
                continue
            title = str(raw.get("title", "")) if isinstance(raw, dict) else ""
            out.append({
                "path": f"live:schedule/{scope}/{d.name}", "doc": "travel · LIVE",
                "name": title or d.name, "viz_type": "visit-schedule", "title": title or d.name,
                "supported": True,
            })
    # newest first across visits AND trips (slugs lead with their date)
    out.sort(key=lambda e: e["path"].rsplit("/", 1)[-1], reverse=True)
    return out


def _h_list_viz(_: dict[str, Any]) -> list[dict[str, Any]]:
    # live entries (config-registered commands) first, then vault discovery — the commands.rs order
    out: list[dict[str, Any]] = [
        {
            "path": f"live:{lv.get('id', '')}",
            "doc": f"{lv.get('lane', '')} · LIVE",
            "name": str(lv.get("label", "")),
            "viz_type": str(lv.get("viz_type", "")),
            "title": str(lv.get("label", "")),
            "supported": True,
        }
        for lv in _app_config().get("live_viz", [])
        if isinstance(lv, dict)
    ]
    vault = _vault_root()
    found: list[dict[str, Any]] = []

    def walk(d: Path, depth: int) -> None:
        if depth > VIZ_MAX_DEPTH:
            return
        try:
            children = sorted(d.iterdir())
        except OSError:
            return
        # a data JSON is a viz candidate only where the co-located convention holds: its dir
        # carries a visuals/ sibling (the layout both the native app and the served console expect)
        has_visuals = any(c.is_dir() and c.name == "visuals" for c in children)
        for c in children:
            if c.is_dir():
                if c.name not in VIZ_SKIP:
                    walk(c, depth + 1)
                continue
            if not has_visuals or c.suffix != ".json":
                continue
            try:
                value = json.loads(c.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            viz_type = _sniff(value)
            found.append(
                {
                    "path": str(c.relative_to(vault)),
                    "doc": str(d.relative_to(vault)) if d != vault else "",
                    "name": c.stem,
                    "viz_type": viz_type,
                    "title": str(value.get("title", "")) if isinstance(value, dict) else "",
                    "supported": viz_type in VIZ_SUPPORTED,
                }
            )

    walk(vault, 0)
    found.sort(key=lambda e: (not e["supported"], e["doc"], e["name"]))
    # a visit/trip schedule.json is listed once, as its LIVE entry (not also as a raw vault file)
    found = [e for e in found if not re.fullmatch(r"travel/(visits|trips)/[^/]+/schedule\.json", e["path"])]
    return out + _schedule_entries(vault) + found


def _h_read_viz(args: dict[str, Any]) -> str:
    path = str(args.get("path") or "")
    if path.startswith("live:schedule/"):
        m = _SCHEDULE_ENTRY.fullmatch(path)
        if not m:
            raise CommandError(f"schedule entry {path!r} fails the scope/slug grammar")
        scope, slug = m.groups()
        return _run_json_command(
            "uv", ["run", "hn", "travel", "schedule", "--scope", scope, "--visit", slug, "--json"],
            ".", f"schedule {slug}",
        )
    if path.startswith("live:"):
        lid = path.removeprefix("live:")
        lv = next(
            (x for x in _app_config().get("live_viz", []) if isinstance(x, dict) and x.get("id") == lid),
            None,
        )
        if lv is None:
            raise CommandError(f"unknown live viz: {lid}")
        return _run_json_command(
            str(lv.get("cmd", "")), [str(a) for a in lv.get("args", [])],
            str(lv.get("cwd", "")), str(lv.get("label", lid)),
        )
    return _read_vault_file(path)


def _h_list_packs(_: dict[str, Any]) -> list[dict[str, Any]]:
    # The bundled sample packs, shaped like the native PackInfo: lanes are the lane dirs present.
    from harness.packs import discover_bundled_packs

    return [
        {
            "name": p.name,
            "path": p.path,
            "lanes": [lane for lane in ("finance", "travel", "career") if (Path(p.path) / lane).is_dir()],
        }
        for p in discover_bundled_packs()
    ]


def _h_get_active_pack(_: dict[str, Any]) -> str | None:
    return _active_pack() or None


def _h_set_active_pack(args: dict[str, Any]) -> None:
    pack = args.get("pack")
    # The demo serves sample personas only: a personal pack blends real corpus lanes, and clearing
    # the pack would leave the empty floor. Either would break what the demo promises.
    if _demo_mode() and not (pack and scenario.is_bundled(Path(str(pack)).expanduser())):
        raise CommandError("the demo switches between the bundled sample packs only")
    try:
        scenario.set_active_pack(str(pack) if pack is not None else None)
    except ValueError as exc:
        raise CommandError(str(exc)) from exc
    if _demo_mode() and pack:
        # Seed the new persona's Inbox before answering, so the console's refetch after the switch
        # never shows the previous persona's events.
        from harness.console.demo import seed_inbox

        seed_inbox(Path(str(pack)).expanduser(), scenario.demo_seal_state_dir() / "bus.db")


def _h_run_producer(args: dict[str, Any]) -> str:
    """Re-run a registered producer (a standing agent's `hn` verb) under the active scenario. The
    client names a producer id; the command comes from the operator's registry and passes the same
    `hn`-on-a-known-lane allowlist as every spawn. Returns "<label> → exit <code>" (the native
    contract); producers publish to the bus, they don't answer with JSON."""
    import os
    import shutil

    pid = str(args.get("id") or "")
    producers = [p for p in _app_config().get("producers", []) if isinstance(p, dict)]
    producer = next((p for p in producers if p.get("id") == pid), None)
    if producer is None:
        raise CommandError(f"unknown producer: {pid}")
    cmd, argv = str(producer.get("cmd", "")), [str(a) for a in producer.get("args", [])]
    _validate_tool(cmd, argv)
    argv = _substitute_dates(argv)
    env = scenario.spawn_env({**os.environ, "PATH": augmented_path(os.environ.get("PATH", ""))})
    hn = shutil.which("hn", path=env["PATH"])
    if cmd == "uv" and argv[:1] == ["run"] and "hn" in argv and hn:
        cmd, argv = hn, argv[argv.index("hn") + 1 :]
    cwd = Path(str(producer.get("cwd") or "")).expanduser()
    try:
        out = subprocess.run(  # noqa: S603 — allowlisted above; config is operator-owned
            [cmd, *argv], cwd=cwd if cwd.is_dir() else None, env=env,
            capture_output=True, text=True, timeout=600,
        )
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        raise CommandError(f"{producer.get('label', pid)}: {exc}") from exc
    return f"{producer.get('label', pid)} → exit {out.returncode}"


def _h_save_dashboard(args: dict[str, Any]) -> None:
    if scenario.active_bundled_pack() is not None:
        raise CommandError("a demo pack is active — its dashboards are transient and cannot be saved")
    dash = args.get("dashboard")
    if not isinstance(dash, dict):
        raise CommandError('"dashboard" must be an object')
    try:
        dashboards.save_to(_config_dir() / "dashboards", dash)
    except (ValueError, OSError) as exc:
        raise CommandError(str(exc)) from exc


def _h_reset_dashboard(args: dict[str, Any]) -> dict[str, Any]:
    if scenario.active_bundled_pack() is not None:
        raise CommandError("a demo pack is active — its dashboards are transient and cannot be reset")
    try:
        return dashboards.reset_to(_config_dir() / "dashboards", str(args.get("lane") or ""))
    except (ValueError, OSError) as exc:
        raise CommandError(str(exc)) from exc


def _h_article_card(args: dict[str, Any]) -> dict[str, str]:
    """The opened catalyst's article card (lead image, outlet, dek). Takes a bus EVENT id, never a
    URL: the server only ever fetches a link a producer wrote onto that event (the resolved
    publisher URL, else the original), so the door can't be pointed at arbitrary addresses."""
    from harness.bus.service import BusService
    from harness.finance.providers.article_provider import article_card

    try:
        event_id = int(args.get("id"))  # type: ignore[arg-type]
    except (TypeError, ValueError) as e:
        raise CommandError("article_card needs an event id") from e
    svc = BusService(scenario.bus_db())
    try:
        ev = svc.get_event(event_id)
    finally:
        svc.close()
    if ev is None:
        raise CommandError(f"no event {event_id}")
    payload = ev.payload or {}
    url = str(payload.get("resolved_url") or payload.get("url") or "")
    if not url.startswith(("http://", "https://")):
        return {"url": url, "error": "no article link on this event"}
    return article_card(url)


HANDLERS: dict[str, Callable[[dict[str, Any]], Any]] = {
    "list_events": _h_list_events,
    "ack_events": _h_ack_events,
    "unread_count": _h_unread_count,
    "distinct_meta": _h_distinct_meta,
    "app_version": _h_app_version,
    "get_config": _h_get_config,
    "get_user_overlay": _h_get_user_overlay,
    "list_surfaces": _h_list_surfaces,
    "run_surface": _h_run_surface,
    "list_dashboards": _h_list_dashboards,
    "list_portfolio_symbols": _h_list_portfolio_symbols,
    "run_widget": _h_run_widget,
    "list_vault_docs": _h_list_vault_docs,
    "read_doc": _h_read_doc,
    "list_vault_dir": _h_list_vault_dir,
    "read_image": _h_read_image,
    "list_packs": _h_list_packs,
    "get_active_pack": _h_get_active_pack,
    "set_active_pack": _h_set_active_pack,
    "run_producer": _h_run_producer,
    "save_dashboard": _h_save_dashboard,
    "reset_dashboard": _h_reset_dashboard,
    "list_viz": _h_list_viz,
    "read_viz": _h_read_viz,
    "article_card": _h_article_card,
}

# The pocket agent's door commands live in its own package (harness.pocket.door) — one merge here.
from harness.pocket.door import HANDLERS as _POCKET_HANDLERS  # noqa: E402

HANDLERS.update(_POCKET_HANDLERS)
MAX_BODY_BYTES = 64 * 1024  # invoke args are tiny; see the check in invoke()
MAX_EVENTS_LIMIT = 500  # the bus route's ceiling, mirrored on the door

# Writes answer 403 unless the serve enables them (`console_routes(writes=…)`): the door is
# read-only by default. set_bus_config/test_bus_connection stay gated everywhere — connection
# config is the host's, and a browser must never rewrite the server's bus wiring.
_serve_writes: frozenset[str] = frozenset()  # what console_routes() enabled; get_config reports it
WRITE_GATED = {"set_active_pack", "run_producer", "save_dashboard", "reset_dashboard",
               "set_bus_config", "test_bus_connection"}
NOT_YET: set[str] = set()  # empty today; kept for the next unmirrored command


IMMUTABLE = "public, max-age=31536000, immutable"


def _console_files(directory: Path) -> Any:
    """A static mount for a built console, with a cache policy per file.

    A file under `assets/` is named by a hash of its content (the bundler's convention), so it can be
    kept for a year and never asked about again. Everything else (the page, the service worker, the
    manifest, the icons) keeps its name across builds, so the browser must ask each time; the answer
    is a 304 when nothing changed, and a new deploy is picked up on the next load."""
    from starlette.staticfiles import StaticFiles

    root = directory.resolve()

    class ConsoleFiles(StaticFiles):
        def file_response(self, full_path: Any, *args: Any, **kwargs: Any) -> Any:
            response = super().file_response(full_path, *args, **kwargs)
            resolved = Path(full_path).resolve()
            hashed = resolved.is_relative_to(root) and "assets" in resolved.relative_to(root).parts[:-1]
            response.headers["Cache-Control"] = IMMUTABLE if hashed else "no-cache"
            return response

    return ConsoleFiles(directory=directory, html=True)


def ui_mounts(specs: list[str]) -> list[Any]:
    """Static UI mount table — the multi-console affordance (one server should
    serve many consoles). Each spec is either a bare DIR (mounted at `/` — the default console) or
    `name=DIR` (mounted at `/ui/<name>/` — variants: a phone-tuned build, an A/B candidate, a
    `next` build soak-testing before promotion). Mount order rides the caller's route order, and
    the `/` mount must come LAST overall so `/api/*` always wins — `console_routes() + ui_mounts()`
    in that order gives Starlette first-match-wins correctness for free.

    ⚠ Variant builds must be Vite-built with `--base=/ui/<name>/` or their asset URLs resolve
    against `/` and load the DEFAULT console's bundle — the silent way to think you're A/B testing
    two consoles while serving one.
    """
    from starlette.routing import Mount

    named: list[Any] = []
    root: list[Any] = []
    for spec in specs:
        name, _, raw = spec.partition("=")
        if raw:  # name=DIR → a named variant
            directory = Path(raw).expanduser()
            named.append(Mount(f"/ui/{name}", app=_console_files(directory)))
        else:  # bare DIR → the default console at /
            directory = Path(name).expanduser()
            root.append(Mount("/", app=_console_files(directory)))
    if len(root) > 1:
        raise ValueError("only one bare DIR --ui spec may mount the root console")
    return named + root  # root last — it swallows everything after the API routes


def console_routes(token: str, writes: frozenset[str] = frozenset()) -> list[Route]:
    """The RPC door, ready to mount into the bus server's `create_app(extra_routes=…)` — one
    server, one token, one bind. `writes` names the gated commands this serve allows."""
    global _serve_writes
    writes = frozenset(writes) & WRITE_GATED - {"set_bus_config", "test_bus_connection"}
    _serve_writes = writes
    clock.use(scenario.pinned_instant)  # this process follows the loaded sample pack's moment
    from harness.bus.server import require_token

    async def invoke(request: Request) -> JSONResponse:
        cmd = request.path_params["cmd"]
        if cmd in WRITE_GATED and cmd not in writes:
            return JSONResponse(
                {"error": f"{cmd} is write-gated on the web console (read-only by design)"},
                status_code=403,
            )
        if cmd in NOT_YET:
            return JSONResponse({"error": f"{cmd} is not mirrored yet"}, status_code=501)
        handler = HANDLERS.get(cmd)
        if handler is None:
            return JSONResponse({"error": f"unknown command: {cmd}"}, status_code=404)
        # Invoke bodies are small arg objects (a path, a lane+id, a list of ids). Anything past the
        # cap is not a console call — refuse before parsing rather than JSON-decode an arbitrary
        # upload on the event loop. Header first (cheap), then the read body as the real check.
        declared = request.headers.get("content-length")
        if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
            return JSONResponse({"error": "request body too large"}, status_code=413)
        body = await request.body()
        if len(body) > MAX_BODY_BYTES:
            return JSONResponse({"error": "request body too large"}, status_code=413)
        try:
            args: Any = json.loads(body) if body else {}
        except json.JSONDecodeError:
            return JSONResponse({"error": "body must be JSON"}, status_code=400)
        if not isinstance(args, dict):
            return JSONResponse({"error": "body must be a JSON object of args"}, status_code=400)
        try:
            # run_in_threadpool — the spawn_blocking port: a sync handler (subprocess, filesystem
            # walk) must never sit on the event loop: sync handlers on the event loop serialize
            # concurrent widget calls. The pool gives true widget concurrency; the
            # dedupe above keeps identical spawns from multiplying under it.
            from starlette.concurrency import run_in_threadpool

            return JSONResponse(await run_in_threadpool(handler, args))
        except CommandError as exc:
            # The Tauri failure shape: invoke rejects with the command's error string — the
            # transport turns this into the same rejection the native path produces.
            return JSONResponse(exc.to_response(), status_code=400)

    return [Route("/api/invoke/{cmd}", require_token(token)(invoke), methods=["POST"])]
