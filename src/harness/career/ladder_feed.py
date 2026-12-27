"""The ladder feed — the standing, PACED refresh of the comp cache.

`hn career comp --refresh-stale [--limit N] [--pool] [--dry-run] [--notify]`. The Ladders tab only
holds what `hn career comp <company>` has fetched; without this verb that is a manual fetch. This makes it
a standing feed with a hard per-run cap, so the cache grows and stays fresh on its own while
levels.fyi is never burst. The cap's default is 40, sized from a clean paced run;
pacing + stop-on-throttle are the real guards, the cap is the ceiling.

The plan, in order (the first `limit` are this run's; the rest wait for the next):
  1. STALE   — cached ladders past the TTL for the feed's `{family}/{location}` key, oldest first.
  2. WATCHLIST — watchlist companies with no ladder for that key, in watchlist order (the curated
     top-down list IS the priority); a name the slug index cannot resolve exactly is SKIPPED with
     the `hn career slugs` pointer, never guessed into a paced 404.
  With `--location` naming another place, step 2 is instead the companies whose country ladder has a
  pay split and no copy for that place.
  3. POOL (`--pool`) — companies in the newest persisted pool survey per cut (in-play rows only —
     the screen-gated pane gets no fetch budget) with no ladder. Survey rows only; the watchlist is
     never written.
One company per fetch through `comp.get_ladder` (the provider's own min-interval paces the run;
the feed adds no second throttle). A company the site shows only with an account is logged, set aside
for 90 days and counted in the summary; the run continues. The run STOPS the first time the site
refuses a request — any error status but a 404, or its empty-page answer — logs it by name and never
retries inside the same run. A 404 (a slug the site does not know) is logged and the run continues.

Every candidate writes one line to `role-hunt/comp/feed-log.jsonl` (`ts · slug · action
fetched|skipped|error · reason`) — the did-it-run audit, next to the cache it feeds. `--notify`
publishes ONE bus event with the counts ("ladders: 3 refreshed, 2 new, 33 fresh"): `info` for a
normal run, `warn` for one the site stopped, so a refusal reaches a person. A run with nothing to do
publishes nothing (the pacing budget is the only thing that costs; silence is fine).
A weekly scheduled run (e.g. a launchd timer) runs it with
the default cap; launchd does not catch up after a dark week, by design.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from harness import clock
from harness.autocommit import CommitOutcome, commit_path
from harness.career import comp as compmod
from harness.career.pool import pool_dir
from harness.career.providers.levels_auth import signed_in_at
from harness.career.providers.levels_mcp import SignInRequired
from harness.career.watchlist import load_watchlist
from harness.errors import ProviderError
from harness.settings import overlay_get

LANE = "career"
PRODUCER = "ladders"
KIND = "ladder_feed"
LOG_NAME = "feed-log.jsonl"
DEFAULT_LIMIT = 40
SIGN_IN_REASON = "needs a levels.fyi sign-in"
SIGN_IN_RECHECK_DAYS = 90  # the open set can grow; ask again this often, not every run

Reason = Literal["stale", "watchlist", "place", "pool"]
Action = Literal["fetched", "skipped", "error"]


class Candidate(BaseModel):
    slug: str
    company: str
    reason: Reason
    detail: str = ""  # "fetched 2026-09-01 (8d)" / "tier: core" / "staff · US · #12"


class Skipped(BaseModel):
    """A name the plan could not turn into a fetch — reported, never guessed."""

    company: str
    reason: str


class FeedPlan(BaseModel):
    family: str
    location: str
    limit: int
    ttl_days: int
    candidates: list[Candidate] = Field(default_factory=list)  # every candidate, in feed order
    unresolved: list[Skipped] = Field(default_factory=list)
    sign_in: list[str] = Field(default_factory=list)  # slugs set aside: the site wants an account for them
    fresh: int = 0  # cached ladders inside the TTL for this key (the "N fresh" of the summary)

    @property
    def selected(self) -> list[Candidate]:
        return self.candidates[: self.limit]

    @property
    def deferred(self) -> list[Candidate]:
        return self.candidates[self.limit :]


class FeedEntry(BaseModel):
    ts: str
    slug: str
    action: Action
    reason: str


class FeedResult(BaseModel):
    plan: FeedPlan
    entries: list[FeedEntry] = Field(default_factory=list)
    stopped: str | None = None  # the throttle-shaped refusal that ended the run, verbatim

    @property
    def refreshed(self) -> int:
        return sum(1 for e in self.entries if e.action == "fetched" and e.reason == "stale")

    @property
    def new(self) -> int:
        return sum(1 for e in self.entries if e.action == "fetched" and e.reason != "stale")

    @property
    def errors(self) -> int:
        return sum(1 for e in self.entries if e.action == "error")

    @property
    def sign_in(self) -> int:
        return len(self.plan.sign_in) + sum(1 for e in self.entries if e.reason == SIGN_IN_REASON)

    def summary(self) -> str:
        s = f"ladders: {self.refreshed} refreshed, {self.new} new, {self.plan.fresh} fresh"
        if self.sign_in:
            s += f", {self.sign_in} need a sign-in"
        if self.errors:
            s += f", {self.errors} error{'s' if self.errors != 1 else ''}"
        if self.stopped:
            s += " · stopped: the site refused"
        return s


def _now() -> datetime:
    return clock.now(UTC).replace(microsecond=0)


def feed_limit() -> int:
    """The per-run cap: `career.levels.feed_limit` in the operator's overlay, else 40 (the proven batch)."""
    raw = overlay_get("career", "levels", "feed_limit", default=DEFAULT_LIMIT)
    try:
        n = int(str(raw))
    except (TypeError, ValueError):
        return DEFAULT_LIMIT
    return n if n > 0 else DEFAULT_LIMIT


