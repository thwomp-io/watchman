// ProjectionTiles — the Projections tab component:
// rarity-classed tiles, the portal item-tooltip on hover/focus (fixed-position — the
// clipping fix), Held/ilvl anatomy, click→DocPopup provenance. DocPopup's readDoc is
// mocked at the api layer (same pattern as ScorecardBook.test.tsx).

import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import ProjectionTiles, { type Projection, type ProjectionData } from "./ProjectionTiles";

vi.mock("./api", async (importOriginal) => {
  const mod = await importOriginal<Record<string, unknown>>();
  return { ...mod, readDoc: vi.fn().mockResolvedValue("# The research artifact\n\nbody") };
});
vi.mock("./nav", () => ({
  useNav: () => ({ navigate: vi.fn() }),
}));

function proj(over: Partial<Projection>): Projection {
  return {
    // synthetic round numbers — a fixture must never mirror a real params entry
    symbol: "AAA",
    price: 100,
    price_source: "live",
    fwd_eps: 5,
    eps_basis: "non-GAAP annualized",
    fwd_multiple_now: 20.0,
    growth_pct_low: 10,
    growth_pct_high: 20,
    mult_low: 15,
    mult_mid: 20,
    mult_high: 25,
    as_of: "2026-01-01",
    provenance: "finance/research/candidates/AAA/card.md",
    notes: null,
    screen_note: null,
    stale: false,
    held: false,
    item_level: 8,
    rarity: "rare",
    grid: [
      {
        horizon: "12mo",
        years: 1,
        tier: "estimate",
        price: { low: 82.5, mid: 108, high: 150 },
        return_pct: { low: -17.5, mid: 8.0, high: 50.0 },
      },
      {
        horizon: "24mo",
        years: 2,
        tier: "sketch",
        price: { low: 90, mid: 126, high: 180 },
        return_pct: { low: -10.0, mid: 26.0, high: 80.0 },
      },
    ],
    ...over,
  };
}

function data(projections: Projection[]): ProjectionData {
  const by_rarity: Record<string, number> = {};
  for (const p of projections) by_rarity[p.rarity] = (by_rarity[p.rarity] ?? 0) + 1;
  return {
    projections,
    summary: {
      total: projections.length,
      held: projections.filter((p) => p.held).length,
      stale: projections.filter((p) => p.stale).length,
      by_rarity,
    },
    disclaimer: "Scenario grids — never forecasts.",
  };
}

