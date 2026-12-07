"""Generate each sample pack's `finance/global.json`: a made-up global read for the offline demo.

    python3 scripts/gen_sample_global.py            # rewrite every pack's global.json
    python3 scripts/gen_sample_global.py --check    # exit 1 if a pack's file differs from a fresh run

`hn finance global` asks live sources for the present (quotes, the exchange calendar, the Treasury
curve, fed funds contracts, crypto). A pack that carries this file is answered from it instead (see
`harness/finance/global_fixture.py`), so the Global tab shows the same afternoon whenever the demo
runs. The file is written for the packs' shared moment, a Monday at 12:30 New York time: New York
is open, Asia and Europe have closed for the day (their rows read as that day's close), and the
overnight venue and Tokyo open that evening. Contract months, session labels and every time below
belong to that moment, so `--check` fails if a pack's `as_of` moves: rewrite the tables then.
Every level and move here is made up.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

PACKS = Path(__file__).resolve().parents[1] / "samples" / "packs"
MOMENT = "2026-08-24T12:30:00-04:00"  # the packs' as_of this file is written for
NOW = datetime.fromisoformat(MOMENT)
ET = timezone(timedelta(hours=-4))
CLOSE = "Mon 08-24 close"  # how a market that has finished its Monday is labeled


def at(day: int, hh: int, mm: int, offset_hours: int) -> str:
    """An instant `day` days after the moment's date, at a local wall time, as ISO with its offset."""
    tz = timezone(timedelta(hours=offset_hours))
    base = NOW.astimezone(tz).replace(hour=hh, minute=mm, second=0, microsecond=0)
    return (base + timedelta(days=day)).isoformat()


def quote(symbol: str, name: str, price: float, pct: float, *, live: bool = True,
          contract: str | None = None, month: str | None = None, minutes_ago: int = 2) -> dict:
    prev = price / (1 + pct / 100)
    stamp = NOW - timedelta(minutes=minutes_ago)
    return {
        "symbol": symbol, "name": f"{name} · {month}" if month else name, "price": price,
        "change": round(price - prev, 4), "change_pct": pct, "market_state": "REGULAR" if live else "CLOSED",
        "market_time": int(stamp.timestamp()), "contract": contract, "contract_month": month,
        "roll_day": False, "rolled_from": None, "session_date": "2026-08-24", "live": live,
        "session_label": "live" if live else CLOSE, "session_note": "",
    }


def fut(symbol: str, name: str, price: float, pct: float, contract: str, month: str) -> dict:
    return quote(symbol, name, price, pct, contract=contract, month=month)


def shut(symbol: str, name: str, price: float, pct: float, minutes_ago: int) -> dict:
    return quote(symbol, name, price, pct, live=False, minutes_ago=minutes_ago)


