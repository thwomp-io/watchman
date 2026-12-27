// House — the House tab: what a price costs in cash and a month, where values are moving, and what
// that money bought. One widget over `hn house view --json`, because its three controls (price, down
// payment, rate), the size filters and the zip picked on the map drive every panel at once.
//
// The arithmetic is houseModel.ts; the engine supplies the figures. Each part of the view has its own
// status: one that failed shows its last good figures, the date and the reason, and the rest stand.
// Every hover card is also reached by tap and by keyboard focus.

import { useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import type { CSSProperties, ReactNode } from "react";
import * as d3 from "d3";
import "./House.css";
import HouseHomes from "./HouseHomes";
import type { HouseView, ListingRow, Payment, Reading, Status, Zip } from "./generated/contracts";
import {
  acres, cashPath, cashToClose, count, decodeSales, funding, loanPayment, matches, median, monthlyCost, short,
  signedPct, usd, type Choice, type Filters, type Sale,
} from "./houseModel";
import { useMeasure } from "./viz/common";

// ————— the hover card —————

interface Card { x: number; y: number; body: ReactNode }
type Show = (at: { clientX: number; clientY: number }, body: ReactNode) => void;

function useCard() {
  const [card, setCard] = useState<Card | null>(null);
  const show: Show = useCallback((at, body) => setCard({ x: at.clientX, y: at.clientY, body }), []);
  const hide = useCallback(() => setCard(null), []);
  return { card, show, hide };
}

function HoverCard({ card }: { card: Card }) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState({ left: card.x + 14, top: card.y + 16 });
  useEffect(() => {
    const box = ref.current?.getBoundingClientRect();
    if (!box) return;
    const below = card.y + 16 + box.height <= window.innerHeight;
    setPos({ left: Math.max(4, Math.min(card.x + 14, window.innerWidth - box.width - 8)),
             top: Math.max(4, below ? card.y + 16 : card.y - box.height - 12) });
  }, [card]);
  return <div ref={ref} className="house-card" role="tooltip" style={pos}>{card.body}</div>;
}

const plural = (n: number) => `${count(n)} ${n === 1 ? "sale" : "sales"}`;
const center = (el: Element) => {
  const b = el.getBoundingClientRect();
  return { clientX: b.left + b.width / 2, clientY: b.top + b.height / 2 };
};

// ————— small parts —————

function Panel({ title, sub, status, className = "", children }: {
  title: string; sub?: ReactNode; status?: Status; className?: string; children: ReactNode;
}) {
  return (
    <section className={`house-panel ${className}`}>
      <h3>{title}</h3>
      {sub && <p className="house-sub">{sub}</p>}
      {status?.error && (
        <p className="house-late">
          {status.ok ? `Last good figures: ${status.fetched}. ` : ""}Couldn't update: {status.error}
        </p>
      )}
      {children}
    </section>
  );
}

const Line = ({ label, value, swatch, rule }: { label: string; value: string; swatch?: string; rule?: boolean }) => (
  <div className={`house-line${rule ? " rule" : ""}`}>
    <span>{swatch && <i className={`house-swatch ${swatch}`} />}{label}</span><span>{value}</span>
  </div>
);

function StackBar({ parts, total, label }: { parts: { cls: string; value: number }[]; total: number; label: string }) {
  return (
    <div className="house-bar" role="img" aria-label={label}>
      {parts.filter((p) => p.value > 0).map((p) => (
        <div key={p.cls} className={p.cls} style={{ width: `${(p.value / total) * 100}%` }} />
      ))}
    </div>
  );
}

function Slider({ label, value, shown, min, max, step, onChange }: {
  label: string; value: number; shown: string; min: number; max: number; step: number; onChange: (v: number) => void;
}) {
  return (
    <label className="house-slider">
      <span className="house-line"><span>{label}</span><span>{shown}</span></span>
      <input type="range" aria-label={label} aria-valuetext={shown} min={min} max={max} step={step} value={value}
             onChange={(e) => onChange(Number(e.target.value))} />
    </label>
  );
}

// ————— the map —————

type MapMode = "value" | "change" | "sold";
type Geometry = { type: "Polygon"; coordinates: number[][][] } | { type: "MultiPolygon"; coordinates: number[][][][] };
const polygons = (g: Geometry): number[][][][] => (g.type === "Polygon" ? [g.coordinates] : g.coordinates);
/** The middle of a zip's largest piece's box: where its label and its place in the frame come from. */
function middle(g: Geometry): [number, number] {
  const ring = polygons(g).map((p) => p[0]).sort((a, b) => b.length - a.length)[0];
  const [x0, x1] = d3.extent(ring, (p) => p[0]) as [number, number];
  const [y0, y1] = d3.extent(ring, (p) => p[1]) as [number, number];
  return [(x0 + x1) / 2, (y0 + y1) / 2];
}

