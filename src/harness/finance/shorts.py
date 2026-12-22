"""Short interest and short-sale volume per name: a measured read of whether shorts are adding or covering.

A rally led by heavily shorted names is often read as shorts being forced to buy back. That read needs
the short position itself. FINRA publishes it twice a month, about a week after each settlement date, so
the newest figure is always one to three weeks old; the output says how old. The daily short-sale volume
is fresher, but it counts every sale marked short (market makers' hedging included). It is shown as a
share of the day's volume and never described as positioning.

Rules the assembly keeps:
- A row FINRA flags as a split (`stockSplitFlag`) compares a pre-split count with a post-split one, so
  its change is blank with the reason, never a jump in shorting; a change across such a row is too.
- FINRA floors days to cover at 1.00; that value reads "1 day or less".
- Short interest as a share of shares outstanding uses the company's own cover count (EDGAR). When the
  count is missing, or predates a split FINRA flagged, the share is blank with the reason.
- A name FINRA does not carry is "not reported", never zero.

The functions here are pure; the caller fetches.
"""

from __future__ import annotations

import statistics
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any

DTC_FLOOR = 1.0  # FINRA reports days to cover of one day or less as 1.00
VOLUME_LABEL = "short-sale volume, includes market-making; not short interest"


def _num(v: Any) -> float | None:
    try:
        return None if v is None else float(v)
    except (TypeError, ValueError):
        return None


def _pct(new: float | None, old: float | None) -> float | None:
    if new is None or not old:
        return None
    return round((new / old - 1) * 100, 2)


