// ProjectionTiles — the Projections tab:
// one loot-card tile per name, classified by the ENGINE's rarity ladder (12mo mid-corner return:
// rare ≈ conservative ballast · epic · legendary — the "hunt by item level" convention). Hover or
// focus a tile → the scenario grid as an item-description tooltip: rarity-colored name, item-level
// line, white stat lines, the horizon table in effect-green/red, gold flavor text carrying the
// EPS basis + provenance. Click → DocPopup on the research artifact.
//
// The tooltip renders through a PORTAL at document.body with fixed positioning from the tile's
// rect — never clipped by widget overflow (an in-tile absolute tooltip clips against the widget
// container). The panel is self-contained dark (its own bg, like the noir SVGs) so it reads
// identically on every console theme. Data contract = `hn finance projections --json`; rarity and
// item_level are ENGINE fields — the UI never re-derives them (one classification, every surface).

import { useState } from "react";
import { createPortal } from "react-dom";
import { FilterChips } from "./FilterChips";
import { useTipCard, type TipPos } from "./tips";
import DocPopup from "./DocPopup";

export interface HorizonRow {
  horizon: string;
  years: number;
  tier: "estimate" | "sketch";
  price: { low: number; mid: number; high: number };
  return_pct: { low: number; mid: number; high: number };
}

export interface Ruling {
  kind: "declined" | "no-new-money" | "waiting";
  date: string;
  quote: string;
  source: string;
}

export interface Projection {
  symbol: string;
  price: number;
  price_source: "live" | "close" | "last trade" | "ref" | "last close";
  price_basis?: string; // what the price is: "live", "close 2026-01-05" (the official close), …
  fwd_eps: number;
  eps_basis: string;
  fwd_multiple_now: number | null;
  growth_pct_low: number;
  growth_pct_high: number;
  mult_low: number;
  mult_mid: number;
  mult_high: number;
  as_of: string;
  provenance: string;
  notes: string | null;
  screen_note: string | null;
  // The owner's decision on the name, apart from the values screen. Absent from an older engine.
  ruling?: Ruling | null;
  sector?: string | null;
  defensive?: boolean; // on the defensive roster: a tag, never a color or a level
  stale: boolean;
  // The company reported after as_of (the numbers predate a print): true / false, or null when the
  // filings could not decide it, with the reason in overtaken_unchecked. Absent from an older engine.
  overtaken?: boolean | null;
  overtaken_by?: { form: string; filed: string; accession: string; basis: string } | null;
  overtaken_unchecked?: string;
  // The same in one word. "unchecked" = looked up and not decidable (the tile says so); "pending" =
  // not looked up yet (a new entry, or an install that never ran the check: the item card says so).
  print_check?: "overtaken" | "current" | "unchecked" | "pending";
  // The true 52-week closing range (null until the engine has stored the bars), where the multiple
  // band came from, and any split with an ex-date after as_of (the per-share numbers predate it).
  range_52w?: { low: number; low_date: string; high: number; high_date: string } | null;
  band_source?: string;
  split_since?: { ex_date: string; ratio: number }[];
  held: boolean;
  item_level: number;
  rarity: string; // legendary | epic | rare | common | poor (engine ladder)
  basis?: number;
  basis_return_pct?: number;
  grid: HorizonRow[];
}

export interface ProjectionData {
  projections: Projection[];
  summary?: {
    total: number; held: number; stale: number; overtaken?: number; unchecked?: number;
    by_rarity?: Record<string, number>;
  };
  disclaimer?: string;
}

const RARITY_ORDER = ["legendary", "epic", "rare", "common", "poor"];
// An overtaken entry has no rarity to show: its item level rests on numbers a print replaced. It
// sits in its own "pre-print" group, out of the rarity counts and after the fresh tiles in a pane.
const PRE_PRINT = "pre-print";
// A declined name is not on offer whatever its level: its own group, out of the rarity counts too.
const DECLINED = "declined";
const isDeclined = (p: Projection) => p.ruling?.kind === "declined";
const groupOf = (p: Projection) => (isDeclined(p) ? DECLINED : p.overtaken ? PRE_PRINT : p.rarity);
const tone = (p: Projection) => (p.overtaken ? "preprint" : p.rarity);
const NO_SECTOR = "No sector yet";
const RULING_LABEL: Record<Ruling["kind"], string> = {
  declined: "Declined", "no-new-money": "No new money", waiting: "Waiting",
};