function ZipMap({ view, choice, soldIn, picked, onPick, show, hide }: {
  view: HouseView; choice: Choice; soldIn: Map<string, number>; picked: string | null;
  onPick: (zip: string | null) => void; show: Show; hide: () => void;
}) {
  const [mode, setMode] = useState<MapMode>("value");
  const W = 760, H = 720;
  // the drawing scales with the panel; its words keep one size on screen, so a phone shows fewer, not smaller
  const { ref, width } = useMeasure(H / W);
  const em = Math.max(1, W / Math.max(300, width));
  const frame = useMemo(() => {
    const loop = view.loop as [number, number][];
    const mids = view.zips.map((z) => middle(z.geometry as unknown as Geometry));
    const project = d3.geoMercator().fitExtent([[10, 10], [W - 10, H - 24 * em - 16]],
      { type: "MultiPoint", coordinates: [...loop, ...mids] });
    const ring = (pts: number[][]) =>
      `M${pts.map((p) => project(p as [number, number])!.map((v) => v.toFixed(1)).join(",")).join("L")}Z`;
    const paths = new Map(view.zips.map((z) =>
      [z.zip, polygons(z.geometry as unknown as Geometry).map((p) => p.map(ring).join("")).join("")]));
    // one label per city, at the middle of its zips; a label that would sit on another is left out
    const labels: { city: string; x: number; y: number }[] = [];
    for (const [city, pts] of d3.group(view.zips.map((z, i) => ({ city: z.city, at: project(mids[i])! })), (d) => d.city)) {
      const x = d3.mean(pts, (p) => p.at[0])!, y = d3.mean(pts, (p) => p.at[1])!;
      if (y > H - 24 * em - 20 || labels.some((l) => Math.abs(l.x - x) < 74 * em && Math.abs(l.y - y) < 17 * em)) continue;
      labels.push({ city, x, y });
    }
    return { paths, labels, loop: ring(loop) };
  }, [view, em]);

  const values = view.zips.map((z) => z.value);
  // a few very dear zips would push every other to one end: the scale stops at the usual outlier fence
  const q1 = d3.quantile(values, 0.25) ?? 0, q3 = d3.quantile(values, 0.75) ?? 1, dearest = d3.max(values) ?? 1;
  const top = Math.min(dearest, q3 + 1.5 * (q3 - q1)), bottom = d3.min(values) ?? 0;
  const deepest = Math.max(0.01, ...view.zips.map((z) => Math.abs(z.year_change ?? 0)));
  const most = Math.max(1, ...soldIn.values());
  const rises = view.zips.some((z) => (z.year_change ?? 0) > deepest * 0.15);  // enough to look blue
  /** 0 to 100 along the mode's scale; null = no figure. */
  const level = (z: Zip): number | null => {
    if (mode === "value") return Math.max(0, Math.min(1, (z.value - bottom) / (top - bottom || 1))) * 100;
    if (mode === "change") return z.year_change === null ? null : (Math.abs(z.year_change) / deepest) * 100;
    return z.has_sales ? ((soldIn.get(z.zip) ?? 0) / most) * 100 : null;
  };
  const scale = mode === "change" ? "down" : "up";
  const fill = (z: Zip) => {
    const v = level(z);
    if (v === null) return "var(--house-none)";
    // a rise takes the other hue from the same "no change" end, so a small one stays quiet
    const tone = mode === "change" && (z.year_change ?? 0) > 0 ? "up" : scale;
    return `color-mix(in oklab, var(--house-${tone}-hi) ${v.toFixed(0)}%, var(--house-${scale}-lo))`;
  };
  const about = (z: Zip) => (
    <>
      <b>{z.city} {z.zip}</b>
      <div>Typical value {short(z.value)}</div>
      {z.year_change !== null && <div>{signedPct(z.year_change)} in a year</div>}
      <div>Loan payment {usd(loanPayment(z.value * (1 - choice.downPct / 100), choice.ratePct))} a month at your settings</div>
      <div>{z.has_sales ? `${plural(soldIn.get(z.zip) ?? 0)} matched your filters and price`
        : `${z.county.split(",")[0]}: sales not loaded yet`}</div>
    </>
  );
  const ends = mode === "value" ? [short(bottom), top < dearest ? `${short(top)} or more` : short(top)]
    : mode === "change" ? ["0%", `−${(deepest * 100).toFixed(0)}%`] : ["0", plural(most)];
  const missing = mode !== "sold" ? [] : [...new Set(view.zips.filter((z) => !z.has_sales).map((z) => z.county.split(",")[0]))];

  return (
    <>
      <div className="house-tools" role="group" aria-label="What the map shows">
        {([["value", "Typical value"], ["change", "Change in a year"], ["sold", "Sold inside your price"]] as const).map(
          ([m, label]) => (
            <button key={m} type="button" aria-pressed={mode === m} onClick={() => setMode(m)}>{label}</button>
          ))}
      </div>
      <div ref={ref} className="house-measure">
      <svg className="house-map" viewBox={`0 0 ${W} ${H}`} style={{ "--em": em } as CSSProperties} role="group" aria-label="Home values by zip">
        <defs><clipPath id="house-map-clip"><rect width={W} height={H - 24 * em - 10} /></clipPath></defs>
        <g clipPath="url(#house-map-clip)">
          {view.zips.map((z) => (
            <path key={z.zip} d={frame.paths.get(z.zip)} fillRule="evenodd" style={{ fill: fill(z) }}
                  className={`house-zip${picked === z.zip ? " picked" : ""}`} role="button" tabIndex={0}
                  aria-pressed={picked === z.zip} aria-label={`${z.city} ${z.zip}, typical value ${short(z.value)}`}
                  onPointerMove={(e) => e.pointerType === "mouse" && show(e, about(z))} onPointerLeave={hide}
                  onFocus={(e) => e.currentTarget.matches(":focus-visible") && show(center(e.currentTarget), about(z))}
                  onBlur={hide}
                  onClick={(e) => { onPick(picked === z.zip ? null : z.zip); show(e, about(z)); }}
                  onKeyDown={(e) => {
                    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); onPick(picked === z.zip ? null : z.zip); }
                  }} />
          ))}
          <path d={frame.loop} className="house-loop" />
          {frame.labels.map((l) => <text key={l.city} x={l.x} y={l.y} className="house-city">{l.city}</text>)}
        </g>
        <g transform={`translate(10,${H - 24 * em})`}>
          {d3.range(40).map((i) => (
            <rect key={i} x={i * 5 * em} width={5.5 * em} height={9}
                  style={{ fill: `color-mix(in oklab, var(--house-${scale}-hi) ${(i / 39) * 100}%, var(--house-${scale}-lo))` }} />
          ))}
          <text x={0} y={10 + 12 * em}>{ends[0]}</text><text x={200 * em} y={10 + 12 * em} textAnchor="end">{ends[1]}</text>
          {missing.length > 0 && <text x={214 * em} y={9}>Gray zips: {missing.join(", ")}, not loaded yet</text>}
          {mode === "change" && rises && <text x={214 * em} y={9}>Blue zips rose</text>}
        </g>
      </svg>
      </div>
      <p className="house-sub">
        Dashed line: {view.loop_note}. Click a zip to filter the sales. Typical value for a single-family home,
        Zillow, {monthName(view.values_month)}.
      </p>
    </>
  );
}

