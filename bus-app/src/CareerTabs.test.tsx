// The Career tabs besides Openings and Pay (their own files): Campaign, and the Pool's link to Openings.
// Synthetic fixtures only.

import { fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import CampaignBoard, { countdown } from "./CampaignBoard";
import { orderDashboards } from "./Dash";
import PoolTiles, { type PoolData, type PoolRow } from "./PoolTiles";
import type { CampaignReport } from "./generated/contracts";
import { resetSelections } from "./selection";
import type { Dashboard } from "./types";

const navigate = vi.fn();
vi.mock("./nav", () => ({ useNav: () => ({ navigate }) }));
vi.mock("./api", async (importOriginal) => {
  const mod = await importOriginal<Record<string, unknown>>();
  return { ...mod, readDoc: vi.fn().mockResolvedValue("# note") };
});

beforeEach(() => { navigate.mockClear(); resetSelections(); });

const CAMPAIGN: CampaignReport = {
  as_of: "2030-03-01", stale_days: 21,
  in_flight: [
    { company: "Northwind Labs", role: "Senior Data Engineer", stage: "screening", next_step: "Intro call Mon 3/4",
      next_date: "2030-03-04", next_time: "14:00", last_touch: "2030-02-21", days_since: 8, channel: "gmail",
      screen_line: "clear", ref: "role-hunt/inbound/northwind.md", url: "", location: "", comp_signal: "",
      drift: false, stale: false },
    { company: "Drifter Systems", role: "Staff SRE", stage: "inbound", next_step: "", next_date: null,
      next_time: "", last_touch: "2030-02-25", days_since: 4, channel: "linkedin", screen_line: "gray: labor",
      ref: "role-hunt/inbound/drifter.md", url: "", location: "", comp_signal: "", drift: true, stale: false },
    { company: "Old Lead Inc", role: "Principal SRE", stage: "inbound", next_step: "decide", next_date: null,
      next_time: "", last_touch: "2029-11-19", days_since: 102, channel: "linkedin", screen_line: "clear",
      ref: "", url: "", location: "", comp_signal: "", drift: false, stale: true },
  ],
  calendar: [
    { date: "2030-03-04", label: "Northwind — recruiter screen", kind: "screen", time: "14:00", ref: "", approx: false, days: 3 },
    { date: "2030-11-26", label: "Deadline", kind: "deadline", time: "", ref: "", approx: false, days: 270 },
  ],
  calendar_notes: [], mail: [], mail_note: "",
};

describe("Campaign", () => {
  it("cards carry the next step, drift and stale; the calendar counts down", () => {
    render(<CampaignBoard data={CAMPAIGN} />);
    const cards = document.querySelectorAll(".camp-card");
    expect(cards[0].textContent).toContain("Northwind Labs");
    expect(cards[0].querySelector(".camp-next")?.textContent).toContain("in 3d");
    expect(cards[1]).toHaveClass("drift");
    expect(within(cards[1] as HTMLElement).getByText("not in the pipeline")).toBeInTheDocument();
    expect(cards[2]).toHaveClass("stale");
    expect(within(cards[2] as HTMLElement).getByText("decide or archive")).toBeInTheDocument();
    expect(document.querySelectorAll(".camp-milestone")).toHaveLength(2);
    expect(countdown(3)).toEqual({ big: "3", unit: "days" });
    expect(countdown(270)).toEqual({ big: "9", unit: "months" });
  });
});

describe("Pool → Openings", () => {
  it("the openings chip lands on the subtab that follows `company`, with the company picked", () => {
    const r = { rank: 1, company: "Quiet Co", slug: "quiet-co", label: "", median_tc: 500000, on_watchlist: true,
      bench: false, screen_flag: "none", screened_out: false, base_ilvl: 10, base_rarity: "rare", modifiers: [],
      set_bonuses: [], modifier_sum: 0, final_ilvl: 10, rarity: "rare", capped: false, agency: "",
      openings: { openings: 5, on_profile: 2, new: 1 } } as PoolRow;
    const data = { cut: { family: "f", level: "l", kind: "k", geo: "g", url: "u", key: "k" }, as_of: "x",
      anchor: 300000, rows: [r], screen_gated: [], attribution: "", constitution: "" } as PoolData;
    render(<PoolTiles data={data} />);
    fireEvent.click(screen.getByText("2 on-profile openings"));
    expect(navigate).toHaveBeenCalledWith({ zone: "dash", follows: "company", pick: "quiet-co" });
  });
});

describe("subtab order", () => {
  it("groups keep their place; within a group `order` wins, unordered tabs follow", () => {
    const d = (lane: string, group: string, order?: number) => ({ lane, title: lane, group, order, widgets: [] }) as Dashboard;
    const out = orderDashboards([
      d("career", "Career", 1), d("career-ladders", "Career", 3), d("career-pool", "Career", 2),
      d("finance", "Finance"), d("career-campaign", "Career", 0), d("career-extra", "Career"),
    ]);
    expect(out.map((x) => x.lane)).toEqual([
      "career-campaign", "career", "career-pool", "career-ladders", "career-extra", "finance"]);
  });
});
