// Outlook — the home forecast as panels instead of a row of single-number tiles and two tables.
// NowStrip reads `hn travel pulse --json` (the right-now numbers and today's outdoor window);
// WeekCards reads `hn travel weather --json` (one card per day, every card on the same temperature
// scale, a day that crosses one of the user's alert lines marked); AirBand reads
// `hn travel air --json` (a cell per day in its air-quality category's color).

import type React from "react";
import { todayIso } from "./clock";

export interface WeatherDay {
  date: string; condition: string;
  temp_max: number | null; temp_min: number | null; feels_max: number | null; feels_min: number | null;
  precip_prob: number | null; precip_sum: number | null; precip_hours: number | null; snowfall_sum: number | null;
  uv_index_max: number | null; wind_gusts_max: number | null; sunrise: string; sunset: string;
}
export interface WeatherData {
  location?: string; temperature_unit?: string; precipitation_unit?: string; wind_unit?: string;
  days?: WeatherDay[];
  lines?: { gusts?: number; heat?: number; uv?: number };
  alerts?: { date: string; kind: string; message: string }[];
}
export interface AirDay { date: string; us_aqi_max: number | null; pm2_5_max: number | null; category: string }
export interface AirData { location?: string; current_us_aqi?: number | null; current_category?: string; days?: AirDay[] }
export interface PulseData {
  tiles?: Record<string, number | string | null>;
  air?: AirData | null;
  weather?: { temperature_unit?: string; wind_unit?: string } | null;
  outdoor?: { windows?: { start: string; end: string }[]; note?: string } | null;
}

const ALERT_WORDS: Record<string, string> = { wind: "wind", wet_day: "wet day", snow: "snow", heat: "heat", uv: "UV", smoke: "smoke" };

// The US AQI category colors, as published. They are the same on every theme because the color is
// the reading: a cell wears it as a band and a light tint, so the numbers keep the theme's ink.
const AQI_COLORS: [number, string][] = [[50, "#00e400"], [100, "#ffff00"], [150, "#ff7e00"], [200, "#ff0000"], [300, "#8f3f97"], [Infinity, "#7e0023"]];
export const aqiColor = (aqi: number | null | undefined): string =>
  aqi == null ? "transparent" : (AQI_COLORS.find(([top]) => aqi <= top) ?? AQI_COLORS[5])[1];

