// SessionBand — the exchange calendar from `hn finance global --json` (`venues`) as one row per
// market on a 24-hour line: what is open now, until when, and what opens next. A table of the same
// rows says the same thing; the line shows the overlap between markets at a glance.

import { clockNow } from "./clock";

export interface Venue {
  market: string; name: string; phase: string; phase_label: string;
  phase_until?: string | null; next_open?: string | null; next_close?: string | null;
  next_label?: string; flags_label?: string;
}
export interface Segment { from: number; to: number; kind: "open" | "extended" | "next" }

const HOUR = 3_600_000;
export const BACK_HOURS = 2;
export const WINDOW_HOURS = 24;
const OPEN = new Set(["core"]);
const EXTENDED = new Set(["overnight", "pre", "post", "lunch"]);

const ms = (iso?: string | null): number | null => {
  if (!iso) return null;
  const t = Date.parse(iso);
  return Number.isNaN(t) ? null : t;
};

/** The stretches to draw for one venue, in epoch ms. The current phase runs from `now` to its end;
 *  the next session is drawn only when the calendar gave both its open and a close after it. */
export function segments(v: Venue, now: number): Segment[] {
  const out: Segment[] = [];
  const until = ms(v.phase_until);
  if (until != null && until > now) {
    if (OPEN.has(v.phase)) out.push({ from: now, to: until, kind: "open" });
    else if (EXTENDED.has(v.phase)) out.push({ from: now, to: until, kind: "extended" });
  }
  const open = ms(v.next_open), close = ms(v.next_close);
  if (open != null && close != null && close > open && open >= now) out.push({ from: open, to: close, kind: "next" });
  return out;
}

/** Position of a time on the band, 0–100, clipped to the window. */
export function place(t: number, start: number): number {
  return Math.max(0, Math.min(100, ((t - start) / (WINDOW_HOURS * HOUR)) * 100));
}

export default function SessionBand({ data }: { data: Venue[] }) {
  const venues = Array.isArray(data) ? data : [];
  if (!venues.length) return <div className="empty">No exchange calendar in this read.</div>;
  const now = clockNow().getTime();
  const start = now - BACK_HOURS * HOUR;
  const firstTick = Math.ceil(start / (2 * HOUR)) * 2 * HOUR;
  const ticks: number[] = [];
  for (let t = firstTick; t <= start + WINDOW_HOURS * HOUR; t += 2 * HOUR) ticks.push(t);
  const hour = (t: number) => new Date(t).toLocaleTimeString([], { hour: "numeric" });
  return (
    <div className="session-band">
      {venues.map((v) => (
        <div key={v.market} className="session-row" data-market={v.market} title={[v.next_label, v.flags_label].filter(Boolean).join(" · ")}>
          <b>{v.name}</b>
          <div className="session-track">
            {segments(v, now).map((s, i) => {
              const left = place(s.from, start), right = place(s.to, start);
              return right > left ? <i key={i} className={s.kind} style={{ left: `${left}%`, width: `${right - left}%` }} /> : null;
            })}
            <u style={{ left: `${place(now, start)}%` }} />
          </div>
          <span className={OPEN.has(v.phase) ? "open" : EXTENDED.has(v.phase) ? "extended" : ""}>
            {v.phase_label}{v.flags_label ? ` · ${v.flags_label}` : ""}
          </span>
        </div>
      ))}
      <div className="session-row session-axis" aria-hidden="true">
        <b /><div className="session-track">{ticks.map((t) => <em key={t} style={{ left: `${place(t, start)}%` }}>{hour(t)}</em>)}</div><span>your local time</span>
      </div>
    </div>
  );
}
