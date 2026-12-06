// Destinations — the picker (filters, the shared selection, what a tile says) and the dossier
// (fares per origin, lodging bands, food labels, ages, the honest-empty states). All data is made up.

import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { ageText, DestinationDossier, DestinationPicker, onFile } from "./Destinations";
import type { DestinationDossier as Dossier, DestinationEntry, DestinationIndex } from "./generated/contracts";
import { getSelection, resetSelections } from "./selection";

vi.mock("./api", async (importOriginal) => {
  const mod = await importOriginal<Record<string, unknown>>();
  return {
    ...mod,
    readImage: vi.fn().mockResolvedValue("data:image/png;base64,AAAA"),
    readDoc: vi.fn().mockResolvedValue("# The report\n\nbody"),
  };
});
vi.mock("./nav", () => ({ useNav: () => ({ navigate: vi.fn() }) }));

const entry = (slug: string, over: Partial<DestinationEntry> = {}): DestinationEntry => ({
  slug, name: slug[0].toUpperCase() + slug.slice(1), doc: `travel/destinations/${slug}/${slug}.md`,
  region: "coast", archetype: "beach", hero: null, blurb: "", airport: "DST", home_airport: "HOM",
  home_direct: false, best_months: [], in_season: null, counts: { flights: 0, lodging: 0, food: 0 },
  cheapest: null, ...over,
});

const index: DestinationIndex = {
  scope: "destination", default: "sampleton", home_airport: "HOM", regions: ["coast", "inland"],
  archetypes: ["beach", "city"],
  entries: [
    entry("sampleton", {
      home_direct: true, in_season: true, counts: { flights: 2, lodging: 1, food: 1 },
      cheapest: { price: 210, origin: "HOM", home: true, nonstop: false, depart: "2030-04-10",
                  researched: "2030-02-20", age_days: 9 },
    }),
    entry("oldfare", {
      counts: { flights: 1, lodging: 0, food: 0 },
      cheapest: { price: 1400, origin: "HUB", home: false, nonstop: true, depart: "2030-06-01",
                  researched: "2029-12-01", age_days: 90 },
    }),
    entry("plainville", { region: "inland", archetype: "city", airport: "" }),
  ],
};

const dossier: Dossier = {
  ...entry("sampleton", { home_direct: true, best_months: [4, 5], counts: { flights: 2, lodging: 1, food: 1 },
                          hero: "travel/destinations/sampleton/assets/pier.jpg" }),
  hero_caption: "The pier at dusk.", tags: [], access: "home-direct",
  trip_shape: "Walk the harbor, eat fish.", season_note: "April through June.",
  lodging_anchors: [], screens: ["Geological: clean."],
  fares: [
    { depart: "2030-04-10", return: "2030-04-13", researched: "2030-02-20", age_days: 9, past: false,
      report: "travel/destinations/sampleton/flights/2030-04-10.md", dest_iata: "DST",
      origins: [
        { origin: "HOM", home: true, economy: 210, economy_nonstop: 252, first: 1600, airline: "Acme Air",
          aircraft: "E175", duration_min: 173 },
        { origin: "HUB", home: false, economy: 180, economy_nonstop: 180, first: null, airline: "Other Air",
          aircraft: "737", duration_min: 160 },
      ] },
    { depart: "2030-01-05", return: "2030-01-08", researched: "2029-11-01", age_days: 120, past: true,
      report: "travel/destinations/sampleton/flights/2030-01-05.md", dest_iata: "DST",
      origins: [{ origin: "HOM", home: true, economy: null, economy_nonstop: null, first: null, airline: "",
                  aircraft: "", duration_min: null }] },
  ],
  lodging: [{
    check_in: "2030-04-10", check_out: "2030-04-13", nights: 3, researched: "2030-02-21", age_days: 8, past: false,
    report: "travel/destinations/sampleton/lodging/2030-04-10.md",
    hotels: [
      { name: "Harbor House", hotel_class: 4, rating: 4.6, reviews: 310, price_per_night: 640, total: 1920,
        deal: "", link: "https://example.invalid/h", photo: null, band: "in-band" },
      { name: "The Grand Example", hotel_class: 5, rating: 4.8, reviews: 1280, price_per_night: 1250, total: 3750,
        deal: "", link: "", photo: null, band: "splurge" },
      { name: "No Price Inn", hotel_class: 4, rating: null, reviews: null, price_per_night: null, total: null,
        deal: "", link: "", photo: null, band: null },
    ],
  }],
  food: [{
    report: "travel/destinations/sampleton/food/2030-02-22-food-bank.md", researched: "2030-02-22",
    rows: [
      { place: "Fish Shack", rating: "4.7 (3,920)", area: "the pier", label: "institution", note: "fried fish" },
      { place: "A Third Place", rating: null, area: null, label: null, note: "no label" },
    ],
  }],
  seasonal: [{
    name: "Harbor lights walk", place: "the pier", start: "2030-11-27", end: "2031-01-03", times: "nightly 5-9pm",
    cost: "free", url: "https://lights.example/walk", verified: "2029-11-20", note: "", verify: "dates from 2029: verify for this year",
  }],
};

