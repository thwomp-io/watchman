// The homes a listing alert sent, as photo cards: what each costs a month at the tab's down payment and
// rate, beside the typical home in its zip and the sales most like it.
//
// Photos are the stored copies, read through the console like any corpus image and only once a card is
// near the screen. The listing link is the alert's own, so opening it is the same as clicking the email.

import { useEffect, useRef, useState } from "react";
import { loadImage } from "./BankTiles";
import type { Controls, ListingRow, Status, Zip } from "./generated/contracts";
import {
  byRoom, count, homeFilters, homeTag, lotLabel, mapUrl, monthlyCost, newestFirst, openAhead, roomy, short, usd,
  type Choice, type HomeFilter,
} from "./houseModel";
import { useMeasure } from "./viz/common";

const CARD = 290, GAP = 14; // the grid's, from House.css
const when = (iso: string) =>
  new Date(`${iso}T12:00:00Z`).toLocaleDateString("en-US", { month: "short", day: "numeric", timeZone: "UTC" });

function Photo({ path, alt }: { path: string | null; alt: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [near, setNear] = useState(() => typeof IntersectionObserver === "undefined");
  const [src, setSrc] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  useEffect(() => {
    if (near || !ref.current) return;
    const io = new IntersectionObserver((seen) => { if (seen.some((e) => e.isIntersecting)) { setNear(true); io.disconnect(); } },
      { rootMargin: "300px" });
    io.observe(ref.current);
    return () => io.disconnect();
  }, [near]);
  useEffect(() => {
    if (!path || !near) return;
    let live = true;
    loadImage(path).then((d) => { if (live) setSrc(d); }).catch(() => { if (live) setFailed(true); });
    return () => { live = false; };
  }, [path, near]);
  return (
    <span ref={ref} className="house-photo">
      {src ? <img src={src} alt={alt} /> : (!path || failed) && <i>No photo</i>}
    </span>
  );
}

function Home({ l, zip, choice, controls, today }: {
  l: ListingRow; zip?: Zip; choice: Choice; controls: Controls; today: string;
}) {
  const tag = homeTag(l);
  const picture = <><Photo path={l.photo} alt={l.address} />{tag && <span className="house-tag">{tag}</span>}</>;
  return (
    <article className="house-home" data-address={l.address}>
      {l.link
        ? <a className="house-shot" href={l.link} target="_blank" rel="noreferrer" aria-label={`${l.address}, open the listing`}>{picture}</a>
        : <div className="house-shot">{picture}</div>}
      <div className="house-home-body">
        <div className="house-asking">{usd(l.price)}{l.was !== null && <s>{usd(l.was)}</s>}</div>
        <div className="house-facts">{l.beds} bed, {l.baths} bath, {count(l.sqft)} sq ft, {lotLabel(l.lot)}</div>
        <div className="house-dim">{l.address}, {l.city}</div>
        {l.features.length > 0 && (
          <div className="house-dim house-features">
            {byRoom(l.features).map((f, i) => <span key={f}>{i > 0 && ", "}{roomy(f) ? <b>{f}</b> : f}</span>)}
          </div>
        )}
        {openAhead(l, today) && <div className="house-open">Open house {l.open_house}</div>}
        <dl>
          <div><dt>Monthly cost</dt><dd>{usd(monthlyCost(l.price, choice, controls, l.hoa_month ?? 0).total)}</dd></div>
          <div><dt>Asking, a sq ft</dt><dd>{usd(l.price / l.sqft)}</dd></div>
          {zip && <div><dt>Typical home in {l.zip}</dt><dd>{short(zip.value)}</dd></div>}
          {l.similar_median !== null && <div><dt>{l.similar} similar sales, median</dt><dd>{short(l.similar_median)}</dd></div>}
        </dl>
        <div className="house-links">
          {l.link && <a href={l.link} target="_blank" rel="noreferrer">Redfin listing</a>}
          <a href={mapUrl(l)} target="_blank" rel="noreferrer">Map</a>
          <span>Sent {when(l.last_seen)}</span>
        </div>
      </div>
    </article>
  );
}

export default function HouseHomes({ rows, zips, choice, controls, minLot, today, status, picked }: {
  rows: ListingRow[]; zips: Map<string, Zip>; choice: Choice; controls: Controls; minLot: number; today: string;
  status: Status; picked: string | null;
}) {
  const [filter, setFilter] = useState<HomeFilter | null>(null);
  const [all, setAll] = useState(false);
  const { ref, width } = useMeasure();
  const here = newestFirst(rows.filter((l) => picked === null || l.zip === picked));
  const filters = homeFilters(today, minLot, choice.price);
  const kept = here.filter(filters.find((f) => f.key === filter)?.keep ?? (() => true));
  // two full rows, however many cards the panel is wide
  const first = Math.max(6, 2 * Math.floor((width + GAP) / (CARD + GAP)));
  const shown = all ? kept : kept.slice(0, first);
  const missing = here.filter((l) => l.similar_median === null && !l.has_sales).length;
  return (
    <section className="house-panel wide house-homes">
      <h3>Homes from your alerts</h3>
      {status.error && <p className="house-late">Couldn't read them: {status.error}</p>}
      <div className="house-tools" role="group" aria-label="Filter the homes">
        <button type="button" aria-pressed={filter === null} onClick={() => setFilter(null)}>All <i>{here.length}</i></button>
        {filters.map((f) => (
          <button key={f.key} type="button" aria-pressed={filter === f.key} onClick={() => setFilter(filter === f.key ? null : f.key)}>
            {f.label} <i>{here.filter(f.keep).length}</i>
          </button>
        ))}
      </div>
      {shown.length === 0 && <p className="house-sub">{picked && here.length === 0 ? "None in this zip." : "None right now."}</p>}
      <div ref={ref} className="house-homes-grid">
        {shown.map((l) => <Home key={l.address + l.zip} l={l} zip={zips.get(l.zip)} choice={choice} controls={controls} today={today} />)}
      </div>
      {kept.length > first && (
        <div className="house-tools house-more">
          <button type="button" onClick={() => setAll(!all)}>{all ? `Show the newest ${first}` : `Show all ${kept.length}`}</button>
        </div>
      )}
      {missing > 0 && <p className="house-sub">{missing} of these are in a county whose past sales are not loaded, so they have no similar sales.</p>}
    </section>
  );
}
