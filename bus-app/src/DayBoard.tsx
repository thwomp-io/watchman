// DayBoard — `hn finance daygl --json` as the answer to "who moved the book today": the day's
// dollars by group, one ranked bar per position, and a map of the book (size = value, color = the
// move). An estimated fund is hatched and labeled, never drawn like an exact quote.

import { useMemo, useState } from "react";
import * as d3 from "d3";
import type { DayGL, DayGLPosition } from "./generated/contracts";
import { heat, signedPct, signedUsd, tone } from "./heat";
import { useCatColors, useMeasure } from "./viz/common";
import { useTipCard } from "./tips";
import TipNote, { TIP_NOTE_HEIGHT, TIP_NOTE_WIDTH } from "./TipNote";

export type MapMode = "day" | "total";
type Tip = ReturnType<typeof useTipCard>;
const tipKey = (p: DayGLPosition) => `${p.account}:${p.symbol}`;
const usd0 = (v: number) => `$${Math.round(v).toLocaleString("en-US")}`;
const MODES: { id: MapMode; label: string; full: number }[] = [
  { id: "day", label: "Day", full: 8 },
  { id: "total", label: "Vs cost", full: 40 },
];

/** Bar geometry on a shared zero line: the widest loss and the widest gain both fit. */
export function barScale(positions: DayGLPosition[]): { zero: number; per: number } {
  const loss = Math.max(0, ...positions.map((p) => -p.day_gl));
  const gain = Math.max(0, ...positions.map((p) => p.day_gl));
  const span = loss + gain;
  if (!span) return { zero: 50, per: 0 };
  // keep the zero line off the very edge so a one-sided day still shows which side is empty
  const zero = Math.min(92, Math.max(8, (loss / span) * 100));
  const per = Math.min(loss ? zero / loss : Infinity, gain ? (100 - zero) / gain : Infinity);
  return { zero, per };
}

function BookMap({ positions, mode, tip }: { positions: DayGLPosition[]; mode: MapMode; tip: Tip }) {
  const { ref, width: W, height: H } = useMeasure(0.7);
  const full = MODES.find((m) => m.id === mode)?.full ?? 8;
  const leaves = useMemo(() => {
    const held = positions.filter((p) => p.market_value > 0);
    const root = d3.hierarchy<{ children: DayGLPosition[] }>({ children: held } as never)
      .sum((d) => (d as unknown as DayGLPosition).market_value ?? 0)
      .sort((a, b) => (b.value ?? 0) - (a.value ?? 0));
    d3.treemap<{ children: DayGLPosition[] }>().size([W, H]).paddingInner(2)(root);
    return root.leaves() as unknown as d3.HierarchyRectangularNode<DayGLPosition>[];
  }, [positions, W, H]);
  return (
    <div className="book-map" ref={ref}>
      {leaves.map((leaf) => {
        const p = leaf.data;
        const v = mode === "day" ? p.day_pct : p.total_gl_pct;
        const h = heat(v, full);
        const w = leaf.x1 - leaf.x0, ht = leaf.y1 - leaf.y0;
        return (
          <div key={tipKey(p)} className={`book-tile${h.strong ? " strong" : ""}${p.kind === "est" && mode === "day" ? " est" : ""}`}
               style={{ left: leaf.x0, top: leaf.y0, width: w, height: ht, backgroundColor: h.background }}
               tabIndex={0} data-symbol={p.symbol} {...tip.bind(tipKey(p), () => {})}>
            {w > 40 && ht > 26 && <b>{p.symbol}</b>}
            {w > 52 && ht > 40 && <span>{signedPct(v, Math.abs(v ?? 0) >= 10 ? 1 : 2)}{p.kind === "est" && mode === "day" ? " est" : ""}</span>}
          </div>
        );
      })}
    </div>
  );
}

/** `initialMode` is the map's color when the board opens: the day's move where the question is
 *  "who moved the book today", gain against cost where it is "what is the book". */
