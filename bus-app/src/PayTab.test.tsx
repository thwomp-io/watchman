// The Pay tab: order, the guess split, the seat/place/order controls, the picked company, and empty states.

import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { PayCompany, PayLevel, PayView } from "./generated/contracts";
import { money } from "./pay-parts";
import PayTab from "./PayTab";

vi.mock("./DocPopup", () => ({ default: ({ doc }: { doc: string }) => <p>doc {doc}</p> }));

const lv = (level: string, cash: number, stock: number, listed: boolean): PayLevel => ({
  level, title: null, base: cash * 1000, bonus: 0, stock: stock * 1000, total: (cash + stock) * 1000,
  liquid: (cash + (listed ? stock : 0)) * 1000, median: (cash + stock) * 1000, p10: (cash + stock) * 800, p90: (cash + stock) * 1300,
});
const co = (company: string, cash: number, stock: number, over: Partial<PayCompany> = {}): PayCompany => {
  const listed = over.ticker !== "";
  return {
    company, slug: company.toLowerCase(), on_watchlist: false, ticker: "TICK", parent: "", fetched: "2026-12-24", doc: null, url: "https://example.invalid/",
    seats: { senior: { level: "L5", confirmed: true }, staff: { level: "L6", confirmed: true } },
    places: { us: [lv("L5", cash / 2, stock / 2, listed), lv("L6", cash, stock, listed), lv("L7", cash * 2, stock * 2, listed)] },
    ...over,
  };
};
const view = (companies: PayCompany[], over: Partial<PayView> = {}): PayView => ({
  companies, totals_only: [], no_level_data: [], default_seat: "staff", anchor: 400_000, target: 500_000, attribution: "Data source: X",
  seats: [{ key: "senior", label: "Senior" }, { key: "staff", label: "Staff" }], places: [{ key: "us", label: "United States" }], ...over,
});
const DATA = view([
  co("Private", 300, 900, { ticker: "" }),
  co("Listed", 300, 400, { on_watchlist: true, doc: "role-hunt/companies/listed.md" }),
  co("Guessed", 500, 900, { seats: { staff: { level: "L6", confirmed: false } } }),
]);
const names = () => screen.getAllByRole("button", { name: /, .* \$/ }).map((b) => b.getAttribute("aria-label")!.split(" ")[0]);
const press = (name: string) => fireEvent.click(screen.getByRole("button", { name }));

describe("PayTab", () => {
  it("orders by liquid pay, so private stock does not count, and lists guesses last", () => {
    render(<PayTab data={DATA} />);
    expect(names()).toEqual(["Listed", "Private", "Guessed"]);
    expect(screen.getByText(/No source names the Staff level/)).toBeInTheDocument();
    expect(screen.getByText(/Of 2, 1 clear the anchor and 1 clear the target/)).toBeInTheDocument();
    press("Total pay");
    expect(names()).toEqual(["Private", "Listed", "Guessed"]);
  });

  it("changes seat, names who has no figure there, and filters to the watchlist", () => {
    render(<PayTab data={DATA} />);
    press("Senior");
    expect(screen.getByRole("heading", { name: "Senior pay by company, United States" })).toBeInTheDocument();
    expect(screen.getByText("No Senior figure for United States: Guessed.")).toBeInTheDocument();
    press("Watchlist");
    expect(names()).toEqual(["Listed"]);
  });

  it("shows the picked company's levels against the anchor and the target", () => {
    render(<PayTab data={DATA} />);
    fireEvent.click(screen.getByRole("button", { name: /^Private/ }));
    const side = screen.getByRole("region", { name: "Levels at Private" });
    expect(within(side).getByText(/can't be sold/)).toBeInTheDocument();
    expect(within(side).getByText("Liquid pay against the target").nextSibling).toHaveTextContent("−$200k");
    expect(within(side).getByText("Next level, L7, adds in liquid pay").nextSibling).toHaveTextContent("+$300k");
    fireEvent.click(screen.getByRole("button", { name: /^Listed/ }));
    press("Open the research entry");
    expect(screen.getByText("doc role-hunt/companies/listed.md")).toBeInTheDocument();
  });

  it("hatches private stock, and hovering a row says which kind it is", () => {
    render(<PayTab data={DATA} />);
    const row = screen.getByRole("button", { name: /^Private/ });
    expect(row.querySelector(".private")).toBeInTheDocument();
    expect(row.querySelector(".stock")).not.toBeInTheDocument();
    fireEvent.mouseEnter(row);
    expect(within(screen.getByRole("tooltip")).getByText("Private stock")).toBeInTheDocument();
  });

  it("works with no anchor or target, lists totals without a split, and says when there is nothing", () => {
    const { unmount } = render(<PayTab data={view(DATA.companies, { anchor: null, target: null, totals_only: [{ company: "Old", median: 480_000, fetched: "2026-10-21" }] })} />);
    expect(screen.queryByText(/clear the/)).not.toBeInTheDocument();
    expect(screen.getByText("$480k")).toBeInTheDocument();
    unmount();
    render(<PayTab data={undefined} />);
    expect(screen.getByText(/No pay on file yet/)).toBeInTheDocument();
  });

  it("fills in when the data arrives after the tab has opened, and when a chosen place goes away", () => {
    const { rerender } = render(<PayTab data={undefined} />);
    rerender(<PayTab data={DATA} />);
    expect(names()).toEqual(["Listed", "Private", "Guessed"]);
    expect(screen.getByRole("button", { name: "Staff" })).toHaveAttribute("aria-pressed", "true");
    const places = [{ key: "us", label: "United States" }, { key: "metro", label: "Metro" }];
    rerender(<PayTab data={{ ...DATA, places }} />);
    press("Metro");
    expect(screen.getByRole("heading", { name: "Staff pay by company, Metro" })).toBeInTheDocument();
    rerender(<PayTab data={DATA} />);
    expect(screen.getByRole("heading", { name: "Staff pay by company, United States" })).toBeInTheDocument();
  });

  it("writes money short", () => {
    expect([money(999_600), money(680_000), money(null)]).toEqual(["$1.00M", "$680k", "—"]);
  });
});
