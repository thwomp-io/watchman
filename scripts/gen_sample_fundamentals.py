"""Generate each sample pack's `finance/fundamentals.json`: made-up reported financials for the
offline demo.

    python3 scripts/gen_sample_fundamentals.py            # rewrite every pack's fundamentals.json
    python3 scripts/gen_sample_fundamentals.py --check    # exit 1 if a pack's file differs from a fresh run

The Compare tab asks for valuation multiples, and those are reported figures against a price. A pack
that carries this file reads the figures from it and requests nothing (see `StaticEdgarProvider` in
`harness/finance/providers/edgar_provider.py`); without it the demo would show real companies'
current filings beside made-up prices pinned to the pack's moment.

Each pack carries the companies its own Compare tab names (a fund on that tab files no reports and
has no entry). Each filer below is a handful of round figures. From them the script writes the rows a filer's
quarterly and annual reports would carry, in the shape of the public `companyfacts` document: three
quarters and a fiscal year for 2025 (the fourth quarter appears only inside the annual figure, as
it does for most real filers), two quarters of 2026, and a balance sheet dated 2026-06-30. The
packs' clock is pinned after those filing dates. Every figure here is made up.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKS = ROOT / "samples" / "packs"
TICKERS = ROOT / "src" / "harness" / "finance" / "config" / "company_tickers.json"
DEFAULT_PICKS = ("AAPL", "MSFT", "COST", "NVDA")  # the packaged Compare tab's pick-set

# symbol → shares outstanding, then trailing-twelve-month figures in $ billions (revenue, operating
# income, net income, depreciation and amortization), then long-term debt, its current part, and
# cash, also $ billions. None leaves the line out, as a filer that does not report it would: a bank
# has no operating income, so its EV/EBITDA reads unavailable in the demo as it does on real data.
Figures = tuple[float, float, float | None, float, float | None, float | None, float | None, float]
FILERS: dict[str, Figures] = {
    "AAPL": (15.0e9, 410.0, 125.0, 100.0, 12.0, 85.0, 10.0, 30.0),
    "MSFT": (7.43e9, 290.0, 130.0, 100.0, 28.0, 40.0, 3.0, 20.0),
    "COST": (0.444e9, 275.0, 10.5, 8.2, 2.4, 5.7, 0.1, 12.0),
    "NVDA": (24.4e9, 150.0, 92.0, 80.0, 2.2, 8.5, None, 12.0),
    "AVGO": (4.7e9, 62.0, 25.0, 21.0, 9.5, 62.0, 3.0, 10.0),
    "CRWD": (0.249e9, 4.6, 0.35, 0.95, 0.25, 0.75, None, 4.3),
    "DDOG": (0.345e9, 3.2, 0.12, 0.45, 0.06, 1.6, None, 1.9),
    "ARM": (1.06e9, 4.4, 0.9, 0.85, 0.2, 0.3, None, 2.1),
    "JNJ": (2.41e9, 90.0, 22.0, 17.0, 7.4, 33.0, 3.0, 20.0),
    "PG": (2.35e9, 85.0, 20.0, 15.5, 2.9, 25.0, 8.0, 9.0),
    "KO": (4.3e9, 47.0, 14.0, 11.0, 1.1, 38.0, 2.0, 11.0),
    "JPM": (2.75e9, 180.0, None, 56.0, None, None, None, 25.0),
}

# (fiscal year, period, start, end, form, filed, share of the trailing twelve months). The last four
# quarters (Q3 2025 through Q2 2026, the fourth one derived) sum to 1.00.
PERIODS = [
    (2025, "Q1", "2025-01-01", "2025-03-31", "10-Q", "2025-04-29", 0.22),
    (2025, "Q2", "2025-04-01", "2025-06-30", "10-Q", "2025-07-29", 0.23),
    (2025, "Q3", "2025-07-01", "2025-09-30", "10-Q", "2025-10-28", 0.24),
    (2025, "FY", "2025-01-01", "2025-12-31", "10-K", "2026-02-10", 0.22 + 0.23 + 0.24 + 0.25),
    (2026, "Q1", "2026-01-01", "2026-03-31", "10-Q", "2026-04-28", 0.25),
    (2026, "Q2", "2026-04-01", "2026-06-30", "10-Q", "2026-07-28", 0.26),
]
BALANCE = (2026, "Q2", "2026-06-30", "10-Q", "2026-07-28")
COVER_DATE = "2026-07-17"  # the share count on a quarterly report's cover


def flow(ttm_billions: float) -> dict:
    rows = [
        {"start": start, "end": end, "val": round(ttm_billions * 1e9 * share), "fy": fy, "fp": fp,
         "form": form, "filed": filed}
        for fy, fp, start, end, form, filed, share in PERIODS
    ]
    return {"units": {"USD": rows}}


def instant(value: float, *, unit: str = "USD", end: str = BALANCE[2]) -> dict:
    fy, fp, _, form, filed = BALANCE
    return {"units": {unit: [{"end": end, "val": round(value), "fy": fy, "fp": fp, "form": form,
                              "filed": filed}]}}


def pack_picks(pack: Path) -> list[str]:
    """The symbols a pack's Compare tab asks for: the arguments of its `hn finance compare` widget,
    or the packaged tab's pick-set when the pack has no Compare dashboard of its own."""
    path = pack / "dashboards" / "compare.json"
    if path.is_file():
        for widget in json.loads(path.read_text()).get("widgets", []):
            args = (widget.get("source") or {}).get("args") or []
            if "compare" in args:
                return [a.upper() for a in args[args.index("compare") + 1:] if not a.startswith("-")]
    return list(DEFAULT_PICKS)