export default function DayBoard({ data, initialMode = "day" }: { data: DayGL; initialMode?: MapMode }) {
  const colors = useCatColors();
  const tip = useTipCard(TIP_NOTE_WIDTH, TIP_NOTE_HEIGHT);
  const [mode, setMode] = useState<MapMode>(initialMode);
  const positions = data?.positions ?? [];
  const groups = data?.groups ?? [];
  if (!positions.length) return <div className="empty">Nothing was priced in this read.</div>;
  const groupColor = (id: string) => colors[Math.max(0, groups.findIndex((g) => g.id === id)) % colors.length];
  const { zero, per } = barScale(positions);
  const anyEst = positions.some((p) => p.kind === "est");
  const hovered = tip.hover && positions.find((p) => tipKey(p) === tip.hover!.key);
  return (
    <div className="day-board">
      <div className="day-groups">
        <div className="day-group total">
          <span>Full book{anyEst ? " (est)" : ""}</span>
          <b className={tone(data.total_day_gl)}>{signedUsd(data.total_day_gl)}</b>
          <em>{signedPct(data.total_day_pct)}</em>
        </div>
        {groups.map((g) => (
          <div key={g.id} className="day-group" style={{ borderLeftColor: groupColor(g.id) }} data-group={g.id}>
            <span>{g.label}</span>
            <b className={tone(g.day_gl)}>{signedUsd(g.day_gl)}</b>
            <em>{g.count} {g.count === 1 ? "position" : "positions"}</em>
          </div>
        ))}
      </div>
      <div className="day-split">
        <div className="day-bars" role="list">
          {positions.map((p) => {
            const w = Math.abs(p.day_gl) * per;
            return (
              <div key={tipKey(p)} className="day-bar-row" role="listitem" data-symbol={p.symbol}
                   tabIndex={0} {...tip.bind(tipKey(p), () => {})}>
                <i className="day-chip" style={{ background: groupColor(p.group) }} />
                <b className="day-sym">{p.symbol}</b>
                <div className="day-track">
                  <u style={{ left: `${zero}%` }} />
                  <i className={`${tone(p.day_gl)}${p.kind === "est" ? " est" : ""}`}
                     style={p.day_gl < 0 ? { right: `${100 - zero}%`, width: `${w}%` } : { left: `${zero}%`, width: `${w}%` }} />
                </div>
                <span className={`day-pct ${tone(p.day_pct)}`}>{signedPct(p.day_pct)}</span>
                <span className={`day-usd ${tone(p.day_gl)}`}>{signedUsd(p.day_gl)}</span>
              </div>
            );
          })}
        </div>
        <div className="day-map">
          <div className="day-map-head">
            <span>size = value · color =</span>
            {MODES.map((m) => (
              <button key={m.id} className={m.id === mode ? "active" : ""} aria-pressed={m.id === mode} onClick={() => setMode(m.id)}>{m.label}</button>
            ))}
          </div>
          <BookMap positions={positions} mode={mode} tip={tip} />
        </div>
      </div>
      {data.flat_value > 0 && (
        <div className="day-flat">
          Not drawn: {usd0(data.flat_value)} in balances with no daily quote, counted as unchanged
          {data.net_worth > 0 ? ` · net worth ${usd0(data.net_worth)}` : ""}
        </div>
      )}
      {tip.hover && hovered && (
        <TipNote name={hovered.symbol} pos={tip.hover.pos} lines={[
          hovered.name,
          `${usd0(hovered.market_value)} · today ${signedUsd(hovered.day_gl)} (${signedPct(hovered.day_pct)})`,
          hovered.total_gl_pct != null && `against cost ${signedPct(hovered.total_gl_pct)}`,
          hovered.kind === "est" && "today's move is estimated from its proxy basket",
          hovered.basis === "nav" && "today's move is the fund's published NAV",
        ]} />
      )}
    </div>
  );
}
