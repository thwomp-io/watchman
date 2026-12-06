"""The probe: what is due, how a curl write-out becomes a result, the record, and the report."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from harness.errors import HarnessError
from harness.probe import core
from harness.probe.cli import app
from harness.probe.core import Result, Target

runner = CliRunner()
NOW = datetime(2026, 3, 2, 12, 0, 30, tzinfo=UTC)

HEALTH = Target(name="health", url="http://127.0.0.1:8787/health")
PAGE = Target(name="page", url="https://console.example.net:8788/", every=600, asset=True)
PAGE_BODY = '<html><script type="module" crossorigin src="/assets/index-AbC123.js"></script></html>'


def _written(**fields: object) -> str:
    base = {"exitcode": 0, "http_code": 200, "time_namelookup": 0.001, "time_connect": 0.002,
            "time_appconnect": 0.0, "time_starttransfer": 0.004, "time_total": 0.005,
            "size_download": 61, "http_version": "1.1"}
    return json.dumps({**base, **fields}) + "\n"


@pytest.fixture
def db(tmp_path: Path) -> core.Store:
    return core.store(tmp_path / "state" / "ledger.db")


def _fetcher(outcomes: dict[str, str], at: datetime = NOW):
    """A fetch that answers from a table of write-outs keyed by target name; pages return PAGE_BODY."""
    calls: list[str] = []

    def fetch(target: Target) -> tuple[Result, str]:
        calls.append(target.name)
        written = outcomes.get(target.name, _written())
        return core.result_from_curl(target, written, core._iso(at)), PAGE_BODY if target.asset else ""

    fetch.calls = calls  # type: ignore[attr-defined]
    return fetch


def test_a_write_out_becomes_a_result_with_times_in_milliseconds() -> None:
    r = core.result_from_curl(HEALTH, _written(size_download=360000, http_version="2") + "gzip", "t")
    assert (r.ok, r.status, r.error) == (1, 200, "")
    assert (r.dns_ms, r.connect_ms, r.tls_ms, r.ttfb_ms, r.total_ms) == (1.0, 2.0, None, 4.0, 5.0)
    assert (r.bytes, r.http_version, r.encoding) == (360000, "2", "gzip")


@pytest.mark.parametrize(
    ("fields", "error"),
    [({"exitcode": 7, "http_code": 0}, "connect"), ({"exitcode": 6, "http_code": 0}, "dns"),
     ({"exitcode": 28, "http_code": 0}, "timeout"), ({"exitcode": 60, "http_code": 0}, "tls"),
     ({"exitcode": 56, "http_code": 0}, "reset"), ({"exitcode": 99, "http_code": 0}, "curl-99"),
     ({"http_code": 503}, "http-503"), ({"http_code": 403}, "http-403")],
)
def test_a_failure_is_named_by_its_class(fields: dict[str, object], error: str) -> None:
    r = core.result_from_curl(HEALTH, _written(**fields), "t")
    assert (r.ok, r.error) == (0, error)


def test_output_that_is_not_curls_json_is_a_failure_not_a_crash() -> None:
    assert core.result_from_curl(HEALTH, "", "t").error == "curl-output"


def test_a_target_is_due_when_its_interval_has_passed(db: core.Store) -> None:
    fetch = _fetcher({})
    first = core.run([HEALTH, PAGE], db=db, fetch=fetch, cert_days=lambda h, p: 50.0, now=NOW)
    assert [r.target for r in first] == ["health", "page", "page:asset"]
    assert first[2].url == "https://console.example.net:8788/assets/index-AbC123.js"
    assert first[0].cert_days is None and first[1].cert_days == 50.0  # plain HTTP has no certificate

    fetch.calls.clear()  # type: ignore[attr-defined]
    core.run([HEALTH, PAGE], db=db, fetch=fetch, cert_days=lambda h, p: 50.0, now=NOW + timedelta(seconds=60))
    assert fetch.calls == ["health"]  # type: ignore[attr-defined]  # the page waits for its ten minutes

    fetch.calls.clear()  # type: ignore[attr-defined]
    core.run([HEALTH, PAGE], db=db, fetch=fetch, cert_days=lambda h, p: 50.0,
             now=NOW + timedelta(seconds=75), force=True)
    assert fetch.calls == ["health", "page", "page:asset"]  # type: ignore[attr-defined]


def test_the_certificate_is_read_once_per_host_in_a_run(db: core.Store) -> None:
    seen: list[tuple[str, int]] = []

    def cert_days(host: str, port: int) -> float:
        seen.append((host, port))
        return 12.5

    core.run([PAGE], db=db, fetch=_fetcher({}), cert_days=cert_days, now=NOW)
    assert seen == [("console.example.net", 8788)]


def _row(minute: int, *, ok: bool = True, ttfb: float = 4.0, target: str = "health", marked: str = "",
         day: int = 2) -> Result:
    ts = core._iso(datetime(2026, 3, day, 12, minute, tzinfo=UTC))
    return Result(ts=ts, target=target, url="u", ok=int(ok), status=200 if ok else 0,
                  error="" if ok else "connect", ttfb_ms=ttfb if ok else None,
                  total_ms=ttfb + 1 if ok else None, bytes=61, http_version="1.1", marked=marked)


def test_the_report_sets_announced_failures_apart_and_ranks_successes(db: core.Store) -> None:
    rows = [_row(m, ttfb=float(m + 1)) for m in range(20)]  # ttfb 1..20
    rows += [_row(20, ok=False), _row(21, ok=False, marked="deploy"), _row(22, marked="deploy"),
             _row(5, day=3, target="other")]
    db.add(*rows)
    found = core.report(since=datetime(2026, 3, 1, tzinfo=UTC), until=datetime(2026, 3, 4, tzinfo=UTC), db=db)
    health = next(s for s in found.targets if s.target == "health")
    assert (health.probes, health.failed, health.availability) == (21, 1, 95.238)
    assert (health.announced, health.announced_failed) == (2, 1)
    assert (health.ttfb_p50, health.ttfb_p95, health.ttfb_p99) == (10.0, 19.0, 20.0)
    assert [(s.window, s.target) for s in found.days] == [("2026-03-02", "health"), ("2026-03-03", "other")]
    assert [(f.error, f.marked) for f in found.failures] == [("connect", ""), ("connect", "deploy")]


def test_percentile_is_nearest_rank() -> None:
    assert core.percentile([], 95) is None
    assert core.percentile([7.0], 99) == 7.0
    assert core.percentile([float(v) for v in range(1, 101)], 95) == 95.0
    assert core.percentile([3.0, 1.0, 2.0], 50) == 2.0


def test_a_probe_inside_a_marked_window_carries_its_label(db: core.Store) -> None:
    core.mark("deploy", 3, db=db, now=NOW - timedelta(minutes=1))
    inside = core.run([HEALTH], db=db, fetch=_fetcher({"health": _written(exitcode=7, http_code=0)}), now=NOW)
    assert (inside[0].error, inside[0].marked) == ("connect", "deploy")
    later = NOW + timedelta(minutes=5)
    after = core.run([HEALTH], db=db, fetch=_fetcher({}, at=later), now=later)
    assert after[0].marked == ""


def test_results_past_the_retention_window_are_dropped_on_the_hour(db: core.Store) -> None:
    db.add(_row(0, day=1))
    on_the_hour = datetime(2026, 3, 20, 13, 0, 5, tzinfo=UTC)
    core.run([HEALTH], db=db, fetch=_fetcher({}, at=on_the_hour), now=on_the_hour, keep_days=7)
    assert [r.ts[:10] for r in db.all(Result)] == ["2026-03-20"]


def test_targets_are_validated_with_the_entry_named() -> None:
    assert core.load_targets(None) == []
    assert core.load_targets([{"name": "a", "url": "http://x/"}])[0].every == 60
    with pytest.raises(HarnessError, match="not valid"):
        core.load_targets([{"name": "a"}])
    with pytest.raises(HarnessError, match="share a name"):
        core.load_targets([{"name": "a", "url": "http://x/"}, {"name": "a", "url": "http://y/"}])


def test_run_without_targets_fails_with_the_fix(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("TRACKER_PATH", str(tmp_path / "corpus"))
    monkeypatch.delenv("WEIGHTS_PACK", raising=False)
    result = runner.invoke(app, ["run"])
    assert result.exit_code == 1
    assert "no probe targets are configured" in result.output and "hint:" in result.output


def test_mark_and_report_verbs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HARNESS_STATE_DIR", str(tmp_path / "state"))
    assert runner.invoke(app, ["report"]).output.strip() == "no probes recorded in the window"
    assert "marked deploy" in runner.invoke(app, ["mark", "deploy", "--minutes", "2"]).output
    core.store().add(Result(ts=core._iso(core.now_utc()), target="health", url="u", ok=1, status=200,
                            ttfb_ms=3.5, total_ms=4.0, bytes=61, http_version="1.1"))
    out = json.loads(runner.invoke(app, ["report", "--json"]).output)
    assert out["targets"][0]["availability"] == 100.0 and out["marks"][0]["label"] == "deploy"
    assert "health" in runner.invoke(app, ["report", "--daily"]).output
