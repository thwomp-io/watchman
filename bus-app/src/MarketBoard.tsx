// MarketBoard — three views of `hn finance market --json` that say what kind of day the tape had
// underneath the index. PairCards sets two legs side by side and states the gap (the verb writes
// the sentence; this draws it). SectorBars ranks the sectors on one zero line with the index's own
// move drawn through them. QuoteTiles colors a group of instruments by the day. Together they
// replace a row of single-number tiles and five tables that all showed the same column.

import type { MarketOverview, MarketPair, MarketQuote } from "./generated/contracts";
import { heat, signedPct, tone } from "./heat";

/** Where the zero line sits (percent from the left) and how many percent of width one unit takes,
 *  so the largest loss and the largest gain both fit. `floor` is the smallest move the scale is
 *  drawn for: without it a day of hundredths would fill the track like a day of whole points. */
export function zeroScale(values: (number | null | undefined)[], floor = 0): { zero: number; per: number } {
  const vs = values.filter((v): v is number => v != null && Number.isFinite(v));
  let loss = Math.max(0, ...vs.map((v) => -v));
  let gain = Math.max(0, ...vs.map((v) => v));
  if (!loss && !gain) return { zero: 50, per: 0 };
  if (loss) loss = Math.max(loss, floor);
  if (gain) gain = Math.max(gain, floor);
  const zero = Math.min(92, Math.max(8, (loss / (loss + gain)) * 100));
  const per = Math.min(loss ? zero / loss : Infinity, gain ? (100 - zero) / gain : Infinity);
  return { zero, per };
}

function Bar({ value, zero, per }: { value: number | null | undefined; zero: number; per: number }) {
  const w = value == null ? 0 : Math.abs(value) * per;
  return (
    <div className="mkt-track">
      <u style={{ left: `${zero}%` }} />
      {value != null && value !== 0 && (
        <i className={tone(value)} style={value < 0 ? { right: `${100 - zero}%`, width: `${w}%` } : { left: `${zero}%`, width: `${w}%` }} />
      )}
    </div>
  );
}

const PAIR_FLOOR = 0.5;  // percent: the smallest move a pair's track is scaled to

function PairCard({ pair }: { pair: MarketPair }) {
  const { zero, per } = zeroScale([pair.a_pct, pair.b_pct], PAIR_FLOOR);
  const legs: [string, number | null | undefined][] = [[pair.a_label, pair.a_pct], [pair.b_label, pair.b_pct]];
  return (
    <div className="pair-card" data-pair={pair.key}>
      <div className="pair-title">{pair.title}</div>
      {legs.map(([label, pct]) => (
        <div key={label} className="pair-leg">
          <span>{label}</span>
          <Bar value={pct} zero={zero} per={per} />
          <b className={tone(pct)}>{signedPct(pct)}</b>
        </div>
      ))}
      {pair.gap_pct == null ? <div className="pair-say">a leg has no quote in this read</div> : (
        <>
          <div className="pair-say">{pair.sentence}</div>
          {pair.gap_pct !== 0 && <div className="pair-gap">{Math.abs(pair.gap_pct).toFixed(2)} pts</div>}
        </>
      )}
    </div>
  );
}

export function PairCards({ data }: { data: MarketOverview }) {
  const pairs = data?.pairs ?? [];
  if (!pairs.length) return <div className="empty">No comparisons in this read.</div>;
  const b = data.breadth;
  return (
    <div className="pair-cards">
      <div className="mkt-basis">
        {[data.price_basis, b ? `sectors up ${b.sectors_advancing} · down ${b.sectors_declining}` : ""].filter(Boolean).join(" · ")}
      </div>
      <div className="pair-row">{pairs.map((p) => <PairCard key={p.key} pair={p} />)}</div>
    </div>
  );
}

export function SectorBars({ data }: { data: MarketOverview }) {
  const rows = [...(data?.sectors ?? [])].filter((s) => s.day_change_pct != null)
    .sort((a, b) => (a.day_change_pct ?? 0) - (b.day_change_pct ?? 0));
  if (!rows.length) return <div className="empty">No sector rows in this read.</div>;
  const index = data.breadth?.spy_pct ?? null;
  const { zero, per } = zeroScale([...rows.map((r) => r.day_change_pct), index]);
  const indexLeft = index == null ? null : zero + index * per;
  return (
    <div className="sector-bars">
      <div className="sector-bar-row sector-bar-key" aria-hidden="true">
        <span />
        <div className="mkt-track">
          {indexLeft != null && <em style={{ left: `${indexLeft}%` }}>S&amp;P {signedPct(index)}</em>}
        </div>
        <span />
      </div>
      {rows.map((s) => (
        <div key={s.symbol} className="sector-bar-row" data-symbol={s.symbol} title={`${s.symbol} · ${s.label}`}>
          <span>{s.label}</span>
          <div className="mkt-track">
            <u style={{ left: `${zero}%` }} />
            {indexLeft != null && <s style={{ left: `${indexLeft}%` }} />}
            <i className={tone(s.day_change_pct)}
               style={(s.day_change_pct ?? 0) < 0
                 ? { right: `${100 - zero}%`, width: `${Math.abs(s.day_change_pct ?? 0) * per}%` }
                 : { left: `${zero}%`, width: `${(s.day_change_pct ?? 0) * per}%` }} />
          </div>
          <b className={tone(s.day_change_pct)}>{signedPct(s.day_change_pct)}</b>
        </div>
      ))}
    </div>
  );
}

// The move at which a group's color is strongest: a 1% day is large for a bond fund and ordinary
// for a single stock.
export const GROUP_FULL: Record<string, number> = { indices: 3, sectors: 4, megacap: 6, semis: 6, credit: 1.5, rates: 1.5 };
type GroupKey = "indices" | "sectors" | "megacap" | "semis" | "credit" | "rates";

/** The tiles for the named groups, each symbol once (a fund can sit in two groups). `ranked` sorts
 *  them weakest first; otherwise they keep the read's order, which keeps like funds together. */
export function quoteTiles(data: MarketOverview, groups: string[], ranked: boolean): MarketQuote[] {
  const seen = new Set<string>();
  const rows = groups.flatMap((g) => (data?.[g as GroupKey] ?? []) as MarketQuote[])
    .filter((q) => q.day_change_pct != null && !seen.has(q.symbol) && seen.add(q.symbol));
  return ranked ? rows.sort((a, b) => (a.day_change_pct ?? 0) - (b.day_change_pct ?? 0)) : rows;
}

const price = (v: number | null | undefined): string =>
  v == null ? "—" : v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** `compact` is the one-line strip for funds (symbol, move, what it is); the full tile shows the
 *  price instead, for names a reader knows by their symbol. */
export function QuoteTiles({ data, groups, compact }: { data: MarketOverview; groups: string[]; compact?: boolean }) {
  const tiles = quoteTiles(data, groups, !compact);
  if (!tiles.length) return <div className="empty">No rows for these groups in this read.</div>;
  return (
    <div className={`quote-tiles${compact ? " compact" : ""}`}>
      {tiles.map((q) => {
        const h = heat(q.day_change_pct, GROUP_FULL[q.group] ?? 3);
        return (
          <div key={q.symbol} className={`quote-tile${h.strong ? " strong" : ""}`} style={{ backgroundColor: h.background }}
               data-symbol={q.symbol} title={`${q.symbol} · ${q.label} · ${price(q.price)}`}>
            <b>{q.symbol}</b>
            <strong>{signedPct(q.day_change_pct)}</strong>
            <span>{compact ? q.label : price(q.price)}</span>
          </div>
        );
      })}
    </div>
  );
}
