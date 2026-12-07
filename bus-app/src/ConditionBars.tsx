// ConditionBars — `hn finance conditions --json`: each measured line as a bar of how close the
// value is to it, and each hand-marked line as a chip. A reading, never an instruction.


export interface ConditionRow {
  id: string; label: string; kind?: string; when?: string | null;
  line?: number | null; value?: number | null; value_date?: string | null;
  met?: boolean | null; distance_pct?: number | null;
  source?: string | null; marked_date?: string | null; problem?: string | null;
}
export interface ConditionsData {
  as_of?: string;
  summary?: { total: number; met: number; not_met: number; unscored: number };
  conditions: ConditionRow[];
}

// A value this far from its line (percent of the line) draws an empty bar.
export const FAR_PCT = 20;

/** 0 = far from the line (or unknown), 1 = on or past it. */
export function closeness(row: ConditionRow): number {
  if (row.met) return 1;
  if (row.distance_pct == null) return 0;
  return Math.max(0, 1 - Math.min(Math.abs(row.distance_pct), FAR_PCT) / FAR_PCT);
}

const num = (v: number) => (Math.abs(v) >= 100 ? v.toLocaleString("en-US", { maximumFractionDigits: 2 }) : String(Number(v.toPrecision(4))));

export default function ConditionBars({ data }: { data: ConditionsData }) {
  const rows = data?.conditions ?? [];
  const measured = rows.filter((r) => r.line != null);
  const marked = rows.filter((r) => r.line == null);
  if (!rows.length) return <div className="empty">No conditions are configured.</div>;
  const s = data.summary;
  return (
    <div className="condition-bars">
      {s && <div className="condition-summary"><b>{s.met}</b> of {s.total} met{data.as_of ? ` · closes through ${data.as_of}` : ""}</div>}
      {measured.map((r) => {
        const c = closeness(r);
        return (
          <div key={r.id} className={`condition-row${r.met ? " met" : c >= 0.9 ? " near" : ""}`} data-id={r.id}>
            <div className="condition-label" title={r.label}>{r.label}</div>
            <div className="condition-track" title={r.when === "above" ? "Met when the value closes above the line" : "Met when the value closes below the line"}>
              <i style={{ width: `${(c * 100).toFixed(1)}%` }} />
            </div>
            <div className="condition-read">
              {r.value != null && r.line != null ? `${num(r.value)} → ${num(r.line)}` : r.problem ?? "not scored"}
              <b>{r.met ? "met" : r.distance_pct != null ? `${Math.abs(r.distance_pct).toFixed(1)}% away` : ""}</b>
            </div>
          </div>
        );
      })}
      {marked.length > 0 && (
        <div className="condition-marked">
          {marked.map((r) => (
            <div key={r.id} className={`condition-chip${r.met ? " met" : ""}`} data-id={r.id}
                 title={[r.source, r.marked_date].filter(Boolean).join(" · ")}>
              <b>{r.met ? "met" : "not met"}</b><span>{r.label}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