def history_rows(raw: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """FINRA rows → the fields this view uses, oldest first."""
    out = []
    for r in sorted(raw, key=lambda r: str(r["settlementDate"])):
        split = bool(r.get("stockSplitFlag"))
        out.append({
            "settlement": str(r["settlementDate"])[:10],
            "short_shares": _num(r.get("currentShortPositionQuantity")),
            "previous": _num(r.get("previousShortPositionQuantity")),
            # FINRA's own change compares across a split as if nothing happened
            "change_pct": None if split else _num(r.get("changePercent")),
            "days_to_cover": _num(r.get("daysToCoverQuantity")),
            "avg_daily_volume": _num(r.get("averageDailyVolumeQuantity")),
            "split": split,
            "revised": bool(r.get("revisionFlag")),
            "name": str(r.get("issueName") or ""),
        })
    return out


def _since(rows: Sequence[Mapping[str, Any]], since: date | None) -> dict[str, Any] | None:
    """The change from the last settlement on or before `since` to the newest one."""
    if since is None or not rows:
        return None
    base = [r for r in rows if r["settlement"] <= since.isoformat()]
    if not base:
        return {"from": None, "short_shares": None, "change_pct": None,
                "note": f"no settlement on or before {since.isoformat()} in FINRA's answer"}
    first, last = base[-1], rows[-1]
    between = [r for r in rows if first["settlement"] < r["settlement"] <= last["settlement"] and r["split"]]
    if between:
        return {"from": first["settlement"], "short_shares": first["short_shares"], "change_pct": None,
                "note": f"a split settled {between[0]['settlement']}: the counts on either side are not "
                        f"comparable"}
    return {"from": first["settlement"], "short_shares": first["short_shares"],
            "change_pct": _pct(last["short_shares"], first["short_shares"]), "note": ""}


def published(settlement: str, pairs: Sequence[tuple[date, date]]) -> str | None:
    """The publication date FINRA's schedule lists for a settlement, if it lists one."""
    return next((p.isoformat() for s, p in pairs if s.isoformat() == settlement), None)


def schedule_line(latest: str | None, pairs: Sequence[tuple[date, date]], today: date) -> dict[str, Any]:
    """How old the newest figure is, and when the next one lands, from FINRA's own schedule."""
    nxt = next(((s, p) for s, p in pairs if latest is None or s.isoformat() > latest), None)
    return {
        "latest_settlement": latest,
        "published": published(latest, pairs) if latest else None,
        "age_days": (today - date.fromisoformat(latest)).days if latest else None,
        "next_settlement": nxt[0].isoformat() if nxt else None,
        "next_publication": nxt[1].isoformat() if nxt else None,
    }


def short_share(
    short_shares: float | None, shares: Mapping[str, Any] | None, rows: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Short interest as a percent of shares outstanding. `shares` = {value, as_of, note} from the
    company's filings, or None."""
    if short_shares is None:
        return {"pct": None, "shares": None, "as_of": None, "note": "no short position reported"}
    if not shares or not shares.get("value"):
        why = (shares or {}).get("note") or "no share count in the company's filings"
        return {"pct": None, "shares": None, "as_of": None, "note": why}
    as_of = shares.get("as_of")
    after = [r for r in rows if r["split"] and as_of and r["settlement"] > as_of]
    if after:
        return {"pct": None, "shares": shares["value"], "as_of": as_of,
                "note": f"the share count ({as_of}) predates a split settled {after[0]['settlement']}"}
    return {"pct": round(short_shares / float(shares["value"]) * 100, 2), "shares": shares["value"],
            "as_of": as_of, "note": shares.get("note") or ""}


def volume_line(days: Sequence[tuple[str, tuple[float, float] | None]]) -> dict[str, Any]:
    """Short-sale volume per day, newest first, and its average share. A day the file lacks the
    symbol is listed blank."""
    out: list[dict[str, Any]] = []
    pcts: list[float] = []
    for day, got in days:
        if got is None or not got[1]:
            out.append({"date": day, "short": None, "total": None, "pct": None})
            continue
        pct = round(got[0] / got[1] * 100, 1)
        pcts.append(pct)
        out.append({"date": day, "short": round(got[0]), "total": round(got[1]), "pct": pct})
    return {"label": VOLUME_LABEL, "days": out,
            "avg_pct": round(sum(pcts) / len(pcts), 1) if pcts else None}


def name_view(
    symbol: str, raw: Sequence[Mapping[str, Any]], *, since: date | None,
    pairs: Sequence[tuple[date, date]], shares: Mapping[str, Any] | None,
    volume: Sequence[tuple[str, tuple[float, float] | None]],
) -> dict[str, Any]:
    """Everything the view says about one symbol. Pure."""
    rows = history_rows(raw)
    vol = volume_line(volume)
    if not rows:
        return {"symbol": symbol, "available": False, "name": "",
                "reason": "not reported: FINRA lists no short interest for this symbol in the range",
                "latest": None, "since": None, "short_pct_shares": None, "history": [], "volume": vol}
    last = rows[-1]
    dtc = last["days_to_cover"]
    latest = {
        **{k: last[k] for k in ("settlement", "short_shares", "previous", "change_pct",
                                "avg_daily_volume", "split", "revised")},
        "change_note": ("a split: FINRA's change compares pre- and post-split counts" if last["split"]
                        else ""),
        "days_to_cover": dtc,
        "days_to_cover_text": (None if dtc is None else "1 day or less" if dtc <= DTC_FLOOR
                               else f"{dtc:.2f} days"),
        "published": published(last["settlement"], pairs),
    }
    return {
        "symbol": symbol, "available": True, "name": last["name"], "reason": "",
        "latest": latest, "since": _since(rows, since),
        "short_pct_shares": short_share(last["short_shares"], shares, rows),
        "history": [{k: r[k] for k in ("settlement", "short_shares", "change_pct", "days_to_cover", "split")}
                    for r in rows],
        "volume": vol,
    }


def _median(xs: Sequence[float | None]) -> float | None:
    got = [x for x in xs if x is not None]
    return round(statistics.median(got), 2) if got else None


def group_lines(
    views: Sequence[Mapping[str, Any]], groups: Mapping[str, Sequence[str]],
) -> list[dict[str, Any]]:
    """Each group's medians over the members that report: the change vs the prior settlement, the
    change since `--since`, days to cover, short % of shares, and the short-volume share."""
    by = {v["symbol"]: v for v in views}
    out = []
    for name, members in groups.items():
        got = [by[m] for m in members if m in by and by[m]["available"]]
        out.append({
            "name": name, "members": list(members), "counted": len(got),
            "median_change_pct": _median([v["latest"]["change_pct"] for v in got]),
            "median_since_pct": _median([(v["since"] or {}).get("change_pct") for v in got]),
            "median_days_to_cover": _median([v["latest"]["days_to_cover"] for v in got]),
            "median_short_pct_shares": _median([(v["short_pct_shares"] or {}).get("pct") for v in got]),
            "median_volume_pct": _median([v["volume"]["avg_pct"] for v in by.values()
                                          if v["symbol"] in members]),
        })
    return out


# --- fetching: the one place this view touches the network -------------------------------------------

HISTORY_DAYS = 75  # with no --since, about five settlements of history
MAX_VOLUME_DAYS = 20


def _shares(symbol: str) -> dict[str, Any] | None:
    """The company's cover count of shares outstanding from its filings, with its date."""
    import re

    from harness.errors import ProviderError
    from harness.finance.cik_resolver import CikResolver
    from harness.finance.multiples import _shares_outstanding
    from harness.finance.providers.edgar_provider import EdgarProvider

    cik = CikResolver().cik_for(symbol)
    if cik is None:
        return {"value": None,
                "note": "not an SEC filer by this ticker (an ADR or a fund files no cover count)"}
    try:
        comp = _shares_outstanding(EdgarProvider(), cik)
    except ProviderError as e:
        return {"value": None, "note": f"the share count could not be read ({e})"}
    m = re.search(r"\((\d{4}-\d{2}-\d{2})\)", comp.note or "")
    return {"value": comp.value, "as_of": m.group(1) if m else None, "note": comp.note or ""}


def build_view(
    symbols: Sequence[str], *, since: date | None = None, days: int = 5,
    groups: Mapping[str, Sequence[str]] | None = None, refresh: bool = False,
) -> dict[str, Any]:
    """Fetch and assemble the view for `symbols` (group members included). Requests are paced; the
    short-volume walk stops at its first failed request and says so."""
    from datetime import timedelta

    from harness import clock
    from harness.errors import ProviderError
    from harness.finance.providers import finra_provider as finra

    if not 0 <= days <= MAX_VOLUME_DAYS:
        raise ValueError(f"--days is between 0 and {MAX_VOLUME_DAYS}")
    wanted = list(dict.fromkeys([*(s.upper() for s in symbols),
                                 *(m.upper() for ms in (groups or {}).values() for m in ms)]))
    today = clock.today()
    start = min(since - timedelta(days=20), today - timedelta(days=HISTORY_DAYS)) if since \
        else today - timedelta(days=HISTORY_DAYS)
    warnings: list[str] = []
    try:
        pairs = finra.schedule(refresh=refresh)
    except ProviderError as e:
        pairs = []
        warnings.append(f"FINRA's publication schedule is unavailable: {e}")

    # The last `days` trading days FINRA has a file for, newest first.
    volume_days: list[tuple[str, dict[str, tuple[float, float]]]] = []
    d, tried = today, 0
    while len(volume_days) < days and tried < days + 8:
        tried += 1
        if d.weekday() < 5:
            try:
                got = finra.short_volume(d, wanted)
            except ProviderError as e:
                warnings.append(f"short volume stopped at {d.isoformat()}: {e}")
                break
            if got is not None:
                volume_days.append((d.isoformat(), got))
        d -= timedelta(days=1)

    views: list[dict[str, Any]] = []
    for sym in wanted:
        try:
            raw = finra.short_interest(sym, start, today, refresh=refresh)
        except ProviderError as e:
            views.append({"symbol": sym, "available": False, "name": "",
                          "reason": f"FINRA did not answer: {e}", "latest": None, "since": None,
                          "short_pct_shares": None, "history": [],
                          "volume": volume_line([(day, got.get(sym)) for day, got in volume_days])})
            continue
        shares = _shares(sym) if raw else None
        views.append(name_view(sym, raw, since=since, pairs=pairs, shares=shares,
                               volume=[(day, got.get(sym)) for day, got in volume_days]))
    latest = max((v["latest"]["settlement"] for v in views if v["available"]), default=None)
    return {
        "as_of": today.isoformat(),
        "since": since.isoformat() if since else None,
        "schedule": schedule_line(latest, pairs, today),
        "symbols": views,
        "groups": group_lines(views, groups or {}),
        "warnings": warnings,
        "notes": [
            "Short interest: FINRA's consolidated figure, reported by member firms twice a month and "
            "published about a week after each settlement date.",
            "Short-sale volume counts every sale marked short, market makers' included (they sell short "
            "to fill buy orders), so a share near half is ordinary; it is not short interest.",
            "Days to cover: short shares over average daily volume; FINRA reports one day or less as 1.00.",
        ],
    }
