// The House tab's arithmetic: what a price, a down payment and a rate cost, and which sales match.
// Pure functions over `hn house view --json`; the engine supplies the figures and the assumptions, and
// these run in the page because the sliders move them many times a second.

import type { Controls, HouseView, ListingRow, Money } from "./generated/contracts";

export interface Sale {
  zip: string; date: string; price: number; sqft: number; lot: number; beds: number; baths: number;
  built: number; renovated: number | null; address: string; garage: boolean;
}

/** The sales, from rows in `sale_columns` order. */
export function decodeSales(view: Pick<HouseView, "sale_columns" | "sales">): Sale[] {
  return view.sales.map((row) => Object.fromEntries(view.sale_columns.map((c, i) => [c, row[i]])) as unknown as Sale);
}

/** The level monthly payment on a 30-year fixed loan. */
export function loanPayment(loan: number, ratePct: number): number {
  const i = ratePct / 1200, n = 360;
  return i === 0 ? loan / n : (loan * i) / (1 - (1 + i) ** -n);
}

export interface Choice { price: number; downPct: number; ratePct: number }

export interface MonthlyCost { loan: number; tax: number; insurance: number; upkeep: number; hoa: number; total: number }

/** Everything a home costs a month at the chosen down payment and rate. */
export function monthlyCost(price: number, choice: Choice, c: Controls, hoa = 0): MonthlyCost {
  const loan = loanPayment(price * (1 - choice.downPct / 100), choice.ratePct);
  const tax = (price * c.tax_pct) / 100 / 12, upkeep = (price * c.upkeep_pct) / 100 / 12;
  return { loan, tax, insurance: c.insurance_month, upkeep, hoa, total: loan + tax + c.insurance_month + upkeep + hoa };
}

export interface CashToClose { need: number; down: number; loan: number; jumbo: boolean }

export function cashToClose(choice: Choice, c: Controls): CashToClose {
  const down = (choice.price * choice.downPct) / 100, loan = choice.price - down;
  return { need: down + (choice.price * c.closing_pct) / 100, down, loan,
           jumbo: c.conforming_limit !== null && loan > c.conforming_limit };
}

export interface Funding { fromCash: number; sold: number; soldShare: number; left: number; short: number }

/** Where the cash to close comes from: cash first, then investments sold. */
export function funding(need: number, m: Money): Funding {
  const free = Math.max(0, m.free);
  const fromCash = Math.min(free, need);
  const sold = Math.min(m.invested, Math.max(0, need - m.free));
  return { fromCash, sold, soldShare: m.invested ? sold / m.invested : 0,
           left: Math.max(0, m.usable - need), short: Math.max(0, need - m.usable) };
}

/** Money that could be used now and at the end of each of the next twelve months, if the invested part
 *  moves by `change` over the year in a straight line. */
export function cashPath(m: Money, change: number): number[] {
  let cash = m.free;
  return [m.usable, ...m.ahead.map((a, i) => (cash += a.added) + m.invested * (1 + (change * (i + 1)) / 12))];
}

export interface Filters { minSqft: number; minLot: number; zip: string | null }

export const matches = (s: Sale, f: Filters): boolean =>
  s.sqft >= f.minSqft && s.lot >= f.minLot && (f.zip === null || s.zip === f.zip);

export function median(values: number[]): number | null {
  if (!values.length) return null;
  const v = [...values].sort((a, b) => a - b), mid = v.length >> 1;
  return v.length % 2 ? v[mid] : (v[mid - 1] + v[mid]) / 2;
}

// ————— the homes a listing alert sent —————

const YARD = /\byard\b/i;
const ROOM = /yard|patio|deck|porch|outdoor|garden|garage|pool|corner lot|cul-de-sac|single story|basement|bonus|guest|in-law/i;
/** A feature about outdoor space, parking or room for people, which the card puts first. */
export const roomy = (feature: string): boolean => ROOM.test(feature);
export const byRoom = (features: string[]): string[] => [...features].sort((a, b) => Number(roomy(b)) - Number(roomy(a)));

export type HomeFilter = "open" | "yard" | "beds" | "cut" | "price";
export const openAhead = (l: ListingRow, today: string): boolean => l.open_day !== null && l.open_day >= today;

/** The filters over the homes, with what each keeps. The yard one uses the lot size set for the sales. */
export function homeFilters(today: string, minLot: number, price: number): { key: HomeFilter; label: string; keep: (l: ListingRow) => boolean }[] {
  return [
    { key: "open", label: "Open house ahead", keep: (l) => openAhead(l, today) },
    { key: "yard", label: "Yard", keep: (l) => (l.lot ?? 0) >= minLot || l.features.some((f) => YARD.test(f)) },
    { key: "beds", label: "4 or more bedrooms", keep: (l) => l.beds >= 4 },
    { key: "cut", label: "Price cut", keep: (l) => l.was !== null },
    { key: "price", label: `At or under ${short(price)}`, keep: (l) => l.price <= price },
  ];
}

/** Newest alert first, then by price. */
export const newestFirst = (rows: ListingRow[]): ListingRow[] =>
  [...rows].sort((a, b) => b.last_seen.localeCompare(a.last_seen) || b.price - a.price);

/** The tag on a home's photo: news about the listing, or nothing for one that is simply for sale. */
export function homeTag(l: ListingRow): string | null {
  if (l.was !== null) return `Price cut ${short(l.was - l.price)}`;
  return { "New Listing": "New listing", "Back on Market": "Back on market" }[l.status] ?? null;
}

export const lotLabel = (lot: number | null): string =>
  lot === null ? "lot not given" : lot >= 10_890 ? acres(lot) : `${count(lot)} lot`;
export const mapUrl = (l: ListingRow): string =>
  `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(`${l.address}, ${l.city} ${l.zip}`)}`;

const whole = new Intl.NumberFormat("en-US", { maximumFractionDigits: 0 });
export const count = (v: number): string => whole.format(v);
export const usd = (v: number): string => `${v < 0 ? "−" : ""}$${whole.format(Math.abs(Math.round(v)))}`;
/** $1.30M, $279k */
export const short = (v: number): string =>
  Math.abs(v) >= 1e6 ? `$${(v / 1e6).toFixed(2)}M` : `$${whole.format(Math.round(v / 1e3))}k`;
export const signedPct = (v: number): string => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v * 100).toFixed(1)}%`;
export const acres = (lot: number): string => `${(lot / 43560).toFixed(2)} acre`;
