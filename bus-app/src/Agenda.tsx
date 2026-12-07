// Agenda — dated things worth planning around (`hn travel reference --json`, `hn travel events
// --flat --json`: the same row shape) as cards under week headings, soonest first: the date large,
// what it is, where, and how many days away. A row the user's own tiering calls a centerpiece is
// drawn heavier than the rest. A table of the same rows gives every date the same weight and makes
// the reader work out which week each falls in.

import { todayIso } from "./clock";

export interface AgendaRow {
  name: string; segment: string; genre?: string; subgenre?: string; local_date: string; local_time?: string | null;
  venue?: string; city?: string; url?: string; tier?: string;
}
export interface Week { key: string; label: string; rows: AgendaRow[] }

const DAY = 86_400_000;
const utc = (iso: string): number => { const [y, m, d] = iso.split("-").map(Number); return Date.UTC(y, m - 1, d); };
const fmt = (ms: number, opts: Intl.DateTimeFormatOptions): string => new Date(ms).toLocaleDateString("en-US", { ...opts, timeZone: "UTC" });

/** Whole days from `today` to `iso` (both YYYY-MM-DD). */
export const daysUntil = (iso: string, today: string): number => Math.round((utc(iso) - utc(today)) / DAY);

/** "today", "tomorrow", "in 12 days". */
export const untilLabel = (n: number): string => (n === 0 ? "today" : n === 1 ? "tomorrow" : `in ${n} days`);

/** The Monday that starts the week `iso` falls in, as epoch ms. */
export function weekStart(iso: string): number {
  const t = utc(iso);
  return t - ((new Date(t).getUTCDay() + 6) % 7) * DAY;
}

/** What kind of thing a row is, in a word a reader scans for. */
export function kindOf(r: AgendaRow): { kind: "key" | "sports" | "show" | "other"; label: string } {
  const seg = (r.segment ?? "").toLowerCase();
  if (seg === "sports") return { kind: "sports", label: r.subgenre || r.genre || "sports" };
  if (seg === "music" || seg.startsWith("arts")) return { kind: "show", label: r.genre && r.genre !== "Undefined" ? r.genre : r.segment };
  if (seg === "holiday" || seg === "personal" || seg === "mega-event") return { kind: "key", label: r.segment.toLowerCase() };
  return { kind: "other", label: r.segment || "event" };
}

/** Rows from today on, soonest first, grouped by week. */
export function byWeek(rows: AgendaRow[], today: string): Week[] {
  const upcoming = rows.filter((r) => /^\d{4}-\d{2}-\d{2}$/.test(r.local_date ?? "") && r.local_date >= today)
    .sort((a, b) => a.local_date.localeCompare(b.local_date) || (a.local_time ?? "").localeCompare(b.local_time ?? ""));
  const thisWeek = weekStart(today);
  const weeks: Week[] = [];
  for (const r of upcoming) {
    const start = weekStart(r.local_date);
    const key = String(start);
    let w = weeks[weeks.length - 1];
    if (!w || w.key !== key) {
      const label = start === thisWeek ? "This week" : start === thisWeek + 7 * DAY ? "Next week" : `Week of ${fmt(start, { month: "short", day: "numeric" })}`;
      w = { key, label, rows: [] };
      weeks.push(w);
    }
    w.rows.push(r);
  }
  return weeks;
}

const clock = (t?: string | null): string => {
  const m = /^(\d{2}):(\d{2})/.exec(t ?? "");
  if (!m) return "";
  const h = Number(m[1]);
  return `${((h + 11) % 12) + 1}:${m[2]}${h < 12 ? "a" : "p"}`;
};

/** `repeat` is a card on the same date as the one above it: the date is not printed again. */
function Card({ row, today, repeat }: { row: AgendaRow; today: string; repeat: boolean }) {
  const t = utc(row.local_date);
  const { kind, label } = kindOf(row);
  const where = row.venue || row.city || "";
  const n = daysUntil(row.local_date, today);
  return (
    <div className={`agenda-card kind-${kind}${row.tier === "centerpiece" ? " centerpiece" : ""}`} data-date={row.local_date}>
      <div className="agenda-date">
        {!repeat && <><b>{new Date(t).getUTCDate()}</b><span>{fmt(t, { weekday: "short" })}</span><span>{fmt(t, { month: "short" })}</span></>}
      </div>
      <div className="agenda-body">
        <div className="agenda-name">
          {row.url ? <a href={row.url} target="_blank" rel="noreferrer">{row.name}</a> : row.name}
        </div>
        <div className="agenda-meta">
          <i>{label}</i>
          {[clock(row.local_time), where].filter(Boolean).join(" · ")}
        </div>
      </div>
      <div className="agenda-until">{repeat ? "" : untilLabel(n)}</div>
    </div>
  );
}

export default function Agenda({ data }: { data: AgendaRow[] }) {
  const today = todayIso();
  const weeks = byWeek(Array.isArray(data) ? data : [], today);
  if (!weeks.length) return <div className="empty">Nothing dated in this window.</div>;
  return (
    <div className="agenda">
      {weeks.map((w) => (
        <section key={w.key} className="agenda-week">
          <h4>{w.label}{w.rows.length > 1 && <span>{w.rows.length}</span>}</h4>
          {w.rows.map((r, i) => (
            <Card key={`${r.local_date}:${r.name}:${i}`} row={r} today={today} repeat={i > 0 && w.rows[i - 1].local_date === r.local_date} />
          ))}
        </section>
      ))}
    </div>
  );
}