/** The ruling as a chip on a tile; the whole of it is in the item card. */
export function RulingChip({ ruling }: { ruling?: Ruling | null }) {
  if (!ruling) return null;
  return <em className="ruling-chip" title={`${ruling.date}: “${ruling.quote}”`}>{RULING_LABEL[ruling.kind]}</em>;
}

/** The ruling in an item card: kind, date, the words and where they are recorded. */
export function RulingLine({ ruling }: { ruling?: Ruling | null }) {
  if (!ruling) return null;
  return (
    <div className="item-tip-ruling">
      <b>{RULING_LABEL[ruling.kind]}</b> {ruling.date}: “{ruling.quote}”
      <span className="item-tip-ruling-source">{ruling.source.split("/").pop()}</span>
    </div>
  );
}

interface Pane { title: string; items: Projection[] }

/** The tab's usual order: held, then the names on offer, the declined, the screened. A held name is
 *  always under held, and the values screen outranks a ruling. */
function byStatus(tiles: Projection[]): Pane[] {
  const open = tiles.filter((t) => !t.held && !t.screen_note);
  return [
    { title: "Held positions", items: tiles.filter((t) => t.held) },
    { title: "In-play targets — unheld, screen-clear", items: open.filter((t) => !isDeclined(t)) },
    { title: "Declined", items: open.filter(isDeclined) },
    { title: "Screen-gated — screened-out or undecided (research only)",
      items: tiles.filter((t) => !t.held && t.screen_note) },
  ];
}

/** One pane per sector, alphabetical, the names with none last; inside each, the usual order. */
function bySector(tiles: Projection[]): Pane[] {
  const ordered = byStatus(tiles).flatMap((p) => p.items);
  const names = [...new Set(ordered.map((t) => t.sector || NO_SECTOR))].sort((a, b) =>
    Number(a === NO_SECTOR) - Number(b === NO_SECTOR) || a.localeCompare(b));
  return names.map((title) => ({ title, items: ordered.filter((t) => (t.sector || NO_SECTOR) === title) }));
}
// Whole percents on the tile, so three of them fit one line; the item card has the decimals.
const whole = (v: number) => { const n = Math.round(v); return `${n > 0 ? "+" : ""}${n === 0 ? 0 : n}%`; };
const PRICE_LABEL: Record<Projection["price_source"], string> = {
  live: "Live", close: "Close", "last trade": "Last trade", ref: "Ref price", "last close": "Last close",
};
const money = (v: number) => v.toLocaleString(undefined, { maximumFractionDigits: 2 });
const pct = (v: number) => `${v >= 0 ? "+" : ""}${v.toFixed(1)}%`;