function monthName(month: string): string {
  if (!month) return "not loaded";
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-US", { month: "long", year: "numeric", timeZone: "UTC" });
}
const shortMonth = (month: string) => {
  const [y, m] = month.split("-").map(Number);
  return new Date(Date.UTC(y, m - 1, 1)).toLocaleDateString("en-US", { month: "short", timeZone: "UTC" });
};

// ————— charts —————

/** Pointer handlers that find the nearest index along a width of `n` evenly spaced points. */
function useScrub(n: number, x: (i: number) => number, body: (i: number) => ReactNode, show: Show, hide: () => void) {
  const [at, setAt] = useState<number | null>(null);
  const find = (e: React.PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - box.left) / box.width) * e.currentTarget.viewBox.baseVal.width;
    const i = d3.leastIndex(d3.range(n), (a, b) => Math.abs(x(a) - px) - Math.abs(x(b) - px)) ?? 0;
    setAt(i);
    show(e, body(i));
  };
  return { at, handlers: { onPointerMove: find, onPointerDown: find, onPointerLeave: () => { setAt(null); hide(); } } };
}

const GridLines = ({ ticks, y, x0, x1, label }: {
  ticks: number[]; y: (v: number) => number; x0: number; x1: number; label: (v: number) => string;
}) => (
  <g className="house-grid">
    {ticks.map((t) => (
      <g key={t}><line x1={x0} x2={x1} y1={y(t)} y2={y(t)} /><text x={x0 - 6} y={y(t) + 4} textAnchor="end">{label(t)}</text></g>
    ))}
  </g>
);

const OUTCOMES = [["Up 10%", 0.1, "s3"], ["Flat", 0, "s1"], ["Down 30%", -0.3, "s2"]] as const;

