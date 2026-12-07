// PrintStrip — the held names' next earnings reports (`hn finance watch --only prints --json`) on
// one line from today out to ninety days: a marker per name at its date, solid when the date is
// confirmed and hollow when it is estimated from the filing cadence. A table of the same rows hides
// what the line shows at once: which reports are close, and which cluster in the same week.

import { useTipCard } from "./tips";
import TipNote, { TIP_NOTE_HEIGHT, TIP_NOTE_WIDTH } from "./TipNote";

export interface PrintRow { symbol: string; estimate: string; days_out: number | null; confirmed: boolean }

export const HORIZON_DAYS = 90;
export const LABELED = 4;
const TICKS = [0, 30, 60, 90];

/** The date inside an estimate string ("≈ 2027-01-23 (est. …)"), as "Jan 23"; else the string. */
export function printDate(estimate: string): string {
  const m = /(\d{4})-(\d{2})-(\d{2})/.exec(estimate ?? "");
  if (!m) return estimate ?? "";
  return new Date(Number(m[1]), Number(m[2]) - 1, Number(m[3])).toLocaleDateString("en-US", { month: "short", day: "numeric" });
}

/** The reports inside the horizon, soonest first, and how many fall outside it or have no date. */
export function onStrip(rows: PrintRow[]): { shown: PrintRow[]; beyond: number; undated: number } {
  const dated = rows.filter((r) => r.days_out != null && r.days_out >= 0);
  const shown = dated.filter((r) => (r.days_out as number) <= HORIZON_DAYS).sort((a, b) => (a.days_out as number) - (b.days_out as number));
  return { shown, beyond: dated.length - shown.length, undated: rows.length - dated.length };
}

export default function PrintStrip({ data }: { data: PrintRow[] }) {
  const tip = useTipCard(TIP_NOTE_WIDTH, TIP_NOTE_HEIGHT);
  const rows = Array.isArray(data) ? data : [];
  const { shown, beyond, undated } = onStrip(rows);
  if (!rows.length) return <div className="empty">No upcoming reports for held names.</div>;
  const hovered = tip.hover && shown.find((r) => r.symbol === tip.hover!.key);
  const left = (days: number) => `${(days / HORIZON_DAYS) * 100}%`;
  return (
    <div className="print-strip">
      <div className="print-line">
        {TICKS.map((t) => <em key={t} style={{ left: left(t) }}>{t === 0 ? "today" : `${t}d`}</em>)}
        {shown.map((r, i) => (
          <div key={r.symbol} className={`print-mark${r.confirmed ? " confirmed" : ""}${i < LABELED ? ` labeled row-${i % 2}` : ""}`}
               style={{ left: left(r.days_out as number) }} tabIndex={0} data-symbol={r.symbol} {...tip.bind(r.symbol, () => {})}>
            <i />
            {i < LABELED && <span><b>{r.symbol}</b> {printDate(r.estimate)}</span>}
          </div>
        ))}
      </div>
      <div className="print-key">
        <span><i className="confirmed" /> confirmed</span><span><i /> estimated</span>
        <span>{shown.length} in the next {HORIZON_DAYS} days{beyond ? ` · ${beyond} later` : ""}{undated ? ` · ${undated} undated` : ""}</span>
      </div>
      {tip.hover && hovered && (
        <TipNote name={hovered.symbol} pos={tip.hover.pos}
                 lines={[hovered.estimate, `${hovered.days_out} days out`, hovered.confirmed ? "date confirmed by the company" : "date estimated"]} />
      )}
    </div>
  );
}
