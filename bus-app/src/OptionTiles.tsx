// OptionTiles — a trip's option bank, for a trip still being decided: one tile per candidate
// (`hn travel options --json`, OptionBank). It follows the Trips tab's picker like the schedule and
// bank widgets do, and shows nothing but a line when the picked trip has no bank.
//
// A tile: the hero photo, the name and lane, the all-in cost (one fare per traveler plus the nights at
// the cheapest in-band stay, as the verb computed it, with the numbers it added on hover), the fare with its
// snapshot age, the in-band and splurge stays (or the price range when no lodging band is set), and the
// reason it is in the bank. Clicking opens every stay with its photo, rating and booking link.
//
// Filters: lane, tags, the planner's lead picks, a budget ("under $X all-in"), and the shortlist. The
// shortlist is the viewer's own: a ☆ on each tile, kept in this browser (the console never edits the
// vault), seeded from the options the file already marks `shortlist`. "Copy" puts it on the clipboard
// as text, to send on or hand back to whoever keeps the file.

import { useEffect, useMemo, useState, useSyncExternalStore } from "react";
import { Gallery } from "./BankTiles";
import { ageText, STALE_DAYS } from "./Destinations";
import DocPopup from "./DocPopup";
import type { OptionBank, OptionCard, OptionStay } from "./generated/contracts";

const usd = (n: number) => `$${n.toLocaleString()}`;

// --- the viewer's shortlist, per trip, in localStorage ------------------------------------------
const SHORTLIST_PREFIX = "watchman.shortlist.";
const listeners = new Set<() => void>();
const memory = new Map<string, string>();

function readShortlist(trip: string): string | null {
  if (memory.has(trip)) return memory.get(trip) ?? null;
  try {
    return window.localStorage.getItem(SHORTLIST_PREFIX + trip);
  } catch {
    return null;
  }
}

export function setShortlist(trip: string, ids: string[]): void {
  const v = JSON.stringify(ids);
  memory.set(trip, v);
  try {
    window.localStorage.setItem(SHORTLIST_PREFIX + trip, v);
  } catch {
    /* a per-viewer convenience only */
  }
  listeners.forEach((l) => l());
}

/** The viewer's shortlist for a trip; before they have touched it, the options the file marks. */
export function useShortlist(trip: string, seeded: string[]): string[] {
  const raw = useSyncExternalStore(
    (cb) => { listeners.add(cb); return () => listeners.delete(cb); },
    () => readShortlist(trip),
  );
  if (raw == null) return seeded;
  try {
    const v = JSON.parse(raw);
    return Array.isArray(v) ? v.filter((x): x is string => typeof x === "string") : seeded;
  } catch {
    return seeded;
  }
}

// --- the text a tile and the copy button share --------------------------------------------------

export function fareText(c: OptionCard): string {
  if (c.drive) return c.note || "drive";
  if (!c.fare) return "no fare on file";
  return `${c.fare.origin} ${usd(c.fare.price)}${c.fare.nonstop ? " nonstop" : " 1-stop"}`;
}

/** The two stays a tile names: in band + splurge when the bank has tiers, else the cheapest and dearest. */
export function stayPair(c: OptionCard): { label: string; stay: OptionStay }[] {
  if (c.in_band || c.splurge) {
    return [
      ...(c.in_band ? [{ label: "in band", stay: c.in_band }] : []),
      ...(c.splurge ? [{ label: "splurge", stay: c.splurge }] : []),
    ];
  }
  const priced = c.stays.filter((s) => s.nightly != null).sort((a, b) => (a.nightly ?? 0) - (b.nightly ?? 0));
  if (!priced.length) return [];
  const low = priced[0];
  const high = priced[priced.length - 1];
  return high === low ? [{ label: "from", stay: low }] : [{ label: "from", stay: low }, { label: "up to", stay: high }];
}

export function shortlistText(bank: OptionBank, ids: string[]): string {
  const picked = bank.options.filter((o) => ids.includes(o.id));
  const lines = picked.map((o, i) => {
    const cost = o.all_in != null ? `${usd(o.all_in)} all-in` : "no all-in yet";
    return `${i + 1}. ${o.name} — ${cost}${o.all_in_basis ? ` (${o.all_in_basis})` : ""}`;
  });
  return [`Shortlist — ${bank.trip_name}`, ...lines].join("\n");
}

export function visibleOptions(
  options: OptionCard[], f: { lane: string | null; tags: string[]; stars: boolean; shortlist: string[] | null; budget: number | null },
): OptionCard[] {
  return options.filter((o) =>
    (f.lane == null || o.lane === f.lane)
    && f.tags.every((t) => o.tags.includes(t))
    && (!f.stars || o.star)
    && (f.shortlist == null || f.shortlist.includes(o.id))
    && (f.budget == null || (o.all_in != null && o.all_in <= f.budget)));
}

type Sort = "file" | "all_in" | "fare";

function sorted(options: OptionCard[], sort: Sort): OptionCard[] {
  if (sort === "file") return options;
  const key = (o: OptionCard) => (sort === "all_in" ? o.all_in : o.drive ? 0 : o.fare?.price) ?? Infinity;
  return [...options].sort((a, b) => key(a) - key(b));
}

