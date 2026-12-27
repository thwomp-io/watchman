// Holdings — the Holdings tab: what was decided about each position, and whether anything has brought it
// back up. One widget over `hn finance holdings-view --json`, because a position picked in one panel is
// marked in all of them.
//
// The words on a card are the reader's own, from a file they keep; nothing here is advice and nothing is
// filled in. A card's size is its share of the account. The entry appraisal, the cost and the note behind a
// quote sit behind a click. A part that could not be read says so in its own panel.

import { createContext, useContext, useMemo, useState } from "react";
import type { CSSProperties, PointerEvent, ReactNode } from "react";
import "./Holdings.css";
import DocPopup from "./DocPopup";
import type { HeldPosition, HoldingsView, LaneTotal } from "./generated/contracts";
import {
  checkDay, day, dollars, heavy, placeChecks, riskRows, share, signed, sizeOf, twoColumns,
} from "./holdingsModel";
import { useMeasure } from "./viz/common";

const CHANGED: Record<string, string> = { price: "Price", business: "Business", view: "Your view" };
const MOVE_STATE: Record<string, string> = { ticket: "Ticket written", draft: "Draft" };
const tone = (v: number | null | undefined) => (v == null || Math.abs(v) < 0.005 ? "" : v < 0 ? "neg" : "pos");

// ————— one position marked everywhere —————

interface Focus {
  active: string | null; // under the pointer or the keyboard, else pinned
  pinned: string | null;
  over: (symbol: string | null) => void;
  pin: (symbol: string) => void;
  openDoc: (doc: string) => void;
}
const FocusContext = createContext<Focus>(null as never);
const useFocus = () => useContext(FocusContext);

/** Handlers that mark `symbol` while a mouse is on it or it has the keyboard. A finger pins instead. */
function useMark(symbol: string) {
  const { over } = useFocus();
  return {
    onPointerEnter: (e: PointerEvent) => { if (e.pointerType === "mouse") over(symbol); },
    onPointerLeave: (e: PointerEvent) => { if (e.pointerType === "mouse") over(null); },
    onFocus: () => over(symbol),
    onBlur: () => over(null),
  };
}
/** The class that dims a mark belonging to none of the marked position's names. */
function useDim() {
  const { active } = useFocus();
  return (symbols: string[]) => (active && !symbols.includes(active) ? " hv-dim" : "");
}

function Panel({ title, note, className = "", children }: {
  title: string; note?: ReactNode; className?: string; children: ReactNode;
}) {
  return (
    <section className={`hv-panel ${className}`}>
      <h3>{title}</h3>
      {children}
      {note && <p className="hv-note">{note}</p>}
    </section>
  );
}

// ————— the decisions —————

function Details({ p, since }: { p: HeldPosition; since: string | null }) {
  const { openDoc } = useFocus();
  const a = p.appraisal;
  const rows: [string, ReactNode][] = [];
  if (p.avg_cost) rows.push(["Shares", `${p.shares.toLocaleString("en-US", { maximumFractionDigits: 3 })} at $${p.avg_cost.toFixed(2)}`]);
  if (p.added && since) rows.push([`Added since ${day(since)}`, dollars(p.added)]);
  if (p.risk_pct !== null) rows.push(["Share of risk", `${p.risk_pct.toFixed(1)}% on ${p.money_pct.toFixed(1)}% of the money`]);
  if (p.stand_in) rows.push(["Measured by", p.stand_in]);
  rows.push(["Entry appraisal", a
    ? `Item level ${a.item_level}, ${a.entry_item_level} at your cost`
    : `None: ${p.appraisal_missing}`]);
  const docs: [string, string][] = [];
  if (p.source) docs.push([p.quote_date ? `Your note, ${day(p.quote_date)}` : "Your note", p.source.split("#")[0]]);
  if (a?.provenance) docs.push(["Research", a.provenance]);
  return (
    <div className="hv-more" id={`hv-more-${p.symbol}`}>
      <dl>{rows.map(([k, v]) => <div key={k}><dt>{k}</dt><dd>{v}</dd></div>)}</dl>
      {docs.length > 0 && (
        <div className="hv-docs">
          {docs.map(([label, doc]) => <button key={doc} type="button" onClick={() => openDoc(doc)}>{label}</button>)}
        </div>
      )}
    </div>
  );
}