describe("ProjectionTiles", () => {
  it("names the close it is priced at once the session is over", () => {
    render(<ProjectionTiles data={data([proj({ price_source: "close", price_basis: "close 2026-01-05" })])} />);
    fireEvent.focus(screen.getByRole("button", { name: /AAA — item level/ }));
    expect(screen.getByText("2026-01-05 close")).toBeInTheDocument();
  });

  it("renders a rarity-classed tile with ilvl and the 12mo band headline", () => {
    render(<ProjectionTiles data={data([proj({})])} />);
    expect(screen.getByText("AAA")).toBeInTheDocument();
    expect(screen.getByText("ilvl 8")).toBeInTheDocument();
    expect(screen.getByText("+8%")).toBeInTheDocument(); // 12mo mid, whole percents on the tile
    const tile = screen.getByRole("button", { name: /AAA — item level 8, rare/ });
    expect(tile.className).toContain("rarity-rare");
    // rarity chip row
    expect(screen.getByText("rare")).toBeInTheDocument();
  });

  it("mounts the item tooltip through the portal on hover, with anatomy + sketch tiers", () => {
    render(<ProjectionTiles data={data([proj({})])} />);
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
    fireEvent.mouseEnter(screen.getByRole("button", { name: /AAA/ }));
    const tip = screen.getByRole("tooltip");
    expect(tip.className).toContain("rarity-rare");
    expect(tip.parentElement).toBe(document.body); // the portal — never clipped by the widget
    expect(screen.getByText("Item Level 8")).toBeInTheDocument();
    expect(screen.getByText("Status: Watchlist")).toBeInTheDocument();
    expect(screen.getByText(/\+10–20% Earnings Growth/)).toBeInTheDocument();
    expect(screen.getByText("sketch")).toBeInTheDocument();
    expect(screen.getByText(/"non-GAAP annualized"/)).toBeInTheDocument(); // gold flavor line
    fireEvent.mouseLeave(screen.getByRole("button", { name: /AAA/ }));
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });

  it("held names read Status: Held with basis; stale params warn in the tooltip", () => {
    render(
      <ProjectionTiles
        data={data([
          proj({
            symbol: "HHH",
            held: true,
            basis: 80,
            basis_return_pct: 25.0,
            stale: true,
            rarity: "epic",
            item_level: 21,
          }),
        ])}
      />,
    );
    expect(screen.getByText("HELD")).toBeInTheDocument();
    fireEvent.mouseEnter(screen.getByRole("button", { name: /HHH/ }));
    expect(screen.getByText("Status: Held")).toBeInTheDocument();
    expect(screen.getByText(/\(\+25.0%\)/)).toBeInTheDocument();
    expect(screen.getByText(/Params stale — re-anchor/)).toBeInTheDocument();
  });

  it("marks values-screened names with the chip and the tooltip line", () => {
    render(
      <ProjectionTiles
        data={data([proj({ symbol: "SSS", screen_note: "VALUES-SCREENED OUT (test axis)" })])}
      />,
    );
    expect(screen.getByTitle("VALUES-SCREENED OUT (test axis)")).toBeInTheDocument(); // tile chip
    fireEvent.mouseEnter(screen.getByRole("button", { name: /SSS/ }));
    expect(screen.getByText(/⊘ VALUES-SCREENED OUT \(test axis\)/)).toBeInTheDocument();
  });

  it("opens the provenance artifact in DocPopup on click", async () => {
    render(<ProjectionTiles data={data([proj({})])} />);
    fireEvent.click(screen.getByRole("button", { name: /AAA/ }));
    await waitFor(() => expect(screen.getByText("The research artifact")).toBeInTheDocument());
  });

  it("splits in-play targets from screen-gated names into two panes", () => {
    render(
      <ProjectionTiles
        data={data([
          proj({ symbol: "LIVE1" }),
          proj({ symbol: "GATED1", screen_note: "VALUES-SCREENED OUT (test)" }),
        ])}
      />,
    );
    expect(screen.getByText(/^In-play targets/)).toBeInTheDocument();
    expect(screen.getByText(/Screen-gated/)).toBeInTheDocument();
    const panes = document.querySelectorAll(".projections-pane");
    expect(panes).toHaveLength(2);
    expect(panes[0].textContent).toContain("LIVE1");
    expect(panes[0].textContent).not.toContain("GATED1");
    expect(panes[1].textContent).toContain("GATED1");
  });

  it("renders the honest empty state and ships the disclaimer from the data", () => {
    const { rerender } = render(<ProjectionTiles data={data([])} />);
    expect(screen.getByText(/No projection params yet/)).toBeInTheDocument();
    rerender(<ProjectionTiles data={data([proj({})])} />);
    expect(screen.getByText("Scenario grids — never forecasts.")).toBeInTheDocument();
  });

  it("filters both panes by rarity chip; the active chip toggles back to All", () => {
    render(
      <ProjectionTiles
        data={data([
          proj({ symbol: "AAA", rarity: "epic", item_level: 15 }),
          proj({ symbol: "BBB", rarity: "rare", item_level: 6 }),
          proj({ symbol: "CCC", rarity: "epic", item_level: 12, screen_note: "VALUES-SCREENED OUT" }),
        ])}
      />,
    );
    // all three tiles render initially, and the All chip carries the total
    expect(screen.getByText("AAA")).toBeInTheDocument();
    expect(screen.getByText("BBB")).toBeInTheDocument();
    expect(screen.getByText("CCC")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^all 3$/i })).toHaveAttribute("aria-pressed", "true");

    // click the epic chip: rare tile disappears, BOTH panes keep their epic members
    fireEvent.click(screen.getByRole("button", { name: /^epic 2$/i }));
    expect(screen.getByText("AAA")).toBeInTheDocument();
    expect(screen.getByText("CCC")).toBeInTheDocument(); // screen-gated pane still filters correctly
    expect(screen.queryByText("BBB")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^epic 2$/i })).toHaveAttribute("aria-pressed", "true");

    // clicking the ACTIVE chip toggles back to All
    fireEvent.click(screen.getByRole("button", { name: /^epic 2$/i }));
    expect(screen.getByText("BBB")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^all 3$/i })).toHaveAttribute("aria-pressed", "true");
  });

  it("restores the full set via the All chip after filtering", () => {
    render(
      <ProjectionTiles
        data={data([
          proj({ symbol: "AAA", rarity: "legendary", item_level: 40 }),
          proj({ symbol: "BBB", rarity: "poor", item_level: -2 }),
        ])}
      />,
    );
    fireEvent.click(screen.getByRole("button", { name: /^legendary 1$/i }));
    expect(screen.queryByText("BBB")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /^all 2$/i }));
    expect(screen.getByText("AAA")).toBeInTheDocument();
    expect(screen.getByText("BBB")).toBeInTheDocument();
  });

  it("two-tap on coarse pointers: first tap shows the item card, second opens the doc", async () => {
    // jsdom ships no matchMedia — stub a coarse-pointer environment (a phone/tablet).
    vi.stubGlobal("matchMedia", (q: string) => ({
      matches: q === "(pointer: coarse)",
      addEventListener: () => {},
      removeEventListener: () => {},
    }));
    try {
      render(<ProjectionTiles data={data([proj({ symbol: "AAA" })])} />);
      const tile = screen.getByRole("button", { name: /AAA — item level/i });
      fireEvent.click(tile); // tap 1: arms + shows the item card, does NOT open the doc
      expect(screen.getByRole("tooltip")).toBeInTheDocument();
      expect(document.querySelector(".doc-popup-backdrop")).toBeNull();
      fireEvent.click(tile); // tap 2 on the armed tile: opens the research doc
      await waitFor(() => expect(document.querySelector(".doc-popup-backdrop")).not.toBeNull());
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("splits into Held / In-play / Screen-gated panes in scan order", () => {
    render(
      <ProjectionTiles
        data={data([
          proj({ symbol: "HHH", rarity: "epic", held: true }),
          proj({ symbol: "III", rarity: "rare", held: false }),
          proj({ symbol: "JJJ", rarity: "rare", held: false, screen_note: "VALUES-SCREENED OUT" }),
        ])}
      />,
    );
    const titles = screen.getAllByRole("heading", { level: 4 }).map((h) => h.textContent);
    expect(titles[0]).toMatch(/^Held positions/);
    expect(titles[1]).toMatch(/^In-play targets/);
    expect(titles[2]).toMatch(/^Screen-gated/);
    // membership: held name only in pane 1's grid, etc. (verify by pane DOM containment)
    const panes = document.querySelectorAll(".projections-pane");
    expect(panes[0].textContent).toContain("HHH");
    expect(panes[0].textContent).not.toContain("III");
    expect(panes[1].textContent).toContain("III");
    expect(panes[1].textContent).not.toContain("JJJ");
    expect(panes[2].textContent).toContain("JJJ");
  });

  // The no-scrollbar bug: the widget container is overflow:hidden at a definite
  // height, so the tri-pane MUST sit inside one scroll container (.projections-body) with the
  // chip row and disclaimer OUTSIDE it (they stay fixed; only the panes scroll). At ~30-70 bank
  // entries nothing overflowed and the missing scroller was invisible; at 133 the last two panes
  // were unreachable. jsdom can't measure overflow, so this pins the STRUCTURE the CSS relies on.
  it("wraps every pane in the single scroll body, with chips and disclaimer outside it", () => {
    render(
      <ProjectionTiles
        data={{
          ...data([
            proj({ symbol: "HHH", held: true }),
            proj({ symbol: "III" }),
            proj({ symbol: "JJJ", screen_note: "VALUES-SCREENED OUT" }),
          ]),
          disclaimer: "an extra lens, never sole reasoning",
        }}
      />,
    );
    const body = document.querySelector(".projections-body");
    expect(body).not.toBeNull();
    const panes = document.querySelectorAll(".projections-pane");
    expect(panes.length).toBe(3);
    for (const pane of panes) expect(body!.contains(pane)).toBe(true);
    expect(body!.contains(document.querySelector(".projections-chips")!)).toBe(false);
    expect(body!.contains(document.querySelector(".projections-disclaimer")!)).toBe(false);
  });
});

describe("ProjectionTiles — entries overtaken by a print", () => {
  const filing = { form: "8-K", filed: "2026-02-03", accession: "0000000000-26-000001", basis: "8-K item 2.02" };
  const data: ProjectionData = {
    projections: [
      proj({ symbol: "OLD", rarity: "legendary", item_level: 40, overtaken: true, overtaken_by: filing }),
      proj({ symbol: "NEW", rarity: "legendary", item_level: 30, overtaken: false }),
      proj({ symbol: "UNK", rarity: "rare", overtaken: null, print_check: "unchecked",
             overtaken_unchecked: "no SEC filer id for this symbol" }),
      proj({ symbol: "PEND", rarity: "rare", overtaken: null, print_check: "pending",
             overtaken_unchecked: "not looked up yet" }),
    ],
  };

  it("shows pre-print in place of the item level and takes the tile out of its rarity", () => {
    render(<ProjectionTiles data={data} />);
    const old = screen.getByRole("button", { name: /OLD — pre-print, the company reported 2026-02-03/ });
    expect(old).toHaveClass("rarity-preprint", "overtaken");
    expect(old).not.toHaveClass("rarity-legendary");
    expect(old).toHaveTextContent("pre-print");
    expect(old).not.toHaveTextContent("ilvl 40");
  });

  it("counts an overtaken tile under pre-print, not under its rarity", () => {
    render(<ProjectionTiles data={data} />);
    expect(screen.getByRole("button", { name: "legendary 1" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "pre-print 1" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "legendary 1" }));
    expect(screen.queryByRole("button", { name: /^OLD/ })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^NEW/ })).toBeInTheDocument();
  });

  it("orders fresh tiles before overtaken ones in a pane", () => {
    render(<ProjectionTiles data={data} />);
    const names = screen.getAllByRole("button", { name: /click to open/ }).map((b) => b.textContent ?? "");
    expect(names.findIndex((n) => n.startsWith("NEW"))).toBeLessThan(names.findIndex((n) => n.startsWith("OLD")));
  });

  it("labels an entry that could not be checked, with the reason", () => {
    render(<ProjectionTiles data={data} />);
    const chip = screen.getByText("unchecked");
    expect(chip).toHaveAttribute("title", "no SEC filer id for this symbol");
  });

  it("keeps the chip off an entry that has only not been looked up yet; its item card says so", () => {
    render(<ProjectionTiles data={data} />);
    expect(screen.getAllByText("unchecked")).toHaveLength(1);
    fireEvent.mouseEnter(screen.getByRole("button", { name: /^PEND/ }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("Print check: not looked up yet");
  });

  it("names the filing in the item card", () => {
    render(<ProjectionTiles data={data} />);
    fireEvent.mouseEnter(screen.getByRole("button", { name: /^OLD/ }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("Pre-print — 8-K filed 2026-02-03");
    expect(screen.getByRole("tooltip")).not.toHaveTextContent("Item Level");
  });
});

describe("ProjectionTiles — computed range and splits", () => {
  it("shows the 52-week closes and where the band came from in the item card", () => {
    const data: ProjectionData = {
      projections: [proj({
        symbol: "RNG", band_source: "bars",
        range_52w: { low: 80, low_date: "2026-01-20", high: 130.5, high_date: "2026-01-16" },
      })],
    };
    render(<ProjectionTiles data={data} />);
    fireEvent.mouseEnter(screen.getByRole("button", { name: /^RNG/ }));
    const tip = screen.getByRole("tooltip");
    expect(tip).toHaveTextContent("52-week closes $80 (2026-01-20) to $130.5 (2026-01-16)");
    expect(tip).toHaveTextContent("(from its 52-week closes)");
  });

  it("marks an entry written before a split", () => {
    const data: ProjectionData = {
      projections: [
        proj({ symbol: "SPL", split_since: [{ ex_date: "2026-09-03", ratio: 2 }] }),
        proj({ symbol: "FINE", split_since: [] }),
      ],
    };
    render(<ProjectionTiles data={data} />);
    expect(screen.getAllByText("split")).toHaveLength(1);
    fireEvent.mouseEnter(screen.getByRole("button", { name: /^SPL/ }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("Split 2-for-1 on 2026-09-03");
  });

  const ruling = (kind: "declined" | "no-new-money" | "waiting") =>
    ({ kind, date: "2026-01-04", quote: "not for me", source: "notes/rulings.md" });
  const paneOf = (sym: string) =>
    screen.getByText(sym, { selector: ".projection-sym" }).closest("section")!.querySelector("h4")!.textContent;

  it("moves a declined name to its own group and out of the rarity counts; the other rulings only add a chip", () => {
    render(<ProjectionTiles data={data([
      proj({ symbol: "DDD", ruling: ruling("declined") }), proj({ symbol: "WWW", ruling: ruling("waiting") }),
      proj({ symbol: "HHH", held: true, ruling: ruling("no-new-money") }), proj({ symbol: "PPP" }),
    ])} />);
    expect(paneOf("DDD")).toBe("Declined");
    expect(paneOf("WWW")).toBe(paneOf("PPP"));
    expect(paneOf("HHH")).toBe("Held positions");
    expect(screen.getByRole("button", { name: "rare 3" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "declined 1" })).toBeInTheDocument();
    expect(screen.getByText("Waiting")).toBeInTheDocument();
    expect(screen.getByText("No new money")).toBeInTheDocument();
    fireEvent.focus(screen.getByRole("button", { name: /^DDD/ }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("Declined 2026-01-04: “not for me”rulings.md");
  });

  it("leaves a screened name in the screened group whatever the ruling", () => {
    render(<ProjectionTiles data={data([proj({ screen_note: "out", ruling: ruling("declined") })])} />);
    expect(paneOf("AAA")).toMatch(/^Screen-gated/);
  });

  it("groups by sector, drops nobody, and filters inside the groups", () => {
    render(<ProjectionTiles data={data([
      proj({ symbol: "UUU", sector: "Utilities" }), proj({ symbol: "NNN" }),
      proj({ symbol: "EEE", sector: "Energy", rarity: "epic" }), proj({ symbol: "FFF", sector: "Energy" }),
    ])} />);
    fireEvent.click(screen.getByRole("button", { name: "Group by sector" }));
    const panes = () => screen.getAllByRole("heading", { level: 4 }).map((h) => h.textContent);
    expect(panes()).toEqual(["Energy · 2", "Utilities · 1", "No sector yet · 1"]);
    fireEvent.click(screen.getByRole("button", { name: "epic 1" }));
    expect(panes()).toEqual(["Energy · 1"]);
    fireEvent.click(screen.getByRole("button", { name: "all 4" }));
    fireEvent.click(screen.getByRole("button", { name: "Group by sector" }));
    expect(panes()).toHaveLength(1);
  });

  it("tags a defensive name and leaves its color and level alone", () => {
    render(<ProjectionTiles data={data([proj({ defensive: true })])} />);
    expect(screen.getByText("defensive")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /^AAA/ })).toHaveClass("rarity-rare");
  });
});
