import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import DayBoard, { barScale } from "./DayBoard";
import type { DayGL, DayGLPosition } from "./generated/contracts";

const pos = (symbol: string, day_gl: number, over: Partial<DayGLPosition> = {}): DayGLPosition => ({
  symbol, name: "", account: "brokerage", kind: "exact", basis: "quote", market_value: 1000, day_gl, day_pct: day_gl / 10,
  total_gl_pct: 25, group: "other", ...over,
});
const day = (positions: DayGLPosition[]): DayGL => ({
  total_day_gl: positions.reduce((a, p) => a + p.day_gl, 0), total_day_pct: -2.5, exact_day_gl: 0,
  est_day_gl: null, est_coverage_pct: null, fund_day_gl: null, fund_basis: null, fund_title: "",
  flat_value: 0, net_worth: 0, quoted_positions: 0,
  quote_gaps: [], accounts: {}, rows: [], notes: [], positions,
  groups: [{ id: "chips", label: "Chips", day_gl: -400, value: 2000, count: 1 }, { id: "FUND", label: "FUND (est)", day_gl: -100, value: 5000, count: 1 }, { id: "other", label: "Other", day_gl: 50, value: 1000, count: 1 }],
});

describe("DayBoard", () => {
  it("puts every bar on one zero line that fits the widest loss and the widest gain", () => {
    const { zero, per } = barScale([pos("A", -400), pos("B", 100)]);
    expect(zero).toBeCloseTo(80);
    expect(400 * per).toBeCloseTo(80);       // the widest loss reaches the left edge
    expect(100 * per).toBeCloseTo(20);       // and the gain is drawn at the same dollars-per-width
    // a day with no gains keeps a sliver right of zero, so the empty side is visible
    expect(barScale([pos("A", -400)]).zero).toBe(92);
    expect(barScale([pos("A", 0)])).toEqual({ zero: 50, per: 0 });
  });

  it("lists positions in the order given with their dollars, and totals by group", () => {
    const { container } = render(<DayBoard data={day([pos("AAA", -400, { group: "chips" }), pos("FUND", -100, { kind: "est", group: "FUND" }), pos("CCC", 50)])} />);
    const rows = [...container.querySelectorAll(".day-bar-row")];
    expect(rows.map((r) => r.getAttribute("data-symbol"))).toEqual(["AAA", "FUND", "CCC"]);
    expect(rows[0].textContent).toContain("−$400");
    expect(rows[2].querySelector(".day-usd")!.className).toContain("pos");
    expect(container.querySelector('[data-group="chips"]')!.textContent).toContain("−$400");
    expect(container.querySelector(".day-group.total")!.textContent).toContain("−$450");
  });

  it("marks an estimated fund on its bar, on its tile and in the total", () => {
    const { container } = render(<DayBoard data={day([pos("AAA", -400), pos("FUND", -100, { kind: "est" })])} />);
    expect(container.querySelector('[data-symbol="FUND"] .day-track i')!.className).toContain("est");
    expect(container.querySelector('[data-symbol="AAA"] .day-track i')!.className).not.toContain("est");
    expect(container.querySelector(".day-group.total")!.textContent).toContain("(est)");
    fireEvent.mouseEnter(container.querySelector('.day-bar-row[data-symbol="FUND"]')!);
    expect(screen.getByRole("tooltip").textContent).toContain("estimated from its proxy basket");
  });

  it("draws a fund whose session NAV is synced like any exact line, and says the NAV is published", () => {
    const { container } = render(<DayBoard data={day([pos("AAA", -400), pos("FUND", 85, { kind: "exact", basis: "nav" })])} />);
    expect(container.querySelector('[data-symbol="FUND"] .day-track i')!.className).not.toContain("est");
    expect(container.querySelector(".day-group.total")!.textContent).not.toContain("(est)");
    expect(container.querySelector('.book-tile.est')).toBeNull();
    fireEvent.mouseEnter(container.querySelector('.day-bar-row[data-symbol="FUND"]')!);
    const tip = screen.getByRole("tooltip").textContent;
    expect(tip).toContain("the fund's published NAV");
    expect(tip).not.toContain("estimated");
  });

  it("recolors the map by gain against cost, where no tile is an estimate", () => {
    const { container, getByText } = render(<DayBoard data={day([pos("AAA", -400), pos("FUND", -100, { kind: "est" })])} />);
    expect(container.querySelectorAll(".book-tile.est")).toHaveLength(1);
    fireEvent.click(getByText("Vs cost"));
    expect(container.querySelectorAll(".book-tile.est")).toHaveLength(0);
    fireEvent.mouseEnter(container.querySelector(".book-tile")!);
    expect(screen.getByRole("tooltip").textContent).toContain("against cost +25.00%");
  });

  it("opens on gain against cost when the tab asks for it", () => {
    const { getByText } = render(<DayBoard data={day([pos("AAA", -400)])} initialMode="total" />);
    expect(getByText("Vs cost").getAttribute("aria-pressed")).toBe("true");
    expect(getByText("Day").getAttribute("aria-pressed")).toBe("false");
  });

  it("states the accounts it does not draw as one line", () => {
    const data = { ...day([pos("AAA", -400)]), flat_value: 200000.4, net_worth: 500000 };
    const { container } = render(<DayBoard data={data} />);
    expect(container.querySelector(".day-flat")!.textContent).toContain("$200,000");
    expect(container.querySelector(".day-flat")!.textContent).toContain("net worth $500,000");
    expect(render(<DayBoard data={day([pos("AAA", -400)])} />).container.querySelector(".day-flat")).toBeNull();
  });

  it("says so when nothing was priced", () => {
    const { container } = render(<DayBoard data={day([])} />);
    expect(container.textContent).toContain("Nothing was priced");
  });
});
