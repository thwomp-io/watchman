import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { pinClock } from "./clock";
import { AirBand, NowStrip, WeekCards, aqiColor, minutesOf, tempScale, windowSentence } from "./Outlook";
import type { PulseData, WeatherData, WeatherDay } from "./Outlook";

const day = (date: string, over: Partial<WeatherDay> = {}): WeatherDay => ({
  date, condition: "Overcast", temp_max: 45, temp_min: 34, feels_max: 41, feels_min: 29,
  precip_prob: 20, precip_sum: 0, precip_hours: 0, snowfall_sum: 0, uv_index_max: 1, wind_gusts_max: 20,
  sunrise: `${date}T07:10`, sunset: `${date}T16:50`, ...over,
});
const weather = (over: Partial<WeatherData> = {}): WeatherData => ({
  precipitation_unit: "inch", wind_unit: "mph", lines: { gusts: 30 },
  days: [day("2026-12-06"), day("2026-12-07", { temp_max: 52, wind_gusts_max: 36, precip_prob: 80, precip_sum: 0.07, precip_hours: 9 })],
  alerts: [{ date: "2026-12-07", kind: "wind", message: "gusts to 36 mph" }, { date: "2026-12-07", kind: "wet_day", message: "wet day" }],
  ...over,
});

beforeEach(() => pinClock("2026-12-06T12:00:00-08:00"));
afterEach(() => pinClock(null));

describe("WeekCards", () => {
  it("puts every day on one temperature scale, feels-like included", () => {
    expect(tempScale(weather().days!)).toEqual({ lo: 29, hi: 52 });
    expect(tempScale([day("2026-12-06", { temp_max: 40, temp_min: 40, feels_max: 40, feels_min: 40 })])).toEqual({ lo: 39, hi: 41 });
    expect(tempScale([])).toBeNull();
  });
  it("reads a clock time out of a local timestamp", () => {
    expect(minutesOf("2026-12-06T07:10")).toBe(430);
    expect(minutesOf("")).toBeNull();
  });
  it("marks today, and marks a day that crosses the configured gust line", () => {
    const { container } = render(<WeekCards data={weather()} />);
    expect(container.querySelector('[data-date="2026-12-06"]')!.className).toContain("today");
    const gusty = container.querySelector('[data-date="2026-12-07"]')!;
    expect(gusty.className).toContain("alert");
    expect(gusty.querySelector(".day-card-gusts")!.className).toContain("over");
    expect(gusty.textContent).toContain("over 30");
    expect(gusty.textContent).toContain("wind · wet day");
    expect(gusty.textContent).toContain("0.07 in · 9h");
    expect(container.querySelector('[data-date="2026-12-06"] .day-card-gusts')!.className).not.toContain("over");
  });
  it("uses the line in the read, not a constant", () => {
    const { container } = render(<WeekCards data={weather({ lines: { gusts: 40 }, alerts: [] })} />);
    expect(container.querySelector(".day-card-gusts.over")).toBeNull();
  });
  it("draws daylight as a share of the day and prints both ends", () => {
    const { container } = render(<WeekCards data={weather()} />);
    const band = container.querySelector<HTMLElement>('[data-date="2026-12-06"] .day-card-band i')!;
    expect(parseFloat(band.style.left)).toBeCloseTo((430 / 1440) * 100, 3);
    expect(screen.getAllByText("7:10a–4:50p").length).toBe(2);
  });
  it("names snow when any is forecast", () => {
    render(<WeekCards data={weather({ days: [day("2026-12-06", { snowfall_sum: 1.2 })], alerts: [] })} />);
    expect(screen.getByText("snow 1.2 in")).toBeInTheDocument();
  });
});

describe("AirBand", () => {
  it("colors each day by the published category color", () => {
    expect(aqiColor(35)).toBe("#00e400");
    expect(aqiColor(58)).toBe("#ffff00");
    expect(aqiColor(151)).toBe("#ff0000");
    expect(aqiColor(null)).toBe("transparent");
    const { container } = render(<AirBand data={{ days: [{ date: "2026-12-06", us_aqi_max: 58, pm2_5_max: 16.9, category: "Moderate" }] }} />);
    expect(container.querySelector<HTMLElement>(".air-cell")!.style.getPropertyValue("--aqi")).toBe("#ffff00");
    expect(screen.getByText("PM2.5 16.9")).toBeInTheDocument();
    expect(screen.getByText("Today")).toBeInTheDocument();
  });
});

describe("NowStrip", () => {
  const pulse = (over: Partial<PulseData> = {}): PulseData => ({
    tiles: { now_temp: 42, feels: 35, condition: "Overcast", uv: 0, gusts: 20, aqi: 58, sunset: "16:50", window: "none" },
    air: { current_category: "Moderate" }, weather: { wind_unit: "mph" },
    outdoor: { windows: [], note: "no comfortable outdoor window today" }, ...over,
  });
  it("says the outdoor window as a sentence", () => {
    expect(windowSentence(pulse())).toBe("none today");
    expect(windowSentence(pulse({ outdoor: { windows: [{ start: "14:00", end: "16:00" }] } }))).toBe("14:00–16:00");
  });
  it("shows the temperature with its feels-like and the air category", () => {
    render(<NowStrip data={pulse()} />);
    expect(screen.getByText("42°")).toBeInTheDocument();
    expect(screen.getByText("feels 35°")).toBeInTheDocument();
    expect(screen.getByText("Moderate")).toBeInTheDocument();
    expect(screen.getByText("20 mph")).toBeInTheDocument();
  });
  it("has an empty state", () => {
    render(<NowStrip data={{}} />);
    expect(screen.getByText("No current conditions in this read.")).toBeInTheDocument();
  });
});