function CashAhead({ view, need, show, hide }: { view: HouseView; need: number; show: Show; hide: () => void }) {
  const { ref, width } = useMeasure(0.6);
  const m = view.money!, W = Math.max(300, width), H = 300, pad = { t: 14, r: 74, b: 26, l: 50 };
  const lines = OUTCOMES.map(([name, change, cls]) => ({ name, cls, v: cashPath(m, change) }));
  const x = d3.scaleLinear([0, 12], [pad.l, W - pad.r]);
  const y = d3.scaleLinear([Math.min(0, ...lines.flatMap((l) => l.v)), Math.max(need, ...lines.flatMap((l) => l.v)) * 1.06], [H - pad.b, pad.t]);
  const month = (i: number) => (i ? monthName(m.ahead[i - 1].month) : "Now");
  const scrub = useScrub(13, x, (i) => (
    <><b>{month(i)}</b>{lines.map((l) => <div key={l.name}>{l.name}: {usd(l.v[i])}</div>)}<div>Cash to close: {usd(need)}</div></>
  ), show, hide);
  // end labels sit on their lines unless two would touch
  const ends = lines.map((l) => ({ ...l, ly: y(l.v[12]) })).sort((a, b) => a.ly - b.ly);
  ends.forEach((e, i) => { if (i && e.ly - ends[i - 1].ly < 13) e.ly = ends[i - 1].ly + 13; });
  return (
    <div ref={ref} className="house-measure">
      <svg viewBox={`0 0 ${W} ${H}`} style={{ height: H }} role="img" aria-label="Money you could use over the next 12 months" {...scrub.handlers}>
        <GridLines ticks={y.ticks(5)} y={y} x0={pad.l} x1={W - pad.r} label={(v) => (v ? short(v) : "0")} />
        {[0, 3, 6, 9, 12].map((i) => (
          <text key={i} x={x(i)} y={H - 8} textAnchor={i ? "middle" : "start"}>{i ? shortMonth(m.ahead[i - 1].month) : "Now"}</text>
        ))}
        <line x1={pad.l} x2={W - pad.r} y1={y(need)} y2={y(need)} className="house-mark" />
        <text x={pad.l + 6} y={y(need) - 6}>Cash to close {short(need)}</text>
        {scrub.at !== null && <line x1={x(scrub.at)} x2={x(scrub.at)} y1={pad.t} y2={H - pad.b} className="house-cross" />}
        {lines.map((l) => (
          <g key={l.name}>
            <path d={d3.line<number>((_, i) => x(i), (v) => y(v))(l.v) ?? ""} className={`house-stroke ${l.cls}`} />
            <circle cx={x(12)} cy={y(l.v[12])} r={4} className={l.cls} />
          </g>
        ))}
        {ends.map((e) => <text key={e.name} x={x(12) + 9} y={e.ly + 4}>{e.name}</text>)}
      </svg>
    </div>
  );
}

const print = (r: Reading, v: number) =>
  r.format === "count" ? count(v) : `${(v * 100).toFixed(r.format === "percent1" ? 1 : 0)}%`;

function MarketReading({ r, show, hide }: { r: Reading; show: Show; hide: () => void }) {
  const pts = r.months as [string, number][];
  const W = 280, H = 56, last = pts[pts.length - 1], before = pts[pts.length - 13];
  const x = d3.scaleLinear([0, Math.max(1, pts.length - 1)], [2, W - 6]);
  const [lo, hi] = d3.extent(pts, (p) => p[1]) as [number, number];
  const y = d3.scaleLinear([r.from_zero ? 0 : lo, hi], [H - 4, 6]);
  const scrub = useScrub(pts.length, x, (i) => <><b>{monthName(pts[i][0])}</b><div>{r.label}: {print(r, pts[i][1])}</div></>, show, hide);
  if (!last) return null;
  return (
    <div className="house-reading">
      <span className="house-dim">{r.label}</span>
      <b>{print(r, last[1])}</b>
      {before && <span className="house-dim">{print(r, before[1])} a year earlier</span>}
      <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={`${r.label} since ${pts[0][0].slice(0, 4)}`} {...scrub.handlers}>
        <path d={d3.line<[string, number]>((_, i) => x(i), (p) => y(p[1]))(pts) ?? ""} className="house-stroke s1" />
        <circle cx={x(scrub.at ?? pts.length - 1)} cy={y(pts[scrub.at ?? pts.length - 1][1])} r={4} className="s1" />
      </svg>
    </div>
  );
}

