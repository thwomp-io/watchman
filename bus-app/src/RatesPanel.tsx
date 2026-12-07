// RatesPanel — the rates half of `hn finance global --json`: the Treasury curve drawn against the
// prior day, its spreads, and the move fed funds futures price at each coming meeting.

export interface CurveRow { tenor: string; label: string; yield_pct: number; chg_bp: number | null }
export interface Curve {
  as_of: string; prior_date?: string | null; rows: CurveRow[];
  spreads_bp?: Record<string, number>; spread_changes_bp?: Record<string, number>;
}
export interface Meeting { decision_date: string; rate_after: number; move_bp: number; priced: number; label: string }
export interface FedPath { as_of?: string; rate_now?: number | null; meetings: Meeting[] }
export interface RatesData { curve?: Curve | null; fed_path?: FedPath | null }

const W = 520, H = 190, PAD = { l: 38, r: 18, t: 26, b: 40 };

/** Screen points for today's curve and the prior day's, on one scale. Tenors are evenly spaced:
 *  the shape between neighbours is the reading, not the years between them. */
export function curvePoints(rows: CurveRow[]): { now: [number, number][]; prior: [number, number][]; lo: number; hi: number } {
  const today = rows.map((r) => r.yield_pct);
  const before = rows.map((r) => r.yield_pct - (r.chg_bp ?? 0) / 100);
  const lo = Math.min(...today, ...before) - 0.06, hi = Math.max(...today, ...before) + 0.06;
  const x = (i: number) => PAD.l + (rows.length > 1 ? (i / (rows.length - 1)) * (W - PAD.l - PAD.r) : 0);
  const y = (v: number) => PAD.t + (1 - (v - lo) / (hi - lo || 1)) * (H - PAD.t - PAD.b);
  return { now: today.map((v, i) => [x(i), y(v)]), prior: before.map((v, i) => [x(i), y(v)]), lo, hi };
}

const bp = (v: number | null | undefined): string => (v == null ? "—" : `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(0)}bp`);
const line = (pts: [number, number][]) => pts.map(([a, b]) => `${a.toFixed(1)},${b.toFixed(1)}`).join(" ");
const meetingDay = (iso: string) => {
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, d)).toLocaleDateString("en-US", { weekday: "short", month: "short", day: "numeric", timeZone: "UTC" });
};

export default function RatesPanel({ data }: { data: RatesData }) {
  const curve = data?.curve ?? null, path = data?.fed_path ?? null;
  if (!curve?.rows?.length && !path?.meetings?.length) return <div className="empty">No curve or Fed path in this read.</div>;
  const pts = curve?.rows?.length ? curvePoints(curve.rows) : null;
  return (
    <div className="rates-panel">
      {curve && pts && (
        <div className="rates-curve">
          <div className="rates-cap">Treasury curve · {curve.as_of}{curve.prior_date ? ` against ${curve.prior_date} (dashed)` : ""}</div>
          <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label="Treasury yield curve">
            <polyline className="prior" points={line(pts.prior)} />
            <polyline className="now" points={line(pts.now)} />
            {curve.rows.map((r, i) => (
              <g key={r.tenor} data-tenor={r.tenor}>
                <circle cx={pts.now[i][0]} cy={pts.now[i][1]} r="3.5" />
                <text x={pts.now[i][0]} y={pts.now[i][1] - 9} textAnchor="middle" className="lvl">{r.yield_pct.toFixed(2)}</text>
                <text x={pts.now[i][0]} y={H - 20} textAnchor="middle" className="tenor">{r.tenor}</text>
                <text x={pts.now[i][0]} y={H - 6} textAnchor="middle" className={`chg ${(r.chg_bp ?? 0) > 0 ? "up" : (r.chg_bp ?? 0) < 0 ? "down" : ""}`}>{bp(r.chg_bp)}</text>
              </g>
            ))}
          </svg>
          <div className="rates-spreads">
            {Object.entries(curve.spreads_bp ?? {}).map(([k, v]) => (
              <div key={k} className="rates-spread" data-spread={k}><span>{k}</span><b>{bp(v)}</b><em>{bp(curve.spread_changes_bp?.[k])} on the day</em></div>
            ))}
          </div>
        </div>
      )}
      {path && path.meetings.length > 0 && (
        <div className="rates-path">
          <div className="rates-cap">Fed path · priced by fed funds futures{path.rate_now != null ? ` · rate now ${path.rate_now.toFixed(2)}%` : ""}</div>
          {path.meetings.map((m) => (
            <div key={m.decision_date} className="rates-meeting" data-meeting={m.decision_date}>
              <div className="rates-meeting-head"><b>{meetingDay(m.decision_date)}</b><span>{m.label}</span></div>
              <div className={`rates-odds ${m.move_bp < 0 ? "cut" : "hike"}`}><i style={{ width: `${(Math.min(Math.abs(m.priced), 1) * 100).toFixed(1)}%` }} /></div>
              <em>{bp(m.move_bp)} priced → {m.rate_after.toFixed(2)}% after</em>
            </div>
          ))}
          {path.as_of && <div className="rates-cap">{path.as_of}</div>}
        </div>
      )}
    </div>
  );
}
