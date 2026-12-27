// The Career ▸ Openings tab: which openings deserve a look, and at which companies. One row per company,
// a square per opening under its kind of work, beside what the company's Staff level pays; on the side,
// the best match at each company, or every opening at the one picked. The engine decides the groups, the
// places and the pay (`harness.career.openings_board`); this page filters, orders and draws.

import { useEffect, useRef, useState } from "react";
import type { BoardCompany, BoardOpening, OpeningsBoard } from "./generated/contracts";
import { setSelection } from "./selection";
import { money, PayBar, Pick } from "./pay-parts";
import "./Pay.css";
import "./Openings.css";

type Where = "home" | "us" | "all";
type Order = "liquid" | "count" | "fresh";
interface Row { c: BoardCompany; list: BoardOpening[] }

const PLACES: Record<Where, string[] | null> = {
  home: ["home", "remote_us"], us: ["home", "remote_us", "relocation"], all: null,
};
const newest = (r: Row) => Math.min(...r.list.map((o) => o.days_old ?? 999));
const total = (c: BoardCompany) => (c.pay ? c.pay.cash + c.pay.stock : 0);
const ORDERS: Record<Order, (a: Row, b: Row) => number> = {
  liquid: (a, b) => (b.c.pay?.liquid ?? -1) - (a.c.pay?.liquid ?? -1),
  count: (a, b) => b.list.length - a.list.length,
  fresh: (a, b) => newest(a) - newest(b),
};
const day = (d: string) => new Date(`${d}T12:00`).toLocaleDateString("en-US", { month: "short", day: "numeric" });
const ago = (n: number) => (n < 1 ? "today" : n === 1 ? "yesterday" : n < 60 ? `${n} days ago` : `${Math.round(n / 30)} months ago`);
const plural = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

function Item({ o, kind, company, hot }: { o: BoardOpening; kind: string; company?: BoardCompany; hot?: boolean }) {
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => { if (hot) ref.current?.scrollIntoView?.({ block: "nearest" }); }, [hot]);
  const facts = [kind, o.place || "No place listed", o.posted && `Posted ${o.posted}`, o.days_old != null && `Updated ${ago(o.days_old)}`];
  return (
    <li ref={ref} className={hot ? "hot" : undefined}>
      {company && <span className="op-co">{company.company}{company.pay ? `, ${money(company.pay.liquid)} liquid` : ""}</span>}
      <span className="op-title">
        <a href={o.url} target="_blank" rel="noreferrer">{o.title}</a>
        {o.new && <span className="op-new">New</span>}
      </span>
      <span className="op-facts">{facts.filter(Boolean).join(". ")}</span>
    </li>
  );
}

