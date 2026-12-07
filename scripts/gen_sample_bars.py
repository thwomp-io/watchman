"""Generate each sample pack's `finance/bars.json`: fictional daily closes for the offline demo.

    python3 scripts/gen_sample_bars.py            # rewrite every pack's bars.json
    python3 scripts/gen_sample_bars.py --check    # exit 1 if a pack's file differs from a fresh run

The static provider lays these closes on the weekdays ending today (see
`harness/finance/providers/static_provider.py`), so the series carries no dates. Everything here is
made up, and deterministic: the same seed gives the same file, so a regenerated pack diffs clean.

How a series is built. The year has three kinds of bad day, at fixed positions per pack: days a
chip index falls hard, days long bonds fall, days a software index falls. Each symbol has a profile
saying what it does on each kind (its mean move that day) and how it wanders on ordinary days. The
three factor symbols are the indexes themselves: they fall past the defensive view's default
thresholds on their own bad days and never on the others. The walk is then anchored so its last
close is the pack's static quote and the one before it is that quote's previous close: the chart,
the quote and the day move agree.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path

PACKS = Path(__file__).resolve().parents[1] / "samples" / "packs"
SESSIONS = 262  # a year of sessions and a little lead for the first day's move
BAD_DAYS = {"chip": 26, "rates": 15, "software": 17}

# The factor symbols the defensive view's default rules read, and the range each falls in on its
# own bad days (the rules: -4%, -1%, -3% or worse). On every other day it is clipped above the rule.
FACTORS = {
    "SOXX": ("chip", (-7.5, -4.3), 1.7, -3.4),
    "TLT": ("rates", (-2.0, -1.1), 0.55, -0.85),
    "IGV": ("software", (-5.5, -3.3), 1.3, -2.6),
}

# symbol -> (mean move on chip days, on rate days, on software days, ordinary-day volatility)
STRONG = {"JNJ": (0.9, 0.3, 0.5), "PG": (1.0, 0.3, 0.9), "KO": (0.8, 0.35, 0.6), "PEP": (0.9, 0.3, 0.5),
          "WMT": (1.1, 0.4, 0.45), "XLP": (0.8, 0.3, 0.6), "MO": (1.2, 0.4, 0.45), "ABBV": (0.7, 0.4, 0.4)}
MIXED = {"DUK": (0.9, -0.9, 0.7), "SO": (0.8, -0.8, 0.6), "XLU": (0.7, -1.0, 0.6), "VZ": (0.6, -0.6, 0.45),
         "MCD": (0.7, -0.45, 0.4), "KMB": (1.0, -0.5, 0.5), "COST": (0.9, -0.4, 0.6), "O": (0.5, -1.1, 0.45),
         "UNH": (0.8, 0.35, -0.6), "SCHD": (0.45, -0.4, 0.35)}
WEAK = {"GIS": (0.6, -0.7, -0.5), "XOM": (-0.7, 0.4, -0.45)}
CHIPS = {"NVDA", "AVGO", "ARM", "SMH", "AMD", "QQQ", "XLK", "TSLA"}
SOFTWARE = {"MSFT", "ORCL", "DDOG", "CRWD", "PLTR", "IBM", "META", "GOOGL", "AMZN", "AAPL", "XLC"}
BONDS = {"BND", "IEF", "SHY", "LQD", "HYG", "TIP"}


def profile(sym: str) -> tuple[float, float, float, float]:
    for group in (STRONG, MIXED, WEAK):
        if sym in group:
            return (*group[sym], 0.9)
    if sym in CHIPS:
        return (-3.4, -0.5, -1.8, 2.0)
    if sym in SOFTWARE:
        return (-1.6, -0.4, -3.2, 1.6)
    if sym in BONDS:
        return (0.2, -0.6, 0.1, 0.3)
    return (-1.5, -0.35, -1.2, 1.0)  # a broad index, a bank, anything unnamed


def bad_days(rng: random.Random) -> dict[str, set[int]]:
    """Positions of each kind of bad day: disjoint, and clear of the last two sessions, which the
    static quote pins."""
    free = list(range(1, SESSIONS - 2))
    rng.shuffle(free)
    out: dict[str, set[int]] = {}
    for kind, n in BAD_DAYS.items():
        out[kind], free = set(free[:n]), free[n:]
    return out


def returns(sym: str, days: dict[str, set[int]], rng: random.Random) -> list[float]:
    if sym in FACTORS:
        kind, (lo, hi), vol, floor = FACTORS[sym]
        out = [rng.uniform(lo, hi) if i in days[kind] else max(rng.gauss(0.06, vol), floor)
               for i in range(SESSIONS)]
        # the ordinary days make back what the bad days lose (in log terms), so the index ends the
        # year near where it began: without this a chip index with 26 hard days reads 80% under
        # its high. The lift only raises ordinary days, so none of them crosses the rule.
        lost = sum(math.log1p(r / 100) for i, r in enumerate(out) if i in days[kind])
        lift = (math.expm1(-lost / (SESSIONS - len(days[kind]))) * 100)
        return [r if i in days[kind] else r + lift for i, r in enumerate(out)]
    chip, rates, soft, vol = profile(sym)
    mean = {"chip": chip, "rates": rates, "software": soft}
    # ordinary days lean against the bad days' total, so a name that rises on every bad day does not
    # also climb all year and sit on its high: the year nets out near a small seeded drift
    ordinary = SESSIONS - sum(BAD_DAYS.values())
    drift = rng.uniform(-0.03, 0.06) - sum(mean[k] * n for k, n in BAD_DAYS.items()) / ordinary
    out = []
    for i in range(SESSIONS):
        kind = next((k for k, idx in days.items() if i in idx), None)
        out.append(rng.gauss(mean[kind], 0.3) if kind else rng.gauss(drift, vol))
    return out


def closes(rets: list[float], price: float, prev_close: float | None) -> list[float]:
    """The walk backwards from the quote: the last close is `price`, the one before it `prev_close`
    when the quote has one, and each earlier close undoes that session's return."""
    series = [price]
    if prev_close:
        series.append(prev_close)
    for r in reversed(rets[1:len(rets) - len(series) + 1]):
        series.append(series[-1] / (1 + r / 100))
    return [round(c, 2) for c in reversed(series)]


