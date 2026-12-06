// DefensiveBoard — the defensive view: the rules line, pass and fail marks, the screened-out group,
// client-side re-sorting with blanks last, the rule controls handing back widget parameters, and
// the name card (the roster entry's words first, the registry's label only without tags).

import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import DefensiveBoard, { GRADE_TEXT, type DefensiveData, type DefensiveRow } from "./DefensiveBoard";
import type { WidgetParam } from "./types";

vi.mock("./api", async (importOriginal) => {
  const mod = await importOriginal<Record<string, unknown>>();
  return { ...mod, readDoc: vi.fn().mockResolvedValue("# The research note\n\nbody") };
});
vi.mock("./nav", () => ({
  useNav: () => ({ navigate: vi.fn() }),
}));

function row(symbol: string, over: Partial<DefensiveRow> = {}): DefensiveRow {
  return {
    symbol, available: true, data_note: "", screened_out: false, passes: true,
    tests_passed: 2, tests_total: 2, grade: "strong",
    tests: {
      ai: { avg_pct: 1.2, days: 3, pass: true },
      rates: { avg_pct: 0.1, days: 2, pass: true },
    },
    corr: -0.4, vol_pct: 21, from_high_pct: -2.8, held_weight_pct: null,
    bank: { low_12mo_pct: -5, mid_12mo_pct: 6, fwd_multiple: 20, overtaken: false, screen_note: null },
    ...over,
  };
}

// synthetic names in the engine's order (the low corner, best first), the gated one last
const data: DefensiveData = {
  window: { sessions: 251, start: "2026-01-02", end: "2026-12-31" },
  rules: [
    { key: "ai", label: "AI days", symbol: "CHIP", pct: -4, rule: "CHIP -4% or worse", test: true, days: 3 },
    { key: "rates", label: "Rate days", symbol: "BOND", pct: -1, rule: "BOND -1% or worse", test: true, days: 2 },
  ],
  pass_line: 0,
  corr_to: "CHIP",
  rows: [
    row("AAA", { held_weight_pct: 6.2, bank: { low_12mo_pct: -0.4, mid_12mo_pct: 9, fwd_multiple: 19, overtaken: true, screen_note: null } }),
    row("BBB", { passes: false, tests_passed: 1, grade: "mixed", vol_pct: 30, tests: { ai: { avg_pct: 0.8, days: 3, pass: true }, rates: { avg_pct: -0.97, days: 2, pass: false } } }),
    row("CCC", { vol_pct: 18, bank: null, passes: false, tests_passed: 0, grade: "weak" }),
    row("NNN", { available: false, data_note: "no bars on the exchange feed", passes: null, tests: {},
                 tests_passed: null, tests_total: null, grade: null,
                 corr: null, vol_pct: null, from_high_pct: null, bank: null }),
    row("ZZZ", { screened_out: true, bank: { low_12mo_pct: -12, mid_12mo_pct: 7, fwd_multiple: 12, overtaken: false, screen_note: "SCREENED OUT — a ruling" } }),
  ],
  sleeve: { held_weight_pct: 21.5, passing_weight_pct: 6.2, target_pct: 20, passing: ["AAA"],
            weight_by_grade: { strong: 6.2, mixed: 9.4, weak: 5.9 } },
  notes: ["Close-to-close price returns; dividends are not added back."],
};

const names = () => screen.getAllByRole("rowheader").map((th) => th.textContent?.replace(/HELD|⊘/g, "") ?? "");