def log_path(role_hunt: Path) -> Path:
    return compmod.comp_dir(role_hunt) / LOG_NAME


def _age_days(stamp: str, now: datetime) -> int | None:
    try:
        then = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    if then.tzinfo is None:
        then = then.replace(tzinfo=UTC)
    return (now - then).days


def _needs_sign_in(role_hunt: Path, now: datetime) -> set[str]:
    """Slugs whose latest line in the feed log, within the recheck window, asked for an account. A
    refusal from before the current sign-in says nothing now, so it does not count."""
    since = signed_in_at()
    try:
        lines = log_path(role_hunt).read_text(encoding="utf-8").splitlines()
    except OSError:
        return set()
    last: dict[str, dict[str, Any]] = {}
    for ln in lines:
        try:
            row = json.loads(ln)
            last[str(row["slug"])] = row
        except (ValueError, KeyError, TypeError):
            continue
    out = set()
    for slug, row in last.items():
        stamp = str(row.get("ts", ""))
        age = _age_days(stamp, now)
        if since is not None and age is not None and datetime.fromisoformat(stamp).timestamp() < since:
            continue
        if row.get("reason") == SIGN_IN_REASON and age is not None and age < SIGN_IN_RECHECK_DAYS:
            out.add(slug)
    return out


def _cached_for_key(role_hunt: Path, key: str) -> dict[str, dict[str, Any]]:
    """slug → the cached ladder entry for `key` (every cache file, readable ones only)."""
    out: dict[str, dict[str, Any]] = {}
    d = compmod.comp_dir(role_hunt)
    if not d.exists():
        return out
    for p in sorted(d.glob("*.json")):
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, dict):
            continue
        entry = (raw.get("ladders") or {}).get(key)
        if isinstance(entry, dict):
            out[str(raw.get("slug") or p.stem)] = entry
    return out


def _newest_survey_rows(role_hunt: Path) -> list[tuple[str, str, str]]:
    """(slug, company, detail) for the in-play rows of the newest survey per cut key — the same
    newest-per-cut rule `pool --survey` merges by."""
    d = pool_dir(role_hunt)
    if not d.exists():
        return []
    newest: dict[str, Path] = {}
    for p in sorted(d.glob("*.json")):
        newest[p.stem.split("-", 3)[-1]] = p
    rows: list[tuple[str, str, str]] = []
    for p in newest.values():
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        cut = data.get("cut") or {}
        level = str(cut.get("level", "")).lower().split("-")[0] or "all"
        geo = str(cut.get("geo", "")).replace("-", " ")
        for r in data.get("rows", []):
            slug, company = str(r.get("slug", "")), str(r.get("company", ""))
            if slug:
                rows.append((slug, company or slug, f"{level} · {geo} · #{r.get('rank', '?')}"))
    return rows


def _index_candidates(role_hunt: Path, company: str) -> list[str]:
    """The slug index's nearest candidates for a name (empty without an index)."""
    from harness.career.levels_index import load_index, resolve_slug_in_index

    try:
        index = load_index(role_hunt)
    except ProviderError:
        return []
    if index is None:
        return []
    hit, candidates = resolve_slug_in_index(index, company)
    return [hit] if hit else list(candidates)