// --- the widget ----------------------------------------------------------------------------------

function Age({ days }: { days: number | null | undefined }) {
  if (days == null) return null;
  return <span className={`option-age${days > STALE_DAYS ? " stale" : ""}`}>{ageText(days)}</span>;
}

function OptionPopup({ o, onClose, onOpen }: { o: OptionCard; onClose: () => void; onOpen: (doc: string) => void }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="doc-popup-backdrop" onClick={onClose}>
      <div className="doc-popup bezel bank-popup option-popup" role="dialog" aria-label={o.name}
           onClick={(e) => e.stopPropagation()}>
        <header className="doc-popup-head">
          <strong className="doc-popup-name">{o.name}</strong>
          <span className="doc-popup-path">{[o.lane_label, fareText(o)].filter(Boolean).join(" · ")}</span>
          <button className="doc-popup-close" onClick={onClose} title="Close (Esc)">✕</button>
        </header>
        <div className="doc-popup-body bank-popup-body">
          {o.why && <p className="bank-why">{o.why}</p>}
          {o.all_in != null && (
            <p className="option-allin-line"><b>{usd(o.all_in)} all-in</b> <span>{o.all_in_basis}</span></p>
          )}
          <div className="bank-links">
            {o.fare?.report && (
              <a className="bank-link" href="#" onClick={(e) => { e.preventDefault(); onOpen(o.fare!.report!); }}>
                Flights report ↗
              </a>
            )}
            {o.food && (
              <a className="bank-link" href="#" onClick={(e) => { e.preventDefault(); onOpen(o.food!); }}>Food bank ↗</a>
            )}
            {o.destination_doc && (
              <a className="bank-link" href="#" onClick={(e) => { e.preventDefault(); onOpen(o.destination_doc!); }}>
                Destination page ↗
              </a>
            )}
          </div>
          <ul className="option-stays">
            {o.stays.map((s) => (
              <li key={s.name}>
                <Gallery paths={s.image ? [s.image] : []} alt="" />
                <div>
                  <strong>{s.name}</strong>
                  <span>
                    {[s.stars ? `${s.stars}★` : null, s.rating != null ? `${s.rating}${s.reviews ? ` (${s.reviews.toLocaleString()})` : ""}` : null]
                      .filter(Boolean).join(" · ")}
                  </span>
                  <span>
                    {s.nightly != null ? <b>{usd(s.nightly)}/night</b> : "no rate returned"}
                    {s.tier && <em className={`option-tier tier-${s.tier}`}>{s.tier}</em>} <Age days={s.age_days} />
                  </span>
                  {s.link && <a href={s.link} target="_blank" rel="noreferrer">Book ↗</a>}
                </div>
              </li>
            ))}
            {!o.stays.length && o.lodging && (
              <li className="option-range">
                {usd(o.lodging.low)}–{usd(o.lodging.high)}/night in the lodging report <Age days={o.lodging.age_days} />
              </li>
            )}
          </ul>
        </div>
      </div>
    </div>
  );
}

