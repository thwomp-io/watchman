// The Holdings tab's arithmetic and wording: pure functions over `hn finance holdings-view --json`.

import type { CheckView, HeldPosition } from "./generated/contracts";

export type Size = "large" | "medium" | "small";

/** How much room a card gets: the share of the account the position is. */
export const sizeOf = (p: HeldPosition): Size => (p.money_pct >= 12 ? "large" : p.money_pct >= 2 ? "medium" : "small");

/** $83.8k reads as $84k; under ten thousand keeps a decimal; under one thousand is whole dollars. */
export function dollars(v: number): string {
  const a = Math.abs(v), sign = v < 0 ? "−" : "";
  if (a >= 999_500) return `${sign}$${(a / 1e6).toFixed(2)}M`;
  if (a >= 9_950) return `${sign}$${Math.round(a / 1e3)}k`;
  if (a >= 999.5) return `${sign}$${(a / 1e3).toFixed(1)}k`;
  return `${sign}$${Math.round(a)}`;
}

/** A signed percent with a real minus sign; a value that rounds to nothing carries no sign. */
export function signed(v: number, digits = 1): string {
  const text = Math.abs(v).toFixed(digits);
  return Number(text) === 0 ? `${text}%` : `${v < 0 ? "−" : "+"}${text}%`;
}
export const share = (v: number): string => {
  const n = Math.round(v);
  return n === 0 ? "0%" : `${n < 0 ? "−" : ""}${Math.abs(n)}%`;
};

export const day = (iso: string, withYear = false): string =>
  new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-US",
    { month: "short", day: "numeric", timeZone: "UTC", ...(withYear ? { year: "numeric" } : {}) });
export const checkDay = (c: CheckView): string => `${c.confirmed ? "" : "about "}${day(c.date)}`;

/** A gap worth drawing attention to: the position moves the account by at least three points more than
 *  its share of the money. */
export const heavy = (p: HeldPosition): boolean => p.risk_pct !== null && Math.round(p.risk_pct) - Math.round(p.money_pct) >= 3;

/** The rows of the money and risk chart, and one line for the positions too small to plot. */
export function riskRows(positions: HeldPosition[]): { rows: HeldPosition[]; rest: { count: number; money: number; risk: number } } {
  const big = (p: HeldPosition) => p.money_pct >= 1.4 || (p.risk_pct ?? 0) >= 1.4;
  const small = positions.filter((p) => !big(p));
  return { rows: positions.filter(big), rest: {
    count: small.length,
    money: small.reduce((a, p) => a + p.money_pct, 0),
    risk: small.reduce((a, p) => a + (p.risk_pct ?? 0), 0),
  } };
}

/** Cards into two columns of about equal height, biggest first, each to the shorter column. */
export function twoColumns(cards: HeldPosition[]): [HeldPosition[], HeldPosition[]] {
  const height = (p: HeldPosition) =>
    ({ large: 150, medium: 116, small: 58 })[sizeOf(p)] + (p.quote ? 22 : 0) + (p.what_changed ? 20 : 0)
    + ((p.revisit_if?.length ?? 0) > 44 ? 18 : 0);
  const out: [HeldPosition[], HeldPosition[]] = [[], []];
  const tall = [0, 0];
  for (const p of cards) {
    const i = tall[0] <= tall[1] ? 0 : 1;
    out[i].push(p);
    tall[i] += height(p);
  }
  return out;
}

export interface Placed { check: CheckView; x: number; above: boolean; tier: number }

/** Places the dated labels on both sides of a time line so that none covers another and no stem crosses
 *  one. Working back from the last date, each label takes the nearest place that is clear to its right. */
export function placeChecks(checks: CheckView[], today: string, width: number): { placed: Placed[]; above: number; below: number } {
  const wide = (c: CheckView) => Math.max(c.label.length, checkDay(c).length) * 7 + 18;
  const t = (iso: string) => Date.parse(`${iso}T12:00:00Z`);
  const start = t(today), end = Math.max(start + 86_400_000, ...checks.map((c) => t(c.date)));
  const left = 52; // "Today" sits at the start of the line
  const along = (c: CheckView) => (t(c.date) - start) / (end - start);
  // the line ends where every label, not only the last, still fits
  const right = Math.max(60, Math.min(width, ...checks.filter((c) => along(c) > 0)
    .map((c) => left + (width - wide(c) - left) / along(c))));
  const placed: Placed[] = [];
  for (const check of [...checks].reverse()) {
    const x = left + along(check) * (right - left), edge = x + wide(check);
    // blocked by a label in the same place, or by the stem of one reaching further out
    const tierOn = (above: boolean) => {
      let tier = 0;
      while (placed.some((p) => p.above === above && p.tier >= tier && p.x < edge)) tier += 1;
      return tier;
    };
    const [under, over] = [tierOn(false), tierOn(true)];
    placed.unshift({ check, x, above: over < under, tier: Math.min(under, over) });
  }
  const depth = (above: boolean) => Math.max(0, ...placed.filter((p) => p.above === above).map((p) => p.tier + 1));
  return { placed, above: depth(true), below: depth(false) };
}
