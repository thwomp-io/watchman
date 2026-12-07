import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import RatesPanel, { curvePoints, type RatesData } from "./RatesPanel";

const rows = [
  { tenor: "2y", label: "2-year", yield_pct: 4.79, chg_bp: -7 },
  { tenor: "10y", label: "10-year", yield_pct: 5.01, chg_bp: -7 },
  { tenor: "30y", label: "30-year", yield_pct: 5.37, chg_bp: 5 },
];
const data: RatesData = {
  curve: { as_of: "2026-12-04", prior_date: "2026-12-03", rows, spreads_bp: { "2s10s": 22 }, spread_changes_bp: { "2s10s": 0 } },
  fed_path: { as_of: "Fri close", rate_now: 3.868, meetings: [
    { decision_date: "2026-12-09", rate_after: 4.149, move_bp: 28.1, priced: 1.123, label: "hike 25bp priced; 50bp: 12%" },
    { decision_date: "2027-01-27", rate_after: 4.0, move_bp: -8, priced: -0.32, label: "cut 25bp: 32%" },
  ] },
};

describe("RatesPanel", () => {
  it("puts today's curve and the prior day's on one scale", () => {
    const p = curvePoints(rows);
    expect(p.now[0][1]).toBeGreaterThan(p.now[2][1]);        // a higher yield sits higher on screen
    expect(p.prior[0][1]).toBeLessThan(p.now[0][1]);          // the 2-year fell 7bp: yesterday's point is above today's
    expect(p.prior[2][1]).toBeGreaterThan(p.now[2][1]);       // the 30-year rose: yesterday's is below
    expect(p.now[1][0]).toBeCloseTo((p.now[0][0] + p.now[2][0]) / 2);  // tenors evenly spaced
  });

  it("labels each tenor with its level and its change, a rise marked as such", () => {
    const { container } = render(<RatesPanel data={data} />);
    const thirty = container.querySelector('[data-tenor="30y"]')!;
    expect(thirty.textContent).toContain("5.37");
    expect(thirty.querySelector(".chg")!.getAttribute("class")).toContain("up");
    expect(container.querySelector('[data-tenor="2y"] .chg')!.textContent).toBe("−7bp");
    expect(container.querySelector('[data-spread="2s10s"]')!.textContent).toContain("+22bp");
  });

  it("fills a meeting's bar by what is priced, capped at fully priced, and tells a cut from a hike", () => {
    const { container } = render(<RatesPanel data={data} />);
    const dec = container.querySelector('[data-meeting="2026-12-09"]')!;
    expect((dec.querySelector(".rates-odds i") as HTMLElement).style.width).toBe("100%");
    expect(dec.querySelector(".rates-odds")!.className).toContain("hike");
    expect(dec.textContent).toContain("Wed, Dec 9");
    expect(dec.textContent).toContain("+28bp priced → 4.15% after");
    const jan = container.querySelector('[data-meeting="2027-01-27"]')!;
    expect(jan.querySelector(".rates-odds")!.className).toContain("cut");
    expect((jan.querySelector(".rates-odds i") as HTMLElement).style.width).toBe("32%");
  });

  it("draws whichever half the read has, and says so when it has neither", () => {
    expect(render(<RatesPanel data={{ curve: null, fed_path: data.fed_path }} />).container.querySelector(".rates-curve")).toBeNull();
    expect(render(<RatesPanel data={{}} />).container.textContent).toContain("No curve or Fed path");
  });
});
