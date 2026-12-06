// FareMatrix, the nudge price line and the decision's cost cell: what a price says, when it is
// marked stale, and that a missing report reads as missing. All data is made up.

import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import { costText } from "./DecisionPanel";
import FareMatrix, { heat } from "./FareMatrix";
import type { FareMatrix as FareMatrixData } from "./generated/contracts";
import { priceLine } from "./NudgeCards";

vi.mock("./api", async (importOriginal) => {
  const mod = await importOriginal<Record<string, unknown>>();
  return { ...mod, readDoc: vi.fn().mockResolvedValue("# The fare report\n\nbody") };
});
vi.mock("./nav", () => ({ useNav: () => ({ navigate: vi.fn() }) }));

const cell = (price: number, over: object = {}) => ({
  price, nonstop: true, with_stops: null, first: null, researched: "2030-02-20", age_days: 9,
  report: "travel/destinations/sampleton/flights/2030-04-10.md", ...over,
});

const data: FareMatrixData = {
  home_airport: "HOM", today: "2030-03-01",
  windows: [
    { key: "a", depart: "2030-04-10", return: "2030-04-13", label: "Wed 4/10 – 4/13" },
    { key: "b", depart: "2030-05-22", return: "2030-05-25", label: "Wed 5/22 – 5/25" },
  ],
  rows: [
    { origin: "HOM", home: true, dest_iata: "DST", names: ["Sampleton"], slugs: ["sampleton"], low: 250,
      cells: { a: cell(250, { with_stops: 210, first: 1600 }), b: cell(520, { nonstop: false, age_days: 40 }) } },
    { origin: "HUB", home: false, dest_iata: "FAR", names: ["Farville", "Far Beach"], slugs: ["farville", "far-beach"],
      low: 900, cells: { a: cell(900) } },
  ],
};

describe("FareMatrix", () => {
  it("shades each route against its own lowest fare", () => {
    expect([heat(250, 250), heat(300, 250), heat(390, 250), heat(480, 250), heat(520, 250)]).toEqual([0, 1, 2, 3, 4]);
    render(<FareMatrix data={data} />);
    const [, home, group, hub] = screen.getAllByRole("row");
    const [low, high] = within(home).getAllByRole("cell");
    expect(low).toHaveClass("heat-0");
    expect(low).toHaveTextContent("$250first $1,600");
    expect(within(low).getByRole("button")).toHaveAttribute(
      "title", "nonstop · $210 with a stop · first $1,600 · snapshot 9 days old (2030-02-20)");
    expect(high).toHaveClass("heat-4", "stale"); // more than double the route's low, and a 40-day-old snapshot
    expect(high).toHaveTextContent("$5201-stop40 days old");
    expect(group).toHaveTextContent("From other airports");
    expect(within(hub).getByRole("rowheader")).toHaveTextContent("HUB → FARFarville / Far Beach");
    expect(within(hub).getByLabelText("no report")).toBeInTheDocument(); // no report for the second window
  });

  it("opens the report behind a cell, and says so when there are none", async () => {
    const { unmount } = render(<FareMatrix data={data} />);
    fireEvent.click(screen.getAllByRole("button")[0]);
    expect(await screen.findByText("The fare report")).toBeInTheDocument();
    unmount();
    render(<FareMatrix data={{ ...data, rows: [] }} />);
    expect(screen.getByText(/No fare reports for an upcoming window yet/)).toBeInTheDocument();
  });
});

describe("the price on a card", () => {
  const fare = { origin: "HOM", price: 967, nonstop: true, age_days: 1, researched: "2030-02-28" };
  const lodging = { low: 309, high: 1168, basis: 414, age_days: 30 };

  it("names the fare, the lodging range and the older snapshot's age", () => {
    expect(priceLine({ fare, lodging: null, nights: 3, total: null })).toEqual(
      { text: "HOM $967 nonstop · 1 day old", stale: false, none: false });
    expect(priceLine({ fare: { ...fare, nonstop: false }, lodging, nights: 3, total: 2209 })).toEqual(
      { text: "HOM $967 1-stop · hotels $309–$1,168 a night · 30 days old", stale: true, none: false });
  });

  it("says no price yet when no report matches the window", () => {
    expect(priceLine(undefined)).toEqual({ text: "no price yet", stale: false, none: true });
    expect(priceLine({ fare: null, lodging: null, nights: 3, total: null }).none).toBe(true);
  });

  it("totals a decision candidate only when both halves are on file", () => {
    const stay = { basis: 414, basis_name: "Harbor House", basis_band: "in-band", age_days: 2 };
    const f = { origin: "HOM", price: 352, nonstop: true, age_days: 1 };
    expect(costText({ fare: f, lodging: stay, nights: 3, total: 1594 })).toEqual(
      { main: "$1,594", sub: "HOM $352 + 3 × $414 in band" });
    expect(costText({ fare: f, lodging: null, nights: 3, total: null })).toEqual(
      { main: "$352", sub: "HOM $352 + no lodging priced" });
    expect(costText(undefined)).toEqual({ main: "no price yet", sub: "" });
  });
});