def build(symbols: list[str], filers: dict[str, tuple[str, str]]) -> dict:
    """The fixture for one pack. `filers` maps a ticker to (filer id, name) for every company that
    files reports; a pick that is not one (a fund) has no fundamentals and is left out, and a filer
    with no figures in the table above is an error to fix here, never a silent gap in the demo."""
    out: dict = {}
    for sym in symbols:
        if sym not in filers:
            continue
        if sym not in FILERS:
            raise SystemExit(f"{sym} is on a pack's Compare tab and has no made-up figures in FILERS")
        cik, name = filers[sym]
        shares, revenue, op_income, net_income, da, debt, debt_current, cash = FILERS[sym]
        gaap = {
            "RevenueFromContractWithCustomerExcludingAssessedTax": flow(revenue),
            "NetIncomeLoss": flow(net_income),
            "CashAndCashEquivalentsAtCarryingValue": instant(cash * 1e9),
        }
        for tag, value in (("OperatingIncomeLoss", op_income), ("DepreciationDepletionAndAmortization", da)):
            if value is not None:
                gaap[tag] = flow(value)
        for tag, value in (("LongTermDebtNoncurrent", debt), ("LongTermDebtCurrent", debt_current)):
            if value is not None:
                gaap[tag] = instant(value * 1e9)
        out[cik] = {
            "entityName": name,
            "note": "Made-up figures for the sample packs. Not this company's reported results.",
            "facts": {
                "us-gaap": gaap,
                "dei": {"EntityCommonStockSharesOutstanding": instant(shares, unit="shares", end=COVER_DATE)},
            },
        }
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="verify the committed files; write nothing")
    args = ap.parse_args()
    filers = {row["ticker"]: (f"CIK{int(row['cik_str']):010d}", row["title"])
              for row in json.loads(TICKERS.read_text()).values()}
    stale = []
    for pack in sorted(p for p in PACKS.iterdir() if (p / "finance").is_dir()):
        doc = build(pack_picks(pack), filers)
        text = json.dumps(doc, indent=1, sort_keys=True) + "\n"
        path = pack / "finance" / "fundamentals.json"
        if args.check:
            if not path.is_file() or path.read_text() != text:
                stale.append(pack.name)
        else:
            path.write_text(text)
            print(f"  {pack.name}/finance/fundamentals.json — {', '.join(sorted(doc)) or 'no filers'}")
    if stale:
        print(f"fundamentals.json differs from a fresh run in: {', '.join(stale)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
