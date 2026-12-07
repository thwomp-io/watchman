import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import OrderBars, { FULL_DISTANCE, byDistance, gapShare } from "./OrderBars";
import type { Order } from "./OrderBars";
import PrintStrip, { onStrip, printDate } from "./PrintStrip";
import type { PrintRow } from "./PrintStrip";

const order = (symbol: string, distance: number | null, over: Partial<Order> = {}): Order => ({
  symbol, side: "buy", qty: 5, limit: 200, price: distance == null ? null : 200 * (1 + distance / 100),
  distance_pct: distance, day_pct: 0.5, expires: "2027-03-31", note: `why ${symbol} rests there`, ...over,
});

describe("OrderBars", () => {
  it("lists the order nearest to filling first and an unpriced one last", () => {
    expect(byDistance([order("FAR", 9), order("NONE", null), order("NEAR", 2)]).map((o) => o.symbol)).toEqual(["NEAR", "FAR", "NONE"]);
  });
  it("fills the track in proportion to the gap and stops at the full distance", () => {
    expect(gapShare(FULL_DISTANCE / 2)).toBe(50);
    expect(gapShare(40)).toBe(100);
    expect(gapShare(-3)).toBe(20);
    expect(gapShare(null)).toBe(0);
  });
  it("prints the gap, the limit and the dollars committed", () => {
    render(<OrderBars data={[order("AAA", 5.6, { qty: 4, limit: 250.5 })]} />);
    expect(screen.getByText("5.6% away")).toBeInTheDocument();
    expect(screen.getByText("buy 4 @ 250.50")).toBeInTheDocument();
    expect(screen.getByText("$1,002")).toBeInTheDocument();
    expect(screen.getByText("to 2027-03-31")).toBeInTheDocument();
  });
  it("draws a buy from the right end, where the price is, and a sell from the left", () => {
    const { container } = render(<OrderBars data={[order("BUY", 3), order("SELL", 6, { side: "sell" })]} />);
    expect(container.querySelector<HTMLElement>('[data-symbol="BUY"] .order-track i')!.style.right).toBe("0px");
    expect(container.querySelector<HTMLElement>('[data-symbol="SELL"] .order-track i')!.style.left).toBe("0px");
    expect(container.querySelector('[data-symbol="SELL"] .order-track')!.className).toContain("sell");
  });
  it("shows the order's note in a hover card", () => {
    const { container } = render(<OrderBars data={[order("AAA", 4)]} />);
    fireEvent.mouseEnter(container.querySelector('[data-symbol="AAA"]')!);
    expect(screen.getByRole("tooltip").textContent).toContain("why AAA rests there");
    fireEvent.mouseLeave(container.querySelector('[data-symbol="AAA"]')!);
    expect(screen.queryByRole("tooltip")).toBeNull();
  });
  it("has an empty state", () => {
    render(<OrderBars data={[]} />);
    expect(screen.getByText("No resting orders.")).toBeInTheDocument();
  });
});

const print = (symbol: string, days: number | null, confirmed = false): PrintRow => ({
  symbol, estimate: days == null ? "no estimate" : "≈ 2027-01-23 (est. from filing cadence)", days_out: days, confirmed,
});

describe("PrintStrip", () => {
  it("reads the date out of an estimate", () => {
    expect(printDate("≈ 2027-01-23 (est. from 10-Q/10-K filing cadence)")).toBe("Jan 23");
    expect(printDate("unknown")).toBe("unknown");
  });
  it("keeps the next ninety days, soonest first, and counts the rest", () => {
    const { shown, beyond, undated } = onStrip([print("C", 60), print("A", 3, true), print("LATE", 120), print("NONE", null), print("B", 48)]);
    expect(shown.map((r) => r.symbol)).toEqual(["A", "B", "C"]);
    expect([beyond, undated]).toEqual([1, 1]);
  });
  it("labels the nearest four and marks a confirmed date solid", () => {
    const rows = [print("A", 3, true), print("B", 10), print("C", 20), print("D", 30), print("E", 45)];
    const { container } = render(<PrintStrip data={rows} />);
    expect(container.querySelectorAll(".print-mark.labeled").length).toBe(4);
    expect(container.querySelector('[data-symbol="A"]')!.className).toContain("confirmed");
    expect(container.querySelector('[data-symbol="B"]')!.className).not.toContain("confirmed");
    expect(container.querySelector<HTMLElement>('[data-symbol="E"]')!.style.left).toBe("50%");
    expect(screen.getByText("5 in the next 90 days")).toBeInTheDocument();
  });
  it("has an empty state", () => {
    render(<PrintStrip data={[]} />);
    expect(screen.getByText("No upcoming reports for held names.")).toBeInTheDocument();
  });
});
