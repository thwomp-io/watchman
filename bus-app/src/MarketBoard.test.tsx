import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PairCards, QuoteTiles, SectorBars, quoteTiles, zeroScale } from "./MarketBoard";
import type { MarketOverview, MarketPair, MarketQuote } from "./generated/contracts";

const row = (symbol: string, group: string, pct: number | null, label = `${symbol} label`): MarketQuote => ({
  symbol, label, group, available: pct != null, price: 100, prev_close: 99, day_change: 1, day_change_pct: pct, note: "", trend: null,
});
const pair = (over: Partial<MarketPair> = {}): MarketPair => ({
  key: "breadth", title: "Cap-weighted vs equal-weight", a_label: "S&P 500", a_pct: -1.5, b_label: "Equal-wt", b_pct: -0.07,
  gap_pct: -1.43, sentence: "the average stock beat the index by", ...over,
});
const overview = (over: Partial<MarketOverview> = {}): MarketOverview => ({
  indices: [], semis: [row("SMH", "semis", -6.05)],
  sectors: [row("XLV", "sectors", 1.57, "Health care"), row("XLK", "sectors", -3.76, "Technology"), row("XLE", "sectors", 0.13, "Energy")],
  megacap: [row("AAPL", "megacap", -0.28), row("NVDA", "megacap", -7.81), row("META", "megacap", null)],
  credit: [row("HYG", "credit", 0.03), row("IEF", "credit", 0.54)], rates: [row("SHY", "rates", 0.17), row("IEF", "rates", 0.54)],
  leaders: [], laggards: [], pairs: [pair()],
  breadth: { sectors_advancing: 5, sectors_declining: 6, spy_pct: -1.5 } as MarketOverview["breadth"],
  as_of: null, price_basis: "close 2026-12-04", notes: [], ...over,
});

describe("zeroScale", () => {
  it("fits the largest loss and the largest gain on one line", () => {
    const { zero, per } = zeroScale([-3, 1]);
    expect(zero).toBe(75);
    expect(per).toBe(25);
  });
  it("keeps the zero line off the edge on a one-sided day", () => {
    expect(zeroScale([-2, -1]).zero).toBe(92);
    expect(zeroScale([2, 1]).zero).toBe(8);
  });
  it("does not stretch a day of hundredths to the full track", () => {
    // +0.03 against a 0.5 floor is 6% of the gain side, not all of it
    const { zero, per } = zeroScale([0.03, 0.02], 0.5);
    expect(0.03 * per).toBeCloseTo((100 - zero) * 0.06, 5);
  });
  it("has no scale when nothing moved or nothing is quoted", () => {
    expect(zeroScale([0, null, undefined])).toEqual({ zero: 50, per: 0 });
  });
});

describe("PairCards", () => {
  it("prints both legs, the verb's sentence and the size of the gap", () => {
    render(<PairCards data={overview()} />);
    expect(screen.getByText("−1.50%")).toBeInTheDocument();
    expect(screen.getByText("−0.07%")).toBeInTheDocument();
    expect(screen.getByText("the average stock beat the index by")).toBeInTheDocument();
    expect(screen.getByText("1.43 pts")).toBeInTheDocument();
    expect(screen.getByText("close 2026-12-04 · sectors up 5 · down 6")).toBeInTheDocument();
  });
  it("says a leg is missing and prints no gap", () => {
    render(<PairCards data={overview({ pairs: [pair({ a_pct: null, gap_pct: null, sentence: "" })] })} />);
    expect(screen.getByText("a leg has no quote in this read")).toBeInTheDocument();
    expect(screen.queryByText(/pts$/)).toBeNull();
  });
  it("prints no size for two legs that moved together", () => {
    render(<PairCards data={overview({ pairs: [pair({ b_pct: -1.5, gap_pct: 0, sentence: "the index and the average stock moved together" })] })} />);
    expect(screen.getByText("the index and the average stock moved together")).toBeInTheDocument();
    expect(screen.queryByText(/pts$/)).toBeNull();
  });
  it("has an empty state", () => {
    render(<PairCards data={overview({ pairs: [] })} />);
    expect(screen.getByText("No comparisons in this read.")).toBeInTheDocument();
  });
});

describe("SectorBars", () => {
  it("ranks the sectors weakest first and labels the index line", () => {
    const { container } = render(<SectorBars data={overview()} />);
    const syms = [...container.querySelectorAll(".sector-bar-row[data-symbol]")].map((e) => e.getAttribute("data-symbol"));
    expect(syms).toEqual(["XLK", "XLE", "XLV"]);
    expect(screen.getByText("S&P −1.50%")).toBeInTheDocument();
    // the index line sits left of zero on a down day, the same place in every row
    const lines = [...container.querySelectorAll<HTMLElement>(".sector-bar-row[data-symbol] s")].map((e) => e.style.left);
    expect(new Set(lines).size).toBe(1);
    expect(parseFloat(lines[0])).toBeLessThan(parseFloat(container.querySelector<HTMLElement>(".sector-bar-row[data-symbol] u")!.style.left));
  });
  it("draws no index line when the index has no quote", () => {
    const { container } = render(<SectorBars data={overview({ breadth: {} as MarketOverview["breadth"] })} />);
    expect(container.querySelector(".sector-bar-row s")).toBeNull();
  });
});

describe("QuoteTiles", () => {
  it("shows each symbol once and drops a row with no quote", () => {
    expect(quoteTiles(overview(), ["semis", "credit", "rates"], false).map((q) => q.symbol)).toEqual(["SMH", "HYG", "IEF", "SHY"]);
    expect(quoteTiles(overview(), ["megacap"], true).map((q) => q.symbol)).toEqual(["NVDA", "AAPL"]);
  });
  it("prints the price on a full tile and the label on a compact one", () => {
    const { rerender, container } = render(<QuoteTiles data={overview()} groups={["megacap"]} />);
    expect(container.querySelector('[data-symbol="NVDA"] span')?.textContent).toBe("100.00");
    rerender(<QuoteTiles data={overview()} groups={["credit"]} compact />);
    expect(container.querySelector('[data-symbol="HYG"] span')?.textContent).toBe("HYG label");
  });
  it("colors with backgroundColor so a class's pattern survives", () => {
    const { container } = render(<QuoteTiles data={overview()} groups={["megacap"]} />);
    const tile = container.querySelector<HTMLElement>('[data-symbol="NVDA"]')!;
    expect(tile.style.backgroundColor).not.toBe("");
    expect(tile.className).toContain("strong");
  });
});