function Card({ p, rank, since }: { p: HeldPosition; rank: number; since: string | null }) {
  const { active, pinned, pin } = useFocus();
  const mark = useMark(p.symbol);
  const open = pinned === p.symbol;
  const loud = Math.abs(p.day_pct ?? 0) >= 5 ? ` loud ${tone(p.day_pct)}` : "";
  return (
    <article className={`hv-card ${sizeOf(p)}${active === p.symbol ? " on" : ""}`} data-symbol={p.symbol}
             style={{ order: rank }}>
      <button type="button" className="hv-face" aria-expanded={open} aria-controls={open ? `hv-more-${p.symbol}` : undefined}
              onClick={() => pin(p.symbol)} {...mark}>
        <span className="hv-top">
          <span className="hv-who"><b>{p.name}</b>{p.job && <span className="hv-job">{p.job}</span>}</span>
          <span className="hv-figures">
            <b>{dollars(p.value)}</b>
            {p.day_pct !== null && (
              <span className={`hv-today${loud}`}>
                <i>Today{p.day_estimated ? ", estimated" : ""}</i> <em className={tone(p.day_pct)}>{signed(p.day_pct)}</em>
              </span>
            )}
            {p.gain_pct !== null && (
              <span><i>Vs cost</i> <em className={tone(p.gain_pct)}>{signed(p.gain_pct, 0)}</em></span>
            )}
          </span>
        </span>
        {p.quote && <q className="hv-quote">{p.quote}</q>}
        <span className="hv-facts">
          {p.what_changed && <><i>What changed</i><span>{CHANGED[p.what_changed] ?? p.what_changed}</span></>}
          <i>{p.lane === "leaving" ? "Waiting on" : "Revisit if"}</i>
          {p.revisit_if
            ? <span>{p.revisit_if}</span>
            : <span className="hv-unset">{p.discussed ? "Not written yet" : "Not discussed yet"}</span>}
        </span>
      </button>
      {open && <Details p={p} since={since} />}
    </article>
  );
}

function Lane({ lane, view }: { lane: LaneTotal; view: HoldingsView }) {
  const cards = view.positions.filter((p) => p.lane === lane.id);
  const columns = lane.id === "hold" && cards.length > 2 ? twoColumns(cards) : [cards]; // Hold has twice the width
  return (
    <section className={`hv-lane ${lane.id}`} aria-label={lane.label}>
      <header>
        <h3>{lane.label}</h3>
        <span>{dollars(lane.value)}, {share(lane.pct)} of account</span>
        <div className="hv-lane-rule" aria-hidden="true"><i style={{ width: `${Math.min(100, lane.pct)}%` }} /></div>
      </header>
      {cards.length === 0 && <p className="hv-note">Nothing here.</p>}
      <div className="hv-columns" data-columns={columns.length}>
        {columns.map((col, i) => (
          <div key={i} className="hv-column">{col.map((p) => <Card key={p.symbol} p={p} rank={cards.indexOf(p)} since={view.since} />)}</div>
        ))}
      </div>
    </section>
  );
}

// ————— the panels —————

function RiskChart({ view }: { view: HoldingsView }) {
  const dim = useDim();
  const { rows, rest } = useMemo(() => riskRows(view.positions), [view.positions]);
  const top = Math.max(10, ...rows.flatMap((p) => [p.money_pct, p.risk_pct ?? 0]));
  const max = Math.ceil(top / 10) * 10;
  const at = (v: number) => `${(Math.max(0, v) / max) * 100}%`;
  const ticks = Array.from({ length: max / 10 + 1 }, (_, i) => i * 10);
  if (view.risk_error) return <p className="hv-warn">Could not be measured: {view.risk_error}</p>;
  return (
    <>
      <div className="hv-risk-head">
        <span className="hv-key"><span><i className="money" />Money</span><span><i className="risk" />Risk, past year</span></span>
        <span>Money</span><span>Risk</span>
      </div>
      <div className="hv-risk">
        <div className="hv-grid" aria-hidden="true">
          {ticks.map((t) => <i key={t} style={{ left: `${(t / max) * 100}%` }}><span>{t}%</span></i>)}
        </div>
        {rows.map((p) => <RiskRow key={p.symbol} p={p} at={at} dim={dim([p.symbol])} />)}
      </div>
      {rest.count > 0 && (
        <div className="hv-risk-rest">
          <span>{rest.count} smaller positions</span><span>{share(rest.money)}</span><span>{share(rest.risk)}</span>
        </div>
      )}
    </>
  );
}

