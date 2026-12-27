// The House tab: every panel follows the controls, a zip filters the sales, and a failed part says so
// while the rest stands. The view is synthetic.

import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import House from "./House";
import type { HouseView } from "./generated/contracts";

const ok = { ok: true, fetched: "2026-12-21", error: "" };
const square = (x: number) => ({ type: "Polygon", coordinates: [[[x, 1], [x + 1, 1], [x + 1, 2], [x, 2], [x, 1]]] });
const COLUMNS = ["zip", "date", "price", "sqft", "lot", "beds", "baths", "built", "renovated", "address", "garage"];
const sale = (zip: string, price: number, address: string) => [zip, "2026-12-01", price, 2400, 8000, 3, 2, 1990, null, address, true];

function view(over: Partial<HouseView> = {}): HouseView {
  return {
    available: true, reason: "", hint: "", as_of: "2026-12-21",
    controls: { price: 500_000, price_low: 100_000, price_high: 900_000, down_pct: 20, min_sqft: 2000, min_lot: 5000,
      closing_pct: 1.5, tax_pct: 1.2, insurance_month: 100, upkeep_pct: 1.2, conforming_limit: null },
    loop: [[0, 0], [4, 0], [4, 3], [0, 3]], loop_note: "a square", metro: "Testville, ZZ",
    zips: [
      { zip: "00001", city: "Ada", county: "Read County, ZZ", has_sales: true, value: 450_000, year_change: -0.1, geometry: square(1) },
      { zip: "00002", city: "Bly", county: "Dark County, ZZ", has_sales: false, value: 330_000, year_change: 0.1, geometry: square(2) },
    ],
    values_status: ok, values_month: "2026-11", market: [], rate_status: ok, rate: 6, rate_date: "2026-12-17",
    payments: [{ month: "2026-10", value: 400_000, rate: 6, payment: 1900 }, { month: "2026-11", value: 390_000, rate: 6, payment: 1871 }],
    sales_status: ok, sales_counties: ["Read County, ZZ"], sales_since: "2025-12-21", sale_columns: COLUMNS,
    sales: [sale("00001", 450_000, "1 A St"), sale("00001", 700_000, "2 A St"), sale("00003", 480_000, "3 C St")],
    money_status: ok,
    money: { usable: 200_000, free: 50_000, invested: 150_000, unrealized_gain: 1000, reserves: [["a floor", 10_000]], paycheck_month: 6000,
      rent_month: 1500, living_month: 3000, price_basis: "live", ahead: Array.from({ length: 12 }, (_, i) => ({ month: `2027-${String(i + 1).padStart(2, "0")}`, added: 3000 })) },
    listings_status: ok,
    listings: [{ address: "8 For Sale Rd", city: "Ada", zip: "00001", price: 400_000, beds: 3, baths: 2, sqft: 2200, lot: 7000, hoa_month: 50,
      open_house: "Sat, Dec 26 1-3pm", open_day: "2026-12-26", status: "Price Drop", features: ["Quartz Counters", "Fenced Yard"], was: 420_000,
      photo: null, link: "https://redmail3.redfin.com/a/click?x=1", first_seen: "2026-12-10", last_seen: "2026-12-18", prices: [["2026-12-10", 420_000], ["2026-12-18", 400_000]],
      has_sales: true, similar: 7, similar_median: 430_000 }],
    ...over,
  } as HouseView;
}

const panel = (title: string) => within(screen.getByRole("heading", { name: title }).closest("section")!);

