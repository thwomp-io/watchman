// The console's clock. Normally the browser's. When the server reports a pinned moment (a sample pack
// states the moment its made-up data describes, and the engine treats that as now), the console
// follows it: ages, the masthead clock, "market open" and the calendar's today all read from here,
// so the page agrees with the data behind it. Every reading goes through these functions; a bare
// `new Date()` or `Date.now()` in a component would show the real day over a sample persona.
//
// The pin is one instant. The console counts forward from it while the page is open, so "3m ago"
// still grows; the server's clock stays put.

let offsetMs = 0;
let pinned: string | null = null;

/** Follow the server's pinned moment (an ISO instant), or with null return to the browser's clock. */
export function pinClock(iso: string | null | undefined): void {
  const at = iso ? Date.parse(iso) : NaN;
  pinned = Number.isNaN(at) ? null : (iso as string);
  offsetMs = pinned ? at - Date.now() : 0;
}

/** The pinned moment as the server stated it, or null on the real clock. */
export const pinnedNow = (): string | null => pinned;

export const clockMs = (): number => Date.now() + offsetMs;
export const clockNow = (): Date => new Date(clockMs());

const pad = (n: number) => String(n).padStart(2, "0");

/** Today as YYYY-MM-DD. Pinned, it is the date written in the pin itself (the server's day), so a
 * viewer many time zones away sees the same today the data was built around. */
export function todayIso(): string {
  if (pinned && /^\d{4}-\d{2}-\d{2}/.test(pinned)) return pinned.slice(0, 10);
  const d = clockNow();
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

/** "DEC 4, 2026" for the pinned day, or null on the real clock: the masthead's as-of note. */
export function asOfLabel(): string | null {
  if (!pinned) return null;
  const [y, m, d] = todayIso().split("-").map(Number);
  const month = new Date(Date.UTC(y, m - 1, d)).toLocaleString("en-US", { month: "short", timeZone: "UTC" });
  return `${month.toUpperCase()} ${d}, ${y}`;
}
