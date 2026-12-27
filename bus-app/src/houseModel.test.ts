// The House tab's arithmetic, against a worked example with made-up balances.

import { describe, expect, it } from "vitest";
import type { Controls, ListingRow, Money } from "./generated/contracts";
import { cashPath, cashToClose, funding, loanPayment, matches, median, monthlyCost, byRoom, homeFilters, homeTag, lotLabel, newestFirst, openAhead, short, signedPct, type Sale } from "./houseModel";

const c = { closing_pct: 1.5, tax_pct: 0.9, insurance_month: 250, upkeep_pct: 1, conforming_limit: 700_000 } as Controls;
const pick = { price: 800_000, downPct: 20, ratePct: 6.5 };
const m: Money = {
  usable: 350_000, free: 50_000, invested: 300_000, unrealized_gain: null, reserves: [], paycheck_month: 13_000,
  rent_month: 0, living_month: 0, price_basis: "", ahead: Array.from({ length: 12 }, (_, i) => ({ month: `2027-${i + 1}`, added: 1000 })),
};

describe("the house arithmetic", () => {
  it("prices the loan, the monthly cost and the cash to close", () => {
    expect(Math.round(loanPayment(640_000, 6.5))).toBe(4045);
    expect(loanPayment(360_000, 0)).toBe(1000);
    const cost = monthlyCost(pick.price, pick, c, 100);
    expect([cost.tax, cost.insurance, cost.upkeep].map(Math.round)).toEqual([600, 250, 667]);
    expect(Math.round(cost.total)).toBe(5662);
    expect(cashToClose(pick, c)).toMatchObject({ need: 172_000, down: 160_000, loan: 640_000, jumbo: false });
    expect(cashToClose({ ...pick, downPct: 10 }, c).jumbo).toBe(true);
  });

  it("spends cash before investments, and says when it falls short", () => {
    expect(funding(172_000, m)).toMatchObject({ fromCash: 50_000, sold: 122_000, left: 178_000, short: 0 });
    expect(funding(40_000, m)).toMatchObject({ fromCash: 40_000, sold: 0 });
    expect(funding(400_000, m)).toMatchObject({ sold: 300_000, left: 0, short: 50_000 });
    // reserves larger than the cash on hand come out of investments too
    expect(funding(10_000, { ...m, free: -5_000, usable: 295_000 })).toMatchObject({ fromCash: 0, sold: 15_000 });
  });

  it("walks the next year", () => {
    expect(cashPath(m, 0)).toHaveLength(13);
    expect(cashPath(m, 0)[12]).toBe(362_000);
    expect(cashPath(m, -0.3)[12]).toBeCloseTo(272_000);
  });

  it("filters, takes a median and prints", () => {
    const s = { zip: "1", sqft: 2000, lot: 7000 } as Sale;
    expect(matches(s, { minSqft: 2000, minLot: 7000, zip: null })).toBe(true);
    expect(matches(s, { minSqft: 2001, minLot: 0, zip: null })).toBe(false);
    expect(matches(s, { minSqft: 0, minLot: 0, zip: "2" })).toBe(false);
    expect([median([]), median([3, 1, 2]), median([1, 2, 3, 4])]).toEqual([null, 2, 2.5]);
    expect([short(1_300_000), short(172_400), signedPct(-0.041), signedPct(0)]).toEqual(["$1.30M", "$172k", "−4.1%", "0.0%"]);
  });

  it("sorts, tags and filters the homes an alert sent", () => {
    const l = (over: object) => ({ price: 900_000, was: null, status: "Active", lot: 5000, beds: 3, features: [], open_day: null, last_seen: "2026-12-20", ...over }) as unknown as ListingRow;
    expect(newestFirst([l({ price: 1 }), l({ price: 2 }), l({ price: 0, last_seen: "2026-12-23" })]).map((r) => r.price)).toEqual([0, 2, 1]);
    expect([homeTag(l({ was: 1_050_000 })), homeTag(l({ status: "Back on Market" })), homeTag(l({ status: "Open House" }))]).toEqual(["Price cut $150k", "Back on market", null]);
    expect([openAhead(l({ open_day: "2026-12-26" }), "2026-12-26"), openAhead(l({ open_day: "2026-12-19" }), "2026-12-26"), openAhead(l({}), "2026-12-26")]).toEqual([true, false, false]);
    const keep = Object.fromEntries(homeFilters("2026-12-26", 7000, 1_000_000).map((f) => [f.key, f.keep]));
    expect([keep.yard(l({ lot: 7000 })), keep.yard(l({ lot: null, features: ["Fenced Yard"] })), keep.yard(l({ lot: null }))]).toEqual([true, true, false]);
    expect([keep.price(l({ price: 1_000_000 })), keep.price(l({ price: 1_000_001 })), keep.beds(l({ beds: 4 })), keep.cut(l({}))]).toEqual([true, false, true, false]);
    expect(byRoom(["Quartz Counters", "2 Car Garage", "Fenced Yard"])).toEqual(["2 Car Garage", "Fenced Yard", "Quartz Counters"]);
    expect([lotLabel(null), lotLabel(8192), lotLabel(16_988)]).toEqual(["lot not given", "8,192 lot", "0.39 acre"]);
  });
});
