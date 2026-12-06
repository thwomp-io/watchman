// FareMatrix — every researched route against every upcoming travel window (`hn travel fares --json`).
//
// A cell is the cheapest nonstop economy round trip in that window's flights report, or the cheapest
// with stops when no nonstop was returned (marked), with first class where it was pulled. Shading is
// per route: how far a window sits above that route's own lowest fare, so the cheap weekend for each
// place stands out. A snapshot older than three weeks is marked stale. A cell opens its report; an
// empty cell means no report for that window. Nothing here is fetched or estimated.

import { useState } from "react";
import { ageText, STALE_DAYS } from "./Destinations";
import DocPopup from "./DocPopup";
import type { FareCell, FareMatrix as FareMatrixData } from "./generated/contracts";

const usd = (n: number) => `$${n.toLocaleString()}`;

/** 0 = the route's lowest fare … 4 = double it or more. */
export function heat(price: number, low: number): number {
  if (low <= 0) return 0;
  const over = price / low - 1;
  return over < 0.05 ? 0 : over < 0.25 ? 1 : over < 0.6 ? 2 : over < 1 ? 3 : 4;
}

function Cell({ c, low, onOpen }: { c: FareCell | undefined; low: number; onOpen: (doc: string) => void }) {
  if (!c) return <td className="fare-none" aria-label="no report">·</td>;
  const stale = (c.age_days ?? 0) > STALE_DAYS;
  const title = [
    c.nonstop ? "nonstop" : "with a stop: no nonstop returned",
    c.with_stops != null ? `${usd(c.with_stops)} with a stop` : "",
    c.first != null ? `first ${usd(c.first)}` : "",
    `snapshot ${ageText(c.age_days)}${c.researched ? ` (${c.researched})` : ""}`,
  ].filter(Boolean).join(" · ");
  return (
    <td className={`fare-cell heat-${heat(c.price, low)}${stale ? " stale" : ""}`}>
      <button type="button" title={title} onClick={() => onOpen(c.report)}>
        <b>{usd(c.price)}</b>
        {!c.nonstop && <em>1-stop</em>}
        {c.first != null && <span>first {usd(c.first)}</span>}
        {stale && <span className="fare-age">{ageText(c.age_days)}</span>}
      </button>
    </td>
  );
}

export default function FareMatrix({ data }: { data: FareMatrixData }) {
  const [doc, setDoc] = useState<string | null>(null);
  const rows = data?.rows ?? [];
  const windows = data?.windows ?? [];
  if (!rows.length) {
    return <p className="projections-empty">No fare reports for an upcoming window yet. `hn travel flights --report` writes one.</p>;
  }
  const home = rows.filter((r) => r.home);
  const other = rows.filter((r) => !r.home);
  const body = (group: typeof rows) => group.map((r) => (
    <tr key={`${r.origin}-${r.dest_iata}`}>
      <th scope="row">
        <span className="fare-route">{r.origin} → {r.dest_iata}</span>
        <span className="fare-names">{r.names.join(" / ")}</span>
      </th>
      {windows.map((w) => <Cell key={w.key} c={r.cells[w.key]} low={r.low} onOpen={setDoc} />)}
    </tr>
  ));
  return (
    <div className="fares">
      <div className="fares-scroll">
        <table className="fares-table">
          <thead>
            <tr>
              <th scope="col">Route</th>
              {windows.map((w) => <th key={w.key} scope="col">{w.label}</th>)}
            </tr>
          </thead>
          {home.length > 0 && <tbody>{body(home)}</tbody>}
          {other.length > 0 && (
            <tbody>
              {home.length > 0 && (
                <tr className="fares-group"><td colSpan={windows.length + 1}>From other airports</td></tr>
              )}
              {body(other)}
            </tbody>
          )}
        </table>
      </div>
      <p className="fares-note">
        Cheapest nonstop economy round trip, per person, from each window's report. Shading is each
        route against its own lowest fare. Prices are snapshots: hover a cell for its date.
      </p>
      {doc && <DocPopup doc={doc} onClose={() => setDoc(null)} />}
    </div>
  );
}