describe("DefensiveBoard", () => {
  it("states the rules, the day counts and the sleeve line", () => {
    render(<DefensiveBoard data={data} />);
    expect(screen.getByText("CHIP -4% or worse · 3 days", { exact: false })).toBeInTheDocument();
    expect(screen.getByText("251 sessions · 2026-01-02 → 2026-12-31")).toBeInTheDocument();
    const sleeve = screen.getByText(/passes every test/).closest("p")!;
    expect(sleeve).toHaveTextContent(
      "Defensive sleeve 21.5% held against a target of 20% · 6.2% passes every test (AAA) · 9.4% fails one · 5.9% fails two or more");
  });

  it("marks pass and fail per test and overall", () => {
    render(<DefensiveBoard data={data} />);
    const bbb = screen.getByRole("rowheader", { name: "BBB" }).closest("tr")!;
    expect(within(bbb).getByText("1/2")).toHaveClass("defensive-score");
    expect(within(bbb).getByText("✗")).toBeInTheDocument();
    expect(within(bbb).getByText("-0.97", { exact: false })).toHaveClass("neg");
    const aaa = screen.getByRole("rowheader", { name: /AAA/ }).closest("tr")!;
    expect(within(aaa).getByText("2/2")).toHaveAttribute("title", "Passed every test");
    expect(within(aaa).getByText("HELD")).toBeInTheDocument();
    expect(within(aaa).getByText("pre-print")).toBeInTheDocument();
  });

  it("keeps a screened-out name in its own group and a name with no bars with its reason", () => {
    render(<DefensiveBoard data={data} />);
    expect(screen.getByText(/Screened out — shown for the record/)).toBeInTheDocument();
    expect(names()).toEqual(["AAA", "BBB", "CCC", "NNN", "ZZZ"]);
    const zzz = screen.getByRole("rowheader", { name: /ZZZ/ }).closest("tr")!;
    expect(zzz).toHaveClass("screened");
    expect(within(zzz).getByText("⊘")).toBeInTheDocument(); // the reason is on the name card
    expect(screen.getByText("no bars on the exchange feed")).toBeInTheDocument();
  });

  it("re-sorts by a column, best first, blanks last, and back to the engine's order", () => {
    render(<DefensiveBoard data={data} />);
    fireEvent.click(screen.getByRole("button", { name: "Vol" }));
    expect(names()).toEqual(["CCC", "AAA", "BBB", "NNN", "ZZZ"]); // lowest volatility first
    fireEvent.click(screen.getByRole("button", { name: /Vol/ }));
    expect(names()).toEqual(["BBB", "AAA", "CCC", "NNN", "ZZZ"]); // flipped; no-bars still last
    fireEvent.click(screen.getByRole("button", { name: "12mo low" }));
    expect(names()).toEqual(["AAA", "BBB", "CCC", "NNN", "ZZZ"]); // CCC has no bank entry: last of the ranked
    fireEvent.click(screen.getByRole("button", { name: "Name" }));
    expect(names()).toEqual(["AAA", "BBB", "CCC", "NNN", "ZZZ"]);
  });

  it("colors each row by the engine's grade and can sort by tests passed", () => {
    render(<DefensiveBoard data={data} />);
    const tr = (name: RegExp) => screen.getByRole("rowheader", { name }).closest("tr")!;
    expect(tr(/AAA/)).toHaveClass("grade-strong");
    expect(tr(/BBB/)).toHaveClass("grade-mixed");
    expect(tr(/CCC/)).toHaveClass("grade-weak");
    expect(tr(/NNN/).className).not.toMatch(/grade-/);
    expect(tr(/ZZZ/)).toHaveClass("grade-strong", "screened");
    // every grade the engine can emit has its text here (harness.finance.defensive.GRADES)
    expect(Object.keys(GRADE_TEXT).sort()).toEqual(["mixed", "strong", "weak"]);
    fireEvent.click(screen.getByRole("button", { name: "Tests" }));
    fireEvent.click(screen.getByRole("button", { name: /Tests/ }));
    expect(names()).toEqual(["CCC", "BBB", "AAA", "NNN", "ZZZ"]); // flipped: fewest passed first
  });

  it("says why when the view is unavailable", () => {
    render(<DefensiveBoard data={{ available: false, reason: "no defensive roster configured", hint: "add one", rows: [], rules: [] }} />);
    expect(screen.getByText(/no defensive roster configured/)).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  const declared: Record<string, WidgetParam> = {
    ai_symbol: { type: "ticker", default: "CHIP" },
    ai_pct: { type: "number", default: -4, min: -30, max: 0 },
    rates_symbol: { type: "ticker", default: "BOND" },
    rates_pct: { type: "number", default: -1, min: -30, max: 0 },
    sessions: { type: "int", default: 251, min: 20, max: 1260 },
    pass_line: { type: "number", default: 0, min: -10, max: 10 },
  };

  it("shows each rule's controls at the declared defaults and sends back only what changed", () => {
    const onParams = vi.fn();
    render(<DefensiveBoard data={data} params={declared} values={{}} onParams={onParams} />);
    expect(screen.getByLabelText("AI days symbol")).toHaveValue("CHIP");
    expect(screen.getByLabelText("AI days threshold %")).toHaveValue("-4");
    expect(screen.getByLabelText("Sessions")).toHaveValue("251");
    expect(screen.getByRole("button", { name: "Apply" })).toBeDisabled();
    fireEvent.change(screen.getByLabelText("AI days symbol"), { target: { value: "smh" } });
    fireEvent.change(screen.getByLabelText("Rate days threshold %"), { target: { value: "-1.5" } });
    fireEvent.click(screen.getByRole("button", { name: "Apply" }));
    expect(onParams).toHaveBeenCalledWith({ ai_symbol: "SMH", rates_pct: -1.5 });
  });

  it("resets to the widget's defaults", () => {
    const onParams = vi.fn();
    render(<DefensiveBoard data={data} params={declared} values={{ ai_pct: -6 }} onParams={onParams} />);
    expect(screen.getByLabelText("AI days threshold %")).toHaveValue("-6");
    fireEvent.click(screen.getByRole("button", { name: "Defaults" }));
    expect(onParams).toHaveBeenCalledWith(null);
  });

  it("shows no controls when the widget declares no parameters", () => {
    render(<DefensiveBoard data={data} />);
    expect(screen.queryByRole("button", { name: "Apply" })).not.toBeInTheDocument();
  });

  const withProfiles: DefensiveData = {
    ...data,
    rows: [
      row("AAA", {
        held_weight_pct: 6.2,
        profile: { name: "Alpha Works", about: "Makes the fictional widgets.", tags: ["Industrials", "Machinery"], industry: "" },
        bank: { low_12mo_pct: -0.4, mid_12mo_pct: 9, fwd_multiple: 19, as_of: "2026-06-01", overtaken: true,
                screen_note: null, provenance: "finance/research/positions/AAA/note.md" },
      }),
      row("BBB", {
        passes: false, tests_passed: 1, grade: "mixed", bank: null,
        tests: { ai: { avg_pct: 0.8, days: 3, pass: true }, rates: { avg_pct: -0.97, days: 2, pass: false } },
        profile: { name: "Bravo Corp", about: "", tags: [], industry: "Industrial Machinery" },
      }),
      row("NNN", { available: false, data_note: "no bars on the exchange feed", passes: null, tests: {},
                   tests_passed: null, tests_total: null, grade: null, bank: null }),
      row("ZZZ", { screened_out: true, bank: { low_12mo_pct: -12, mid_12mo_pct: 7, fwd_multiple: 12,
                                               overtaken: false, screen_note: "SCREENED OUT — a ruling" } }),
    ],
  };

  it("shows a card beside a hovered name: the company, the entry's words, the tests in words, the bank", () => {
    render(<DefensiveBoard data={withProfiles} />);
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
    fireEvent.mouseEnter(screen.getByRole("rowheader", { name: /AAA/ }));
    const tip = screen.getByRole("tooltip");
    expect(tip).toHaveClass("grade-strong");
    expect(tip.parentElement).toBe(document.body); // a portal: the table's scroll box cannot clip it
    expect(tip).toHaveTextContent("Alpha Works");
    expect(tip).toHaveTextContent("Makes the fictional widgets.");
    expect(within(tip).getByText("Industrials")).toBeInTheDocument();
    expect(tip).toHaveTextContent("Passed every test (2/2)");
    expect(tip).toHaveTextContent("Held · 6.2%");
    const lines = within(tip).getAllByRole("row").map((tr) => tr.textContent);
    expect(lines[1]).toBe("AI days3+1.20%pass");
    expect(tip).toHaveTextContent("Correlation to CHIP -0.40 · volatility 21% · 2.8% off the high");
    expect(tip).toHaveTextContent("12-month model: low -0.4% · mid +9.0% · 19x forward");
    expect(tip).toHaveTextContent("The bank entry predates the company's latest report");
    expect(tip).toHaveTextContent("note.md · as of 2026-06-01");
    fireEvent.mouseLeave(screen.getByRole("rowheader", { name: /AAA/ }));
    expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
  });

  it("falls back to the registry's industry label, and says so when a name has no bank entry", () => {
    render(<DefensiveBoard data={withProfiles} />);
    fireEvent.mouseEnter(screen.getByRole("rowheader", { name: /BBB/ }));
    const tip = screen.getByRole("tooltip");
    expect(tip).toHaveClass("grade-mixed");
    expect(tip).toHaveTextContent("Industrial Machinery");
    expect(tip).toHaveTextContent("Failed one test (1/2)");
    expect(tip).toHaveTextContent("Not held");
    expect(within(tip).getByText("fail")).toHaveClass("neg");
    expect(tip).toHaveTextContent("No bank entry: scored from prices only");
  });

  it("gives the screen reason on a screened-out name and the data reason on one with no bars", () => {
    render(<DefensiveBoard data={withProfiles} />);
    fireEvent.mouseEnter(screen.getByRole("rowheader", { name: /ZZZ/ }));
    expect(screen.getByRole("tooltip")).toHaveTextContent("⊘ SCREENED OUT — a ruling");
    fireEvent.mouseEnter(screen.getByRole("rowheader", { name: /NNN/ }));
    const tip = screen.getByRole("tooltip");
    expect(tip).toHaveTextContent("Not graded");
    expect(tip).toHaveTextContent("no bars on the exchange feed");
  });

  it("opens the research note on a click, and does nothing for a name with none", async () => {
    render(<DefensiveBoard data={withProfiles} />);
    fireEvent.click(screen.getByRole("button", { name: /^BBB/ }));
    expect(document.querySelector(".doc-popup-backdrop")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "AAA, Alpha Works, open the research note" }));
    await waitFor(() => expect(screen.getByText("The research note")).toBeInTheDocument());
  });

  it("on touch the first tap shows the card and the second opens the note", async () => {
    vi.stubGlobal("matchMedia", (q: string) => ({
      matches: q === "(pointer: coarse)", addEventListener: () => {}, removeEventListener: () => {},
    }));
    try {
      render(<DefensiveBoard data={withProfiles} />);
      const name = screen.getByRole("button", { name: /^AAA/ });
      fireEvent.click(name);
      expect(screen.getByRole("tooltip")).toBeInTheDocument();
      expect(document.querySelector(".doc-popup-backdrop")).toBeNull();
      fireEvent.click(name);
      await waitFor(() => expect(document.querySelector(".doc-popup-backdrop")).not.toBeNull());
      expect(screen.queryByRole("tooltip")).not.toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