export default function OpeningsTab({ lane, data }: { lane: string; data: OpeningsBoard | undefined }) {
  const [where, setWhere] = useState<Where>("home");
  const [level, setLevel] = useState("staff");
  const [show, setShow] = useState("all");
  const [order, setOrder] = useState<Order>("liquid");
  const [noPlace, setNoPlace] = useState(false);
  const [choice, setChoice] = useState<string | null | undefined>(undefined); // undefined = nothing clicked yet
  const [hot, setHot] = useState<string | null>(null);
  const side = useRef<HTMLElement>(null);
  // Another tab can ask for a company while this one is open: its request replaces an earlier click.
  const asked = data?.pick ?? null;
  useEffect(() => { setChoice(undefined); setHot(null); }, [asked]);

  // `groups` is this contract's own: an answer saved by an older version has companies and no groups.
  if (!data?.groups || !data.companies.length) {
    return <p className="projections-empty">No scan yet. <code>hn career openings --write</code> saves one, and this tab reads the newest.</p>;
  }

  const wanted = choice === undefined ? asked : choice;
  const others = (o: BoardOpening) => (level === "all" || o.staff_up) && (show === "all" || o.new);
  const inPlace = (o: BoardOpening) => {
    const ok = PLACES[where];
    return !ok || ok.includes(o.place_class) || (noPlace && o.place_class === "unknown");
  };
  const unplaced = where === "all" ? 0 : data.companies.flatMap((c) => c.openings).filter((o) => o.place_class === "unknown" && others(o)).length;
  const rows: Row[] = data.companies
    .map((c) => ({ c, list: c.openings.filter((o) => others(o) && inPlace(o)) }))
    // a company asked for by name shows even when the filters leave it nothing, so the page can say so
    .filter((r) => r.list.length > 0 || r.c.slug === wanted);
  rows.sort((a, b) => Number(a.c.screen_flag !== "none") - Number(b.c.screen_flag !== "none") || ORDERS[order](a, b) || b.list.length - a.list.length);
  const all = rows.flatMap((r) => r.list);
  const max = Math.max(1, ...rows.map((r) => total(r.c)));
  const pick = rows.find((r) => r.c.slug === wanted) ?? null;
  const kind = Object.fromEntries(data.groups.map((g) => [g.key, g.one]));

  const choose = (slug: string | null, url: string | null = null) => {
    setChoice(slug);
    setHot(url);
    if (slug === null && asked) setSelection(lane, "company", "auto");
    // On a narrow page the list sits below the board, so bring it into view.
    if (slug && side.current && side.current.getBoundingClientRect().top > window.innerHeight * 0.6) {
      requestAnimationFrame(() => side.current?.scrollIntoView?.({ block: "start", behavior: "smooth" }));
    }
  };

  const notes = [
    ...data.companies.filter((c) => c.kept_from).map((c) => `${c.company} could not be read this time, so its openings are from ${day(c.kept_from!)}.`),
    data.unread.length > 0 && `Could not read: ${data.unread.join(", ")}.`,
    `${plural(data.left_out, "facilities, business or hardware opening")} left out.`,
    `${data.attribution}, US averages.`,
  ].filter(Boolean);

  return (
    <div className="pay openings">
      <div className="pay-controls">
        <Pick label="Where" value={where} onChange={(k) => setWhere(k as Where)}
              options={[{ key: "home", label: data.home ? `${data.home} or remote` : "Remote" }, { key: "us", label: "United States" }, { key: "all", label: "Anywhere" }]} />
        <Pick label="Level" value={level} onChange={setLevel} options={[{ key: "staff", label: "Staff and up" }, { key: "all", label: "All" }]} />
        <Pick label="Show" value={show} onChange={setShow} options={[{ key: "all", label: "All open" }, { key: "new", label: "New" }]} />
        <Pick label="Order by" value={order} onChange={(k) => setOrder(k as Order)}
              options={[{ key: "liquid", label: "Liquid pay" }, { key: "count", label: "Openings" }, { key: "fresh", label: "Newest" }]} />
      </div>
      <div className="pay-cols">
        <section className="pay-panel">
          <h3>Openings by company</h3>
          <p className="pay-sub">
            {plural(all.length, "opening")} at {plural(rows.filter((r) => r.list.length).length, "company", "companies")}. {all.filter((o) => o.new).length} new
            {data.previous ? ` since ${day(data.previous)}` : ""}. Scanned {day(data.as_of)}.
          </p>
          <div className="pay-key">
            <span><i className="op-sq new staff" />New, Staff or above</span>
            <span><i className="op-sq new" />New, Senior or no level</span>
            <span><i className="op-sq staff" />Seen before</span>
          </div>
          <div className="pay-key">
            <span><i className="cash" />Base and bonus</span>
            <span><i className="stock" />Stock you can sell</span>
            <span><i className="private" />Private stock</span>
          </div>
          <div className="op-row op-head" aria-hidden="true">
            <span>Company</span><span>Staff pay</span><span className="pay-num">Liquid</span>
            {data.groups.map((g) => <span key={g.key}>{g.label}</span>)}
          </div>
          {rows.map(({ c, list }) => (
            <div key={c.slug} className={`op-row${pick?.c.slug === c.slug ? " on" : ""}${c.screen_flag !== "none" ? " out" : ""}`}
                 onClick={(e) => { if (!(e.target as HTMLElement).closest("button")) choose(c.slug); }}>
              <button type="button" className="op-name" aria-pressed={pick?.c.slug === c.slug} onClick={() => choose(c.slug)}>
                <b>{c.company}</b>
                {c.screen_flag !== "none" && <span>Screened out: {c.screen_flag}</span>}
                {c.capped && <span>More than the search returns</span>}
                {c.kept_from && <span>From {day(c.kept_from)}</span>}
              </button>
              {c.pay
                ? <><PayBar pay={{ total: total(c), cash: c.pay.cash, stock: c.pay.stock }} listed={c.pay.listed} max={max} /><span className="pay-num">{money(c.pay.liquid)}</span></>
                : <><span className="op-none">No split on file</span><span /></>}
              {data.groups.map((g) => {
                const cell = list.filter((o) => o.group === g.key);
                return (
                  <span key={g.key} className={`op-cell${cell.length ? "" : " empty"}`} data-label={g.label}>
                    {cell.map((o) => (
                      <button key={o.url} type="button" className={hot === o.url ? "hot" : undefined} title={o.title}
                              aria-label={`${o.title} at ${c.company}, ${o.new ? "new" : "seen before"}`} onClick={() => choose(c.slug, o.url)}>
                        <i className={`op-sq${o.staff_up ? " staff" : ""}${o.new ? " new" : ""}`} />
                      </button>
                    ))}
                  </span>
                );
              })}
            </div>
          ))}
          {rows.length === 0 && <p className="pay-sub op-nothing">No opening matches these choices.</p>}
          {unplaced > 0 && (
            <p className="op-more">
              <button type="button" onClick={() => setNoPlace(!noPlace)} aria-pressed={noPlace}>
                {noPlace ? `Hide the ${unplaced} that list no place` : `${unplaced} more list no place`}
              </button>
            </p>
          )}
          <p className="pay-sub op-notes">{notes.join(" ")}</p>
        </section>
        <section className="pay-panel pay-side op-side" ref={side} aria-label={pick ? `Openings at ${pick.c.company}` : "Best match per company"}>
          {pick ? (
            <>
              <div className="op-top"><h3>{pick.c.company}</h3><button type="button" onClick={() => choose(null)}>Best match per company</button></div>
              <p className="pay-sub">
                {pick.list.length ? `${pick.list.length} open` : "None match these choices"}
                {pick.c.closed ? `, ${pick.c.closed} closed since ${day(data.previous)}` : ""}.
                {pick.c.pay && ` Staff${pick.c.pay.confirmed ? " is" : ", our guess, is"} ${pick.c.pay.level}: ${money(pick.c.pay.cash)} cash${pick.c.pay.stock ? ` and ${money(pick.c.pay.stock)} ${pick.c.pay.listed ? "" : "private "}stock` : ", no stock"}.`}
              </p>
              <ul className="op-list">{pick.list.map((o) => <Item key={o.url} o={o} kind={kind[o.group]} hot={hot === o.url} />)}</ul>
            </>
          ) : (
            <>
              <h3>Best match per company</h3>
              <p className="pay-sub">Staff and up first, then {data.groups.map((g) => g.label.toLowerCase().replace("sre", "SRE")).join(", ")}. Pick a company to see all of its openings.</p>
              <ul className="op-list">{rows.filter((r) => r.list.length).map((r) => <Item key={r.c.slug} o={r.list[0]} kind={kind[r.list[0].group]} company={r.c} />)}</ul>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
