import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import ConditionBars, { closeness, type ConditionRow } from "./ConditionBars";

const row = (over: Partial<ConditionRow>): ConditionRow => ({ id: "x", label: "A line", line: 100, value: 90, met: false, distance_pct: -10, when: "above", ...over });

describe("ConditionBars", () => {
  it("fills the bar as the value nears its line, from either side", () => {
    expect(closeness(row({ distance_pct: -10 }))).toBeCloseTo(0.5);
    expect(closeness(row({ distance_pct: 10 }))).toBeCloseTo(0.5);
    expect(closeness(row({ distance_pct: 33 }))).toBe(0);
    expect(closeness(row({ distance_pct: null }))).toBe(0);
    expect(closeness(row({ met: true, distance_pct: 4 }))).toBe(1);  // past the line is full, however far
  });

  it("draws measured lines as bars and hand-marked lines as chips", () => {
    const data = { as_of: "2026-12-04", summary: { total: 3, met: 1, not_met: 2, unscored: 0 }, conditions: [
      row({ id: "far", distance_pct: -8.4, value: 91.6 }),
      row({ id: "near", label: "Yield over 5.00", line: 5, value: 4.97, distance_pct: -0.6 }),
      { id: "tell", label: "A guide cut", met: true, source: "the print", marked_date: "2026-06-30" },
    ] };
    const { container } = render(<ConditionBars data={data} />);
    expect(container.querySelectorAll(".condition-row")).toHaveLength(2);
    const near = container.querySelector('[data-id="near"]')!;
    expect(near.className).toContain("near");
    expect(near.textContent).toContain("4.97 → 5");
    expect(near.textContent).toContain("0.6% away");
    expect(container.querySelector('[data-id="far"]')!.className).not.toContain("near");
    const chip = container.querySelector(".condition-chip")!;
    expect(chip.className).toContain("met");
    expect(chip.getAttribute("title")).toBe("the print · 2026-06-30");
    expect(container.querySelector(".condition-summary")!.textContent).toContain("1 of 3 met · closes through 2026-12-04");
  });

  it("says so when nothing is configured", () => {
    expect(render(<ConditionBars data={{ conditions: [] }} />).container.textContent).toContain("No conditions are configured");
  });
});