const LOT_TICKS: [number, string][] = [[2500, "2,500"], [5000, "5,000"], [10000, "10,000"], [21780, "½ acre"], [43560, "1 acre"], [108900, "2½ acres"]];

function SoldChart({ sales, listings, range, price, minLot, home, forSale, show, hide }: {
  sales: Sale[]; listings: ListingRow[]; range: [number, number]; price: number; minLot: number;
  home: (s: Sale) => ReactNode; forSale: (l: ListingRow) => ReactNode; show: Show; hide: () => void;
}) {
  const { ref, width } = useMeasure(0.45);
  const [near, setNear] = useState<{ x: number; y: number } | null>(null);
  const W = Math.max(300, width), H = 400, pad = { t: 10, r: 14, b: 40, l: 50 };
  const low = Math.max(1500, minLot * 0.95);
  const x = useMemo(() => d3.scaleLog([low, 200_000], [pad.l, W - pad.r]).clamp(true), [low, W, pad.l, pad.r]);
  const y = useMemo(() => d3.scaleLinear(range, [H - pad.b, pad.t]).clamp(true), [range, pad.b, pad.t]);
  const shown = listings.filter((l): l is ListingRow & { lot: number } => l.lot !== null && l.lot >= low);
  const finder = useMemo(() => (sales.length ? d3.Delaunay.from(sales, (s) => x(s.lot), (s) => y(s.price)) : null), [sales, x, y]);
  const dots = useMemo(() => sales.map((s) => (
    <circle key={`${s.address}${s.date}`} cx={x(s.lot)} cy={y(s.price)} r={4} className={s.price <= price ? "in" : "out"} />
  )), [sales, x, y, price]);
  const find = (e: React.PointerEvent<SVGSVGElement>) => {
    const box = e.currentTarget.getBoundingClientRect();
    const px = ((e.clientX - box.left) / box.width) * W, py = ((e.clientY - box.top) / box.height) * H;
    const l = shown.find((q) => Math.hypot(x(q.lot) - px, y(q.price) - py) < 12);
    if (l) { setNear({ x: x(l.lot), y: y(l.price) }); show(e, forSale(l)); return; }
    const s = finder ? sales[finder.find(px, py)] : null;
    if (!s || Math.hypot(x(s.lot) - px, y(s.price) - py) > 30) { setNear(null); hide(); return; }
    setNear({ x: x(s.lot), y: y(s.price) });
    show(e, home(s));
  };
  const ticks = LOT_TICKS.filter(([v]) => v >= low).filter(([v], i, all) => !i || x(v) - x(all[i - 1][0]) > 46);
  return (
    <div ref={ref} className="house-measure">
      <svg viewBox={`0 0 ${W} ${H}`} style={{ height: H }} className="house-sold" role="img" aria-label="Sales by lot size and price"
           onPointerMove={find} onPointerDown={find} onPointerLeave={() => { setNear(null); hide(); }}>
        <GridLines ticks={y.ticks(6)} y={y} x0={pad.l} x1={W - pad.r} label={(v) => (range[1] > 1e6 ? `$${v / 1e6}M` : short(v))} />
        {ticks.map(([v, t]) => <text key={v} x={x(v)} y={H - 22} textAnchor="middle">{t}</text>)}
        <text x={(pad.l + W) / 2} y={H - 5} textAnchor="middle">Lot size, square feet</text>
        {dots}
        <line x1={pad.l} x2={W - pad.r} y1={y(price)} y2={y(price)} className="house-mark" />
        <text x={W - pad.r} y={y(price) - 6} textAnchor="end" className="strong">Your price {short(price)}</text>
        {shown.map((l) => (
          <path key={l.address + l.zip} d={d3.symbol(d3.symbolDiamond, 130)() ?? ""} className="house-listing"
                transform={`translate(${x(l.lot)},${y(l.price)})`} />
        ))}
        {near && <circle cx={near.x} cy={near.y} r={8} className="house-near" />}
      </svg>
    </div>
  );
}

