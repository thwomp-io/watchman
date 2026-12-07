"""The global read's offline answer: a sample pack's `finance/global.json`.

`hn finance global` asks four live sources for the present: index and futures quotes, the exchange
calendar, the Treasury curve with the fed funds contracts, and crypto quotes. Under a pack whose
clock is pinned to its own moment those answers describe the wrong day, so a pack carries one file
with a made-up answer for each, written for the pack's moment by `scripts/gen_sample_global.py`:

    {"rails":    {"futures": [<a quote row>, …], "asia": […], …},
     "venues":   [<a sessions row with its market code>, …],
     "curve":    {<the curve read>},
     "fed_path": {<the priced path>},
     "crypto":   [<a crypto row>, …]}

Each of the four reads asks here first and returns the file's part when a pack carries it, so the
text read, `--json` and every widget over them agree, and nothing is requested. A part the file
leaves out reads as that source having nothing.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from harness.cache import read_json

if TYPE_CHECKING:
    from harness.finance.crypto import CryptoRow
    from harness.finance.fed_path import FedPath
    from harness.finance.providers.global_provider import RailsResult
    from harness.finance.providers.treasury_provider import YieldCurve

FIXTURE = "global.json"
SAMPLE_NOTE = "Sample data: the global read comes from the pack's made-up file, not from live markets."


def load() -> dict[str, Any] | None:
    """The active pack's fixture, or None when no pack is loaded or it carries no file."""
    from harness.finance.config.settings import get_settings

    path = get_settings().pack_file("finance", FIXTURE)
    if path is None or not path.is_file():
        return None
    doc: Any = read_json(path, {})
    return doc if isinstance(doc, dict) else None


def rails(doc: dict[str, Any], sections: list[str] | None) -> RailsResult:
    """The rails and the sessions rows for the sections asked for (all of them when None)."""
    from harness.finance import venue_calendar as vc
    from harness.finance.providers.global_provider import GLOBAL_RAILS, GlobalQuote, RailsResult

    wanted = [s for s in GLOBAL_RAILS if sections is None or s in sections]
    rows = doc.get("rails") or {}
    out = {s: [GlobalQuote(**q) for q in rows.get(s) or []] for s in wanted}
    markets = set(vc.markets_for(sections))
    venues = [v for v in doc.get("venues") or [] if v.get("market") in markets]
    return RailsResult({s: cards for s, cards in out.items() if cards}, [SAMPLE_NOTE], venues)


def curve(doc: dict[str, Any]) -> YieldCurve | None:
    from harness.finance.providers.treasury_provider import YieldCurve

    raw = doc.get("curve")
    return YieldCurve.model_validate(raw) if isinstance(raw, dict) else None


def fed_path(doc: dict[str, Any]) -> FedPath:
    from harness.finance.fed_path import FedPath, MeetingMove

    raw = doc.get("fed_path")
    if not isinstance(raw, dict):
        return FedPath(notes=["the pack's file carries no fed path"])
    meetings = [MeetingMove(**m) for m in raw.get("meetings") or []]
    return FedPath(as_of=str(raw.get("as_of") or ""), rate_now=raw.get("rate_now"), meetings=meetings)


def crypto(doc: dict[str, Any]) -> list[CryptoRow]:
    from harness.finance.crypto import CryptoRow

    return [CryptoRow(**row) for row in doc.get("crypto") or []]
