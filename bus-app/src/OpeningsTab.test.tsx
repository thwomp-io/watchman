// The Openings tab: the default view, its filters, the picked company, and what it says when a board falls short.

import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { BoardCompany, BoardOpening, OpeningsBoard } from "./generated/contracts";
import OpeningsTab from "./OpeningsTab";
import { setSelection } from "./selection";

vi.mock("./selection", () => ({ setSelection: vi.fn() }));
beforeEach(() => vi.mocked(setSelection).mockClear());

let n = 0;
const op = (title: string, over: Partial<BoardOpening> = {}): BoardOpening => ({
  title, url: `https://x.invalid/${++n}`, group: "sre", staff_up: true, new: false, place_class: "home", place: "Lakeport",
  posted: "", days_old: 3, ...over,
});
const co = (company: string, liquid: number | null, openings: BoardOpening[], over: Partial<BoardCompany> = {}): BoardCompany => ({
  company, slug: company.toLowerCase().replace(" ", "-"), openings, closed: null, kept_from: null, capped: false, screen_flag: "none", doc: null,
  pay: liquid === null ? null : { level: "L6", cash: 200_000, stock: liquid - 200_000, liquid, listed: true, confirmed: true }, ...over,
});
const board = (companies: BoardCompany[], over: Partial<OpeningsBoard> = {}): OpeningsBoard => ({
  as_of: "2026-12-24", previous: "2026-10-15", home: "Lakeport", companies, left_out: 4, unread: [], pick: null, attribution: "Data source: X",
  groups: [{ key: "sre", label: "SRE", one: "SRE" }, { key: "lead", label: "Managers", one: "Manager" }], ...over,
});
const DATA = board([
  co("Low Co", 300_000, [op("Low Staff SRE"), op("Low Senior SRE", { staff_up: false }), op("Low Manager", { group: "lead", new: true })], { closed: 5 }),
  co("High Co", 700_000, [op("High Staff SRE", { new: true }), op("High Austin SRE", { place_class: "relocation", place: "Austin" })]),
  co("Vague Co", null, [op("Vague Staff SRE", { place_class: "unknown", place: "2 Locations" })]),
  co("Out Co", 900_000, [op("Out Staff SRE")], { screen_flag: "defense" }),
]);
const names = () => [...document.querySelectorAll(".op-name b")].map((b) => b.textContent);
const press = (name: string | RegExp) => fireEvent.click(screen.getByRole("button", { name }));

describe("OpeningsTab", () => {
  it("opens on Staff roles near home, best paid first, with a screened-out company last and marked", () => {
    render(<OpeningsTab lane="career" data={DATA} />);
    expect(names()).toEqual(["High Co", "Low Co", "Out Co"]);
    expect(screen.getByText("Screened out: defense")).toBeInTheDocument();
    expect(screen.getByText(/4 openings at 3 companies. 2 new since Oct 15. Scanned Dec 24./)).toBeInTheDocument();
    const best = screen.getByRole("region", { name: "Best match per company" });
    expect(within(best).getAllByRole("link").map((a) => a.textContent)).toEqual(["High Staff SRE", "Low Staff SRE", "Out Staff SRE"]);
  });

  it("filters by level, news and place, and reveals the openings that list no place", () => {
    render(<OpeningsTab lane="career" data={DATA} />);
    press("1 more list no place");
    expect(names()).toContain("Vague Co");
    expect(screen.getByText("No split on file")).toBeInTheDocument();
    press("United States");
    expect(screen.getByRole("button", { name: "High Austin SRE at High Co, seen before" })).toBeInTheDocument();
    press("New");
    expect(names()).toEqual(["High Co", "Low Co"]);
    press("Openings");
    press("All open");
    press("All");
    expect(names()[0]).toBe("Low Co");
  });

  it("picking a square opens its company with that opening marked, and goes back", () => {
    render(<OpeningsTab lane="career" data={DATA} />);
    press("Low Manager at Low Co, new");
    const side = screen.getByRole("region", { name: "Openings at Low Co" });
    expect(within(side).getByText(/2 open, 5 closed since Oct 15. Staff is L6: \$200k cash and \$100k stock/)).toBeInTheDocument();
    expect(within(side).getByRole("link", { name: "Low Manager" }).closest("li")).toHaveClass("hot");
    expect(within(side).getByRole("link", { name: "Low Staff SRE" })).toHaveAttribute("href", expect.stringContaining("https://x.invalid/"));
    press("Best match per company");
    expect(screen.getByRole("region", { name: "Best match per company" })).toBeInTheDocument();
  });

  it("lands on the company another tab asked for, even after data arrives late, and lets go of it", () => {
    const { rerender } = render(<OpeningsTab lane="career" data={undefined} />);
    expect(screen.getByText(/No scan yet/)).toBeInTheDocument();
    rerender(<OpeningsTab lane="career" data={{ ...DATA, pick: "vague-co" }} />);
    expect(screen.getByRole("region", { name: "Openings at Vague Co" })).toHaveTextContent("None match these choices");
    press(/^High Co/);
    expect(screen.getByRole("region", { name: "Openings at High Co" })).toBeInTheDocument();
    rerender(<OpeningsTab lane="career" data={{ ...DATA, pick: "low-co" }} />);
    expect(screen.getByRole("region", { name: "Openings at Low Co" })).toBeInTheDocument();
    press("Best match per company");
    expect(setSelection).toHaveBeenCalledWith("career", "company", "auto");
  });

  it("waits when it is handed the answer an older version saved, then draws the new one", () => {
    const older = { as_of: "2026-12-24", rows: [], companies: [{ company: "Low Co", slug: "low-co", openings: 3 }] };
    const { rerender } = render(<OpeningsTab lane="career" data={older as unknown as OpeningsBoard} />);
    expect(screen.getByText(/No scan yet/)).toBeInTheDocument();
    rerender(<OpeningsTab lane="career" data={DATA} />);
    expect(names()).toEqual(["High Co", "Low Co", "Out Co"]);
  });

  it("says when a board is old, cut short or unread", () => {
    render(<OpeningsTab lane="career" data={board([co("Kept Co", 1, [op("A")], { kept_from: "2026-10-15", capped: true })], { unread: ["Gone Co"] })} />);
    expect(screen.getByText("More than the search returns")).toBeInTheDocument();
    expect(screen.getByText(/Kept Co could not be read this time, so its openings are from Oct 15. Could not read: Gone Co. 4 facilities/)).toBeInTheDocument();
  });
});