function PaymentHistory({ rows, show, hide }: { rows: Payment[]; show: Show; hide: () => void }) {
  const { ref, width } = useMeasure(0.22);
  const W = Math.max(300, width), H = 260, pad = { t: 16, r: 58, b: 26, l: 50 };
  const x = d3.scaleLinear([0, Math.max(1, rows.length - 1)], [pad.l, W - pad.r]);
  const y = d3.scaleLinear([0, (d3.max(rows, (r) => r.payment) ?? 1) * 1.08], [H - pad.b, pad.t]);
  const scrub = useScrub(rows.length, x, (i) => (
    <><b>{monthName(rows[i].month)}</b><div>Payment {usd(rows[i].payment)}</div><div>Typical value {short(rows[i].value)}</div><div>Rate {rows[i].rate.toFixed(2)}%</div></>
  ), show, hide);
  const last = rows[rows.length - 1], end = rows.length - 1;
  const every = W < 520 ? 4 : 3;
  return (
    <div ref={ref} className="house-measure">
      <svg viewBox={`0 0 ${W} ${H}`} style={{ height: H }} role="img" aria-label="Monthly payment on the typical home" {...scrub.handlers}>
        <GridLines ticks={y.ticks(4)} y={y} x0={pad.l} x1={W - pad.r} label={usd} />
        {rows.map((r, i) => r.month.endsWith("-01") && Number(r.month.slice(0, 4)) % every === 0 && (
          <text key={r.month} x={x(i)} y={H - 8} textAnchor="middle">{r.month.slice(0, 4)}</text>
        ))}
        <path d={d3.area<Payment>((_, i) => x(i), y(0), (r) => y(r.payment))(rows) ?? ""} className="house-wash" />
        {scrub.at !== null && <line x1={x(scrub.at)} x2={x(scrub.at)} y1={pad.t} y2={H - pad.b} className="house-cross" />}
        <path d={d3.line<Payment>((_, i) => x(i), (r) => y(r.payment))(rows) ?? ""} className="house-stroke s1" />
        <circle cx={x(end)} cy={y(last.payment)} r={4} className="s1" />
        <text x={x(end) + 8} y={y(last.payment) + 4} className="strong">{usd(last.payment)}</text>
      </svg>
    </div>
  );
}

// ————— the tab —————

const SIZES = [1200, 1800, 2300, 2800], LOTS = [1500, 5000, 7000, 10000, 20000];
const withStart = (options: number[], start: number) => [...new Set([...options, start])].sort((a, b) => a - b);
const day = (iso: string) => `${Number(iso.slice(5, 7))}/${Number(iso.slice(8, 10))}`;

export default function House({ data }: { data: HouseView }) {
  if (!data?.available || !data.controls) {
    return <p className="house-empty">{data?.reason || "No house data."}{data?.hint && <span>{data.hint}</span>}</p>;
  }
  return <HouseBoard view={data} />;
}

