"""Probe a list of URLs, record every result, and report availability and latency from the record.

The targets come from the settings overlay (`probe.global_settings.targets`), so the engine names no
host. Each run asks which targets are due (a target carries its own interval), fetches each due one
once with curl, and appends one row per fetch to the shared history database. Nothing is exported:
the rows are operational measurements, not corpus.

curl is the instrument because it reports each phase of a request (name lookup, connect, TLS
handshake, first byte, total), the bytes that crossed the wire and the HTTP version negotiated, and
because the same binary measures a service before and after a change in front of it. The
certificate's remaining days come from a separate standard-library handshake, since the write-out
of a curl built on SecureTransport carries no certificate fields.

A window marked with `mark` (a deploy, a drill) is an announced interruption: the report counts the
probes inside it apart from the rest, so a planned restart is not read as an outage.
"""

from __future__ import annotations

import json
import re
import socket
import ssl
import subprocess
import tempfile
from collections.abc import Callable, Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar
from urllib.parse import urljoin, urlsplit

from pydantic import BaseModel, ValidationError

from harness import __version__, clock
from harness.errors import HarnessError
from harness.history_store import Row, Store, default_db_path
from harness.paths import which_tool

DEFAULT_EVERY = 60  # seconds between probes of a target that names no interval
DEFAULT_TIMEOUT = 10.0
DEFAULT_KEEP_DAYS = 90
_DUE_SLACK = 20  # a timer fires a little early or late; a probe this close to due is taken

# What a curl exit code says went wrong. Anything unlisted is recorded as `curl-<code>`.
_CURL_ERRORS = {
    6: "dns",
    7: "connect",
    28: "timeout",
    35: "tls", 51: "tls", 58: "tls", 59: "tls", 60: "tls", 77: "tls", 83: "tls", 90: "tls", 91: "tls",
    52: "reset", 55: "reset", 56: "reset",
    18: "truncated", 92: "truncated",
}
_WRITE_OUT = "%{json}\n%header{content-encoding}"
_SCRIPT_SRC = re.compile(r"""<script[^>]+src=["']([^"']+\.js)["']""")


class Target(BaseModel):
    """One URL to probe. `asset` also probes the first script the fetched page links to, recorded
    under `<name>:asset`: a built page names its bundle by content hash, so it can't be configured."""

    name: str
    url: str
    every: int = DEFAULT_EVERY
    timeout: float = DEFAULT_TIMEOUT
    asset: bool = False


class Result(Row):
    """One fetch of one target. Times are milliseconds from the start of the request."""

    table: ClassVar[str] = "probe_results"

    ts: str  # UTC, ISO 8601, to the second
    target: str
    url: str
    ok: int  # 1 when the fetch completed with a status below 400
    status: int = 0
    error: str = ""  # "" when ok; else dns, connect, tls, timeout, reset, truncated, http-<code>, curl-<code>
    dns_ms: float | None = None
    connect_ms: float | None = None
    tls_ms: float | None = None
    ttfb_ms: float | None = None
    total_ms: float | None = None
    bytes: int = 0  # the body's bytes on the wire (compressed size when the server compressed it)
    http_version: str = ""
    encoding: str = ""
    cert_days: float | None = None  # days until the served certificate expires; None for plain HTTP
    marked: str = ""  # the label of the announced window this probe fell in, if any


class Mark(Row):
    """An announced interruption: probes between `start` and `end` are reported apart."""

    table: ClassVar[str] = "probe_marks"

    start: str
    end: str
    label: str


Fetch = Callable[[Target], tuple[Result, str]]
CertDays = Callable[[str, int], float | None]


def now_utc() -> datetime:
    return clock.real_now(UTC).replace(microsecond=0)