def plan_feed(
    role_hunt: Path,
    tracker_path: Path,
    *,
    limit: int | None = None,
    include_pool: bool = False,
    family: str = compmod.DEFAULT_FAMILY,
    location: str = compmod.DEFAULT_LOCATION,
    ttl_days: int = compmod.TTL_DAYS,
    now: datetime | None = None,
) -> FeedPlan:
    """The ordered candidate list (stale-oldest → watchlist-without-ladder → pool rows) + the fresh
    count. Pure over the disk (cache files, watchlist, surveys, the slug index); no network."""
    now = now or _now()
    key = f"{family}/{location}"
    plan = FeedPlan(family=family, location=location, limit=limit or feed_limit(), ttl_days=ttl_days)
    cached = _cached_for_key(role_hunt, key)
    seen: set[str] = set()

    # (1) stale, oldest first
    stale: list[tuple[int, Candidate]] = []
    for slug, entry in cached.items():
        stamp = str(entry.get("fetched_at", ""))
        age = _age_days(stamp, now)
        if age is None or age >= ttl_days:
            detail = f"fetched {stamp[:10] or 'unknown'} ({age}d)" if age is not None else "unstamped"
            company = str(entry.get("company") or slug)
            cand = Candidate(slug=slug, company=company, reason="stale", detail=detail)
            stale.append((age if age is not None else 10**6, cand))
        else:
            plan.fresh += 1
    for _, cand in sorted(stale, key=lambda t: -t[0]):
        plan.candidates.append(cand)
        seen.add(cand.slug)

    # A second place: only the companies whose country ladder the site answers in full. The watchlist
    # was already asked there, so asking again here would only repeat its refusals.
    elsewhere = location != compmod.DEFAULT_LOCATION
    if elsewhere:
        for slug, entry in _cached_for_key(role_hunt, f"{family}/{compmod.DEFAULT_LOCATION}").items():
            if slug not in cached and any(lv.get("base") for lv in entry.get("levels", [])):
                seen.add(slug)
                plan.candidates.append(Candidate(
                    slug=slug, company=str(entry.get("company") or slug), reason="place", detail=location
                ))

    # (2) watchlist companies with no ladder for this key
    try:
        wl = None if elsewhere else load_watchlist(tracker_path, root=role_hunt)
    except ProviderError as e:
        plan.unresolved.append(Skipped(company="(watchlist)", reason=str(e)))
        wl = None
    if wl is not None:
        for wc in wl.companies:
            try:
                slug = compmod.resolve_slug(role_hunt, wc.name)
            except ProviderError as e:
                # The index has no exact hit — but a manual fetch may have cached this company by its
                # site slug already (e.g. Example Labs → `example`, Acme Robotics → `acme-robotics`): a cached
                # nearest candidate means COVERED, not unresolved.
                covered = next((c for c in _index_candidates(role_hunt, wc.name) if c in cached), None)
                if covered is None:
                    plan.unresolved.append(Skipped(company=wc.name, reason=str(e)))
                continue
            if slug in seen or slug in cached:
                continue
            seen.add(slug)
            plan.candidates.append(
                Candidate(slug=slug, company=wc.name, reason="watchlist", detail=f"tier: {wc.tier or '—'}")
            )

    # (3) the newest survey per cut, in-play rows only
    if include_pool:
        for slug, company, detail in _newest_survey_rows(role_hunt):
            if slug in seen or slug in cached:
                continue
            seen.add(slug)
            plan.candidates.append(Candidate(slug=slug, company=company, reason="pool", detail=detail))

    gated = _needs_sign_in(role_hunt, now)
    plan.sign_in = [c.slug for c in plan.candidates if c.slug in gated]
    plan.candidates = [c for c in plan.candidates if c.slug not in gated]
    return plan


_HTTP_STATUS = re.compile(r"\bHTTP (\d{3})\b")
_REFUSAL_TELLS = ("empty page", "too many requests", "rate limit")


def is_throttle(err: BaseException) -> bool:
    """Whether the site is saying stop. The run ends on it and never retries.

    Any error status counts except a 404, which only means the site has no such page. The list is
    deliberately not an allowlist of known codes: a site that starts answering with a verification
    page (a 405 here) is refusing just as much as one that answers 429, and a feed that kept going
    would send its whole batch into the refusal.
    """
    msg = str(err)
    status = _HTTP_STATUS.search(msg)
    if status:
        return status.group(1) != "404"
    return any(tell in msg.lower() for tell in _REFUSAL_TELLS)


