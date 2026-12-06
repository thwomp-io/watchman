// OptionTiles: what a tile says, the filters, and the viewer's shortlist (kept in the browser, seeded
// from the file, copied as text). All data is made up.

import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import type { OptionBank, OptionCard } from "./generated/contracts";
import OptionTiles, { fareText, shortlistText, stayPair, visibleOptions } from "./OptionTiles";

vi.mock("./api", async (importOriginal) => {
  const mod = await importOriginal<Record<string, unknown>>();
  return { ...mod, readImage: vi.fn().mockResolvedValue("data:,"), readDoc: vi.fn().mockResolvedValue("# note") };
});
vi.mock("./nav", () => ({ useNav: () => ({ navigate: vi.fn() }) }));

const stay = (name: string, nightly: number | null, tier: string | null = null) => ({
  name, nightly, tier, stars: 4, rating: 4.6, reviews: 300, image: null, link: "https://example.invalid/s",
  researched: "2030-02-25", age_days: 4,
});

const card = (over: Partial<OptionCard>): OptionCard => ({
  id: "x", rank: 1, name: "X", lane: "near", lane_label: "Short nonstop", destination: null, destination_doc: null,
  why: "", note: "", tags: [], hero: null, star: false, shortlist: false, drive: false, fare: null, stays: [],
  in_band: null, splurge: null, lodging: null, all_in: null, all_in_basis: null, food: null, ...over,
});

const harbor = card({
  id: "harbor", name: "Harbor Town", star: true, shortlist: true, tags: ["warm"],
  why: "Fish and a pier.",
  fare: { origin: "HOM", price: 252, nonstop: true, researched: "2030-02-20", age_days: 9, report: "r.md", source: "report" },
  stays: [stay("Harbor House", 640, "in-band"), stay("The Grand", 1250, "splurge")],
  in_band: stay("Harbor House", 640, "in-band"), splurge: stay("The Grand", 1250, "splurge"),
  all_in: 2424, all_in_basis: "2 × HOM $252 + 3 nights at Harbor House $640",
});
const coast = card({
  id: "coast", rank: 2, name: "Up the Coast", lane: "drive", lane_label: "Drive", drive: true, note: "a 3-hour drive",
  tags: ["outdoors"], stays: [stay("Cabin", 200), stay("Lodge", 300)], all_in: 600,
  all_in_basis: "drive + 3 nights at Cabin $200",
});
const far = card({ id: "far", rank: 3, name: "Farville", lane: "far", lane_label: "Farther", tags: ["warm", "new"] });

const data: OptionBank = {
  trip: "2030-04-away", trip_name: "A long weekend away", doc: "travel/trips/2030-04-away/2030-04-away.md",
  start: "2030-04-10", end: "2030-04-13", nights: 3, travelers: 2, researched: "2030-02-25",
  lanes: [
    { id: "near", label: "Short nonstop", count: 1 }, { id: "drive", label: "Drive", count: 1 },
    { id: "far", label: "Farther", count: 1 },
  ],
  tags: [{ tag: "warm", count: 2 }, { tag: "new", count: 1 }, { tag: "outdoors", count: 1 }],
  options: [harbor, coast, far], problems: [], note: "",
};

beforeEach(() => window.localStorage.clear());

describe("OptionTiles helpers", () => {
  it("names the fare, or the drive, or says none is on file", () => {
    expect([fareText(harbor), fareText(coast), fareText(far)]).toEqual(["HOM $252 nonstop", "a 3-hour drive", "no fare on file"]);
  });

  it("shows in band and splurge when tiered, else the cheapest and dearest", () => {
    expect(stayPair(harbor).map((p) => `${p.label} ${p.stay.name}`)).toEqual(["in band Harbor House", "splurge The Grand"]);
    expect(stayPair(coast).map((p) => `${p.label} ${p.stay.name}`)).toEqual(["from Cabin", "up to Lodge"]);
    expect(stayPair(far)).toEqual([]);
  });

  it("filters on lane, every chosen tag, the leads, the shortlist and the budget", () => {
    const ids = (f: Partial<Parameters<typeof visibleOptions>[1]>) =>
      visibleOptions(data.options, { lane: null, tags: [], stars: false, shortlist: null, budget: null, ...f }).map((o) => o.id);
    expect(ids({ lane: "drive" })).toEqual(["coast"]);
    expect(ids({ tags: ["warm", "new"] })).toEqual(["far"]);
    expect(ids({ stars: true })).toEqual(["harbor"]);
    expect(ids({ shortlist: ["coast"] })).toEqual(["coast"]);
    // an option with no all-in is not under any budget
    expect(ids({ budget: 1000 })).toEqual(["coast"]);
  });

  it("writes the shortlist as text with what each all-in adds", () => {
    expect(shortlistText(data, ["harbor", "far"])).toBe(
      "Shortlist — A long weekend away\n"
      + "1. Harbor Town — $2,424 all-in (2 × HOM $252 + 3 nights at Harbor House $640)\n"
      + "2. Farville — no all-in yet",
    );
  });
});

describe("OptionTiles", () => {
  it("renders a tile per option with its all-in and stays", () => {
    render(<OptionTiles data={data} />);
    const tile = screen.getByRole("button", { name: /Harbor Town; open details/ });
    expect(within(tile).getByText("$2,424")).toBeTruthy();
    expect(within(tile).getByText(/HOM \$252 nonstop/)).toBeTruthy();
    expect(within(tile).getByText("Fish and a pier.")).toBeTruthy();
    expect(within(screen.getByRole("button", { name: /Farville; open details/ })).getByText("no all-in yet")).toBeTruthy();
  });

  it("seeds the shortlist from the file, then keeps the viewer's own in the browser", () => {
    const { unmount } = render(<OptionTiles data={data} />);
    expect(screen.getByRole("button", { name: /shortlist 1/ })).toBeTruthy();
    const star = within(screen.getByRole("button", { name: /Up the Coast; open details/ }))
      .getByRole("button", { name: "Add to the shortlist" });
    fireEvent.click(star);
    expect(screen.getByRole("button", { name: /shortlist 2/ })).toBeTruthy();
    expect(JSON.parse(window.localStorage.getItem("watchman.shortlist.2030-04-away") ?? "[]")).toEqual(["harbor", "coast"]);
    // the star did not open the tile
    expect(screen.queryByRole("dialog")).toBeNull();
    unmount();
    render(<OptionTiles data={data} />);
    fireEvent.click(screen.getByRole("button", { name: /shortlist 2/ }));
    expect(screen.queryByRole("button", { name: /Farville; open details/ })).toBeNull();
  });

  it("opens every stay in the popup and says when a hotel returned no rate", () => {
    const odd = card({ ...harbor, id: "odd", stays: [stay("Rateless Inn", null)], in_band: null, splurge: null });
    render(<OptionTiles data={{ ...data, options: [odd] }} />);
    fireEvent.click(screen.getByRole("button", { name: /Harbor Town; open details/ }));
    const dialog = screen.getByRole("dialog");
    expect(within(dialog).getByText("Rateless Inn")).toBeTruthy();
    expect(within(dialog).getByText("no rate returned")).toBeTruthy();
  });

  it("says plainly when the picked trip has no bank", () => {
    render(<OptionTiles data={{ ...data, options: [], note: "no options.json beside this trip's note" }} />);
    expect(screen.getByText("No option bank for A long weekend away.")).toBeTruthy();
  });
});
