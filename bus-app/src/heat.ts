// Heat color for a signed percent: the theme's gain or loss color, stronger the larger the move.
// One function so every heat surface (sector strip, book map) reads on the same scale.

export interface Heat { background: string; strong: boolean }

/** `pct` is a signed percent; `full` is the move at which the color is strongest. */
export function heat(pct: number | null | undefined, full: number): Heat {
  if (pct == null || !Number.isFinite(pct)) return { background: "transparent", strong: false };
  const t = Math.min(Math.abs(pct) / full, 1);
  const mix = Math.round(14 + 70 * t);  // never invisible, never fully opaque
  const tone = pct < 0 ? "var(--neg)" : "var(--pos)";
  return { background: `color-mix(in srgb, ${tone} ${mix}%, transparent)`, strong: mix >= 55 };
}

export const signedPct = (v: number | null | undefined, digits = 2): string =>
  v == null || !Number.isFinite(v) ? "—" : `${v < 0 ? "−" : "+"}${Math.abs(v).toFixed(digits)}%`;

export const signedUsd = (v: number | null | undefined): string =>
  v == null || !Number.isFinite(v) ? "—"
    : `${v < 0 ? "−" : "+"}$${Math.abs(v).toLocaleString("en-US", { maximumFractionDigits: 0 })}`;

export const tone = (v: number | null | undefined): string =>
  v == null || v === 0 ? "" : v < 0 ? "neg" : "pos";
