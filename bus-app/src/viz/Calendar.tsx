// Interactive calendar grid (the `calendar` type's twin) — real month grids over the
// emitter's window: day cells color-dotted by item kind (the static renderer's palette + the live
// segments), hover a day for the quick card, click for the FULL day popup (the BeadTree tile
// grammar: hover = glance, click = detail). Data: {title, subtitle, from, to,
// days:[{date, items:[{label, kind, segment, tier, venue, time, url, source}]}]} — `days`+`from`+
// `to` is the sniff signature on all three surfaces; the derived months[] key (ignored here)
// drives the static SVG renderer from the SAME JSON (the two-consumer contract).

import { useMemo, useState } from "react";
import { createPortal } from "react-dom";
import { linkHost } from "../JsonView";
import { useNav } from "../nav";
import { todayIso } from "../clock";

interface CalItem {
  label: string; kind: string; segment?: string; tier?: string;
  venue?: string; time?: string | null; url?: string; source?: string;
  cost?: string; verify?: string;  // a seasonal entry's price and, when carried over, the verify note
  layer?: string;  // what the layer chips toggle (plans · personal · teams · holidays · events · games)
}
interface CalDay { date: string; items: CalItem[] }
// a trip or visit on file: drawn as a band across its dates, colored by status
export interface CalPlan { slug: string; kind: string; title: string; status: string; start: string; end: string; doc?: string }
interface CalLayer { key: string; label: string; count: number; on: boolean }
interface CalData {
  title?: string; subtitle?: string; from: string; to: string; days: CalDay[];
  variant?: string;  // "big" = the one-month wall board (a fullscreen monitor's calendar)
  plans?: CalPlan[];
  layers?: CalLayer[];
}

// a plan's band color by status: still an idea · being planned · booked or under way · done
export const PLAN_COLOR: Record<string, string> = {
  idea: "#8e8e93", planning: "#d59a3a", shortlist: "#d59a3a", booked: "#34c759", active: "#34c759",
  completed: "#5e7a8a",
};
const planColor = (status: string) => PLAN_COLOR[status] ?? PLAN_COLOR.planning;

// The viewer's layer choice, per browser: the keys switched away from their default.
const LAYER_STORE = "watchman.calendar.layers";
function readLayerFlips(): Record<string, boolean> {
  try {
    const v = JSON.parse(window.localStorage.getItem(LAYER_STORE) ?? "{}");
    return v && typeof v === "object" ? v : {};
  } catch {
    return {};
  }
}

/** The plans whose dates cover `day` (ISO strings compare in date order). */
export function plansOn(plans: CalPlan[], day: string): CalPlan[] {
  return plans.filter((p) => p.start <= day && day <= p.end);
}

/** A day's items with the switched-off layers removed (an item with no layer always shows). */
export function visibleItems(items: CalItem[], on: (layer: string) => boolean): CalItem[] {
  return items.filter((it) => !it.layer || on(it.layer));
}

// The static renderer's kind palette, extended for the live segments (music/arts/misc).
const KIND_COLOR: Record<string, string> = {
  holiday: "#34c759", sports: "#1f5bc4", personal: "#af52de", "mega-event": "#ff9500",
  music: "#e0447f", arts: "#0e9c9c", misc: "#8e8e93", seasonal: "#5ac8fa",
};
const WEEKDAYS = ["S", "M", "T", "W", "T", "F", "S"];

const iso = (d: Date) => {
  const p = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
};

