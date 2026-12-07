// IndexCards — `hn finance market --json --trend N` as one card per index: the day's move, a line
// of its recent closes, and how far it sits below its one-year closing high. A sector strip under
// the cards colors the day by sector. The table this replaces showed the same day move with no
// sense of where the index stands.

import type { MarketOverview, MarketQuote } from "./generated/contracts";
import { heat, signedPct, tone } from "./heat";

// Marks on the distance bar: the conventional names for a decline from a high.
export const DRAWDOWN_MARKS = [10, 20, 30];

/** Points for a closes line in a `width`×`height` box, oldest at the left. */
export function sparkPoints(closes: number[], width: number, height: number): string {
  if (closes.length < 2) return "";
  const lo = Math.min(...closes), hi = Math.max(...closes);
  const span = hi - lo || 1;
  return closes
    .map((c, i) => `${((i / (closes.length - 1)) * width).toFixed(1)},${(height - ((c - lo) / span) * height).toFixed(1)}`)
    .join(" ");
}

/** The cards to show: the named symbols in that order, else every row that carries a trend. */
export function pickCards(data: MarketOverview, symbols: string[]): MarketQuote[] {
  const rows = [...(data.indices ?? []), ...(data.semis ?? [])];
  if (symbols.length) {
    return symbols.flatMap((s) => rows.find((r) => r.symbol === s) ?? []);
  }
  return rows.filter((r) => r.trend != null);
}

/** The marks a dashboard asked for (`"options": {"marks": [5, 10, 15]}`): positive percents below
 *  the high, ascending, the last one the bar's full width. Anything unreadable falls back to the
 *  defaults. */
export function parseMarks(value: unknown): number[] {
  if (!Array.isArray(value)) return DRAWDOWN_MARKS;
  const marks = value.map(Number).filter((n) => Number.isFinite(n) && n > 0).sort((a, b) => a - b);
  return marks.length ? marks : DRAWDOWN_MARKS;
}

function Card({ row, marks }: { row: MarketQuote; marks: number[] }) {
  const W = 200, H = 48;
  const closes = row.trend?.closes ?? [];
  const pts = sparkPoints(closes, W, H);
  const dd = row.trend?.from_high_pct ?? null;
  const BAR_FULL = marks[marks.length - 1];
  const fill = dd == null ? 0 : Math.min(Math.abs(dd), BAR_FULL) / BAR_FULL;
  return (
    <div className="index-card" data-symbol={row.symbol}>
      <div className="index-card-head"><b>{row.symbol}</b><span>{row.label}</span></div>
      <div className="index-card-move">
        <span className={`index-card-pct ${tone(row.day_change_pct)}`}>{signedPct(row.day_change_pct)}</span>
        <span className="index-card-price">{row.price != null ? row.price.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "—"}</span>
      </div>
      {pts ? (
        <>
          <div className="index-card-cap">{closes.length} sessions</div>
          <svg className={`index-card-spark ${tone(row.day_change_pct)}`} viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none" aria-hidden="true">
            <polygon points={`0,${H} ${pts} ${W},${H}`} />
            <polyline points={pts} />
          </svg>
        </>
      ) : <div className="index-card-cap">no daily closes</div>}
      {dd != null && (
        <div className="index-card-dd" title={row.trend?.high_date ? `Highest close of the past year: ${row.trend.high} on ${row.trend.high_date}` : "At its highest close of the past year"}>
          <div className="index-card-cap"><span>from 1-yr high</span><b className={dd < 0 ? "neg" : ""}>{dd === 0 ? "at the high" : `${dd.toFixed(1)}%`}</b></div>
          <div className="dd-bar">
            <i style={{ width: `${(fill * 100).toFixed(1)}%` }} />
            {marks.map((m) => <u key={m} style={{ left: `${(m / BAR_FULL) * 100}%` }} data-mark={`−${m}`} />)}
          </div>
        </div>
      )}
    </div>
  );
}

/** `sectors: false` leaves the strip out, for a tab that draws the sectors another way. */
export default function IndexCards({ data, symbols, sectors: withSectors = true, marks = DRAWDOWN_MARKS }: { data: MarketOverview; symbols: string[]; sectors?: boolean; marks?: number[] }) {
  const cards = pickCards(data, symbols);
  const sectors = !withSectors ? [] : [...(data.sectors ?? [])].filter((s) => s.day_change_pct != null)
    .sort((a, b) => (a.day_change_pct ?? 0) - (b.day_change_pct ?? 0));
  if (!cards.length && !sectors.length) return <div className="empty">No market rows in this read.</div>;
  return (
    <div className="index-cards">
      {data.price_basis && <div className="index-cards-basis">{data.price_basis} · official closes</div>}
      <div className="index-card-row">{cards.map((r) => <Card key={r.symbol} row={r} marks={marks} />)}</div>
      {sectors.length > 0 && (
        <div className="sector-strip" aria-label="Sectors, the day's move">
          {sectors.map((s) => {
            const h = heat(s.day_change_pct, 4);
            return (
              <div key={s.symbol} className={`sector-cell${h.strong ? " strong" : ""}`} style={{ backgroundColor: h.background }} title={`${s.symbol} · ${s.label}`}>
                <span>{s.label}</span><b>{signedPct(s.day_change_pct)}</b>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
