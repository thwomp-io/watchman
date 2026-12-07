import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import Agenda, { byWeek, daysUntil, kindOf, untilLabel, weekStart } from "./Agenda";
import type { AgendaRow } from "./Agenda";
import { pinClock } from "./clock";

const row = (local_date: string, name: string, over: Partial<AgendaRow> = {}): AgendaRow => ({
  name, segment: "Music", genre: "Rock", subgenre: "", local_date, local_time: null, venue: "The Hall", city: "Rivertown", url: "", tier: "perk", ...over,
});

// a Sunday, so "this week" ends the same day
beforeEach(() => pinClock("2026-12-06T12:00:00-08:00"));
afterEach(() => pinClock(null));

describe("Agenda", () => {
  it("counts whole days and says them the way a person does", () => {
    expect(daysUntil("2026-12-25", "2026-12-06")).toBe(19);
    expect(daysUntil("2027-01-09", "2026-12-06")).toBe(34);
    expect([untilLabel(0), untilLabel(1), untilLabel(19)]).toEqual(["today", "tomorrow", "in 19 days"]);
  });
  it("starts a week on Monday", () => {
    expect(weekStart("2026-12-06")).toBe(weekStart("2026-11-30"));  // Sunday belongs to the week before
    expect(weekStart("2026-12-07")).toBe(Date.UTC(2026, 11, 7));
  });
  it("groups upcoming rows by week, soonest first, and drops the past", () => {
    const weeks = byWeek([
      row("2026-12-25", "Holiday"), row("2026-12-07", "Game", { local_time: "17:15:00" }), row("2026-12-07", "Matinee", { local_time: "13:00:00" }),
      row("2026-12-01", "Gone"), row("2026-12-06", "Tonight"), row("", "No date"),
    ], "2026-12-06");
    expect(weeks.map((w) => w.label)).toEqual(["This week", "Next week", "Week of Dec 21"]);
    expect(weeks.map((w) => w.rows.map((r) => r.name))).toEqual([["Tonight"], ["Matinee", "Game"], ["Holiday"]]);
  });
  it("names the kind of thing each row is", () => {
    expect(kindOf(row("2026-12-07", "x", { segment: "Sports", genre: "Football", subgenre: "NFL" }))).toEqual({ kind: "sports", label: "NFL" });
    expect(kindOf(row("2026-12-07", "x", { segment: "Holiday" }))).toEqual({ kind: "key", label: "holiday" });
    expect(kindOf(row("2026-12-07", "x", { segment: "Arts & Theatre", genre: "Theatre" }))).toEqual({ kind: "show", label: "Theatre" });
    expect(kindOf(row("2026-12-07", "x", { segment: "Miscellaneous" }))).toEqual({ kind: "other", label: "Miscellaneous" });
  });
  it("draws a centerpiece heavier, links a row that has a page, and prints where and when", () => {
    const { container } = render(<Agenda data={[
      row("2026-12-07", "Home game", { segment: "Sports", subgenre: "NFL", tier: "centerpiece", venue: "The Stadium" }),
      row("2026-12-08", "A show", { url: "https://example.com/show", local_time: "19:30:00" }),
    ]} />);
    expect(container.querySelector('[data-date="2026-12-07"]')!.className).toContain("centerpiece");
    expect(container.querySelector('[data-date="2026-12-08"]')!.className).not.toContain("centerpiece");
    expect(screen.getByText("A show").closest("a")!.getAttribute("href")).toBe("https://example.com/show");
    expect(screen.getByText("Home game").closest("a")).toBeNull();
    expect(container.querySelector('[data-date="2026-12-08"] .agenda-meta')!.textContent).toContain("7:30p · The Hall");
    expect(screen.getByText("tomorrow")).toBeInTheDocument();
    expect(screen.getByText("in 2 days")).toBeInTheDocument();
  });
  it("has an empty state", () => {
    render(<Agenda data={[row("2026-11-01", "Past")]} />);
    expect(screen.getByText("Nothing dated in this window.")).toBeInTheDocument();
  });
  it("prints a date once for the cards that share it", () => {
    const { container } = render(<Agenda data={[row("2026-12-08", "First"), row("2026-12-08", "Second"), row("2026-12-09", "Third")]} />);
    const dates = [...container.querySelectorAll(".agenda-date")].map((d) => d.textContent);
    expect(dates).toEqual(["8TueDec", "", "9WedDec"]);
    expect(screen.getAllByText("in 2 days")).toHaveLength(1);
  });
});
