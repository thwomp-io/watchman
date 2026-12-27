// The Career ▸ Pay tab: pay by company at one seat, every row on one scale, split into cash, stock that
// can be sold and private stock, with the reported range under each bar. Picking a company shows its
// levels. The engine decides everything with a judgment in it (`harness.career.pay`): what counts as
// liquid, which level is the seat, and whether a source names that level or it is a guess.

import { useState } from "react";
import type { CSSProperties } from "react";
import { createPortal } from "react-dom";
import type { PayCompany, PayLevel, PayView } from "./generated/contracts";
import DocPopup from "./DocPopup";
import { useTipCard, type TipPos } from "./tips";
import { at, money, PayBar, Pick } from "./pay-parts";
import "./Pay.css";

type Order = "liquid" | "total" | "cash" | "low";
interface Row { c: PayCompany; l: PayLevel; confirmed: boolean }

const ORDERS: { key: Order; label: string; of: (l: PayLevel) => number }[] = [
  { key: "liquid", label: "Liquid pay", of: (l) => l.liquid },
  { key: "total", label: "Total pay", of: (l) => l.total },
  { key: "cash", label: "Cash only", of: (l) => l.base + l.bonus },
  { key: "low", label: "Low end", of: (l) => l.p10 ?? 0 },
];

const signed = (n: number) => `${n < 0 ? "−" : "+"}${money(Math.abs(n))}`;
const top = (levels: PayLevel[], refs: number[]) =>
  Math.max(1, ...refs.map((r) => r * 1.2), ...levels.map((l) => Math.max(l.total, l.p90 ?? 0))) * 1.02;

// The dashed lines cross every row, so they are drawn once over the whole chart, in the bars' column.
function Lines({ refs, max }: { refs: { name: string; value: number }[]; max: number }) {
  if (refs.length === 0) return null;
  return (
    <>
      <div className="pay-refs" aria-hidden="true">
        <div>
          {refs.map((r, i) => {
            const side: CSSProperties = i === 0 && refs.length > 1
              ? { right: `calc(100% - ${at(r.value, max)})`, paddingRight: 4 }
              : { left: at(r.value, max), paddingLeft: 4 };
            return <span key={r.name} style={side}>{r.name} {money(r.value)}</span>;
          })}
        </div>
      </div>
      <div className="pay-lines" aria-hidden="true">
        {refs.map((r) => <i key={r.name} style={{ left: at(r.value, max) }} />)}
      </div>
    </>
  );
}

function PayCard({ c, l, pos }: { c: PayCompany; l: PayLevel; pos: TipPos }) {
  const lines: [string, string][] = [
    ["Base", money(l.base)], ["Bonus", money(l.bonus)],
    [c.ticker ? "Stock you can sell" : "Private stock", money(l.stock)],
    ["Average total", money(l.total)], ["Median total", money(l.median)],
    ["10th to 90th", l.p10 != null ? `${money(l.p10)} to ${money(l.p90)}` : "—"],
  ];
  return createPortal(
    <div className="pay-tip" role="tooltip" style={{ left: pos.left, top: pos.top }}>
      <b>{c.company} {l.level}</b>
      {lines.map(([k, v]) => <div key={k}><span>{k}</span><span>{v}</span></div>)}
    </div>,
    document.body,
  );
}