const deg = (v: number | null | undefined): string => (v == null ? "—" : `${Math.round(v)}°`);
const weekday = (iso: string): string => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { weekday: "short" });
const monthDay = (iso: string): string => new Date(`${iso}T12:00:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });

/** Minutes after midnight for an ISO local time ("2026-06-01T06:30"), or null. */
export function minutesOf(iso: string | null | undefined): number | null {
  const m = /T(\d{2}):(\d{2})/.exec(iso ?? "");
  return m ? Number(m[1]) * 60 + Number(m[2]) : null;
}
const clock12 = (mins: number): string => `${((Math.floor(mins / 60) + 11) % 12) + 1}:${String(mins % 60).padStart(2, "0")}${mins < 720 ? "a" : "p"}`;

/** The one temperature scale every card shares: the coldest feels-like low to the warmest high. */
export function tempScale(days: WeatherDay[]): { lo: number; hi: number } | null {
  const vs = days.flatMap((d) => [d.temp_max, d.temp_min, d.feels_max, d.feels_min]).filter((v): v is number => v != null);
  if (!vs.length) return null;
  const lo = Math.floor(Math.min(...vs)), hi = Math.ceil(Math.max(...vs));
  return hi > lo ? { lo, hi } : { lo: lo - 1, hi: hi + 1 };
}

/** A range as `bottom` and `height` percents of a vertical track on `scale`. */
function span(scale: { lo: number; hi: number }, a: number | null, b: number | null): { bottom: string; height: string } | null {
  if (a == null || b == null) return null;
  const at = (v: number) => ((v - scale.lo) / (scale.hi - scale.lo)) * 100;
  const lo = Math.min(a, b), hi = Math.max(a, b);
  return { bottom: `${at(lo).toFixed(1)}%`, height: `${Math.max(at(hi) - at(lo), 2).toFixed(1)}%` };
}

function DayCard({ day, data, scale, today }: { day: WeatherDay; data: WeatherData; scale: { lo: number; hi: number } | null; today: boolean }) {
  const alerts = (data.alerts ?? []).filter((a) => a.date === day.date);
  const gustLine = data.lines?.gusts;
  const gusty = gustLine != null && day.wind_gusts_max != null && day.wind_gusts_max >= gustLine;
  const unit = (data.precipitation_unit ?? "inch").startsWith("inch") ? "in" : "mm";
  const rise = minutesOf(day.sunrise), set = minutesOf(day.sunset);
  const temp = scale && span(scale, day.temp_min, day.temp_max);
  const feels = scale && span(scale, day.feels_min, day.feels_max);
  const wet = [
    day.precip_sum ? `${day.precip_sum.toFixed(2)} ${unit}` : "",
    day.precip_hours ? `${Math.round(day.precip_hours)}h` : "",
    day.snowfall_sum ? `snow ${day.snowfall_sum.toFixed(1)} ${unit}` : "",
  ].filter(Boolean).join(" · ");
  return (
    <div className={`day-card${today ? " today" : ""}${alerts.length ? " alert" : ""}`} data-date={day.date}
         title={alerts.map((a) => a.message).join("\n") || undefined}>
      <div className="day-card-head"><b>{today ? "Today" : weekday(day.date)}</b><span>{monthDay(day.date)}</span></div>
      <div className="day-card-sky">{day.condition}</div>
      <div className="day-card-plot">
        <div className="day-card-col">
          <b>{deg(day.temp_max)}</b>
          <div className="day-card-track temp">
            {feels && <u style={feels} />}
            {temp && <i style={temp} />}
          </div>
          <b>{deg(day.temp_min)}</b>
          <span>feels {deg(day.feels_min)}–{deg(day.feels_max)}</span>
        </div>
        <div className="day-card-col">
          <b>{day.precip_prob == null ? "—" : `${day.precip_prob}%`}</b>
          <div className="day-card-track rain">
            <i style={{ bottom: 0, height: `${Math.min(day.precip_prob ?? 0, 100)}%` }} />
          </div>
          <b className="quiet">rain</b>
          <span>{wet || "dry"}</span>
        </div>
      </div>
      <div className={`day-card-gusts${gusty ? " over" : ""}`}>
        <span>gusts</span>
        <b>{day.wind_gusts_max == null ? "—" : `${Math.round(day.wind_gusts_max)} ${data.wind_unit ?? "mph"}`}</b>
        {gusty && <em>over {Math.round(gustLine)}</em>}
      </div>
      {rise != null && set != null && set > rise && (
        <div className="day-card-light">
          <div className="day-card-band"><i style={{ left: `${(rise / 1440) * 100}%`, width: `${((set - rise) / 1440) * 100}%` }} /></div>
          <span>{clock12(rise)}–{clock12(set)}</span>
        </div>
      )}
      {alerts.length > 0 && <div className="day-card-alerts">{[...new Set(alerts.map((a) => ALERT_WORDS[a.kind] ?? a.kind))].join(" · ")}</div>}
    </div>
  );
}

export function WeekCards({ data }: { data: WeatherData }) {
  const days = data?.days ?? [];
  if (!days.length) return <div className="empty">No forecast days in this read.</div>;
  const scale = tempScale(days);
  const today = todayIso();
  return (
    <div className="week-cards">
      {days.map((d) => <DayCard key={d.date} day={d} data={data} scale={scale} today={d.date === today} />)}
    </div>
  );
}

export function AirBand({ data }: { data: AirData }) {
  const days = data?.days ?? [];
  if (!days.length) return <div className="empty">No air-quality days in this read.</div>;
  const today = todayIso();
  return (
    <div className="air-band">
      {days.map((d) => (
        <div key={d.date} className="air-cell" style={{ "--aqi": aqiColor(d.us_aqi_max) } as React.CSSProperties} data-date={d.date}>
          <span>{d.date === today ? "Today" : weekday(d.date)}</span>
          <b>{d.us_aqi_max ?? "—"}</b>
          <em>{d.category || "no reading"}</em>
          <span>{d.pm2_5_max == null ? "" : `PM2.5 ${d.pm2_5_max.toFixed(1)}`}</span>
        </div>
      ))}
    </div>
  );
}

/** Today's outdoor window as a sentence: the comfortable stretches, or that there is none. */
export function windowSentence(p: PulseData): string {
  const ws = p.outdoor?.windows ?? [];
  if (ws.length) return ws.map((w) => `${w.start}–${w.end}`).join(", ");
  const tile = p.tiles?.window;
  return tile && tile !== "none" ? String(tile) : "none today";
}

export function NowStrip({ data }: { data: PulseData }) {
  const t = data?.tiles ?? {};
  if (t.now_temp == null && t.condition == null) return <div className="empty">No current conditions in this read.</div>;
  const aqi = typeof t.aqi === "number" ? t.aqi : null;
  const wind = data.weather?.wind_unit ?? "mph";
  const cell = (label: string, value: string, extra?: string) => (
    <div className="now-cell"><span>{label}</span><b>{value}</b>{extra && <em>{extra}</em>}</div>
  );
  return (
    <div className="now-strip">
      <div className="now-temp"><b>{deg(typeof t.now_temp === "number" ? t.now_temp : null)}</b><span>feels {deg(typeof t.feels === "number" ? t.feels : null)}</span></div>
      {cell("sky", String(t.condition ?? "—"))}
      {cell("gusts", t.gusts == null ? "—" : `${t.gusts} ${wind}`)}
      {cell("UV", t.uv == null ? "—" : String(Math.round(Number(t.uv))))}
      <div className="now-cell"><span>air</span><b><i className="now-aqi" style={{ backgroundColor: aqiColor(aqi) }} />{aqi == null ? "—" : Math.round(aqi)}</b><em>{data.air?.current_category ?? ""}</em></div>
      {cell("sunset", String(t.sunset ?? "—"))}
      <div className="now-cell wide"><span>outdoor window</span><b>{windowSentence(data)}</b>{data.outdoor?.note && <em>{data.outdoor.note}</em>}</div>
    </div>
  );
}