beforeEach(() => resetSelections());

describe("DestinationPicker", () => {
  it("says what is on file for each destination and marks an old fare stale", () => {
    render(<DestinationPicker lane="travel-destinations" data={index} />);
    const tile = screen.getByRole("button", { name: /Sampleton/ });
    expect(tile).toHaveAttribute("aria-pressed", "true"); // the index's default
    expect(tile).toHaveTextContent("HOM nonstop");
    expect(tile).toHaveTextContent("in season");
    expect(tile).toHaveTextContent("2 fare windows · 1 lodging · food bank");
    expect(tile).toHaveTextContent("from $210 HOM · Apr 10");
    expect(within(screen.getByRole("button", { name: /Oldfare/ })).getByText(/from \$1,400 HUB/)).toHaveClass("stale");
    const bare = screen.getByRole("button", { name: /Plainville/ });
    expect(bare).toHaveClass("bare");
    expect(bare).toHaveTextContent("no airport set");
    expect(bare).toHaveTextContent("page only");
    expect(bare.querySelector(".dest-plate")).toHaveTextContent("PLA"); // no image and no airport: its initials
    expect(tile.querySelector(".dest-plate")).toHaveTextContent("DST");
    expect(screen.getByText("3 of 3")).toBeInTheDocument();
  });

  it("filters by search, region, type, researched and the home-airport flag", () => {
    render(<DestinationPicker lane="travel-destinations" data={index} />);
    fireEvent.change(screen.getByLabelText("Search destinations"), { target: { value: "plain" } });
    expect(screen.getByText("1 of 3")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search destinations"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Region"), { target: { value: "inland" } });
    expect(screen.getByText("1 of 3")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Region"), { target: { value: "" } });
    fireEvent.change(screen.getByLabelText("Type"), { target: { value: "beach" } });
    expect(screen.getByText("2 of 3")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("HOM nonstop"));
    expect(screen.getByText("1 of 3")).toBeInTheDocument();
    fireEvent.click(screen.getByLabelText("HOM nonstop"));
    fireEvent.change(screen.getByLabelText("Type"), { target: { value: "" } });
    fireEvent.click(screen.getByLabelText("researched"));
    expect(screen.getByText("2 of 3")).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Search destinations"), { target: { value: "zzz" } });
    expect(screen.getByText("Nothing matches those filters.")).toBeInTheDocument();
  });

  it("sets the tab's selection on a click, and says so when the corpus has none", () => {
    const { unmount } = render(<DestinationPicker lane="travel-destinations" data={index} />);
    fireEvent.click(screen.getByRole("button", { name: /Plainville/ }));
    expect(getSelection("travel-destinations", "destination")).toBe("plainville");
    expect(screen.getByRole("button", { name: /Plainville/ })).toHaveAttribute("aria-pressed", "true");
    unmount();
    render(<DestinationPicker lane="x" data={{ ...index, entries: [], default: null }} />);
    expect(screen.getByText("No destinations in the corpus yet.")).toBeInTheDocument();
  });

  it("words ages and counts", () => {
    expect([ageText(0), ageText(1), ageText(9), ageText(90), ageText(null)]).toEqual(
      ["today", "1 day old", "9 days old", "3 months old", "date unknown"]);
    expect(onFile(entry("x", { counts: { flights: 1, lodging: 0, food: 0 } }))).toBe("1 fare window");
  });
});