describe("House", () => {
  it("moves every panel with the price", () => {
    render(<House data={view()} />);
    expect(panel("Cash to close").getByText("$107,500")).toBeInTheDocument();
    expect(panel("Monthly cost").getByText("$3,498")).toBeInTheDocument();
    expect(panel("What sold in the past year").getByText(/3 sales match, 2 at or under \$500k/)).toBeInTheDocument();
    expect(panel("Recent sales inside your price").queryByText("2 A St")).toBeNull();
    fireEvent.change(screen.getByRole("slider", { name: "Price" }), { target: { value: "800000" } });
    expect(panel("Cash to close").getByText("$172,000")).toBeInTheDocument();
    expect(panel("Next 12 months of cash").getByText("Cash to close $172k")).toBeInTheDocument();
    expect(panel("What sold in the past year").getByText(/3 at or under \$800k/)).toBeInTheDocument();
    expect(panel("Recent sales inside your price").getByText("2 A St")).toBeInTheDocument();
  });

  it("reprices the listings with the rate and shows a price cut", () => {
    render(<House data={view()} />);
    const homes = panel("Homes from your alerts");
    expect(homes.getByText("Price cut $20k")).toBeInTheDocument();
    expect(homes.getByText("$420,000")).toBeInTheDocument();
    expect(homes.getByText("7 similar sales, median")).toBeInTheDocument();
    expect(homes.getByText("Open house Sat, Dec 26 1-3pm")).toBeInTheDocument();
    expect(homes.getByRole("link", { name: "Redfin listing" })).toHaveAttribute("href", "https://redmail3.redfin.com/a/click?x=1");
    expect(homes.getByRole("link", { name: "Redfin listing" })).toHaveAttribute("rel", "noreferrer");
    const before = homes.getByText("$2,869");
    fireEvent.change(screen.getByRole("slider", { name: "Mortgage rate" }), { target: { value: "8" } });
    expect(before).toHaveTextContent("$3,298");
  });

  it("filters the homes, follows the price, and shows two rows until asked for the rest", () => {
    const [one] = view().listings;
    const many = Array.from({ length: 14 }, (_, i) => ({ ...one, address: `${i} Many St`, price: 390_000 + i * 20_000, link: "" }));
    render(<House data={view({ listings: many })} />);
    const homes = panel("Homes from your alerts"), cards = () => document.querySelectorAll(".house-home").length;
    expect(cards()).toBe(6);
    fireEvent.click(homes.getByRole("button", { name: "Show all 14" }));
    expect(cards()).toBe(14);
    expect(homes.queryByRole("link", { name: "Redfin listing" })).toBeNull();
    fireEvent.click(homes.getByRole("button", { name: /^At or under \$500k 6$/ }));
    expect(cards()).toBe(6);
    fireEvent.change(screen.getByRole("slider", { name: "Price" }), { target: { value: "400000" } });
    expect(homes.getByRole("button", { name: /^At or under \$400k 1$/ })).toBeInTheDocument();
    expect(cards()).toBe(1);
  });

  it("filters by the zip picked on the map, by click or key, and undoes it", () => {
    render(<House data={view()} />);
    const ada = screen.getByRole("button", { name: /^Ada 00001/ });
    fireEvent.click(ada);
    expect(ada).toHaveAttribute("aria-pressed", "true");
    expect(panel("What sold in the past year").getByText(/^Ada 00001: 2 sales match/)).toBeInTheDocument();
    expect(screen.getByRole("tooltip")).toHaveTextContent("1 sale matched your filters and price"); // the tap also shows the card
    fireEvent.click(screen.getByRole("button", { name: "Ada 00001 ×" }));
    fireEvent.keyDown(screen.getByRole("button", { name: /^Bly 00002/ }), { key: "Enter" });
    expect(screen.getByText("Bly 00002: Dark County sales are not loaded yet")).toBeInTheDocument();
  });

  it("shows a part's last good figures with the reason, and no money panels without a ledger", () => {
    render(<House data={view({ values_status: { ok: true, fetched: "2026-12-14", error: "Zillow: timed out" }, money: null,
      money_status: { ok: false, fetched: "", error: "the ledger did not read" } })} />);
    expect(panel("Home values by zip").getByText("Last good figures: 2026-12-14. Couldn't update: Zillow: timed out")).toBeInTheDocument();
    expect(panel("Cash to close").getByText("$107,500")).toBeInTheDocument();
    expect(panel("Cash to close").getByText(/the ledger did not read/)).toBeInTheDocument();
    expect(panel("Cash to close").queryByText("You could use")).toBeNull();
  });

  it("says how to start when no area is set", () => {
    render(<House data={{ ...view(), available: false, reason: "no search area is configured", hint: "add house" }} />);
    expect(screen.getByText(/no search area is configured/)).toBeInTheDocument();
  });
});