def _append_log(path: Path, entry: FeedEntry) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry.model_dump()) + "\n")


def run_feed(
    role_hunt: Path,
    plan: FeedPlan,
    *,
    fetch: compmod.LadderFetch | None = None,
    log: Path | None = None,
    now: datetime | None = None,
) -> FeedResult:
    """Fetch the plan's selected candidates in order, one paced call each, logging every outcome.
    `fetch` resolves at call time inside `get_ladder` (a test replaces the provider; the real
    provider's min-interval is the pacing). Stops on the first throttle-shaped refusal."""
    now = now or _now()
    log = log or log_path(role_hunt)
    res = FeedResult(plan=plan)
    stopped = False
    for cand in plan.selected:
        ts = now.isoformat()
        if stopped:
            entry = FeedEntry(ts=ts, slug=cand.slug, action="skipped", reason="stopped after a refusal")
        else:
            try:
                compmod.get_ladder(
                    role_hunt,
                    cand.company,
                    family=plan.family,
                    location=plan.location,
                    refresh=True,
                    fetch=fetch,
                    slug=cand.slug,
                )
                entry = FeedEntry(ts=ts, slug=cand.slug, action="fetched", reason=cand.reason)
            except SignInRequired:
                entry = FeedEntry(ts=ts, slug=cand.slug, action="skipped", reason=SIGN_IN_REASON)
            except ProviderError as e:
                entry = FeedEntry(ts=ts, slug=cand.slug, action="error", reason=str(e)[:400])
                if is_throttle(e):
                    res.stopped = str(e)[:400]
                    stopped = True
        res.entries.append(entry)
        _append_log(log, entry)
    return res


def commit_run(role_hunt: Path, repo: Path, res: FeedResult, *, notify: bool = False) -> CommitOutcome:
    """Commit what the run wrote (the comp directory: ladders and the feed log) so a scheduled run
    leaves the repository clean. With `notify`, a commit that failed or couldn't be pushed is one
    bus warning: an unattended run's unpushed commit is otherwise invisible until someone trips on it."""
    fetched = sum(1 for e in res.entries if e.action == "fetched")
    outcome = commit_path(
        repo,
        compmod.comp_dir(role_hunt).relative_to(repo).as_posix(),
        f"career(ladders): standing-agent ladder feed {_now():%Y-%m-%d} — {fetched} fetched, "
        f"{res.errors} error{'s' if res.errors != 1 else ''} ({{n}} file(s))",
    )
    if notify and outcome.needs_attention:
        from harness.bus.models import EventDraft
        from harness.bus.service import BusService

        BusService().publish(EventDraft(
            producer=PRODUCER, lane=LANE, kind="ladder_feed_commit", subject="ladders",
            title="ladders: the run's files are not pushed",
            body=f"{outcome.note}\nrepo: {repo}",
            severity="warn",
        ))
    return outcome


def publish_summary(res: FeedResult, *, stamp: str | None = None) -> bool:
    """One bus event per run that did something (a fetch, an error, or a stop): `info`, or `warn`
    when the site stopped the run. A run whose plan was empty publishes nothing. Returns whether an
    event was published."""
    if not res.entries:
        return False
    from harness.bus.models import EventDraft
    from harness.bus.service import BusService

    stamp = stamp or _now().strftime("%Y%m%dT%H%M%SZ")
    fetched = [e.slug for e in res.entries if e.action == "fetched"]
    errored = [f"{e.slug}: {e.reason}" for e in res.entries if e.action == "error"]
    body_lines = []
    if fetched:
        body_lines.append("fetched: " + ", ".join(fetched))
    if errored:
        body_lines.append("errors: " + " · ".join(errored))
    if res.stopped:
        body_lines.append(f"stopped: {res.stopped}")
    deferred = len(res.plan.deferred)
    if deferred:
        body_lines.append(f"{deferred} more wait for the next run (cap {res.plan.limit})")
    BusService().publish(
        EventDraft(
            producer=PRODUCER,
            lane=LANE,
            kind=KIND,
            subject="ladders",
            title=res.summary(),
            body="\n".join(body_lines),
            payload={
                "refreshed": res.refreshed,
                "new": res.new,
                "fresh": res.plan.fresh,
                "errors": res.errors,
                "deferred": deferred,
                "stopped": res.stopped,
                "fetched": fetched,
            },
            severity="warn" if res.stopped else "info",
            idempotency_key=f"{PRODUCER}:{KIND}:{stamp}",
        )
    )
    return True
