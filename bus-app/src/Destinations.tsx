// Destinations — the research a corpus holds about each place, in two widgets on one tab.
//
// DestinationPicker (`hn travel destinations --json`): every destination as a tile (hero, what is on
// file, the home-airport flag, the cheapest upcoming fare with its age), with a search box and
// region / type filters. Clicking a tile sets the tab's shared selection (selection.ts, scope
// `destination`); the dossier widget follows it (`symbols_from: destination`). Nothing selected =
// "auto", which the verb resolves to `default`, the tile this picker highlights.
//
// DestinationDossier (`hn travel destination <slug> --json`): the page's own words (trip shape,
// season, screens) and everything researched: fares by travel window per origin, lodging by window
// with each property's nightly price, and the food banks. Every price shows the date it was
// researched and its age; a row opens the report it came from. Nothing here is fetched or estimated.

import { linkHost } from "./JsonView";
import { useMemo, useState } from "react";
import DocPopup from "./DocPopup";
import type {
  DestinationDossier as Dossier, DestinationEntry, DestinationIndex, FareWindow, LodgingWindow,
} from "./generated/contracts";
import { setSelection, useSelection } from "./selection";
import { Cover } from "./TripPicker";

const SCOPE = "destination";
const MONTHS = ["J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D"];
const MONTH_NAMES = ["January", "February", "March", "April", "May", "June", "July", "August", "September",
  "October", "November", "December"];

const words = (slug: string) => slug.replace(/-/g, " ");
const usd = (n: number | null | undefined) => (n == null ? "—" : `$${n.toLocaleString()}`);

/** "researched 3d ago", worded so an old snapshot reads as old. */
export function ageText(days: number | null | undefined): string {
  if (days == null) return "date unknown";
  if (days <= 0) return "today";
  if (days === 1) return "1 day old";
  return days < 60 ? `${days} days old` : `${Math.round(days / 30)} months old`;
}

/** A snapshot older than this many days is shown as stale. */
export const STALE_DAYS = 21;

const day = (iso: string | null | undefined) => {
  if (!iso) return "";
  const [y, m, d] = iso.split("-").map(Number);
  return new Date(y, m - 1, d).toLocaleDateString(undefined, { month: "short", day: "numeric" });
};
const span = (a: string, b: string | null | undefined) => (b ? `${day(a)} – ${day(b)}` : day(a));

export function onFile(e: DestinationEntry): string {
  const c = e.counts;
  const bits = [
    c.flights ? `${c.flights} fare ${c.flights === 1 ? "window" : "windows"}` : "",
    c.lodging ? `${c.lodging} lodging` : "",
    c.food ? "food bank" : "",
  ].filter(Boolean);
  return bits.length ? bits.join(" · ") : "page only";
}