def roster(pack: Path) -> list[str]:
    """The pack's defensive roster and screened-out names, read from its overlay with no YAML
    dependency: the two lists under `defensive:`, each a flow list of symbols on the key's line or
    a block list whose items are a symbol or `{symbol: SYM, …}`."""
    names: list[str] = []
    inside = listing = False
    for line in (pack / "config" / "harness.yaml").read_text().splitlines():
        text = line.strip()
        if text.startswith("defensive:"):
            inside = True
        elif inside and text.startswith(("roster:", "screened_out:")):
            listing = "[" not in text
            if not listing:
                names += [s.strip() for s in text.split("[", 1)[1].split("]", 1)[0].split(",") if s.strip()]
        elif inside and listing and text.startswith("- "):
            item = text[2:].strip()
            if item.startswith("{"):
                item = item.split("symbol:", 1)[1].split(",", 1)[0].split("}", 1)[0]
            names.append(item.strip().strip("\"'"))
        elif inside and text and not text.startswith("#") and not line.startswith("      "):
            inside = listing = False
        elif inside and text and not text.startswith(("#", "- ")):
            listing = False
    return names


def build(pack: Path) -> str:
    quotes = json.loads((pack / "finance" / "quotes.json").read_text())
    symbols = list(dict.fromkeys([*quotes, *roster(pack), *FACTORS]))
    days = bad_days(random.Random(f"{pack.name}:days"))
    out: dict[str, list[float]] = {}
    for sym in symbols:
        rng = random.Random(f"{pack.name}:{sym}")
        q = quotes.get(sym)
        q = q if isinstance(q, dict) else ({"price": q} if q is not None else {})
        price = float(q.get("price") or round(rng.uniform(40, 260), 2))
        out[sym] = closes(returns(sym, days, rng), price, q.get("prev_close"))
    body = ",\n".join(f'    {json.dumps(s)}: {json.dumps(c, separators=(",", ":"))}' for s, c in out.items())
    note = ("FICTIONAL daily closes for the offline demo, oldest first, generated by "
            "scripts/gen_sample_bars.py. They carry no dates: the static provider lays them on the "
            "weekdays ending today.")
    return f'{{\n  "note": {json.dumps(note)},\n  "closes": {{\n{body}\n  }}\n}}\n'


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    ap.add_argument("--check", action="store_true", help="verify the committed files; write nothing")
    args = ap.parse_args()
    stale = []
    for pack in sorted(p for p in PACKS.iterdir() if (p / "finance" / "quotes.json").is_file()):
        text, path = build(pack), pack / "finance" / "bars.json"
        if args.check:
            if not path.is_file() or path.read_text() != text:
                stale.append(pack.name)
        else:
            path.write_text(text)
            print(f"wrote {path.relative_to(PACKS.parent.parent)} ({len(text) // 1024} KB)")
    if stale:
        print(f"stale bars.json in: {', '.join(stale)} (run scripts/gen_sample_bars.py)", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
