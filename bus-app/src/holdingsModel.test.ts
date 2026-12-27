import { describe, expect, it } from "vitest";
import type { CheckView, HeldPosition } from "./generated/contracts";
import { dollars, heavy, placeChecks, riskRows, share, signed, sizeOf, twoColumns } from "./holdingsModel";

const held = (symbol: string, money_pct: number, risk_pct: number | null = money_pct): HeldPosition =>
  ({ symbol, money_pct, risk_pct, quote: null, what_changed: null, revisit_if: null }) as unknown as HeldPosition;
const check = (date: string, label: string): CheckView => ({ date, label, confirmed: false, symbols: [] });

describe("the Holdings wording", () => {
  it("shortens dollars at the size a reader needs", () => {
    expect([229, 999.6, 1865, 9731, 9986, 83821, 1_250_000, -7561].map(dollars))
      .toEqual(["$229", "$1.0k", "$1.9k", "$9.7k", "$10k", "$84k", "$1.25M", "−$7.6k"]);
  });
  it("gives a figure that rounds to nothing no sign", () => {
    expect([signed(-0.04), signed(-12.62), signed(8, 0), share(-0.3), share(-0.9)]).toEqual(["0.0%", "−12.6%", "+8%", "0%", "−1%"]);
  });
});

describe("the Holdings layout", () => {
  it("sizes a card by its share and flags a position that moves the account more than its share", () => {
    expect([26, 7, 0.6].map((v) => sizeOf(held("A", v)))).toEqual(["large", "medium", "small"]);
    expect([heavy(held("A", 7, 18)), heavy(held("A", 7, 8)), heavy(held("A", 7, null))]).toEqual([true, false, false]);
  });
  it("plots what matters and sums the rest", () => {
    const { rows, rest } = riskRows([held("A", 20), held("B", 0.4, 2), held("C", 0.6, -0.2), held("D", 0.1, null)]);
    expect(rows.map((r) => r.symbol)).toEqual(["A", "B"]);
    expect(rest.count).toBe(2);
    expect(rest.money).toBeCloseTo(0.7);
  });
  it("keeps every card and starts each column with the biggest left", () => {
    const [a, b] = twoColumns(["A", "B", "C", "D"].map((s, i) => held(s, 20 - i * 6)));
    expect([a[0].symbol, b[0].symbol]).toEqual(["A", "B"]);
    expect([...a, ...b]).toHaveLength(4);
  });
  it("keeps a long label near the end inside the panel", () => {
    const long = "A report with quite a long label on it", checks = [check("2027-02-25", long), check("2027-03-03", "Short")];
    const { placed } = placeChecks(checks, "2026-12-22", 800);
    expect(placed[0].x + long.length * 7).toBeLessThanOrEqual(800);
  });
  it("places crowded dates with no label over another and no stem through one", () => {
    const labels = ["2027-01-01", "2027-01-22", "2027-01-27", "2027-01-28", "2027-02-03", "2027-02-12", "2027-02-25"];
    for (const width of [760, 1000, 1400]) {
      const { placed } = placeChecks(labels.map((d) => check(d, "A report with a long label")), "2026-12-22", width);
      expect(placed.map((p) => p.check.date)).toEqual(labels);
      placed.forEach((p, i) => {
        const edge = p.x + 26 * 7;
        expect(edge).toBeLessThanOrEqual(width);
        for (const q of placed.slice(i + 1)) if (q.above === p.above && q.x < edge) expect(q.tier).toBeLessThan(p.tier);
      });
    }
  });
});