export default function Calendar({ data }: { data: CalData }) {
  const nav = useNav();
  const [hover, setHover] = useState<{ x: number; y: number; day: CalDay } | null>(null);
  const [popup, setPopup] = useState<CalDay | null>(null);
  // big-board month cursor (index into the month roster); -1 = uninitialized → today's month
  const [monthIdx, setMonthIdx] = useState(-1);
  const [flips, setFlips] = useState<Record<string, boolean>>(readLayerFlips);
  const layers = data.layers ?? [];
  const layerOn = (key: string) => {
    if (key in flips) return flips[key];
    return layers.find((l) => l.key === key)?.on ?? true;
  };
  const toggleLayer = (key: string) => {
    const next = { ...flips, [key]: !layerOn(key) };
    setFlips(next);
    try { window.localStorage.setItem(LAYER_STORE, JSON.stringify(next)); } catch { /* per-viewer only */ }
  };
  const plans = layerOn("plans") ? (data.plans ?? []) : [];

  // every day with items or a plan, with the switched-off layers' items removed
  const byDate = useMemo(() => {
    const m = new Map<string, CalDay>();
    for (const d of data.days ?? []) {
      const items = visibleItems(d.items, layerOn);
      if (items.length) m.set(d.date, { date: d.date, items });
    }
    return m;
    // layerOn reads flips + data.layers
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data, flips]);
  // a day opens its popup when it has items or sits inside a plan
  const dayOf = (d: string): CalDay | undefined =>
    byDate.get(d) ?? (plansOn(plans, d).length ? { date: d, items: [] } : undefined);

  const layerChips = layers.length > 0 && (
    <div className="cal-layers" role="toolbar" aria-label="Calendar layers">
      {layers.map((l) => (
        <button key={l.key} type="button" aria-pressed={layerOn(l.key)}
                className={`projection-chip cal-layer${layerOn(l.key) ? " active" : ""}`}
                onClick={() => toggleLayer(l.key)}>
          {l.label} <b>{l.count}</b>
        </button>
      ))}
    </div>
  );

  // Month roster from the window bounds — every month the window touches renders, empty ones
  // included (a quiet month IS information on a planning calendar).
  const months = useMemo(() => {
    const out: { label: string; year: number; month: number }[] = [];
    const from = new Date(`${data.from}T00:00`);
    const to = new Date(`${data.to}T00:00`);
    if (Number.isNaN(from.getTime()) || Number.isNaN(to.getTime())) return out;
    const cur = new Date(from.getFullYear(), from.getMonth(), 1);
    while (cur <= to && out.length < 13) {
      out.push({
        label: cur.toLocaleString("en-US", { month: "long", year: "numeric" }),
        year: cur.getFullYear(),
        month: cur.getMonth(),
      });
      cur.setMonth(cur.getMonth() + 1);
    }
    return out;
  }, [data]);

  const today = todayIso();
  const inWindow = (d: string) => d >= data.from && d <= data.to;

  if (!months.length) {
    return <div className="viz-canvas"><p className="viz-hint">NO CALENDAR WINDOW IN THE DATA</p></div>;
  }

  // The full-day popup — shared by both variants (grid + big board).
  const dayPopup = popup && createPortal(
    // The DocPopup chrome (backdrop + bezel + head) with a day-detail body — item cards
    // carrying segment/tier chips, venue/time, and the purchase link named by its site.
    <div className="doc-popup-backdrop" onClick={() => setPopup(null)}>
      <div className="doc-popup bezel cal-popup" role="dialog" aria-label={popup.date}
           onClick={(ev) => ev.stopPropagation()}>
        <header className="doc-popup-head">
          <strong>
            {new Date(`${popup.date}T00:00`).toLocaleDateString("en-US",
              { weekday: "long", month: "long", day: "numeric", year: "numeric" })}
          </strong>
          <button onClick={() => setPopup(null)}>✕ CLOSE</button>
        </header>
        <div className="cal-popup-body">
          {plansOn(plans, popup.date).map((p) => (
            <div key={p.slug} className="cal-popup-item cal-popup-plan">
              <div className="cal-popup-item-head">
                <i style={{ background: planColor(p.status) }} />
                <strong>{p.title}</strong>
                <em className="cal-chip">{p.status.toUpperCase()}</em>
              </div>
              <div className="cal-popup-item-meta">{p.kind} · {p.start}{p.end !== p.start ? ` → ${p.end}` : ""}</div>
              <a className="ext-link" href="#" onClick={(ev) => {
                ev.preventDefault();
                setPopup(null);
                nav.navigate({ zone: "dash", follows: p.kind, pick: p.slug });
              }}>open the {p.kind} ↗</a>
            </div>
          ))}
          {popup.items.map((it, i) => (
            <div key={i} className="cal-popup-item">
              <div className="cal-popup-item-head">
                <i style={{ background: KIND_COLOR[it.kind] ?? KIND_COLOR.misc }} />
                <strong>{it.label}</strong>
                {it.tier === "centerpiece" && <em className="cal-chip centerpiece">CENTERPIECE</em>}
              </div>
              <div className="cal-popup-item-meta">
                {[it.segment, it.venue, it.time].filter(Boolean).join(" · ") || "all day"}
                {it.source === "reference" && " · almanac"}
                {it.cost && ` · ${it.cost}`}
              </div>
              {it.verify && <div className="cal-popup-item-meta cal-verify">{it.verify}</div>}
              {it.url && (
                <a className="ext-link" href={it.url} target="_blank" rel="noreferrer">{linkHost(it.url)} ↗</a>
              )}
            </div>
          ))}
        </div>
      </div>
    </div>,
    document.body,
  );

  // ── the BIG board (variant="big") — one month, wall-display cells with the labels IN the
  // cells (a 27" monitor's calendar), month nav + TODAY. Shares the popup/tooltip/palette. ──
  if (data.variant === "big") {
    const todayIdx = Math.max(0, months.findIndex(
      (m) => `${m.year}-${String(m.month + 1).padStart(2, "0")}` === todayIso().slice(0, 7),
    ));
    const idx = monthIdx >= 0 ? monthIdx : todayIdx;
    const m = months[Math.min(idx, months.length - 1)];
    const first = new Date(m.year, m.month, 1);
    const daysIn = new Date(m.year, m.month + 1, 0).getDate();
    const lead = first.getDay();
    const cells: (string | null)[] = [
      ...Array.from({ length: lead }, () => null),
      ...Array.from({ length: daysIn }, (_, i) => iso(new Date(m.year, m.month, i + 1))),
    ];
    while (cells.length % 7) cells.push(null);
    return (
      <div className="viz-canvas calbig-canvas">
        <header className="calbig-head">
          <button className="calbig-nav" disabled={idx <= 0} onClick={() => setMonthIdx(idx - 1)}>◀</button>
          <h2 className="calbig-title">{m.label}</h2>
          <button className="calbig-nav" disabled={idx >= months.length - 1}
                  onClick={() => setMonthIdx(idx + 1)}>▶</button>
          <button className="calbig-today" onClick={() => setMonthIdx(todayIdx)}>TODAY</button>
          <span className="calbig-legend">
            {Object.entries(KIND_COLOR).map(([k, c]) => (
              <span key={k} className="cal-legend-item"><i style={{ background: c }} />{k}</span>
            ))}
          </span>
        </header>
        {layerChips}
        <div className="calbig-grid">
          {["SUN", "MON", "TUE", "WED", "THU", "FRI", "SAT"].map((w) => (
            <span key={w} className="calbig-wd">{w}</span>
          ))}
          {cells.map((d, i) => {
            if (!d) return <span key={`b${i}`} className="calbig-cell blank" />;
            const day = dayOf(d);
            const items = day?.items ?? [];
            const onDay = plansOn(plans, d);
            const cls = [
              "calbig-cell",
              items.length ? "has-items" : "",
              d === today ? "today" : "",
              inWindow(d) ? "" : "outside",
            ].join(" ");
            return (
              <div key={d}
                   className={cls}
                   data-tier={items.some((it) => it.tier === "centerpiece") ? "centerpiece" : undefined}
                   onClick={() => day && setPopup(day)}>
                <span className="calbig-daynum">{Number(d.slice(8))}</span>
                {onDay.map((p) => (
                  // the title on the plan's first day and at the start of each week; a band elsewhere
                  <span key={p.slug} className="calbig-plan" title={`${p.title} · ${p.status}`}
                        style={{ background: planColor(p.status) }}>
                    {(d === p.start || i % 7 === 0) ? p.title : "\u00a0"}
                  </span>
                ))}
                <div className="calbig-pills">
                  {items.slice(0, 5).map((it, k) => (
                    <span key={k} className="calbig-pill"
                          style={{ borderLeftColor: KIND_COLOR[it.kind] ?? KIND_COLOR.misc }}>
                      {it.time ? `${it.time.slice(0, 5)} ` : ""}{it.label}
                    </span>
                  ))}
                  {items.length > 5 && <em className="calbig-more">+{items.length - 5} more</em>}
                </div>
              </div>
            );
          })}
        </div>
        {dayPopup}
      </div>
    );
  }

  return (
    <div className="viz-canvas cal-canvas">
      {layerChips}
      <div className="cal-months">
        {months.map((m) => {
          const first = new Date(m.year, m.month, 1);
          const daysIn = new Date(m.year, m.month + 1, 0).getDate();
          const lead = first.getDay();
          const cells: (string | null)[] = [
            ...Array.from({ length: lead }, () => null),
            ...Array.from({ length: daysIn }, (_, i) => iso(new Date(m.year, m.month, i + 1))),
          ];
          return (
            <section key={m.label} className="cal-month bezel">
              <h3 className="cal-month-name">{m.label}</h3>
              <div className="cal-grid">
                {WEEKDAYS.map((w, i) => <span key={`h${i}`} className="cal-wd">{w}</span>)}
                {cells.map((d, i) => {
                  if (!d) return <span key={`b${i}`} className="cal-cell blank" />;
                  const day = dayOf(d);
                  const n = day?.items.length ?? 0;
                  const onDay = plansOn(plans, d);
                  const kinds = [...new Set((day?.items ?? []).map((it) => it.kind))];
                  const cls = [
                    "cal-cell",
                    n ? "has-items" : "",
                    d === today ? "today" : "",
                    inWindow(d) ? "" : "outside",
                  ].join(" ");
                  return (
                    <button
                      key={d}
                      className={cls}
                      // centerpiece days get the loud ring — the trip-around-able signal
                      data-tier={day?.items.some((it) => it.tier === "centerpiece") ? "centerpiece" : undefined}
                      onMouseEnter={(ev) => {
                        if (!day) return;
                        const r = (ev.target as HTMLElement).getBoundingClientRect();
                        setHover({ x: r.left + r.width / 2, y: r.bottom, day });
                      }}
                      onMouseLeave={() => setHover(null)}
                      onClick={() => day && setPopup(day)}
                    >
                      <span className="cal-daynum">{Number(d.slice(8))}</span>
                      {onDay.length > 0 && (
                        <span className="cal-plans" aria-label={onDay.map((p) => p.title).join(", ")}>
                          {onDay.slice(0, 2).map((p) => (
                            <i key={p.slug} style={{ background: planColor(p.status) }} />
                          ))}
                        </span>
                      )}
                      {n > 0 && (
                        <span className="cal-dots">
                          {kinds.slice(0, 3).map((k) => (
                            <i key={k} style={{ background: KIND_COLOR[k] ?? KIND_COLOR.misc }} />
                          ))}
                          {n > 3 && <em className="cal-more">+{n - 3}</em>}
                        </span>
                      )}
                    </button>
                  );
                })}
              </div>
            </section>
          );
        })}
      </div>

      <div className="cal-legend">
        {Object.entries(KIND_COLOR).map(([k, c]) => (
          <span key={k} className="cal-legend-item"><i style={{ background: c }} />{k}</span>
        ))}
        {plans.length > 0 && <span className="cal-legend-item"><i className="bar" style={{ background: PLAN_COLOR.planning }} />planning</span>}
        {plans.length > 0 && <span className="cal-legend-item"><i className="bar" style={{ background: PLAN_COLOR.booked }} />booked</span>}
      </div>
      <p className="viz-hint">HOVER A DAY FOR THE GLANCE CARD · CLICK = THE FULL DAY · RING = CENTERPIECE · BAR = A TRIP OR VISIT</p>

      {hover && (
        <div
          className="viz-tip cal-tip"
          style={{
            left: Math.max(8, Math.min(hover.x - 130, window.innerWidth - 280)),
            top: Math.min(hover.y + 6, window.innerHeight - 200),
          }}
        >
          <div className="viz-tip-head"><strong>{hover.day.date}</strong></div>
          {plansOn(plans, hover.day.date).map((p) => (
            <div key={p.slug} className="cal-tip-row">
              <i style={{ background: planColor(p.status) }} />
              <span className="cal-tip-label">{p.title}</span>
              <span className="cal-tip-time">{p.status}</span>
            </div>
          ))}
          {hover.day.items.slice(0, 6).map((it, i) => (
            <div key={i} className="cal-tip-row">
              <i style={{ background: KIND_COLOR[it.kind] ?? KIND_COLOR.misc }} />
              <span className="cal-tip-label">{it.label}</span>
              {it.time && <span className="cal-tip-time">{it.time}</span>}
            </div>
          ))}
          {hover.day.items.length > 6 && (
            <div className="viz-tip-detail">+{hover.day.items.length - 6} more — click for all</div>
          )}
        </div>
      )}

      {dayPopup}
    </div>
  );
}
