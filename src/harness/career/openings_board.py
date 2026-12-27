"""The Openings tab's contract (`hn career roles --board --json`): one row per company, its openings
grouped by kind of work, beside what its Staff level pays.

Pay is the Pay tab's own figure (`career.pay`), looked up and never worked out again. Facilities, business
and hardware roles stay in the scan and off this board; the board says how many it left out.
"""

from __future__ import annotations

import re

from pydantic import BaseModel, Field

from harness.career.models import CompanyScan
from harness.career.pay import PayView
from harness.career.roles import RoleItem

LEAD = "lead"
GROUP_OF = {
    "SRE / Reliability": "sre", "Platform / Infra": "platform", "Security": "security",
    "Software / ML": "software",
}
GROUPS = (  # in reading order, which is also the order a company's openings rank in
    ("sre", "SRE", "SRE"), ("platform", "Platform and infra", "Platform and infra"),
    (LEAD, "Managers", "Manager"), ("security", "Security", "Security"), ("software", "Software", "Software"),
)


class BoardGroup(BaseModel):
    key: str
    label: str  # the column
    one: str  # one opening of it


class BoardOpening(BaseModel):
    title: str
    url: str
    group: str
    staff_up: bool  # Staff or above, or a manager
    new: bool
    place_class: str  # home | remote_us | relocation | outside_us | unknown
    place: str
    posted: str  # the pay range as posted
    days_old: int | None


class BoardPay(BaseModel):
    level: str
    cash: int
    stock: int
    liquid: int
    listed: bool
    confirmed: bool


class BoardCompany(BaseModel):
    company: str
    slug: str
    pay: BoardPay | None
    openings: list[BoardOpening]
    closed: int | None  # gone since the previous scan; None = one of the two scans could not say
    kept_from: str | None  # the board failed today: these rows are from this earlier scan
    capped: bool  # a keyword hit the board's search cap, so there are more openings than these
    screen_flag: str  # "none", or why the company is screened out
    doc: str | None


class OpeningsBoard(BaseModel):
    as_of: str
    previous: str  # the scan before this one, "" when there is none
    home: str  # the home area's first place, as a label
    groups: list[BoardGroup]
    companies: list[BoardCompany] = Field(default_factory=list)
    left_out: int = 0  # facilities, business and hardware openings in the scan
    unread: list[str] = Field(default_factory=list)  # boards that failed with nothing earlier to show
    pick: str | None = None  # the company another tab asked for
    attribution: str = ""


def place_label(location: str, place_class: str, home: list[str], *, remote: bool) -> str:
    """Where the seat is, short: the home place when it has one, "Remote, US", else as posted."""
    if place_class == "remote_us":
        return "Remote, US"
    if place_class == "home":
        low = location.lower()
        hit = next((h for h in home if re.search(rf"(?<![a-z]){re.escape(h)}(?![a-z])", low)), None)
        if hit:
            return hit.title() + (" or remote" if remote or "remote" in low else "")
    return location


def _closed(now: CompanyScan | None, before: CompanyScan | None) -> int | None:
    if now is None or before is None or now.error or before.error:
        return None
    if now.capped or before.capped:
        return None  # a posting can drop out of a capped search and still be open
    still = {o.url.casefold() for o in now.matched}
    return sum(o.url.casefold() not in still for o in before.matched)


def build_board(
    items: list[RoleItem],
    gated: list[RoleItem],
    scans: list[CompanyScan],
    previous: list[CompanyScan],
    pay: PayView,
    *,
    as_of: str,
    previous_day: str,
    home: list[str],
    pick: str | None = None,
) -> OpeningsBoard:
    now = {s.company: s for s in scans}
    before = {s.company: s for s in previous}
    remote = {o.url: o.remote is True for s in scans for o in s.matched}
    paid = {c.slug: c for c in pay.companies}
    board = OpeningsBoard(
        as_of=as_of, previous=previous_day, home=home[0].title() if home else "",
        groups=[BoardGroup(key=k, label=label, one=one) for k, label, one in GROUPS],
        unread=[s.company for s in scans if s.error and not s.matched],
        pick=pick, attribution=pay.attribution,
    )
    by: dict[str, BoardCompany] = {}
    for r in [*items, *gated]:
        group = LEAD if r.level == LEAD else GROUP_OF.get(r.shape)
        if group is None:
            board.left_out += 1
            continue
        c = by.get(r.company)
        if c is None:
            scan, p = now.get(r.company), paid.get(r.slug)
            seat = p.seats.get(pay.default_seat) if p else None
            lv = p and seat and next(
                (x for x in p.places.get("united-states", []) if x.level == seat.level), None)
            c = by[r.company] = BoardCompany(
                company=r.company, slug=r.slug, openings=[],
                pay=BoardPay(level=lv.level, cash=lv.base + lv.bonus, stock=lv.stock, liquid=lv.liquid,
                             listed=bool(p.ticker), confirmed=seat.confirmed) if p and seat and lv else None,
                closed=_closed(scan, before.get(r.company)),
                kept_from=scan.kept_from if scan else None, capped=bool(scan and scan.capped),
                screen_flag=r.screen_flag if r.screened_out else "none", doc=r.profile or r.doc,
            )
        c.openings.append(BoardOpening(
            title=r.title, url=r.url, group=group, staff_up=r.level in ("in_band", LEAD), new=r.new,
            place_class=r.location_class, posted=r.salary, days_old=r.days_old,
            place=place_label(r.location, r.location_class, home, remote=remote.get(r.url, False)),
        ))
    rank = {k: i for i, (k, _, _) in enumerate(GROUPS)}
    for c in by.values():
        c.openings.sort(key=lambda o: (
            not o.staff_up, rank[o.group], not o.new, 999 if o.days_old is None else o.days_old, o.title))
    board.companies = sorted(
        by.values(), key=lambda c: (c.screen_flag != "none", -(c.pay.liquid if c.pay else -1), c.company))
    return board


def board_payload(tracker: object, role_hunt: object, *, company: str | None = None) -> OpeningsBoard:
    """The board from what is on disk. No network."""
    from pathlib import Path

    from harness.career.comp import ladders_contract
    from harness.career.geo import home_area
    from harness.career.roles import scan_items
    from harness.career.service import CareerService, slugify

    tr, rh = Path(str(tracker)), Path(str(role_hunt))
    items, gated, scans, as_of = scan_items(tr, rh)
    previous, day = CareerService(tr, role_hunt_root=rh).previous_scan(as_of)
    want = slugify(company) if company and company != "auto" else None
    pick = want and next((r.slug for r in [*items, *gated] if want in (r.slug, slugify(r.company))), None)
    return build_board(
        items, gated, scans, previous, PayView.model_validate(ladders_contract(rh)["pay"]),
        as_of=as_of, previous_day=day, home=home_area(), pick=pick,
    )
