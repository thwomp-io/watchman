// RailBoard — sections of `hn finance global --json` as heat tiles instead of tables: one tile per
// instrument, colored by its move, sorted weakest first. A venue that is not trading is hatched and
// names the session its number is from, so a completed close is never read as a live move.

import type { GlobalQuote } from "./generated/contracts";
import { heat, signedPct } from "./heat";

export interface CryptoRow { symbol: string; name: string; price: number; change_24h_pct: number | null; change_7d_pct: number | null; stale?: boolean }
export interface GlobalPayload { rails?: Record<string, GlobalQuote[]>; crypto?: CryptoRow[] }
export interface Tile { key: string; name: string; detail: string; price: number | null; pct: number | null; live: boolean; sub: string }

// The move at which a section's color is strongest. Markets differ in how far a normal day goes:
// a 1% day is large for a currency and small for crude.
export const FULL_MOVE: Record<string, number> = { futures: 3, asia: 4, europe: 3, oil: 4, metals: 3, fx: 1, rates: 2, crypto: 10 };
const LABELS: Record<string, string> = { futures: "US futures", asia: "Asia", europe: "Europe", oil: "Oil", metals: "Metals", fx: "FX", rates: "Rates", crypto: "Crypto · 24h" };

const level = (v: number | null): string =>
  v == null ? "—" : v.toLocaleString("en-US", v >= 1000 ? { maximumFractionDigits: 0 } : { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** One section's tiles. `futures` keeps only dated contracts (the rail also carries a yield and two
 *  volatility readings, whose percent change is not a market's move); crypto rows are mapped onto
 *  the same shape with the 7-day change as the second line. */
export function tilesFor(section: string, data: GlobalPayload): Tile[] {
  if (section === "crypto") {
    return (data.crypto ?? []).map((c) => ({
      key: c.symbol, name: c.name, detail: "", price: c.price, pct: c.change_24h_pct, live: !c.stale,
      sub: c.change_7d_pct == null ? "" : `7d ${signedPct(c.change_7d_pct, 1)}`,
    })).sort((a, b) => (a.pct ?? 0) - (b.pct ?? 0));
  }
  const rows = (data.rails?.[section] ?? []).filter((q) => section !== "futures" || q.contract != null);
  return rows.filter((q) => q.price != null && q.symbol !== "BTC-USD").map((q) => {
    const [name, month] = q.name.split(" · ");
    return {
      key: q.symbol, name, detail: month ?? "", price: q.price ?? null, pct: q.change_pct ?? null,
      live: q.live === true, sub: q.live === true ? "live" : q.session_label ?? "",
    };
  }).sort((a, b) => (a.pct ?? 0) - (b.pct ?? 0));
}

export default function RailBoard({ data, sections, compact }: { data: GlobalPayload; sections: string[]; compact?: boolean }) {
  const shown = (sections.length ? sections : Object.keys(data?.rails ?? {})).map((s) => ({ s, tiles: tilesFor(s, data ?? {}) })).filter((g) => g.tiles.length);
  if (!shown.length) return <div className="empty">No rows for these sections in this read.</div>;
  return (
    <div className={`rail-board${compact ? " compact" : ""}`}>
      {shown.map(({ s, tiles }) => (
        <div key={s} className="rail-group" data-section={s} style={compact ? { flexGrow: tiles.length } : undefined}>
          <div className="rail-group-head">{LABELS[s] ?? s}</div>
          <div className="rail-tiles">
            {tiles.map((t) => {
              const h = heat(t.pct, FULL_MOVE[s] ?? 3);
              return (
                <div key={t.key} className={`rail-tile${h.strong ? " strong" : ""}${t.live ? "" : " closed"}`} style={{ backgroundColor: h.background }}
                     data-symbol={t.key} title={`${t.name}${t.detail ? ` · ${t.detail}` : ""} · ${level(t.price)} · ${t.sub}`}>
                  <div className="rail-tile-name"><b>{t.name}</b><span>{[level(t.price), t.detail, compact && t.live ? "" : t.sub].filter(Boolean).join(" · ")}</span></div>
                  <strong>{signedPct(t.pct)}</strong>
                </div>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );
}