export function DestinationPicker({ lane, data }: { lane: string; data: DestinationIndex }) {
  const entries = data?.entries ?? [];
  const picked = useSelection(lane, SCOPE);
  const active = picked && entries.some((e) => e.slug === picked) ? picked : data?.default ?? null;
  const [query, setQuery] = useState("");
  const [region, setRegion] = useState("");
  const [kind, setKind] = useState("");
  const [researched, setResearched] = useState(false);
  const [direct, setDirect] = useState(false);

  const shown = useMemo(() => {
    const q = query.trim().toLowerCase();
    return entries.filter((e) =>
      (!q || e.name.toLowerCase().includes(q) || e.slug.includes(q) || e.airport.toLowerCase() === q)
      && (!region || e.region === region)
      && (!kind || e.archetype === kind)
      && (!researched || e.counts.flights + e.counts.lodging + e.counts.food > 0)
      && (!direct || e.home_direct));
  }, [entries, query, region, kind, researched, direct]);

  if (!entries.length) return <p className="projections-empty">No destinations in the corpus yet.</p>;
  const home = data.home_airport;
  return (
    <div className="dest-picker">
      <div className="dest-filters">
        <input type="search" aria-label="Search destinations" placeholder="Search" value={query}
               onChange={(e) => setQuery(e.target.value)} />
        <select aria-label="Region" value={region} onChange={(e) => setRegion(e.target.value)}>
          <option value="">Every region</option>
          {data.regions.map((r) => <option key={r} value={r}>{words(r)}</option>)}
        </select>
        <select aria-label="Type" value={kind} onChange={(e) => setKind(e.target.value)}>
          <option value="">Every type</option>
          {data.archetypes.map((a) => <option key={a} value={a}>{words(a)}</option>)}
        </select>
        <label><input type="checkbox" checked={researched} onChange={(e) => setResearched(e.target.checked)} /> researched</label>
        {home && (
          <label><input type="checkbox" checked={direct} onChange={(e) => setDirect(e.target.checked)} /> {home} nonstop</label>
        )}
        <span className="dest-count">{shown.length} of {entries.length}</span>
      </div>
      <div className="dest-grid" role="toolbar" aria-label="Destinations">
        {shown.map((e) => {
          const bare = e.counts.flights + e.counts.lodging + e.counts.food === 0;
          return (
            <button key={e.slug} type="button" aria-pressed={e.slug === active} title={e.blurb || e.name}
                    className={`picker-tile dest-tile${e.slug === active ? " active" : ""}${bare ? " bare" : ""}`}
                    onClick={() => setSelection(lane, SCOPE, e.slug)}>
              {e.hero
                ? <Cover path={e.hero} />
                : <span className="picker-cover dest-plate" aria-hidden="true">{e.airport || e.name.slice(0, 3).toUpperCase()}</span>}
              <span className="picker-body">
                <strong>{e.name}</strong>
                <span className="picker-when">
                  {e.airport || "no airport set"}
                  {e.home_direct && <em className="dest-chip direct">{e.home_airport} nonstop</em>}
                  {e.in_season && <em className="dest-chip season">in season</em>}
                </span>
                <span className="picker-sum">{onFile(e)}</span>
                {e.cheapest && (
                  <span className={`dest-fare${(e.cheapest.age_days ?? 0) > STALE_DAYS ? " stale" : ""}`}>
                    from {usd(e.cheapest.price)} {e.cheapest.origin} · {day(e.cheapest.depart)}
                  </span>
                )}
              </span>
            </button>
          );
        })}
        {shown.length === 0 && <p className="projections-empty">Nothing matches those filters.</p>}
      </div>
    </div>
  );
}

function Stamp({ researched, age }: { researched: string | null; age: number | null }) {
  const stale = (age ?? 0) > STALE_DAYS;
  return (
    <span className={`dest-stamp${stale ? " stale" : ""}`} title={researched ? `Researched ${researched}` : undefined}>
      {ageText(age)}
    </span>
  );
}