TEN_YEAR = quote("^TNX", "US 10-yr yield", 4.214, -0.71)
RAILS = {
    "futures": [
        fut("ES=F", "S&P 500 fut", 6031.25, -0.18, "ESU26.CME", "Sep 26"),
        fut("NQ=F", "Nasdaq 100 fut", 21914.5, 2.14, "NQU26.CME", "Sep 26"),
        fut("YM=F", "Dow fut", 44512.0, 0.15, "YMU26.CBT", "Sep 26"),
        fut("RTY=F", "Russell 2000 fut", 2341.8, 1.79, "RTYU26.CME", "Sep 26"),
        TEN_YEAR,
        quote("^VIX", "VIX (spot)", 15.82, -2.4),
        quote("^SKEW", "SKEW (tail)", 141.6, 0.35),
    ],
    "rates": [
        quote("^IRX", "US 3-mo bill", 4.052, 0.0),
        fut("ZT=F", "2-yr note fut (px)", 103.4375, 0.04, "ZTZ26.CBT", "Dec 26"),
        quote("^FVX", "US 5-yr yield", 3.803, -0.89),
        TEN_YEAR,
        quote("^TYX", "US 30-yr yield", 4.861, -0.45),
    ],
    "asia": [
        shut("^N225", "Nikkei 225", 41280.4, 0.62, 630),
        shut("^HSI", "Hang Seng", 24815.7, -0.41, 510),
        shut("000001.SS", "Shanghai Comp", 3542.1, 0.18, 570),
        shut("^TWII", "Taiwan TAIEX", 23910.6, 1.34, 660),
        shut("^KS11", "KOSPI", 3184.2, 0.87, 630),
        shut("^AXJO", "ASX 200", 8760.3, -0.12, 750),
        shut("^NSEI", "Nifty 50", 25104.9, 0.26, 390),
    ],
    "europe": [
        shut("^FTSE", "FTSE 100", 9182.4, 0.31, 60),
        shut("^GDAXI", "DAX", 24360.8, -0.22, 60),
        shut("^FCHI", "CAC 40", 7921.5, -0.38, 60),
        shut("^STOXX50E", "Euro Stoxx 50", 5448.9, -0.09, 60),
    ],
    "oil": [
        fut("CL=F", "WTI crude", 68.42, -0.92, "CLV26.NYM", "Oct 26"),
        fut("BZ=F", "Brent crude", 72.15, -0.81, "BZX26.NYM", "Nov 26"),
        fut("NG=F", "Nat gas", 2.914, 1.46, "NGV26.NYM", "Oct 26"),
        fut("RB=F", "RBOB gasoline", 2.0835, -0.57, "RBV26.NYM", "Oct 26"),
        fut("HO=F", "ULSD diesel", 2.2610, -0.33, "HOV26.NYM", "Oct 26"),
    ],
    "metals": [
        fut("GC=F", "Gold", 3412.6, 0.44, "GCZ26.CMX", "Dec 26"),
        fut("SI=F", "Silver", 38.74, 1.12, "SIZ26.CMX", "Dec 26"),
        fut("HG=F", "Copper", 4.5120, -0.63, "HGZ26.CMX", "Dec 26"),
        fut("PL=F", "Platinum", 1338.9, 0.21, "PLV26.NYM", "Oct 26"),
    ],
    "fx": [
        quote("DX-Y.NYB", "Dollar index", 98.412, -0.27),
        quote("EURUSD=X", "EUR/USD", 1.1634, 0.31),
        quote("USDJPY=X", "USD/JPY", 147.82, -0.36),
        quote("USDCNY=X", "USD/CNY", 7.1704, -0.04),
        quote("BTC-USD", "Bitcoin", 61240.0, 1.86),
    ],
}


def venue(market: str, name: str, phase: str, label: str, until: str | None, next_open: str | None,
          next_close: str | None, next_label: str) -> dict:
    return {"market": market, "name": name, "phase": phase, "phase_label": label, "phase_until": until,
            "next_open": next_open, "next_close": next_close, "next_label": next_label,
            "flags_label": "", "flags": []}


VENUES = [
    venue("NYSE", "New York", "core", "open", at(0, 16, 0, -4), at(1, 9, 30, -4), at(0, 16, 0, -4),
          "closes 16:00 ET (20:00Z)"),
    venue("BOATS", "US overnight venue", "closed", "closed", at(0, 20, 0, -4), at(0, 20, 0, -4),
          at(1, 4, 0, -4), "opens 20:00 ET (00:00Z)"),
    venue("SIFMA", "US bond market", "core", "trading day", None, None, None, ""),
    venue("XTKS", "Tokyo", "closed", "closed", at(0, 9, 0, 9), at(0, 9, 0, 9), at(0, 15, 30, 9),
          "opens Tue 09:00 JST (00:00Z)"),
    venue("XKRX", "Seoul", "closed", "closed", at(0, 9, 0, 9), at(0, 9, 0, 9), at(0, 15, 30, 9),
          "opens Tue 09:00 KST (00:00Z)"),
    venue("XHKG", "Hong Kong", "closed", "closed", at(0, 9, 30, 8), at(0, 9, 30, 8), at(0, 16, 0, 8),
          "opens Tue 09:30 HKT (01:30Z)"),
    venue("XLON", "London", "closed", "closed", at(1, 8, 0, 1), at(1, 8, 0, 1), at(1, 16, 30, 1),
          "opens Tue 08:00 UK (07:00Z)"),
    venue("XETR", "Frankfurt", "closed", "closed", at(1, 9, 0, 2), at(1, 9, 0, 2), at(1, 17, 30, 2),
          "opens Tue 09:00 CET (07:00Z)"),
    venue("XPAR", "Paris", "closed", "closed", at(1, 9, 0, 2), at(1, 9, 0, 2), at(1, 17, 30, 2),
          "opens Tue 09:00 CET (07:00Z)"),
]