function ItemTooltip({ p, pos }: { p: Projection; pos: TipPos }) {
  return createPortal(
    <div
      className={`item-tip rarity-${tone(p)}`}
      style={{ left: pos.left, top: pos.top }}
      role="tooltip"
    >
      <div className="item-tip-name">{p.symbol}</div>
      {p.overtaken && p.overtaken_by ? (
        <div className="item-tip-preprint">
          Pre-print — {p.overtaken_by.form} filed {p.overtaken_by.filed}. These numbers are from before it.
        </div>
      ) : (
        <div className="item-tip-ilvl">Item Level {p.item_level}</div>
      )}
      <div className="item-tip-bind">
        {p.held ? "Status: Held" : "Status: Watchlist"}
        <span className="item-tip-slot">
          {p.price_source === "close" && p.price_basis ? `${p.price_basis.slice(6)} close` : PRICE_LABEL[p.price_source]}
        </span>
      </div>
      {(p.sector || p.defensive) && (
        <div className="item-tip-stat">{[p.sector, p.defensive && "defensive"].filter(Boolean).join(" · ")}</div>
      )}
      {p.screen_note && <div className="item-tip-screen">⊘ {p.screen_note}</div>}
      <RulingLine ruling={p.ruling} />
      <div className="item-tip-stat">
        ${p.price.toLocaleString(undefined, { minimumFractionDigits: 2 })}
        {p.fwd_multiple_now != null && ` · ${p.fwd_multiple_now}x forward`}
        {` on $${p.fwd_eps}/sh`}
      </div>
      <div className="item-tip-stat">
        +{p.growth_pct_low}–{p.growth_pct_high}% Earnings Growth /yr
      </div>
      <div className="item-tip-stat">
        Multiple band {p.mult_low} / {p.mult_mid} / {p.mult_high}x
        {p.band_source === "bars" && " (from its 52-week closes)"}
      </div>
      {p.range_52w && (
        <div className="item-tip-stat">
          {"52-week closes $" + money(p.range_52w.low) + " (" + p.range_52w.low_date + ") to $" +
            money(p.range_52w.high) + " (" + p.range_52w.high_date + ")"}
        </div>
      )}
      {p.held && p.basis != null && (
        <div className="item-tip-stat">
          Basis ${p.basis.toLocaleString(undefined, { minimumFractionDigits: 2 })}
          {p.basis_return_pct != null && (
            <span className={p.basis_return_pct >= 0 ? "pos" : "neg"}> ({pct(p.basis_return_pct)})</span>
          )}
        </div>
      )}
      <table className="item-tip-grid">
        <thead>
          <tr>
            <th />
            <th>Low</th>
            <th>Mid</th>
            <th>High</th>
          </tr>
        </thead>
        <tbody>
          {p.grid.map((row) => (
            <tr key={row.horizon} className={row.tier === "sketch" ? "tier-sketch" : ""}>
              <td>
                {row.horizon}
                {row.tier === "sketch" && <em className="tier-chip">sketch</em>}
              </td>
              {(["low", "mid", "high"] as const).map((c) => (
                <td key={c} className={row.return_pct[c] >= 0 ? "pos" : "neg"}>
                  {pct(row.return_pct[c])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {p.stale && <div className="item-tip-warn">Params stale — re-anchor at the next print</div>}
      {(p.split_since ?? []).map((sp) => (
        <div key={sp.ex_date} className="item-tip-warn">
          Split {sp.ratio}-for-1 on {sp.ex_date}, after this entry was written: its per-share numbers predate it
        </div>
      ))}
      {p.overtaken == null && p.overtaken_unchecked && (
        <div className="item-tip-warn">Print check: {p.overtaken_unchecked}</div>
      )}
      <div className="item-tip-flavor">
        "{p.eps_basis}"
      </div>
      <div className="item-tip-source">{p.provenance.split("/").pop()} · as of {p.as_of}</div>
    </div>,
    document.body,
  );
}

// The card and its two-tap rule on touch are `useTipCard` (tips.ts): first tap shows the item card,
// the second on the same tile opens the research doc.
export default function ProjectionTiles({ data }: { data: ProjectionData }) {
  const [openDoc, setOpenDoc] = useState<string | null>(null);
  const tip = useTipCard();
  const hover = tip.hover;
  // Rarity filter: null = All. Clicking the active tier toggles back to All.
  const [rarityFilter, setRarityFilter] = useState<string | null>(null);
  const [sectors, setSectors] = useState(false);
  const tiles = data?.projections ?? [];

  if (tiles.length === 0) {
    return (
      <p className="projections-empty">
        No projection params yet — entries are authored in{" "}
        <code>finance/reference/projection-params.yaml</code> at research/grade time.
      </p>
    );
  }

  // Counts come from the tiles themselves so the chips always agree with what's filterable
  // (summary.by_rarity is the engine's copy of the same census — kept as the contract, not the source).
  const counts: Record<string, number> = {};
  for (const t of tiles) counts[groupOf(t)] = (counts[groupOf(t)] ?? 0) + 1;
  const shown = rarityFilter ? tiles.filter((t) => groupOf(t) === rarityFilter) : tiles;
  // Fresh tiles first in every pane, overtaken ones after them (the engine's order within each).
  const visible = [...shown.filter((t) => !t.overtaken), ...shown.filter((t) => t.overtaken)];

  return (
    <div className="projections">
      <div className="projections-chips" role="tablist" aria-label="Filter by rarity">
        <FilterChips
          all={{ label: "all", count: tiles.length, className: "rarity-all" }}
          value={rarityFilter} onChange={setRarityFilter}
          options={[...RARITY_ORDER, PRE_PRINT, DECLINED].filter((r) => counts[r]).map((r) => ({
            key: r, count: counts[r], className: `rarity-${r === PRE_PRINT || r === DECLINED ? "preprint" : r}`,
            title: r === PRE_PRINT ? "The company has reported since the entry was written" : undefined,
          }))}
        />
        <button type="button" className={`projection-chip projections-sectors${sectors ? " active" : ""}`}
                aria-pressed={sectors} onClick={() => setSectors(!sectors)}>
          Group by sector
        </button>
      </div>
      {/* The tri-pane scrolls as ONE body under the fixed chip row (the widget container is
          overflow:hidden with a definite height, so without a scroll container every tile past
          the fold is simply unreachable — invisible at ~30-70 entries, a hard bug once the bank
          passed ~130). The chips + disclaimer stay put; only the panes scroll. Holdings scrolls
          its single grid directly; three stacked panes need the shared parent to own it. */}
      <div className="projections-body">
      {(sectors ? bySector(visible) : byStatus(visible))
        .filter((pane) => pane.items.length > 0)
        .map((pane) => (
          <section key={pane.title} className="projections-pane">
            <h4 className="projections-pane-title">{pane.title}{sectors && ` · ${pane.items.length}`}</h4>
            <div className="projections-grid">
              {pane.items.map((p) => {
          return (
            <button
              key={p.symbol}
              className={`projection-tile rarity-${tone(p)}${p.overtaken ? " overtaken" : ""}${isDeclined(p) ? " declined" : ""}${p.stale ? " stale" : ""}`}
              {...tip.bind(p.symbol, () => setOpenDoc(p.provenance))}
              aria-label={
                p.overtaken
                  ? `${p.symbol} — pre-print, the company reported ${p.overtaken_by?.filed ?? "since"}; click to open the research artifact`
                  : `${p.symbol} — item level ${p.item_level}, ${p.rarity}; click to open the research artifact`
              }
            >
              <div className="projection-head">
                <strong className="projection-sym">{p.symbol}</strong>
                {p.held && <span className="projection-held">HELD</span>}
                {p.screen_note && <span className="projection-screened" title={p.screen_note}>⊘</span>}
                {p.defensive && <span className="projection-defensive">defensive</span>}
                <span className="projection-ilvl">{p.overtaken ? "pre-print" : `ilvl ${p.item_level}`}</span>
              </div>
              <div className="projection-year">
                {(() => {
                  const yr = p.grid.find((r) => r.horizon === "12mo");
                  return yr ? (
                    <>
                      12mo{" "}
                      <span className={yr.return_pct.low >= 0 ? "pos" : "neg"}>{whole(yr.return_pct.low)}</span>
                      {" / "}
                      <b className={yr.return_pct.mid >= 0 ? "pos" : "neg"}>{whole(yr.return_pct.mid)}</b>
                      {" / "}
                      <span className={yr.return_pct.high >= 0 ? "pos" : "neg"}>{whole(yr.return_pct.high)}</span>
                    </>
                  ) : null;
                })()}
              </div>
              <div className="projection-sub projection-facts">
                <span>
                  ${p.price.toLocaleString(undefined, { minimumFractionDigits: 2 })}
                  {p.fwd_multiple_now != null && ` · fwd ${p.fwd_multiple_now}x`}
                </span>
                <RulingChip ruling={p.ruling} />
                {p.stale && <em className="stale-chip">stale</em>}
                {(p.split_since ?? []).length > 0 && (
                  <em className="stale-chip" title="A split since the entry was written">split</em>
                )}
                {p.print_check === "unchecked" && (
                  <em className="stale-chip" title={p.overtaken_unchecked}>unchecked</em>
                )}
              </div>
            </button>
              );
              })}
            </div>
          </section>
        ))}
      </div>
      {hover && (() => {
        const p = tiles.find((t) => t.symbol === hover.key);
        return p ? <ItemTooltip p={p} pos={hover.pos} /> : null;
      })()}
      {data?.disclaimer && <p className="projections-disclaimer">{data.disclaimer}</p>}
      {openDoc && <DocPopup doc={openDoc} onClose={() => setOpenDoc(null)} />}
    </div>
  );
}
