"""Generate each sample pack's `travel/events.json`: made-up events for the offline demo.

    python3 scripts/gen_sample_events.py            # rewrite every pack's events.json
    python3 scripts/gen_sample_events.py --check    # exit 1 if a pack's file differs from a fresh run

The static event provider places each event a number of days after today (see
`harness/travel/providers/static_event_provider.py`), so the file carries no dates and the Calendar
tab's list of what is on stays upcoming on any day the demo runs. Venues, acts and teams are
invented; each pack's events are set in its own home city. Everything here is made up.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PACKS = Path(__file__).resolve().parents[1] / "samples" / "packs"

# pack -> its home city, as the pack's travel weights name it
HOMES = {
    "college-grad": "Austin, TX",
    "demo-growth": "Denver, CO",
    "demo-investor": "Minneapolis, MN",
    "early-retiree": "Scottsdale, AZ",
}

# (days from today, name, segment, genre, league or tag, time, venue). One of them is a league the
# packs' weights tier as a centerpiece, so the heavier card has something to draw.
EVENTS: list[tuple[int, str, str, str, str, str, str]] = [
    (1, "The Lanterns with Paper Harbor", "Music", "Indie", "", "20:00", "The Hall (sample)"),
    (2, "Makers Market", "Miscellaneous", "Fairs & Festivals", "", "10:00",
     "Riverfront Green (sample)"),
    (4, "City Symphony: An Evening of Film Scores", "Arts & Theatre", "Classical", "", "19:30",
     "Symphony Center (sample)"),
    (6, "Harbor Gulls vs Lakeside Pines", "Sports", "Hockey", "Minor League", "19:05",
     "Civic Arena (sample)"),
    (9, "Open Mic at the Annex", "Arts & Theatre", "Comedy", "", "20:30", "The Annex (sample)"),
    (12, "Northside Brass Band", "Music", "Jazz", "", "19:00", "Blue Door (sample)"),
    (20, "Capital Comets at the home side", "Sports", "Football", "NFL", "13:00", "Unity Field (sample)"),
    (17, "A Kitchen in Winter", "Arts & Theatre", "Theatre", "", "19:30", "Playhouse on Third (sample)"),
    (22, "Fall Food Truck Rally", "Miscellaneous", "Food & Drink", "", "11:00", "Market Square (sample)"),
    (27, "Dusk Rivers: The Long Way Tour", "Music", "Folk", "", "20:00", "The Hall (sample)"),
    (33, "Riverton Rapids at the home side", "Sports", "Soccer", "MLS", "18:00", "Riverfront Green (sample)"),
    (40, "Winter Lights Preview Night", "Miscellaneous", "Family", "", "17:30", "Botanical Garden (sample)"),
]


def build(pack: str) -> dict:
    city = HOMES[pack]
    # each pack starts a different way down the list, so the four personas do not show one week
    shift = sorted(HOMES).index(pack)
    rows = []
    for i, (days, name, segment, genre, tag, time, venue) in enumerate(EVENTS):
        rows.append({
            "in_days": days + (shift if i % 2 else 0), "name": name, "segment": segment, "genre": genre,
            "subgenre": tag, "local_time": time, "venue": venue, "city": city,
        })
    return {
        "note": "Made-up sample events. They carry no dates: each is placed in_days after today.",
        "events": sorted(rows, key=lambda r: r["in_days"]),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="verify the committed files against a fresh run")
    args = ap.parse_args()
    stale = []
    for pack in sorted(p for p in PACKS.iterdir() if (p / "pack.yaml").is_file()):
        if pack.name not in HOMES:
            print(f"{pack.name}: no home in HOMES, add one", file=sys.stderr)
            return 1
        text = json.dumps(build(pack.name), indent=1) + "\n"
        path = pack / "travel" / "events.json"
        if args.check:
            if not path.is_file() or path.read_text() != text:
                stale.append(pack.name)
        else:
            path.write_text(text)
            print(f"{pack.name}: {path.relative_to(PACKS.parent.parent)}")
    if stale:
        print(f"stale events.json in: {', '.join(stale)}; run scripts/gen_sample_events.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
