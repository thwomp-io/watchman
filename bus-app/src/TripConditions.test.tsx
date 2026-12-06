// The destination card: a trip inside the forecast shows a row a day per place, one beyond it says when
// the forecast opens, and a trip with no place says so. All data is made up.

import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { TripConditionsReport } from "./generated/contracts";
import TripConditions, { seasonText, whenText } from "./TripConditions";

vi.mock("./nav", () => ({ useNav: () => ({ navigate: vi.fn() }) }));

const row = { date: "2030-03-05", day: "Tue", sky: "Rain", high: "56°", low: "41°", feels: "—", rain: "80% · 0.42 in",
  gusts: "32 mph", uv: "—", daylight: "7:04a–5:51p" };
const data: TripConditionsReport = {
  today: "2030-03-01", horizon_days: 16,
  trips: [
    { slug: "near", kind: "trip", title: "Harbor weekend", status: "booked", start: "2030-03-05", end: "2030-03-07",
      starts_in: 4, forecast_from: "", note: "", doc: "",
      places: [{ name: "Harbor Town", location: "Harbor Town, ZZ", rows: [row],
                 air: [{ date: "2030-03-05", us_aqi_max: 41, category: "Good" }], in_season: true, note: "" }] },
    { slug: "away", kind: "trip", title: "Spring away", status: "planning", start: "2030-04-10", end: "2030-04-13",
      starts_in: 40, forecast_from: "2030-03-26", note: "", doc: "",
      places: [{ name: "Sampleton", location: "", rows: [], air: [], in_season: false, note: "" }] },
    { slug: "bare", kind: "trip", title: "Somewhere", status: "idea", start: "2030-03-20", end: "2030-03-21",
      starts_in: 19, forecast_from: "2030-03-05", note: "no place to forecast: the trip names no destination", doc: "",
      places: [] },
  ],
};

describe("TripConditions", () => {
  it("words the countdown and the season", () => {
    expect([whenText(-1), whenText(0), whenText(1), whenText(9)]).toEqual(["under way", "today", "tomorrow", "in 9 days"]);
    expect(seasonText(data.trips[1].places[0])).toBe("not a listed best month");
  });

  it("shows a forecast row a day with the air, the forecast date for a later trip, and a placeless trip's note", () => {
    render(<TripConditions data={data} />);
    expect(screen.getByText("56° / 41°")).toBeInTheDocument();
    expect(screen.getByText("AQI 41")).toBeInTheDocument();
    expect(screen.getByText("forecast opens 2030-03-26")).toBeInTheDocument();
    expect(screen.getByText(/no place to forecast/)).toBeInTheDocument();
  });
});
