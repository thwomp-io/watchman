import { render } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { pinClock } from "./clock";
import SessionBand, { BACK_HOURS, place, segments, type Venue } from "./SessionBand";

const NOW = Date.parse("2026-12-07T03:00:00Z");
const HOUR = 3_600_000;
const venue = (over: Partial<Venue>): Venue => ({ market: "X", name: "Somewhere", phase: "closed", phase_label: "closed", ...over });
afterEach(() => pinClock(null));

describe("SessionBand", () => {
  it("draws the current phase from now to its end, and the next session when both ends are known", () => {
    const open = venue({ phase: "core", phase_until: "2026-12-07T06:30:00Z", next_open: "2026-12-08T00:00:00Z", next_close: "2026-12-07T06:30:00Z" });
    // open now: one stretch; the next session's close is unknown (the calendar gave today's), so it is not drawn
    expect(segments(open, NOW)).toEqual([{ from: NOW, to: Date.parse("2026-12-07T06:30:00Z"), kind: "open" }]);
    const overnight = venue({ phase: "overnight", phase_until: "2026-12-07T09:00:00Z", next_open: "2026-12-07T14:30:00Z", next_close: "2026-12-07T21:00:00Z" });
    expect(segments(overnight, NOW).map((s) => s.kind)).toEqual(["extended", "next"]);
    expect(segments(venue({ next_open: "2026-12-07T08:00:00Z", next_close: "2026-12-07T16:30:00Z" }), NOW).map((s) => s.kind)).toEqual(["next"]);
    expect(segments(venue({ phase: "core", phase_until: "2026-12-07T02:00:00Z" }), NOW)).toEqual([]);  // a phase already over draws nothing
    expect(segments(venue({ phase: "core", phase_until: "not a time" }), NOW)).toEqual([]);
  });

  it("places times on a 24-hour window that starts a little before now", () => {
    const start = NOW - BACK_HOURS * HOUR;
    expect(place(NOW, start)).toBeCloseTo((BACK_HOURS / 24) * 100);
    expect(place(start - HOUR, start)).toBe(0);
    expect(place(start + 30 * HOUR, start)).toBe(100);
  });

  it("renders a row per market with its phase and a now marker, on the console's clock", () => {
    pinClock("2026-12-07T03:00:00Z");
    const { container } = render(<SessionBand data={[
      venue({ market: "XTKS", name: "Tokyo", phase: "core", phase_label: "open", phase_until: "2026-12-07T06:30:00Z" }),
      venue({ market: "XLON", name: "London", phase_label: "closed", next_open: "2026-12-07T08:00:00Z", next_close: "2026-12-07T16:30:00Z", flags_label: "early close" }),
    ]} />);
    const tokyo = container.querySelector('[data-market="XTKS"]')!;
    expect(tokyo.querySelector(".session-track i")!.className).toBe("open");
    expect(tokyo.querySelector("span")!.className).toBe("open");
    const london = container.querySelector('[data-market="XLON"]')!;
    expect(london.querySelector(".session-track i")!.className).toBe("next");
    expect(london.textContent).toContain("closed · early close");
    expect(container.querySelectorAll(".session-track u")).toHaveLength(2);
  });

  it("says so when the read has no calendar", () => {
    expect(render(<SessionBand data={[]} />).container.textContent).toContain("No exchange calendar");
  });
});