function RiskRow({ p, at, dim }: { p: HeldPosition; at: (v: number) => string; dim: string }) {
  const mark = useMark(p.symbol);
  const { pin } = useFocus();
  const risk = p.risk_pct;
  const [lo, hi] = [Math.min(p.money_pct, risk ?? p.money_pct), Math.max(p.money_pct, risk ?? p.money_pct)];
  return (
    <button type="button" className={`hv-risk-row${heavy(p) ? " heavy" : ""}${dim}`} data-symbol={p.symbol}
            onClick={() => pin(p.symbol)} {...mark}>
      <span className="hv-name">{p.name}</span>
      <span className="hv-track">
        {risk !== null && <i className="span" style={{ left: at(lo), width: `calc(${at(hi)} - ${at(lo)})` } as CSSProperties} />}
        <i className="dot money" style={{ left: at(p.money_pct) }} />
        {risk !== null && <i className="dot risk" style={{ left: at(risk) }} />}
      </span>
      <span>{share(p.money_pct)}</span>
      <span className="hv-risk-value">{risk === null ? "—" : share(risk)}</span>
    </button>
  );
}

function Added({ view }: { view: HoldingsView }) {
  const dim = useDim();
  const rows = view.positions.filter((p) => (p.added ?? 0) > 0).sort((a, b) => b.added! - a.added!);
  if (!rows.length) return <p className="hv-note">Nothing bought.</p>;
  const max = rows[0].added!;
  return (
    <>
      <div className="hv-key"><span><i className="build" />Build</span><span><i className="money" />Everything else</span></div>
      <div className="hv-added">{rows.map((p) => <AddedRow key={p.symbol} p={p} max={max} dim={dim([p.symbol])} />)}</div>
    </>
  );
}

function AddedRow({ p, max, dim }: { p: HeldPosition; max: number; dim: string }) {
  const mark = useMark(p.symbol);
  const { pin } = useFocus();
  return (
    <button type="button" className={`hv-added-row${dim}`} data-symbol={p.symbol} onClick={() => pin(p.symbol)} {...mark}>
      <span className="hv-name">{p.name}</span>
      <span className="hv-bar"><i className={p.lane === "build" ? "build" : ""} style={{ width: `${(p.added! / max) * 100}%` }} /></span>
      <span>{dollars(p.added!)}</span>
    </button>
  );
}

function FallBar({ view }: { view: HoldingsView }) {
  const { market_pct: market, account_pct: account, limit_pct: limit } = view.fall;
  if (account === null) return <p className="hv-warn">No estimate: the account's beta could not be measured.</p>;
  const max = Math.max(60, Math.ceil(Math.max(-account, -(limit ?? 0)) / 10) * 10 + 10);
  const at = (v: number) => `${(-v / max) * 100}%`;
  const over = limit !== null && account < limit;
  return (
    <div className="hv-fall" role="img"
         aria-label={`Market ${share(market)}, this account ${share(account)}${limit === null ? "" : `, your limit ${share(limit)}`}`}>
      <span className="hv-fall-account" style={{ width: at(account) }}>This account <b>{share(account)}</b></span>
      <div className="hv-fall-bar">
        <i className={over ? "over" : ""} style={{ width: at(Math.min(0, account)) }} />
        <i className="tick" style={{ left: at(market) }} />
        {limit !== null && <i className="limit" style={{ left: at(limit) }} />}
      </div>
      <div className="hv-fall-marks">
        <span style={{ left: at(market) }}>{view.fall.market} {share(market)}</span>
        {limit !== null && <span className="limit" style={{ left: at(limit) }}>Your limit {share(limit)}</span>}
      </div>
    </div>
  );
}

function Moves({ view, name }: { view: HoldingsView; name: (s: string) => string }) {
  const dim = useDim();
  const { openDoc } = useFocus();
  if (!view.moves.length) return <p className="hv-note">None.</p>;
  return (
    <div className="hv-moves">
      {view.moves.map((m, i) => (
        <div key={i} className={`hv-move${dim([...m.sells, ...m.buys])}`}>
          <div>{m.sells.map((s) => <span key={s}>{name(s)}</span>)}</div>
          <div className="hv-arrow"><span>{dollars(m.usd)}</span><i aria-label="to" /></div>
          <div>{m.buys.map((s) => <span key={s}>{name(s)}</span>)}</div>
          {m.ref
            ? <button type="button" onClick={() => openDoc(m.ref!)}>{MOVE_STATE[m.state] ?? m.state}</button>
            : <span className="hv-state">{MOVE_STATE[m.state] ?? m.state}</span>}
        </div>
      ))}
    </div>
  );
}

