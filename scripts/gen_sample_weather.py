"""Generate each sample pack's `travel/weather.json`: made-up conditions for the offline demo.

    python3 scripts/gen_sample_weather.py            # rewrite every pack's weather.json
    python3 scripts/gen_sample_weather.py --check    # exit 1 if a pack's file differs from a fresh run

The static weather provider lays these days on the calendar starting today (see
`harness/travel/providers/static_weather_provider.py`), so the file carries no dates. Each pack's
four days are the ones its hand-written conditions report describes (`travel/conditions/reports/`),
so the Conditions tab's tiles and the report it shows beside them agree. The hours of day 0 are a
plain daily curve between that day's low and high. Everything here is made up.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

PACKS = Path(__file__).resolve().parents[1] / "samples" / "packs"

# code, high, low, rain hours, UV, gusts, AQI — one row per day, day 0 first.
# WMO codes: 0 clear, 1 mainly clear, 2 partly cloudy, 95 thunderstorm.
HOMES: dict[str, dict] = {
    "college-grad": {
        "place": ("Austin", "Texas", 30.2672, -97.7431, "America/Chicago"), "sun": ("06:55", "20:00"),
        "days": [(1, 97, 76, 0, 9, 11, 52), (0, 101, 78, 0, 10, 8, 57), (2, 98, 77, 0, 9, 13, 48),
                 (95, 91, 75, 3, 6, 19, 36)],
    },
    "demo-growth": {
        "place": ("Denver", "Colorado", 39.7392, -104.9903, "America/Denver"), "sun": ("06:20", "19:45"),
        "days": [(0, 88, 58, 0, 9, 21, 58), (0, 92, 60, 0, 10, 18, 61), (2, 89, 59, 0, 9, 23, 47),
                 (95, 82, 57, 2, 6, 29, 38)],
    },
    "demo-investor": {
        "place": ("Minneapolis", "Minnesota", 44.9778, -93.2650, "America/Chicago"),
        "sun": ("06:25", "20:05"),
        "days": [(2, 84, 64, 0, 6, 14, 41), (0, 88, 66, 0, 7, 11, 44), (2, 85, 65, 1, 6, 16, 39),
                 (95, 78, 63, 4, 3, 22, 33)],
    },
    "early-retiree": {
        "place": ("Scottsdale", "Arizona", 33.4942, -111.9261, "America/Phoenix"), "sun": ("06:00", "19:05"),
        "days": [(0, 104, 82, 0, 10, 12, 64), (0, 108, 84, 0, 11, 9, 70), (2, 105, 83, 0, 10, 14, 55),
                 (95, 98, 81, 1, 7, 20, 49)],
    },
}


def build(name: str) -> dict:
    home = HOMES[name]
    city, state, lat, lon, tz = home["place"]
    rise, sets = home["sun"]
    daily = [
        {
            "weather_code": code, "temp_max": high, "temp_min": low, "feels_max": high, "feels_min": low,
            "precip_prob": 70 if wet else 5, "precip_sum": round(0.06 * wet, 2), "precip_hours": wet,
            "snowfall_sum": 0, "uv_index_max": uv, "wind_gusts_max": gusts,
            "sunrise": rise, "sunset": sets, "us_aqi_max": aqi, "pm2_5_max": round(aqi * 0.24, 1),
        }
        for code, high, low, wet, uv, gusts, aqi in home["days"]
    ]
    _, high, low, _, uv, gusts, _ = home["days"][0]
    hourly = []
    for h in range(24):
        warmth = (1 - math.cos((h - 3) / 24 * 2 * math.pi)) / 2  # coolest near 03:00, warmest near 15:00
        light = max(0.0, math.sin((h - 6) / 14 * math.pi)) if 6 <= h <= 20 else 0.0
        temp = round(low + (high - low) * warmth)
        hourly.append({
            "temp": temp, "feels": temp, "precip_prob": 5, "uv": round(uv * light, 1),
            "gusts": round(gusts * (0.45 + 0.55 * warmth)),
        })
    return {
        "note": "Made-up sample conditions. The days carry no dates: they are laid out from today.",
        "place": {"name": city, "admin1": state, "country_code": "US", "latitude": lat, "longitude": lon,
                  "timezone": tz},
        "daily": daily,
        "hourly": hourly,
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
        path = pack / "travel" / "weather.json"
        if args.check:
            if not path.is_file() or path.read_text() != text:
                stale.append(pack.name)
        else:
            path.write_text(text)
            print(f"{pack.name}: {path.relative_to(PACKS.parent.parent)}")
    if stale:
        names = ", ".join(stale)
        print(f"stale weather.json in: {names}; run scripts/gen_sample_weather.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