function Fares({ fares, onOpen }: { fares: FareWindow[]; onOpen: (doc: string) => void }) {
  const origins = [...new Set(fares.flatMap((w) => w.origins.map((o) => o.origin)))];
  const homes = new Set(fares.flatMap((w) => w.origins.filter((o) => o.home).map((o) => o.origin)));
  origins.sort((a, b) => Number(homes.has(b)) - Number(homes.has(a)) || a.localeCompare(b));
  return (
    <table className="dest-table">
      <thead>
        <tr>
          <th scope="col">Window</th>
          {origins.map((o) => <th key={o} scope="col" colSpan={2}>{o}{homes.has(o) && <em className="dest-chip direct">home</em>}</th>)}
          <th scope="col">Snapshot</th>
        </tr>
        <tr className="dest-subhead">
          <th></th>
          {origins.map((o) => [<th key={`${o}e`} scope="col">Economy</th>, <th key={`${o}f`} scope="col">First</th>])}
          <th></th>
        </tr>
      </thead>
      <tbody>
        {fares.map((w) => (
          <tr key={w.depart} className={w.past ? "past" : ""}>
            <th scope="row">
              <button type="button" className="dest-link" onClick={() => onOpen(w.report)}>{span(w.depart, w.return)}</button>
              {w.past && <em className="dest-chip">past</em>}
            </th>
            {origins.map((code) => {
              const o = w.origins.find((x) => x.origin === code);
              if (!o || o.economy == null) {
                return [<td key={`${code}e`} className="none" colSpan={2}>no fare returned</td>];
              }
              const viaStop = o.economy_nonstop == null || o.economy_nonstop > o.economy;
              return [
                <td key={`${code}e`}>
                  <b>{usd(o.economy)}</b>
                  <span className="dest-sub">
                    {viaStop ? "1+ stop" : "nonstop"}
                    {viaStop && o.economy_nonstop != null && ` · nonstop ${usd(o.economy_nonstop)}`}
                    {viaStop && o.economy_nonstop == null && " · no nonstop"}
                  </span>
                </td>,
                <td key={`${code}f`}>{usd(o.first)}</td>,
              ];
            })}
            <td><Stamp researched={w.researched} age={w.age_days} /></td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

const BAND_TEXT: Record<string, string> = { under: "under band", "in-band": "in band", splurge: "splurge" };
const SHOWN_PROPERTIES = 6;

function Lodging({ stay, onOpen }: { stay: LodgingWindow; onOpen: (doc: string) => void }) {
  const [all, setAll] = useState(false);
  const rows = all ? stay.hotels : stay.hotels.slice(0, SHOWN_PROPERTIES);
  const priced = stay.hotels.filter((p) => p.price_per_night != null);
  return (
    <div className={`dest-stay${stay.past ? " past" : ""}`}>
      <p className="dest-stay-head">
        <button type="button" className="dest-link" onClick={() => onOpen(stay.report)}>
          {span(stay.check_in, stay.check_out)}
        </button>
        {stay.nights != null && <span> · {stay.nights} nights</span>}
        {priced.length > 0 && (
          <span> · {usd(priced[0].price_per_night)} – {usd(priced[priced.length - 1].price_per_night)} a night</span>
        )}
        {stay.past && <em className="dest-chip">past</em>}
        <Stamp researched={stay.researched} age={stay.age_days} />
      </p>
      <table className="dest-table dest-lodging">
        <tbody>
          {rows.map((p) => (
            <tr key={p.name}>
              <th scope="row">{p.link ? <a href={p.link} target="_blank" rel="noreferrer">{p.name}</a> : p.name}</th>
              <td>{p.hotel_class != null ? `${p.hotel_class}★` : ""}</td>
              <td>{p.rating != null ? `${p.rating.toFixed(1)}${p.reviews != null ? ` (${p.reviews.toLocaleString()})` : ""}` : ""}</td>
              <td><b>{p.price_per_night != null ? `${usd(p.price_per_night)}` : "no price"}</b></td>
              <td>{p.band && <em className={`dest-chip band-${p.band}`}>{BAND_TEXT[p.band] ?? p.band}</em>}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {stay.hotels.length > SHOWN_PROPERTIES && (
        <button type="button" className="dest-more" onClick={() => setAll(!all)}>
          {all ? "show fewer" : `show all ${stay.hotels.length}`}
        </button>
      )}
    </div>
  );
}

export function DestinationDossier({ data }: { data: Dossier & { available?: boolean; reason?: string } }) {
  const [doc, setDoc] = useState<string | null>(null);
  if (!data || data.available === false) {
    return <p className="projections-empty">{data?.reason ?? "Pick a destination."}</p>;
  }
  const nothing = !data.fares.length && !data.lodging.length && !data.food.length && !(data.seasonal ?? []).length;
  return (
    <div className="dossier">
      <div className={`dossier-head${data.hero ? "" : " plain"}`}>
        {data.hero && <div className="dossier-hero">
          {/* keyed: Cover loads its image once per mount, and this one changes with the selection */}
          <Cover key={data.hero ?? "none"} path={data.hero} />
          {data.hero_caption && <span className="dossier-caption">{data.hero_caption}</span>}
        </div>}
        <div className="dossier-facts">
          <h3>{data.name}</h3>
          <p className="dossier-chips">
            {data.airport && <em className="dest-chip">{data.airport}</em>}
            {data.home_direct && <em className="dest-chip direct">{data.home_airport} nonstop</em>}
            {data.region && <em className="dest-chip">{words(data.region)}</em>}
            {data.archetype && <em className="dest-chip">{words(data.archetype)}</em>}
          </p>
          {data.trip_shape && <p className="dossier-shape">{data.trip_shape}</p>}
          {data.best_months.length > 0 && (
            <p className="dossier-months" aria-label={`Best months: ${data.best_months.map((m) => MONTH_NAMES[m - 1]).join(", ")}`}>
              <span>Best months</span>
              {MONTHS.map((m, i) => (
                <i key={i} className={data.best_months.includes(i + 1) ? "on" : ""} title={MONTH_NAMES[i]}>{m}</i>
              ))}
            </p>
          )}
          {data.season_note && <p className="dossier-note">{data.season_note}</p>}
          {data.screens.length > 0 && (
            <ul className="dossier-screens">{data.screens.map((s) => <li key={s}>{s}</li>)}</ul>
          )}
          <button type="button" className="dest-link" onClick={() => setDoc(data.doc)}>open the page ↗</button>
        </div>
      </div>

      {nothing && <p className="projections-empty">Nothing researched for {data.name} yet: no fare, lodging or food report on file.</p>}

      {data.fares.length > 0 && (
        <section>
          <h4>Fares by travel window <span>round trip, per person, cheapest returned</span></h4>
          <Fares fares={data.fares} onOpen={setDoc} />
        </section>
      )}
      {data.lodging.length > 0 && (
        <section>
          <h4>Lodging by window <span>nightly price, lowest first</span></h4>
          {data.lodging.map((s) => <Lodging key={s.check_in} stay={s} onOpen={setDoc} />)}
        </section>
      )}
      {data.food.map((bank) => (
        <section key={bank.report}>
          <h4>
            Food bank <span>{bank.rows.length} places · researched {bank.researched}</span>
            <button type="button" className="dest-link" onClick={() => setDoc(bank.report)}>open ↗</button>
          </h4>
          <table className="dest-table dest-food">
            <tbody>
              {bank.rows.map((r) => (
                <tr key={r.place}>
                  <th scope="row">{r.place}</th>
                  <td>{r.label && <em className={`dest-chip label-${r.label}`}>{r.label}</em>}</td>
                  <td>{r.rating ?? ""}</td>
                  <td>{r.area ?? ""}</td>
                  <td className="dest-read">{r.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      ))}
      {(data.seasonal ?? []).length > 0 && (
        <section>
          <h4>Seasonal and free <span>not on a ticketing site; check the source before going</span></h4>
          <table className="dest-table dest-seasonal">
            <tbody>
              {(data.seasonal ?? []).map((r) => (
                <tr key={`${r.name}-${r.start}`}>
                  <th scope="row">{r.name}</th>
                  <td>{r.start === r.end ? r.start : `${r.start} → ${r.end}`}</td>
                  <td>{[r.times, r.cost].filter(Boolean).join(" · ")}</td>
                  <td className="dest-read">
                    {[r.place, r.note].filter(Boolean).join(" · ")}
                    {r.verify && <em className="dest-chip label-verify"> {r.verify}</em>}
                  </td>
                  <td>{r.url && <a className="ext-link" href={r.url} target="_blank" rel="noreferrer">{linkHost(r.url)} ↗</a>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}
      {doc && <DocPopup doc={doc} onClose={() => setDoc(null)} />}
    </div>
  );
}
