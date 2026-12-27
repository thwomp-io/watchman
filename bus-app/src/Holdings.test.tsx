import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { HeldPosition, HoldingsView } from "./generated/contracts";
import Holdings from "./Holdings";

vi.mock("./nav", () => ({ useNav: () => ({ navigate: vi.fn() }) }));

const held = (over: Partial<HeldPosition>): HeldPosition => ({
  symbol: "AAA", name: "Acme", lane: "build", value: 20000, money_pct: 20, risk_pct: 31, beta: 1.5, stand_in: "",
  shares: 100, avg_cost: 150, gain_pct: 33, day_pct: -6.2, day_estimated: false, added: 5000, job: "Makes anvils",
  quote: "I would buy it again", quote_date: "2026-01-05", source: "notes/a.md#2", revisit_if: null, revisit_words: null,
  what_changed: null, discussed: true, appraisal: null, appraisal_missing: "no entry", ...over,
});
const view = (over: Partial<HoldingsView> = {}): HoldingsView => ({
  today: "2026-01-06", decisions_as_of: "2026-01-05", since: "2025-09-01", account: "main", account_value: 100000, cash: 5000,
  day_usd: -900, day_pct: -0.9, price_basis: "live",
  lanes: [["build", "Build"], ["hold", "Hold"], ["decide", "To decide"], ["leaving", "Leaving"]].map(([id, label]) =>
    ({ id, label, value: 20000, pct: 20, count: 1 })) as HoldingsView["lanes"],
  positions: [held({}), held({ symbol: "BBB", name: "Bolt", lane: "leaving", value: 900, money_pct: 0.9, risk_pct: null, added: null,
                              discussed: false, quote: null, revisit_if: "Its report" })],
  fall: { market: "S&P 500", market_pct: -30, account_pct: -44, limit_pct: -50 }, risk_from: "", risk_to: "",
  moves: [{ sells: ["BBB"], buys: ["AAA"], usd: 900, state: "ticket", ref: null }],
  checks: [{ date: "2026-01-28", confirmed: false, label: "Acme report", symbols: ["AAA"] }],
  risk_error: "", added_note: "", warnings: [], notes: [], ...over,
});
const card = (symbol: string) => document.querySelector<HTMLElement>(`.hv-card[data-symbol=${symbol}]`)!;

describe("Holdings", () => {
  it("shows the reader's words, and says what nobody has written", () => {
    render(<Holdings data={view()} />);
    expect(within(card("AAA")).getByText("I would buy it again")).toBeInTheDocument();
    expect(within(card("AAA")).getByText("Not written yet")).toBeInTheDocument();
    expect(within(card("BBB")).getByText("Waiting on")).toBeInTheDocument();
  });
  it("says a position without a decision was not discussed", () => {
    render(<Holdings data={view({ positions: [held({ lane: "decide", discussed: false, quote: null })] })} />);
    expect(screen.getByText("Not discussed yet")).toBeInTheDocument();
  });
  it("a click opens the details and marks the position in the other panels; a second click lets go", () => {
    render(<Holdings data={view()} />);
    const face = within(card("BBB")).getByRole("button");
    expect(screen.queryByText("Entry appraisal")).toBeNull();
    fireEvent.click(face);
    expect(screen.getByText("Entry appraisal")).toBeInTheDocument();
    expect(document.querySelector(".hv-risk-row[data-symbol=AAA]")).toHaveClass("hv-dim");
    expect(document.querySelector(".hv-move")).not.toHaveClass("hv-dim");
    fireEvent.click(face);
    expect(document.querySelector(".hv-dim")).toBeNull();
  });
  it("a part that failed says so and the rest still draws", () => {
    render(<Holdings data={view({ risk_error: "no price history", fall: { market: "S&P 500", market_pct: -30, account_pct: null, limit_pct: -50 },
                                  warnings: ["positions: CCC could not be read (decision: bad)."] })} />);
    expect(screen.getByText(/no price history/)).toBeInTheDocument();
    expect(screen.getByText(/No estimate/)).toBeInTheDocument();
    expect(screen.getByText(/CCC could not be read/)).toBeInTheDocument();
    expect(card("AAA")).toBeInTheDocument();
  });
});