function HouseBoard({ view }: { view: HouseView }) {
  const c = view.controls!, m = view.money;
  const [choice, setChoice] = useState<Choice>({ price: c.price, downPct: c.down_pct, ratePct: view.rate ?? 7 });
  const [filters, setFilters] = useState<Filters>({ minSqft: c.min_sqft, minLot: c.min_lot, zip: null });
  const { card, show, hide } = useCard();
  const later = useDeferredValue(choice);  // the sliders stay smooth; the 1,000-dot chart follows

  const sales = useMemo(() => decodeSales(view), [view]);
  const zips = useMemo(() => new Map(view.zips.map((z) => [z.zip, z])), [view]);
  // one price scale for the tab, from every sale, so a filter never moves the axis under the reader
  const range = useMemo(() => (d3.extent(sales, (s) => s.price)[0] === undefined ? [0, 1e6]
    : d3.extent(sales, (s) => s.price)) as [number, number], [sales]);
  const matching = useMemo(() => sales.filter((s) => matches(s, filters)), [sales, filters]);
  const inside = useMemo(() => matching.filter((s) => s.price <= later.price), [matching, later.price]);
  const soldIn = useMemo(() => {
    const out = new Map<string, number>();
    for (const s of sales) {
      if (s.price <= later.price && matches(s, { ...filters, zip: null })) out.set(s.zip, (out.get(s.zip) ?? 0) + 1);
    }
    return out;
  }, [sales, filters, later.price]);
  const forSale = view.listings.filter((l) => filters.zip === null || l.zip === filters.zip);

  const close = cashToClose(choice, c), cost = monthlyCost(choice.price, choice, c);
  const paid = m && funding(close.need, m);
  const zip = filters.zip ? zips.get(filters.zip) : undefined;
  const mid = median(matching.map((s) => s.price));
  const counties = view.sales_counties.map((n) => n.split(",")[0]).join(" and ");
  const set = (part: Partial<Choice>) => setChoice((was) => ({ ...was, ...part }));
  const pick = (part: Partial<Filters>) => setFilters((was) => ({ ...was, ...part }));

  const home = (s: Sale) => (
    <>
      <b>{s.address}, {zips.get(s.zip)?.city ?? s.zip}</b>
      <div>Sold {s.date} for {usd(s.price)}</div>
      <div>{s.beds} bed, {s.baths} bath, {count(s.sqft)} sq ft</div>
      <div>Lot {count(s.lot)} sq ft ({acres(s.lot)})</div>
      <div>Built {s.built}{s.renovated ? `, renovated ${s.renovated}` : ""}{s.garage ? "" : ", no garage on record"}</div>
    </>
  );
  const listed = (l: ListingRow) => (
    <>
      <b>{l.address}, {l.city}</b>
      <div>For sale at {usd(l.price)}</div>
      <div>{l.beds} bed, {l.baths} bath, {count(l.sqft)} sq ft</div>
      {l.lot !== null && <div>Lot {count(l.lot)} sq ft ({acres(l.lot)})</div>}
      <div>{usd(monthlyCost(l.price, choice, c, l.hoa_month ?? 0).total)} a month, all in</div>
    </>
  );

  return (
    <div className="house" onPointerDown={(e) => { if (!(e.target as Element).closest("svg")) hide(); }} onScroll={hide}>
      <div className="house-cols">
        <Panel title="Purchase" sub="Move these; everything on the page follows" className="third" status={view.rate_status}>
          <Slider label="Price" value={choice.price} shown={short(choice.price)} min={c.price_low} max={c.price_high}
                  step={25_000} onChange={(price) => set({ price })} />
          <Slider label="Down payment" value={choice.downPct} shown={`${choice.downPct}% · ${short(close.down)}`} min={10} max={50}
                  step={1} onChange={(downPct) => set({ downPct })} />
          <Slider label="Mortgage rate" value={choice.ratePct} shown={`${choice.ratePct.toFixed(2)}%`} min={4} max={9}
                  step={0.05} onChange={(ratePct) => set({ ratePct })} />
          {view.rate !== null && <p className="house-sub">Average rate {view.rate.toFixed(2)}% on {day(view.rate_date)}, Freddie Mac</p>}
          <details>
            <summary>Assumptions</summary>
            <p className="house-sub">
              Closing costs {c.closing_pct}% · property tax {c.tax_pct}% a year · insurance {usd(c.insurance_month)} a month ·
              upkeep {c.upkeep_pct}% a year · 30-year fixed.
              {m && ` Paycheck ${usd(m.paycheck_month)} a month after tax, bonus and vests not included. Living costs ${usd(m.living_month)} a month, rent included.`}
              {" "}These are estimates, not quotes.
            </p>
          </details>
        </Panel>

        <Panel title="Cash to close" sub="Down payment and closing costs, against what you could use" className="third"
               status={m ? undefined : view.money_status}>
          <div className="house-big">{usd(close.need)}</div>
          {m && paid && (
            <>
              <StackBar label="Where the cash comes from" total={Math.max(close.need, m.usable)}
                        parts={[{ cls: "s3", value: paid.fromCash }, { cls: "s2", value: paid.sold }, { cls: "rest", value: paid.left }]} />
              <div className="house-key">
                <span><i className="house-swatch s3" />Cash</span><span><i className="house-swatch s2" />Investments sold</span>
                {paid.short > 0 ? <span>Short {usd(paid.short)}</span> : <span><i className="house-swatch rest" />Left over</span>}
              </div>
              <Line label="You could use" value={usd(m.usable)} />
              <Line label="From cash" value={usd(paid.fromCash)} />
              <Line label="From selling investments" value={usd(paid.sold)} />
              <Line label="Share of your investments" value={`${Math.round(paid.soldShare * 100)}%`} />
              <p className="house-sub">
                Held back: {(m.reserves as [string, number][]).map(([label, amount]) => `${usd(amount)} for ${label}`).join(", ") || "nothing"}.
                Leaves out retirement.
                {m.unrealized_gain !== null && ` Across these accounts your ${m.unrealized_gain >= 0 ? "gains" : "losses"} are about ${usd(Math.abs(m.unrealized_gain))}.`}
              </p>
            </>
          )}
          {close.jumbo && (
            <p className="house-sub"><span className="house-warn">▲</span> A {short(close.loan)} loan is over the {usd(c.conforming_limit!)} local
              limit, so it needs a jumbo loan at a different rate.</p>
          )}
        </Panel>

        <Panel title="Monthly cost" sub={m ? "Against your paycheck and your rent" : undefined} className="third">
          <div className="house-big">{usd(cost.total)}</div>
          <StackBar label="Monthly cost against your paycheck" total={Math.max(cost.total, m?.paycheck_month ?? 0)}
                    parts={[{ cls: "s1", value: cost.loan }, { cls: "s2", value: cost.tax }, { cls: "s3", value: cost.insurance + cost.upkeep },
                            { cls: "rest", value: Math.max(0, (m?.paycheck_month ?? 0) - cost.total) }]} />
          <Line label="Loan payment" value={usd(cost.loan)} swatch="s1" />
          <Line label="Property tax" value={usd(cost.tax)} swatch="s2" />
          <Line label="Insurance and upkeep" value={usd(cost.insurance + cost.upkeep)} swatch="s3" />
          {m && (
            <>
              <Line rule label="Share of your paycheck" value={`${Math.round((cost.total / m.paycheck_month) * 100)}%`} />
              <Line label="Your paycheck, a month" value={usd(m.paycheck_month)} />
              <Line label="Your rent now" value={usd(m.rent_month)} />
            </>
          )}
          <Line rule={!m} label="One point lower rate saves"
                value={usd(cost.loan - loanPayment(close.loan, Math.max(0, choice.ratePct - 1)))} />
        </Panel>

        {(view.listings.length > 0 || view.listings_status.error) && (
          <HouseHomes rows={view.listings} zips={zips} choice={choice} controls={c} minLot={filters.minLot} today={view.as_of}
                      status={view.listings_status} picked={filters.zip} />
        )}

        <Panel title="Home values by zip" className="map" status={view.values_status}>
          {view.zips.length > 0
            ? <ZipMap view={view} choice={later} soldIn={soldIn} picked={filters.zip} onPick={(z) => pick({ zip: z })} show={show} hide={hide} />
            : <p className="house-sub">No values yet.</p>}
        </Panel>

        <div className="house-side">
          <Panel title="Next 12 months of cash" status={m ? undefined : view.money_status}
                 sub="If your pay stays as it is and you buy nothing else. Money you could use, by what your investments do">
            {m && <CashAhead view={view} need={close.need} show={show} hide={hide} />}
          </Panel>
          {view.market.length > 0 && (
            <Panel title={`${view.metro.split(",")[0]} market`} sub="Metro area, Zillow. Line runs from 2018">
              <div className="house-readings">{view.market.map((r) => <MarketReading key={r.key} r={r} show={show} hide={hide} />)}</div>
            </Panel>
          )}
        </div>

        <Panel title="What sold in the past year" className="sold" status={view.sales_status}
               sub={zip && !zip.has_sales ? `${zip.city} ${zip.zip}: ${zip.county.split(",")[0]} sales are not loaded yet`
                 : `${zip ? `${zip.city} ${zip.zip}` : `${counties || "No county"} side of your area`}: ${plural(matching.length)} ${matching.length === 1 ? "matches" : "match"}, ${count(inside.length)} at or under ${short(later.price)}${mid === null ? "" : `. Median ${short(mid)}`}`}>
          <div className="house-tools">
            <label>House size at least{" "}
              <select value={filters.minSqft} onChange={(e) => pick({ minSqft: Number(e.target.value) })}>
                {withStart(SIZES, c.min_sqft).map((v) => <option key={v} value={v}>{count(v)} sq ft</option>)}
              </select></label>
            <label>Lot at least{" "}
              <select value={filters.minLot} onChange={(e) => pick({ minLot: Number(e.target.value) })}>
                {withStart(LOTS, c.min_lot).map((v) => <option key={v} value={v}>{v === 20000 ? "about ½ acre" : `${count(v)} sq ft`}</option>)}
              </select></label>
            {zip && <button type="button" onClick={() => pick({ zip: null })}>{zip.city} {zip.zip} ×</button>}
          </div>
          <SoldChart range={range} sales={matching} listings={forSale} price={later.price} minLot={filters.minLot} home={home} forSale={listed} show={show} hide={hide} />
        </Panel>

        <Panel title="Recent sales inside your price" sub="Newest first, with your size filters" className="recent">
          {inside.length === 0 ? <p>No sales match. Loosen the filters or raise the price.</p> : (
            <div className="house-scroll"><table>
              <thead><tr><th>Home</th><th className="n">Price</th><th className="n">House</th><th className="n">Lot</th></tr></thead>
              <tbody>{inside.slice(0, 9).map((s) => (
                <tr key={s.address + s.date}>
                  <td>{s.address}<span className="house-dim">{zips.get(s.zip)?.city ?? s.zip} · {day(s.date)}</span></td>
                  <td className="n">{short(s.price)}</td><td className="n">{count(s.sqft)}</td><td className="n">{count(s.lot)}</td>
                </tr>
              ))}</tbody>
            </table></div>
          )}
        </Panel>

        {view.payments.length > 1 && (
          <Panel title="Monthly payment on the typical home in your area" className="wide"
                 sub="Principal and interest, 20% down, at each month's average mortgage rate">
            <PaymentHistory rows={view.payments} show={show} hide={hide} />
          </Panel>
        )}
      </div>
      {card && <HoverCard card={card} />}
    </div>
  );
}
