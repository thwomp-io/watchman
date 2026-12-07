import { afterEach, describe, expect, it, vi } from "vitest";
import { asOfLabel, clockMs, clockNow, pinClock, pinnedNow, todayIso } from "./clock";

const PIN = "2026-12-04T12:30:00-05:00";

afterEach(() => {
  pinClock(null);
  vi.useRealTimers();
});

describe("the console clock", () => {
  it("is the browser's clock until the server pins it", () => {
    vi.useFakeTimers({ now: new Date("2027-03-01T10:00:00Z") });
    expect(pinnedNow()).toBeNull();
    expect(asOfLabel()).toBeNull();
    expect(clockMs()).toBe(Date.parse("2027-03-01T10:00:00Z"));
  });

  it("follows the pinned moment and counts forward from it", () => {
    vi.useFakeTimers({ now: new Date("2027-03-01T10:00:00Z") });
    pinClock(PIN);
    expect(clockNow().toISOString()).toBe("2026-12-04T17:30:00.000Z");
    vi.advanceTimersByTime(180_000);
    expect(clockNow().toISOString()).toBe("2026-12-04T17:33:00.000Z");
  });

  it("reads today from the pin itself, whatever zone the viewer is in", () => {
    // 23:30 at the pin's offset is already the next day in UTC and beyond
    pinClock("2026-12-04T23:30:00-05:00");
    expect(todayIso()).toBe("2026-12-04");
    expect(asOfLabel()).toBe("DEC 4, 2026");
  });

  it("returns to the browser's clock on null or an unreadable pin", () => {
    vi.useFakeTimers({ now: new Date("2027-03-01T10:00:00Z") });
    pinClock(PIN);
    pinClock("not a date");
    expect(pinnedNow()).toBeNull();
    expect(clockMs()).toBe(Date.now());
  });
});
