import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import IndexCards, { DRAWDOWN_MARKS, parseMarks, pickCards, sparkPoints } from "./IndexCards";
import type { MarketOverview, MarketQuote } from "./generated/contracts";

const row = (symbol: string, pct: number, from: number | null, closes: number[] = [1, 2, 3]): MarketQuote => ({
  symbol, label: `${symbol} label`, group: "indices", available: true, price: 100, prev_close: 99,
  day_change: 1, day_change_pct: pct, note: "",
  trend: from == null ? null : { closes, from_high_pct: from, high: 110, high_date: "2026-01-02", lookback_sessions: 252 },
});
const overview = (over: Partial<MarketOverview> = {}): MarketOverview => ({
  indices: [row("AAA", -1.5, -6.8), row("BBB", 0.4, 0)], semis: [row("CCC", -6.6, -37.1)],
  sectors: [{ ...row("XLK", -3.8, null), label: "Technology", group: "sectors" }, { ...row("XLV", 1.6, null), label: "Health care", group: "sectors" }],
  megacap: [], credit: [], rates: [], leaders: [], laggards: [], pairs: [],
  breadth: {} as MarketOverview["breadth"], as_of: null, price_basis: "close 2026-12-04", notes: [], ...over,
});

describe("IndexCards", () => {
  it("draws a line through the closes, oldest at the left and the highest at the top", () => {
    expect(sparkPoints([10, 20, 15], 100, 50)).toBe("0.0,50.0 50.0,0.0 100.0,25.0");
    expect(sparkPoints([7], 100, 50)).toBe("");
    expect(sparkPoints([5, 5], 100, 50)).toBe("0.0,50.0 100.0,50.0");  // a flat series does not divide by zero
  });

  it("shows the named symbols in the order given, else every row that has a trend", () => {
    const data = overview({ indices: [row("AAA", 1, -1), row("BBB", 1, null)] });
    expect(pickCards(data, []).map((r) => r.symbol)).toEqual(["AAA", "CCC"]);
    expect(pickCards(data, ["CCC", "BBB", "ZZZ"]).map((r) => r.symbol)).toEqual(["CCC", "BBB"]);
  });

  it("renders the day move, the distance from the high and its marks", () => {
    const { container } = render(<IndexCards data={overview()} symbols={[]} />);
    const card = container.querySelector('[data-symbol="AAA"]')!;
    expect(card.textContent).toContain("−1.50%");
    expect(card.textContent).toContain("-6.8%");
    expect(card.querySelectorAll(".dd-bar u")).toHaveLength(3);
    expect((card.querySelector(".dd-bar i") as HTMLElement).style.width).toBe("22.7%");  // 6.8 of 30
    // past the last mark the bar is full, never wider
    const deep = container.querySelector('[data-symbol="CCC"] .dd-bar i') as HTMLElement;
    expect(deep.style.width).toBe("100%");
    expect(container.querySelector('[data-symbol="BBB"]')!.textContent).toContain("at the high");
    expect(screen.getByText("close 2026-12-04 · official closes")).toBeTruthy();
  });

  it("orders the sector strip from the weakest to the strongest", () => {
    const { container } = render(<IndexCards data={overview()} symbols={[]} />);
    const cells = [...container.querySelectorAll(".sector-cell")].map((c) => c.textContent);
    expect(cells).toEqual(["Technology−3.80%", "Health care+1.60%"]);
  });

  it("a row with no daily closes still shows its day move", () => {
    const { container } = render(<IndexCards data={overview({ indices: [row("AAA", 2, null)] })} symbols={["AAA"]} />);
    expect(container.querySelector(".index-card")!.textContent).toContain("no daily closes");
    expect(container.querySelector(".dd-bar")).toBeNull();
  });

  it("leaves the sector strip out when the tab draws sectors another way", () => {
    const { container } = render(<IndexCards data={overview()} symbols={[]} sectors={false} />);
    expect(container.querySelector(".sector-strip")).toBeNull();
    expect(container.querySelectorAll(".index-card").length).toBeGreaterThan(0);
  });

  it("draws the marks a dashboard asks for, the last one the bar's full width", () => {
    expect(parseMarks([20, 5, 10])).toEqual([5, 10, 20]);
    expect(parseMarks(undefined)).toBe(DRAWDOWN_MARKS);
    expect(parseMarks(["abc", -5])).toBe(DRAWDOWN_MARKS);
    const { container } = render(<IndexCards data={overview()} symbols={["AAA"]} marks={[5, 10]} />);
    const marks = [...container.querySelectorAll<HTMLElement>('[data-symbol="AAA"] .dd-bar u')];
    expect(marks.map((m) => m.getAttribute("data-mark"))).toEqual(["−5", "−10"]);
    expect(marks[0].style.left).toBe("50%");
    // −6.8% on a bar that is full at −10
    expect(container.querySelector<HTMLElement>('[data-symbol="AAA"] .dd-bar i')!.style.width).toBe("68%");
  });
});