# tenor, label, yield, change in bp against the prior day
CURVE = [("3m", "3-month bill", 4.05, 0.0), ("2y", "2-year", 3.72, -4.0), ("5y", "5-year", 3.80, -4.0),
         ("10y", "10-year", 4.21, -3.0), ("30y", "30-year", 4.86, -2.0)]
SPREADS = (("2s10s", "10y", "2y"), ("3m10s", "10y", "3m"), ("5s30s", "30y", "5y"))


def curve() -> dict:
    level = {t: y for t, _, y, _ in CURVE}
    change = {t: c for t, _, _, c in CURVE}
    return {
        "as_of": "2026-08-21", "prior_date": "2026-08-20", "levels": level, "changes_bp": change,
        "spreads_bp": {k: round((level[a] - level[b]) * 100, 1) for k, a, b in SPREADS},
        "spread_changes_bp": {k: round(change[a] - change[b], 1) for k, a, b in SPREADS},
        "rows": [{"tenor": t, "label": lb, "yield_pct": y, "chg_bp": c} for t, lb, y, c in CURVE],
        "source": "sample data", "note": "Made-up curve for the sample packs (dated the last close).",
    }


def meeting(day: str, before: float, move_bp: float, contracts: list[str]) -> dict:
    share = abs(move_bp) / 25
    word = "cut" if move_bp < 0 else "hike"
    return {"decision_date": day, "rate_before": before, "rate_after": round(before + move_bp / 100, 3),
            "move_bp": move_bp, "priced": round(move_bp / 25, 3), "label": f"{word} 25bp: {share * 100:.0f}%",
            "contracts": contracts}


FED_PATH = {
    "as_of": "live", "rate_now": 4.33,
    "meetings": [
        meeting("2026-09-16", 4.33, -15.5, ["Aug 26", "Sep 26", "Oct 26"]),
        meeting("2026-10-28", 4.175, -9.0, ["Oct 26", "Nov 26"]),
        meeting("2026-12-09", 4.085, -13.0, ["Nov 26", "Dec 26", "Jan 27"]),
    ],
}

CRYPTO = [
    {"symbol": pair, "name": name, "price": price, "change_24h_pct": day, "change_7d_pct": week,
     "as_of": (NOW - timedelta(minutes=1)).astimezone(UTC).isoformat(timespec="seconds"),
     "stale": False, "source": "sample data"}
    for pair, name, price, day, week in (
        ("BTC/USD", "Bitcoin", 61240.0, 1.86, -3.42), ("ETH/USD", "Ether", 2614.5, 2.31, -1.07),
        ("SOL/USD", "Solana", 148.2, -0.84, 4.65))
]


def build() -> dict:
    return {
        "note": f"Made-up global read for the sample packs, written for {MOMENT}.",
        "rails": RAILS, "venues": VENUES, "curve": curve(), "fed_path": FED_PATH, "crypto": CRYPTO,
    }


def pack_moment(pack: Path) -> str | None:
    m = re.search(r'^as_of:\s*"?([^"\s]+)', (pack / "pack.yaml").read_text(), re.M)
    return m.group(1) if m else None


def main() -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    ap.add_argument("--check", action="store_true", help="verify the committed files against a fresh run")
    args = ap.parse_args()
    text = json.dumps(build(), indent=1) + "\n"
    stale = []
    for pack in sorted(p for p in PACKS.iterdir() if (p / "finance").is_dir()):
        if pack_moment(pack) != MOMENT:
            print(f"{pack.name}: as_of is {pack_moment(pack)}, this file is written for {MOMENT}. "
                  "Rewrite its tables (contract months, session labels, venue times) for the new moment.",
                  file=sys.stderr)
            return 1
        path = pack / "finance" / "global.json"
        if args.check:
            if not path.is_file() or path.read_text() != text:
                stale.append(pack.name)
        else:
            path.write_text(text)
            print(f"{pack.name}: {path.relative_to(PACKS.parent.parent)}")
    if stale:
        print(f"stale global.json in: {', '.join(stale)}; run scripts/gen_sample_global.py", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