const TIER = 42; // one label: its two lines and the air around them

function Checks({ view }: { view: HoldingsView }) {
  const { ref, width } = useMeasure(0.1);
  const dim = useDim();
  const { placed, above, below } = useMemo(() => placeChecks(view.checks, view.today, width), [view.checks, view.today, width]);
  if (!view.checks.length) return <p className="hv-note">None on the calendar.</p>;
  const list = width < 720;
  return (
    <div ref={ref}>
      {list ? (
        <ol className="hv-checks-list">
          {view.checks.map((c) => (
            <li key={c.date + c.label} className={dim(c.symbols)}>
              <i className={c.confirmed ? "sure" : ""} /><span>{checkDay(c)}</span><span>{c.label}</span>
            </li>
          ))}
        </ol>
      ) : (
        <ol className="hv-checks" style={{ height: (above + below) * TIER + 14, "--line": `${above * TIER + 6}px` } as CSSProperties}>
          <li className="today">Today</li>
          {placed.map(({ check: c, x, tier, above: up }) => (
            <li key={c.date + c.label} className={`${up ? "up" : ""}${dim(c.symbols)}`} style={{ left: x }}>
              <i className={c.confirmed ? "sure" : ""} />
              <div style={{ height: (tier + 1) * TIER }}><b>{c.label}</b><span>{checkDay(c)}</span></div>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export default function Holdings({ data: view }: { data: HoldingsView }) {
  const [hover, setHover] = useState<string | null>(null);
  const [pinned, setPinned] = useState<string | null>(null);
  const [doc, setDoc] = useState<string | null>(null);
  const focus = useMemo<Focus>(() => ({
    active: hover ?? pinned, pinned, over: setHover, openDoc: setDoc,
    pin: (s) => setPinned((was) => (was === s ? null : s)),
  }), [hover, pinned]);
  const names = useMemo(() => new Map(view.positions.map((p) => [p.symbol, p.name])), [view.positions]);
  const lane = (id: string) => view.lanes.find((l) => l.id === id)!;
  if (!view.positions.length) return <p className="hv-note">No holdings on record.</p>;
  return (
    <FocusContext.Provider value={focus}>
      <div className="hv">
        {view.warnings.length > 0 && (
          <ul className="hv-warnings">{view.warnings.map((w) => <li key={w}>{w}</li>)}</ul>
        )}
        <div className="hv-cols">
          <section className="hv-panel hv-board">
            <div className="hv-account">
              <span><i>Account</i><b>{dollars(view.account_value)}</b></span>
              {view.day_usd !== null && (
                <span><i>Today</i><b className={tone(view.day_usd)}>{view.day_usd < 0 ? "" : "+"}{dollars(view.day_usd)}</b>
                  {view.day_pct !== null && <em className={tone(view.day_pct)}>{signed(view.day_pct)}</em>}</span>
              )}
              <span><i>Cash</i><b>{dollars(view.cash)}</b></span>
            </div>
            <div className="hv-lanes">
              <Lane lane={lane("build")} view={view} />
              <Lane lane={lane("hold")} view={view} />
              <div className="hv-lane-pair">
                <Lane lane={lane("decide")} view={view} />
                <Lane lane={lane("leaving")} view={view} />
              </div>
              <section className="hv-next"><h3>Next checks</h3><Checks view={view} /></section>
            </div>
          </section>
          <Panel title="Share of money and share of risk" className="hv-riskpanel" note={view.notes.join(" ")}>
            <RiskChart view={view} />
          </Panel>
          <Panel title={view.since ? `Added since ${day(view.since)}` : "Added"} className="hv-addpanel" note={view.added_note}>
            <Added view={view} />
          </Panel>
          <div className="hv-side">
            <Panel title={`If ${view.fall.market === "S&P 500" ? "the S&P 500" : view.fall.market} falls ${-view.fall.market_pct}%`} note={view.fall.account_pct === null ? "" : "A straight line from the past year."}>
              <FallBar view={view} />
            </Panel>
            <Panel title="Planned moves"><Moves view={view} name={(s) => names.get(s) ?? s} /></Panel>
          </div>
        </div>
      </div>
      {doc && <DocPopup doc={doc} onClose={() => setDoc(null)} />}
    </FocusContext.Provider>
  );
}