describe("DestinationDossier", () => {
  it("shows the page's words and the best months", () => {
    render(<DestinationDossier data={dossier} />);
    expect(screen.getByRole("heading", { name: "Sampleton" })).toBeInTheDocument();
    expect(screen.getByText("Walk the harbor, eat fish.")).toBeInTheDocument();
    expect(screen.getByText("The pier at dusk.")).toBeInTheDocument();
    expect(screen.getByLabelText("Best months: April, May")).toBeInTheDocument();
    expect(screen.getByTitle("April")).toHaveClass("on");
    expect(screen.getByTitle("March")).not.toHaveClass("on");
  });

  it("lists fares per origin with the nonstop price, the age, and a past window marked", () => {
    render(<DestinationDossier data={dossier} />);
    const table = screen.getByText("Fares by travel window", { exact: false }).closest("section")!;
    const [upcoming, past] = within(table).getAllByRole("row").slice(2);
    expect(upcoming).toHaveTextContent("Apr 10 – Apr 13");
    expect(upcoming).toHaveTextContent("$2101+ stop · nonstop $252"); // home: a stop is cheaper, the nonstop named
    expect(upcoming).toHaveTextContent("$1,600");
    expect(upcoming).toHaveTextContent("$180nonstop"); // the hub's cheapest is the nonstop
    expect(upcoming).toHaveTextContent("9 days old");
    expect(past).toHaveClass("past");
    expect(past).toHaveTextContent("no fare returned");
    expect(within(past).getByText("4 months old")).toHaveClass("stale");
    expect(within(table).getAllByRole("columnheader").map((h) => h.textContent).slice(0, 4)).toEqual(
      ["Window", "HOMhome", "HUB", "Snapshot"]); // the home airport leads
  });

  it("labels lodging against the band and food by its label", () => {
    render(<DestinationDossier data={dossier} />);
    const stay = screen.getByText("Lodging by window", { exact: false }).closest("section")!;
    expect(stay).toHaveTextContent("3 nights · $640 – $1,250 a night");
    expect(within(stay).getByText("in band")).toHaveClass("band-in-band");
    expect(within(stay).getByText("splurge")).toHaveClass("band-splurge");
    expect(within(stay).getByText("no price")).toBeInTheDocument();
    expect(within(stay).getByRole("link", { name: "Harbor House" })).toHaveAttribute("href", "https://example.invalid/h");
    const food = screen.getByText("Food bank", { exact: false }).closest("section")!;
    expect(food).toHaveTextContent("2 places · researched 2030-02-22");
    expect(within(food).getByText("institution")).toHaveClass("label-institution");
  });

  it("opens the report a row came from", async () => {
    render(<DestinationDossier data={dossier} />);
    fireEvent.click(screen.getAllByRole("button", { name: "Apr 10 – Apr 13" })[0]); // the fare row; lodging has one too
    expect(await screen.findByText("The report")).toBeInTheDocument();
  });

  it("says so when nothing is researched, and when the destination is unknown", () => {
    const { container, unmount } = render(
      <DestinationDossier data={{ ...dossier, hero: null, fares: [], lodging: [], food: [], seasonal: [] }} />);
    expect(screen.getByText(/Nothing researched for Sampleton yet/)).toBeInTheDocument();
    expect(container.querySelector(".dossier-hero")).toBeNull(); // no image: no empty frame
    unmount();
    render(<DestinationDossier data={{ available: false, reason: "no destination named 'zzz'" } as never} />);
    expect(screen.getByText("no destination named 'zzz'")).toBeInTheDocument();
  });
});

describe("the dossier's seasonal section", () => {
  it("lists a seasonal event with its source and the verify note", async () => {
    const { DestinationDossier } = await import("./Destinations");
    render(<DestinationDossier data={dossier} />);
    expect(screen.getByText("Harbor lights walk")).toBeInTheDocument();
    expect(screen.getByText("lights.example ↗")).toBeInTheDocument();
    expect(screen.getByText(/verify for this year/)).toBeInTheDocument();
  });
});