export default function PayTab({ data }: { data: PayView | undefined }) {
  // Only what the reader chose is state. The tab opens before its data arrives, so a default taken once at
  // that moment would stay blank.
  const [seatChoice, setSeat] = useState<string | null>(null);
  const [placeChoice, setPlace] = useState<string | null>(null);
  const [order, setOrder] = useState<Order>("liquid");
  const [who, setWho] = useState("all");
  const [picked, setPicked] = useState<string | null>(null);
  const [doc, setDoc] = useState<string | null>(null);
  const tip = useTipCard(270, 180);

  if (!data || data.companies.length + data.totals_only.length === 0) {
    return <p className="projections-empty">No pay on file yet. <code>hn career comp &lt;company&gt;</code> fetches a company's.</p>;
  }

  const seat = data.seats.find((s) => s.key === seatChoice)?.key ?? data.default_seat;
  const place = data.places.find((p) => p.key === placeChoice)?.key ?? data.places[0]?.key ?? "";
  const by = ORDERS.find((o) => o.key === order)!;
  const rows: Row[] = [];
  const missing: string[] = [];
  for (const c of data.companies) {
    if (who === "watch" && !c.on_watchlist) continue;
    const s = c.seats[seat];
    const l = s && c.places[place]?.find((x) => x.level === s.level);
    if (l) rows.push({ c, l, confirmed: s.confirmed });
    else missing.push(c.company);
  }
  rows.sort((a, b) => Number(b.confirmed) - Number(a.confirmed) || by.of(b.l) - by.of(a.l));
  const sure = rows.filter((r) => r.confirmed);
  const refs = [
    ...(data.anchor ? [{ name: "Anchor", value: data.anchor }] : []),
    ...(data.target ? [{ name: "Target", value: data.target }] : []),
  ].sort((a, b) => a.value - b.value);
  const max = top(rows.map((r) => r.l), refs.map((r) => r.value));
  const pick = rows.find((r) => r.c.slug === picked) ?? rows[0];
  const seatName = data.seats.find((s) => s.key === seat)?.label ?? seat;
  const placeName = data.places.find((p) => p.key === place)?.label ?? place;
  const clears = refs.map((r) => `${sure.filter((x) => x.l.liquid >= r.value).length} clear the ${r.name.toLowerCase()}`);

  const chartRow = ({ c, l }: Row) => {
    const key = `${c.slug}|${l.level}`;
    return (
      <button key={key} type="button" className="pay-row" aria-pressed={pick?.c.slug === c.slug}
              aria-label={`${c.company} ${l.level}, ${by.label.toLowerCase()} ${money(by.of(l))}`}
              {...tip.bind(key, () => setPicked(c.slug))}>
        <span className="pay-name"><b>{c.company}</b><span>{l.level}{c.on_watchlist && " · watchlist"}</span></span>
        <PayBar pay={{ ...l, cash: l.base + l.bonus }} listed={!!c.ticker} max={max} />
        <span className="pay-num">{money(by.of(l))}</span>
      </button>
    );
  };
  const guesses = rows.filter((r) => !r.confirmed);
  const hovered = tip.hover && rows.find((r) => `${r.c.slug}|${r.l.level}` === tip.hover!.key);

  return (
    <div className="pay">
      <div className="pay-controls">
        <Pick label="Seat" options={data.seats} value={seat} onChange={setSeat} />
        {data.places.length > 1 && <Pick label="Place" options={data.places} value={place} onChange={setPlace} />}
        <Pick label="Order by" options={ORDERS} value={order} onChange={(k) => setOrder(k as Order)} />
        <Pick label="Show" options={[{ key: "all", label: "All" }, { key: "watch", label: "Watchlist" }]} value={who} onChange={setWho} />
      </div>
      <div className="pay-cols">
        <section className="pay-panel">
          <h3>{seatName} pay by company, {placeName}</h3>
          <p className="pay-sub">
            Per year, one scale for every row. {clears.length > 0 && `Of ${sure.length}, ${clears.join(" and ")} on liquid pay: base, bonus and stock you can sell. `}
            The number is {by.label.toLowerCase()}.
          </p>
          <div className="pay-key">
            <span><i className="cash" />Base and bonus</span>
            <span><i className="stock" />Stock you can sell</span>
            <span><i className="private" />Private stock</span>
            <span><i className="range" />10th to 90th percentile, total pay</span>
          </div>
          <div className="pay-chart">
            <Lines refs={refs} max={max} />
            {sure.map(chartRow)}
            {guesses.length > 0 && <p className="pay-guess">Level not confirmed. No source names the {seatName} level at these, so it is our guess.</p>}
            {guesses.map(chartRow)}
          </div>
          {missing.length > 0 && <p className="pay-sub">No {seatName} figure for {placeName}: {missing.join(", ")}.</p>}
          <details>
            <summary>Show as a table</summary>
            <div className="pay-scroll">
              <table>
                <thead><tr>{["Company", "Level", "Base", "Bonus", "Stock", "Liquid", "Total", "Median", "10th", "90th"].map((h) => <th key={h}>{h}</th>)}</tr></thead>
                <tbody>
                  {rows.map(({ c, l }) => (
                    <tr key={c.slug}><td>{c.company}</td><td>{l.level}</td>
                      {[l.base, l.bonus, l.stock, l.liquid, l.total, l.median, l.p10, l.p90].map((v, i) => <td key={i}>{money(v)}</td>)}</tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </section>
        {pick && <Company row={pick} place={place} refs={refs} by={by} onDoc={setDoc} />}
      </div>
      {(data.totals_only.length > 0 || data.no_level_data.length > 0) && (
        <section className="pay-panel">
          <h3>Total only</h3>
          <p className="pay-sub">The {data.seats.find((s) => s.key === data.default_seat)?.label} median from the last fetch that worked. There is no split between cash and stock on file for these, so they can't be compared above.</p>
          <div className="pay-chips">
            {data.totals_only.map((t) => <span key={t.company} title={`fetched ${t.fetched}`}>{t.company} <b>{money(t.median)}</b></span>)}
          </div>
          {data.no_level_data.length > 0 && <p className="pay-sub">No level on file: {data.no_level_data.join(", ")}.</p>}
        </section>
      )}
      <p className="pay-sub">{data.attribution}. Bars are averages for the level, from what people reported.</p>
      {hovered && tip.hover && <PayCard c={hovered.c} l={hovered.l} pos={tip.hover.pos} />}
      {doc && <DocPopup doc={doc} onClose={() => setDoc(null)} />}
    </div>
  );
}

function Company({ row, place, refs, by, onDoc }: {
  row: Row; place: string; refs: { name: string; value: number }[]; by: (typeof ORDERS)[number]; onDoc: (doc: string) => void;
}) {
  const { c, l } = row;
  const levels = c.places[place] ?? [];
  const max = top(levels, refs.map((r) => r.value));
  const next = levels[levels.indexOf(l) + 1];
  const facts: [string, string][] = [
    ...refs.map((r): [string, string] => [`Liquid pay against the ${r.name.toLowerCase()}`, signed(l.liquid - r.value)]),
    ["Share of pay in stock", `${Math.round((l.stock / Math.max(l.total, 1)) * 100)}%`],
    ...(l.p10 != null && refs[0] ? [[`Low end against the ${refs[0].name.toLowerCase()}`, signed(l.p10 - refs[0].value)] as [string, string]] : []),
    ...(next ? [[`Next level, ${next.level}, adds in liquid pay`, signed(next.liquid - l.liquid)] as [string, string]] : []),
  ];
  const stock = c.parent ? `Pays in ${c.parent} stock (${c.ticker}).` : c.ticker ? `Stock trades as ${c.ticker}.` : "Private: the stock can't be sold until a sale or a listing.";
  return (
    <section className="pay-panel pay-side" aria-label={`Levels at ${c.company}`}>
      <h3>Levels at {c.company}</h3>
      <p className="pay-sub">{stock} Fetched {c.fetched}.</p>
      <div className="pay-chart">
        <Lines refs={refs} max={max} />
        {levels.map((x) => (
          <div key={x.level} className={`pay-row${x === l ? " on" : ""}`}>
            <span className="pay-name"><b>{x.level}</b>{x.title && <span>{x.title}</span>}</span>
            <PayBar pay={{ ...x, cash: x.base + x.bonus }} listed={!!c.ticker} max={max} />
            <span className="pay-num">{money(by.of(x))}</span>
          </div>
        ))}
      </div>
      <dl>{facts.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      <p className="pay-links">
        {c.doc && <button type="button" onClick={() => onDoc(c.doc!)}>Open the research entry</button>}
        <a href={c.url} target="_blank" rel="noreferrer">Open the levels.fyi page</a>
      </p>
    </section>
  );
}