def _iso(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def store(db_path: Path | None = None) -> Store:
    return Store(db_path or default_db_path(), None, [Result, Mark])


def load_targets(raw: object) -> list[Target]:
    """The overlay's `targets` list as models. A malformed entry is a configuration error, named."""
    if not raw:
        return []
    if not isinstance(raw, list):
        raise HarnessError("probe.targets must be a list", hint="Each entry needs a name and a url.")
    targets = []
    for entry in raw:
        try:
            targets.append(Target.model_validate(entry))
        except ValidationError as e:
            raise HarnessError(
                f"probe target {entry!r} is not valid: {e.errors()[0]['msg']}",
                hint="Each entry needs a name and a url; every, timeout and asset are optional.",
            ) from e
    names = [t.name for t in targets]
    if len(set(names)) != len(names):
        raise HarnessError(
            "two probe targets share a name", hint="Target names key the record; make each unique."
        )
    return targets


# ---- one fetch ----


def _ms(seconds: object) -> float | None:
    return round(float(seconds) * 1000, 2) if isinstance(seconds, int | float) and seconds > 0 else None


def result_from_curl(target: Target, written: str, ts: str) -> Result:
    """A `Result` from curl's write-out: its JSON object, then the Content-Encoding header on a line."""
    head, _, encoding = written.partition("\n")
    try:
        out: dict[str, Any] = json.loads(head)
    except ValueError:
        return Result(ts=ts, target=target.name, url=target.url, ok=0, error="curl-output")
    code = int(out.get("exitcode") or 0)
    status = int(out.get("http_code") or 0)
    if code:
        error = _CURL_ERRORS.get(code, f"curl-{code}")
    elif status >= 400 or status == 0:
        error = f"http-{status}"
    else:
        error = ""
    return Result(
        ts=ts, target=target.name, url=target.url, ok=int(not error), status=status, error=error,
        dns_ms=_ms(out.get("time_namelookup")), connect_ms=_ms(out.get("time_connect")),
        tls_ms=_ms(out.get("time_appconnect")), ttfb_ms=_ms(out.get("time_starttransfer")),
        total_ms=_ms(out.get("time_total")), bytes=int(out.get("size_download") or 0),
        http_version=str(out.get("http_version") or ""), encoding=encoding.strip(),
    )


def fetch_with_curl(target: Target) -> tuple[Result, str]:
    """Fetch the target once. Returns the result and the decoded body (empty unless `asset` wants it)."""
    curl = which_tool("curl")
    if curl is None:
        raise HarnessError(
            "curl is not installed", hint="The probe measures with curl; install it and run again."
        )
    ts = _iso(now_utc())
    with tempfile.TemporaryDirectory() as scratch:
        body = Path(scratch) / "body"
        proc = subprocess.run(  # noqa: S603 — a fixed argv; the URL comes from the operator's own config
            [curl, "--silent", "--compressed", "--max-time", str(target.timeout),
             "--user-agent", f"harness/{__version__}", "--output", str(body if target.asset else "/dev/null"),
             "--write-out", _WRITE_OUT, target.url],
            capture_output=True, text=True, check=False, timeout=target.timeout + 5,
        )
        text = body.read_text(encoding="utf-8", errors="replace") if target.asset and body.exists() else ""
    return result_from_curl(target, proc.stdout, ts), text


def _tls_context() -> ssl.SSLContext:
    """The default verifying context, refusing anything older than TLS 1.2."""
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def cert_days_left(host: str, port: int, *, timeout: float = 5.0) -> float | None:
    """Days until the certificate the server presents expires. None when the handshake fails: the
    fetch itself records that failure, so this adds nothing to it."""
    try:
        with socket.create_connection((host, port), timeout=timeout) as raw, \
                _tls_context().wrap_socket(raw, server_hostname=host) as tls:
            not_after = (tls.getpeercert() or {}).get("notAfter")
    except (OSError, ssl.SSLError):
        return None
    if not isinstance(not_after, str):
        return None
    return round((ssl.cert_time_to_seconds(not_after) - clock.real_now(UTC).timestamp()) / 86400, 1)


def asset_target(page: Target, body: str) -> Target | None:
    """The first script a fetched page links to, as a target of its own."""
    found = _SCRIPT_SRC.search(body)
    if found is None:
        return None
    return Target(name=f"{page.name}:asset", url=urljoin(page.url, found.group(1)),
                  every=page.every, timeout=page.timeout)


# ---- a run ----


def due(targets: Iterable[Target], last_seen: dict[str, str], now: datetime) -> list[Target]:
    """The targets whose last probe is at least their interval old (less a little slack for the timer)."""
    out = []
    for target in targets:
        last = last_seen.get(target.name)
        if last is None or (now - parse_ts(last)).total_seconds() >= target.every - _DUE_SLACK:
            out.append(target)
    return out


def active_mark(marks: Iterable[Mark], ts: str) -> str:
    return next((m.label for m in marks if m.start <= ts <= m.end), "")


def run(
    targets: list[Target],
    *,
    db: Store | None = None,
    force: bool = False,
    fetch: Fetch = fetch_with_curl,
    cert_days: CertDays = cert_days_left,
    now: datetime | None = None,
    keep_days: int = DEFAULT_KEEP_DAYS,
) -> list[Result]:
    """Probe every due target once (every target with `force`), record the results and return them."""
    db = db or store()
    moment = now or now_utc()
    since = _iso(moment - timedelta(seconds=max((t.every for t in targets), default=0) + 3600))
    last_seen: dict[str, str] = {}
    for row in db.select(Result, "ts >= ?", [since]):
        last_seen[row.target] = row.ts
    marks = db.select(Mark, "end >= ?", [_iso(moment - timedelta(hours=1))])
    certs: dict[tuple[str, int], float | None] = {}
    results: list[Result] = []

    def probe(target: Target) -> str:
        result, body = fetch(target)
        parts = urlsplit(target.url)
        if parts.scheme == "https" and parts.hostname:
            key = (parts.hostname, parts.port or 443)
            if key not in certs:
                certs[key] = cert_days(*key)
            result.cert_days = certs[key]
        result.marked = active_mark(marks, result.ts)
        results.append(result)
        return body

    for target in targets if force else due(targets, last_seen, moment):
        body = probe(target)
        if target.asset and (linked := asset_target(target, body)) is not None:
            probe(linked)
    db.add(*results)
    if results and moment.minute == 0:  # hourly is often enough to hold the table to its window
        db.delete(Result, "ts < ?", [_iso(moment - timedelta(days=keep_days))])
    return results


def mark(label: str, minutes: float, *, db: Store | None = None, now: datetime | None = None) -> Mark:
    """Announce an interruption that starts now and lasts `minutes`."""
    start = now or now_utc()
    row = Mark(start=_iso(start), end=_iso(start + timedelta(minutes=minutes)), label=label)
    (db or store()).add(row)
    return row


# ---- the report ----


class Stats(BaseModel):
    """One target over one window. Availability counts the probes outside announced windows; the
    percentiles are over the fetches that succeeded."""

    target: str
    window: str  # a day (YYYY-MM-DD, UTC) or "all"
    probes: int
    failed: int
    availability: float | None  # percent, outside announced windows; None when nothing was probed there
    announced: int  # probes inside an announced window
    announced_failed: int
    ttfb_p50: float | None = None
    ttfb_p95: float | None = None
    ttfb_p99: float | None = None
    total_p50: float | None = None
    total_p95: float | None = None
    bytes: int = 0  # the newest successful fetch's bytes on the wire
    http_version: str = ""
    encoding: str = ""
    cert_days: float | None = None


class Report(BaseModel):
    since: str
    until: str
    targets: list[Stats]  # one per target over the whole window
    days: list[Stats]  # one per target per day
    failures: list[Result]
    marks: list[Mark]


def percentile(values: list[float], pct: float) -> float | None:
    """The nearest-rank percentile: the smallest value with at least `pct` percent at or below it."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, -(-len(ordered) * pct // 100))  # ceiling
    return ordered[int(rank) - 1]


def _stats(target: str, window: str, rows: list[Result]) -> Stats:
    plain = [r for r in rows if not r.marked]
    announced = [r for r in rows if r.marked]
    good = [r for r in rows if r.ok]
    ttfb = [r.ttfb_ms for r in good if r.ttfb_ms is not None]
    total = [r.total_ms for r in good if r.total_ms is not None]
    newest = good[-1] if good else None
    failed = sum(1 for r in plain if not r.ok)
    return Stats(
        target=target, window=window, probes=len(plain), failed=failed,
        availability=round(100 * (len(plain) - failed) / len(plain), 3) if plain else None,
        announced=len(announced), announced_failed=sum(1 for r in announced if not r.ok),
        ttfb_p50=percentile(ttfb, 50), ttfb_p95=percentile(ttfb, 95), ttfb_p99=percentile(ttfb, 99),
        total_p50=percentile(total, 50), total_p95=percentile(total, 95),
        bytes=newest.bytes if newest else 0, http_version=newest.http_version if newest else "",
        encoding=newest.encoding if newest else "", cert_days=newest.cert_days if newest else None,
    )


def report(*, since: datetime, until: datetime | None = None, db: Store | None = None) -> Report:
    """Availability and latency per target, over the window and per UTC day, with every failure."""
    db = db or store()
    end = until or now_utc()
    rows = db.select(Result, "ts >= ? AND ts <= ?", [_iso(since), _iso(end)])
    by_target: dict[str, list[Result]] = {}
    by_day: dict[tuple[str, str], list[Result]] = {}
    for row in rows:
        by_target.setdefault(row.target, []).append(row)
        by_day.setdefault((row.ts[:10], row.target), []).append(row)
    return Report(
        since=_iso(since), until=_iso(end),
        targets=[_stats(name, "all", found) for name, found in by_target.items()],
        days=[_stats(name, day, found) for (day, name), found in sorted(by_day.items())],
        failures=[r for r in rows if not r.ok],
        marks=db.select(Mark, "end >= ? AND start <= ?", [_iso(since), _iso(end)]),
    )