export default function OptionTiles({ data }: { data: OptionBank }) {
  const options = data?.options ?? [];
  const seeded = useMemo(() => options.filter((o) => o.shortlist).map((o) => o.id), [options]);
  const shortlist = useShortlist(data?.trip ?? "", seeded);
  const [lane, setLane] = useState<string | null>(null);
  const [tags, setTags] = useState<string[]>([]);
  const [stars, setStars] = useState(false);
  const [onlyShort, setOnlyShort] = useState(false);
  const [budget, setBudget] = useState<string>("");
  const [sort, setSort] = useState<Sort>("file");
  const [open, setOpen] = useState<string | null>(null);
  const [doc, setDoc] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  if (!options.length) {
    return <p className="projections-empty">No option bank for {data?.trip_name || "this trip"}.</p>;
  }
  const cap = Number(budget.replace(/[$,\s]/g, ""));
  const shown = sorted(visibleOptions(options, {
    lane, tags, stars, shortlist: onlyShort ? shortlist : null, budget: budget && cap > 0 ? cap : null,
  }), sort);
  const toggle = (id: string) =>
    setShortlist(data.trip, shortlist.includes(id) ? shortlist.filter((x) => x !== id) : [...shortlist, id]);
  const copy = () => {
    navigator.clipboard?.writeText(shortlistText(data, shortlist)).then(() => {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    }).catch(() => {});
  };
  const opened = open ? options.find((o) => o.id === open) : undefined;

  return (
    <div className="projections bank options">
      <div className="bank-head">
        <span className="options-sum">
          {options.length} options · {data.nights ?? "?"} nights · all-in for {data.travelers}
        </span>
        <label className="options-sort">sort
          <select value={sort} onChange={(e) => setSort(e.target.value as Sort)}>
            <option value="file">as ranked</option>
            <option value="all_in">all-in, low first</option>
            <option value="fare">fare, low first</option>
          </select>
        </label>
      </div>
      <div className="projections-chips" role="toolbar" aria-label="Filter the options">
        <button type="button" className={`projection-chip${lane === null ? " active" : ""}`}
                aria-pressed={lane === null} onClick={() => setLane(null)}>all</button>
        {data.lanes.map((l) => (
          <button type="button" key={l.id} aria-pressed={lane === l.id}
                  className={`projection-chip bank-chip${lane === l.id ? " active" : ""}`}
                  onClick={() => setLane(lane === l.id ? null : l.id)}>
            {l.label} <b>{l.count}</b>
          </button>
        ))}
        {data.tags.map((t) => (
          <button type="button" key={t.tag} aria-pressed={tags.includes(t.tag)}
                  className={`projection-chip bank-chip${tags.includes(t.tag) ? " active" : ""}`}
                  onClick={() => setTags(tags.includes(t.tag) ? tags.filter((x) => x !== t.tag) : [...tags, t.tag])}>
            {t.tag} <b>{t.count}</b>
          </button>
        ))}
        {options.some((o) => o.star) && (
          <button type="button" aria-pressed={stars} className={`projection-chip bank-chip${stars ? " active" : ""}`}
                  title="The planner's lead picks" onClick={() => setStars(!stars)}>★ leads</button>
        )}
        <label className="options-budget">under $
          <input inputMode="numeric" placeholder="all-in" value={budget} aria-label="Budget, all-in"
                 onChange={(e) => setBudget(e.target.value)} />
        </label>
        <button type="button" aria-pressed={onlyShort}
                className={`projection-chip bank-chip${onlyShort ? " active" : ""}`}
                onClick={() => setOnlyShort(!onlyShort)}>☆ shortlist <b>{shortlist.length}</b></button>
        {shortlist.length > 0 && (
          <button type="button" className="projection-chip" onClick={copy} title="Copy the shortlist as text">
            {copied ? "copied" : "copy"}
          </button>
        )}
      </div>
      <div className="projections-body">
        <div className="bank-grid option-grid">
          {shown.map((o) => {
            const pair = stayPair(o);
            const listed = shortlist.includes(o.id);
            return (
              <div key={o.id} role="button" tabIndex={0} className={`bank-tile option-tile lane-${o.lane ?? "none"}`}
                   onClick={() => setOpen(o.id)}
                   onKeyDown={(e) => {
                     if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); setOpen(o.id); }
                   }}
                   aria-label={`${o.name}; open details`}>
                {o.hero
                  ? <Gallery paths={[o.hero]} alt="" />
                  : <div className="picker-cover dest-plate option-plate" aria-hidden="true">{o.name.replace(/[^A-Za-z]/g, "").slice(0, 3).toUpperCase()}</div>}
                <button type="button" className={`option-star${listed ? " on" : ""}`} aria-pressed={listed}
                        title={listed ? "On the shortlist" : "Add to the shortlist"}
                        aria-label={listed ? "On the shortlist" : "Add to the shortlist"}
                        onClick={(e) => { e.stopPropagation(); toggle(o.id); }}>{listed ? "★" : "☆"}</button>
                <div className="bank-tile-body">
                  <strong className="bank-tile-label">
                    <span className="option-rank">{o.rank}</span> {o.name}{o.star && <span className="option-lead" title="a lead pick"> ★</span>}
                  </strong>
                  <span className="option-allin" title={o.all_in_basis ?? "a fare and a priced stay are both needed"}>
                    {o.all_in != null ? <><b>{usd(o.all_in)}</b> all-in</> : <span className="none">no all-in yet</span>}
                  </span>
                  <span className="bank-tile-sub">{fareText(o)} {!o.drive && o.fare && <Age days={o.fare.age_days} />}</span>
                  {pair.map(({ label, stay }) => (
                    <span key={label} className="bank-tile-sub option-stay">
                      <em>{label}</em> {stay.name} {stay.nightly != null && <b>{usd(stay.nightly)}</b>}
                    </span>
                  ))}
                  {!pair.length && o.lodging && (
                    <span className="bank-tile-sub">{usd(o.lodging.low)}–{usd(o.lodging.high)}/night</span>
                  )}
                  {o.why && <span className="option-why">{o.why}</span>}
                  <span className="bank-tile-chips">
                    {o.lane_label && lane === null && <em>{o.lane_label}</em>}
                    {o.tags.map((t) => <em key={t}>{t}</em>)}
                  </span>
                </div>
              </div>
            );
          })}
        </div>
        {shown.length === 0 && <p className="projections-empty">Nothing in this filter.</p>}
        {data.problems.length > 0 && (
          <p className="projections-disclaimer" title={data.problems.join("\n")}>
            {data.problems.length} problem{data.problems.length > 1 ? "s" : ""} in the option file
            (<code>hn travel options --check</code>)
          </p>
        )}
      </div>
      {opened && <OptionPopup o={opened} onClose={() => setOpen(null)} onOpen={(d) => { setOpen(null); setDoc(d); }} />}
      {doc && <DocPopup doc={doc} onClose={() => setDoc(null)} />}
    </div>
  );
}
