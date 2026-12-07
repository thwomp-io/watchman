"""Static reference-almanac reader — the proactive-surfacing layer.

Parses ``{corpus}/travel/reference/*.md`` (the `sports-schedules` + `key-dates-and-holidays` almanac)
into dated :class:`EventResult` entries tagged ``source="reference"``, so a window scan can MERGE
known centerpiece games + holidays + mega-events with live Ticketmaster results. The point: surface
trip-worthy dates the harness would otherwise only catch by a *reactive* live scan of a window it was
already looking at (e.g. a followed team's away game in a city the user was already eyeing).

The followed teams are **config-driven** (`EventWeights.followed_teams`) — the parser carries no
hardcoded team names or cities; a schedule section is matched to a team by its configured
``section_match`` substring.

Markdown-table driven + column-name aware (tolerant of column order). Full-date cells (e.g.
"Mon Sep 7 2026") parse directly; the year-less NFL game tables infer the year from the file's
``current_through: 2026-2027`` season range (month >= Aug -> first year, else second). A row with no
parseable date is skipped. Heading-anchored classification only — never parses prose for numbers.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from datetime import date
from pathlib import Path

from harness import clock
from harness.travel.models import EventResult
from harness.travel.ranking.weights import FollowedTeam

_MONTHS = {
    m: i
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1
    )
}
# "Mon Sep 7 2026" | "December 7, 2026" | "Sep 7" (year-less → season-inferred)
_DATE_RE = re.compile(
    r"(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*\.?\s+)?"
    r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:,?\s+(\d{4}))?",
    re.IGNORECASE,
)
# "2026-2027" or "2026-27" (the short form a season is usually written in)
_SEASON_RE = re.compile(r"(\d{4})\s*[-–]\s*(\d{4}|\d{2})\b")
# a personal date that comes round every year: its section says "recurring", or its cell says so
_RECURS_RE = re.compile(r"\b(annual|annually|yearly|every year)\b", re.IGNORECASE)


def _clean(cell: str) -> str:
    """Strip markdown emphasis / link-markup / decorative glyphs; collapse whitespace."""
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", cell)  # [text](url) -> text
    s = re.sub(r"\*\([^)]*\)\*", "", s)  # an italic aside, "*(captured 2026-09-19)*"
    for ch in ("**", "*", "⭐", "🏟️", "🏟", "⭐⭐"):
        s = s.replace(ch, "")
    return " ".join(s.split()).strip()


def _parse_date(cell: str, season: tuple[int, int] | None) -> date | None:
    m = _DATE_RE.search(cell)
    if not m:
        return None
    month = _MONTHS[m.group(1)[:3].lower()]
    day = int(m.group(2))
    if m.group(3):
        year = int(m.group(3))
    elif season:
        year = season[0] if month >= 8 else season[1]
    else:
        return None
    try:
        return date(year, month, day)
    except ValueError:
        return None


def read_reference(
    corpus_path: Path, followed_teams: list[FollowedTeam] | None = None, years: Iterable[int] | None = None
) -> list[EventResult]:
    """Parse every ``reference/*.md`` (except README) into source="reference" EventResults.
    `followed_teams` config-drives the schedule parser (default none → no team schedules surfaced).
    A recurring personal date (its section heading says "recurring", or its date cell says "annual")
    is emitted once in each of `years` (default: this year and next), on its month and day."""
    span = sorted(set(years)) if years is not None else [clock.today().year, clock.today().year + 1]
    ref_dir = corpus_path / "reference"
    if not ref_dir.is_dir():
        return []
    teams = followed_teams or []
    out: list[EventResult] = []
    games: list[_Game] = []
    for fp in sorted(ref_dir.glob("*.md")):
        if fp.name.lower() == "readme.md":
            continue
        out.extend(_parse_file(fp, teams, span, games))
    doubled = _same_game_rows(games)
    return [e for e in out if id(e) not in doubled]


# One schedule row as parsed: the event, whose schedule it came from, the opponent as written, and
# whether it is that team's home game.
_Game = tuple[EventResult, FollowedTeam, str, bool]


def _names(team: FollowedTeam, text: str) -> bool:
    """Does an opponent cell name this team: by its name, or by the city of its home venue?"""
    low = text.lower()
    city = team.home_venue.split(",")[0].strip().lower()
    return team.name.lower() in low or bool(city and city in low)


def _same_game_rows(games: list[_Game]) -> set[int]:
    """The rows to drop (by identity) where two followed teams' schedules list one game: same day,
    same league, one team at home and the other away, and at least one row's opponent naming the
    other team. The home team's row is kept, since it carries the venue. Two followed teams playing
    different opponents on one day are two games and both stay."""
    drop: set[int] = set()
    for home_event, home_team, home_opp, at_home in games:
        if not at_home:
            continue
        for away_event, away_team, away_opp, away_home in games:
            if away_home or away_team is home_team or away_event.local_date != home_event.local_date:
                continue
            if away_team.league != home_team.league:
                continue
            if _names(away_team, home_opp) or _names(home_team, away_opp):
                drop.add(id(away_event))
    return drop


def _parse_file(
    fp: Path, teams: list[FollowedTeam], years: list[int], games: list[_Game] | None = None,
) -> list[EventResult]:
    text = fp.read_text()
    season: tuple[int, int] | None = None
    for line in text.splitlines():
        if line.lower().startswith("current_through"):
            sm = _SEASON_RE.search(line)
            if sm:
                first, second = int(sm.group(1)), int(sm.group(2))
                if second < 100:  # "2026-27": the second year shares the first one's century
                    second += first - first % 100
                season = (first, second)
            break
    out: list[EventResult] = []
    section = ""
    cols: list[str] | None = None
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("#"):
            section = s.lstrip("#").strip().lower()
            cols = None
            continue
        if not s:
            cols = None  # blank line ends a table
            continue
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        if set("".join(cells)) <= set("-: "):
            continue  # |---|---| separator
        low = [c.lower() for c in cells]
        if cols is None:
            if any(h in low for h in ("date", "when")):
                cols = low  # header row
            continue
        row = dict(zip(cols, cells, strict=False))
        when = row.get("date", "") or row.get("when", "")
        if "personal" in section and ("recurring" in section or _RECURS_RE.search(when)):
            out.extend(_recurring(row, when, years))
            continue
        entry = _row_to_event(row, section, season, teams, games)
        if entry is not None:
            out.append(entry)
    return out


def _recurring(row: dict[str, str], when: str, years: list[int]) -> list[EventResult]:
    """A personal date on its month and day in each year (Feb 29 falls back to Feb 28)."""
    m = _DATE_RE.search(when)
    if not m:
        return []
    month, day = _MONTHS[m.group(1)[:3].lower()], int(m.group(2))
    name = _clean(row.get("what", "")) or "Personal date"
    out: list[EventResult] = []
    for year in years:
        try:
            d = date(year, month, day)
        except ValueError:
            d = date(year, month, day - 1)
        out.append(EventResult(name=name, segment="Personal", local_date=d.isoformat(), source="reference"))
    return out


def _row_to_event(
    row: dict[str, str], section: str, season: tuple[int, int] | None, teams: list[FollowedTeam],
    games: list[_Game] | None = None,
) -> EventResult | None:
    d = _parse_date(row.get("date", "") or row.get("when", ""), season)
    if d is None:
        return None
    iso = d.isoformat()

    team = next((t for t in teams if t.section_match.lower() in section), None)
    if team is not None and ("opponent" in row or "h/a" in row):
        opp = re.sub(r"^@\s*", "", _clean(row.get("opponent", ""))) or "TBD"
        ha = (row.get("h/a") or "").lower()
        is_home = team.home_only or "home" in ha
        # home → "{team} vs {opp}" at the team's home venue; away → "{team} @ {opp}", venue unknown.
        name = f"{team.name} vs {opp}" if is_home else f"{team.name} @ {opp}"
        city = team.home_venue if is_home else ""
        game = EventResult(
            name=name, segment="Sports", genre=team.sport, subgenre=team.league, local_date=iso,
            venue=city, city=city, source="reference",
        )
        if games is not None:
            games.append((game, team, opp, is_home))
        return game
    if "mega-event" in section:
        return EventResult(
            name=_clean(row.get("event", "")) or "Mega-event", segment="Mega-event",
            local_date=iso, venue=_clean(row.get("where", "")), city=_clean(row.get("where", "")),
            source="reference",
        )
    if "personal" in section:
        return EventResult(
            name=_clean(row.get("what", "")) or "Personal date", segment="Personal",
            local_date=iso, source="reference",
        )
    if "holiday" in section or "long-weekend" in section:
        shape = _clean(row.get("long-weekend shape", ""))
        hol = _clean(row.get("holiday", "")) or "Holiday"
        return EventResult(
            name=f"{hol} — {shape}" if shape else hol, segment="Holiday", local_date=iso,
            source="reference",
        )
    return None  # unrecognized section — don't guess
