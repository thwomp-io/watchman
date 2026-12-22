// DefensiveBoard — the defensive view: what each name in the wing is, and how it has behaved.
//
// It leads with one table grouped by kind of business: earnings since the history's start, debt,
// dividend cover, the worst fall since the start and in the stress year, today's multiple against
// the name's own range, and the held weight. The company figures are the user's records; the falls
// and the multiple are the engine's, from daily closes. No score and no row color: each cell
// carries its own reading. Above it, each sleeve's held weight against its own target.
//
// The bad-day tests sit below in a closed "Final check" section (BadDaysCheck): the rules line,
// pass and fail marks (an average inside the noise band reads "no clear move"), the rule controls,
// which go back as widget parameters the console door checks against the widget's declared types
// and bounds before the verb runs again.
//
// Hover or focus a name → a card beside it: who the company is, the record's caveat, the tests in
// words and the bank's reading. Click the name → the research note (the record's source, else the
// bank entry's). On touch the first tap shows the card and the second opens the note.

import { useMemo, useState } from "react";
import { createPortal } from "react-dom";
import DocPopup from "./DocPopup";
import { useTipCard, type TipPos } from "./tips";
import type { WidgetParam } from "./types";

export interface DefensiveRule {
  key: string;
  label: string;
  symbol: string;
  pct: number;
  rule: string;
  test: boolean;
  days: number;
}

export interface DefensiveRow {
  symbol: string;
  available: boolean;
  data_note: string;
  screened_out: boolean;
  passes: boolean | null;
  // how many tests it passed, and the engine's grade for that count: strong = every test,
  // mixed = failed exactly one, weak = failed two or more. The row's color; never re-derived here.
  tests_passed?: number | null;
  tests_total?: number | null;
  grade?: "strong" | "mixed" | "weak" | null;
  tests: Record<string, {
    avg_pct: number | null; days: number; pass: boolean | null;
    // the standard error of that average, and whether the average is clear of the noise band;
    // verdict "no clear move" = inside it, neither a pass nor a fail
    se_pct?: number | null; clear?: boolean; verdict?: "pass" | "fail" | "no clear move" | null;
  }>;
  corr?: number | null;
  vol_pct?: number | null;
  from_high_pct?: number | null;
  held_weight_pct: number | null;
  // who the company is: `about` and `tags` are the roster entry's own words; `name` falls back to
  // the registry's title, and `industry` is the registry's label, present only without tags
  profile?: { name: string; about: string; tags: string[]; industry: string } | null;
  // the group it sits in: the record's kind of business, else the roster entry's first tag
  kind?: string;
  // the user's filing read; null = "not read yet"
  record?: DefensiveRecord | null;
  // computed from daily closes
  falls?: {
    since_pct: number | null; year_pct: number | null; from: string | null; from_why: string;
    short_history?: boolean;
  } | null;
  multiple?: {
    now: number; price: number; basis: string; fiscal_year: number;
    low: number | null; high: number | null; range_from: number | null;
  } | null;
  bank: {
    low_12mo_pct: number | null;
    mid_12mo_pct: number | null;
    fwd_multiple: number | null;
    as_of?: string | null;
    overtaken: boolean;
    screen_note: string | null;
    // the research note the bank entry cites, a path in the corpus
    provenance?: string | null;
  } | null;
}

export type Tone = "good" | "watch" | "bad" | "neutral";

export interface DefensiveRecord {
  sleeve?: string;
  earnings?: { text: string; tone: Tone } | null;
  net_debt_ebitda?: number | null;
  dividend_cover?: { pct: number | null; text: string; tone: Tone } | null;
  eps_basis?: { value: number; basis: string; fiscal_year: number; note?: string } | null;
  own_range?: [number, number] | null;
  history_from?: { date: string; why: string } | null;
  note?: string;
  source?: string;
  as_of?: string | null;
}

export interface DefensiveSleeve {
  key: string;
  label: string;
  target_pct: number | null;
  held_weight_pct: number;
  held: string[];
  members: string[];
}

export interface DefensiveData {
  available?: boolean;
  reason?: string;
  hint?: string;
  window?: { sessions: number; start: string | null; end: string | null };
  rules?: DefensiveRule[];
  pass_line?: number;
  corr_to?: string | null;
  rows?: DefensiveRow[];
  sleeve?: {
    held_weight_pct: number;
    passing_weight_pct: number;
    weight_by_grade?: { strong: number; mixed: number; weak: number };
    target_pct: number | null;
    passing: string[];
  };
  sleeves?: DefensiveSleeve[];
  groups?: { kind: string; symbols: string[]; screened_out?: boolean }[];
  records?: { count: number; as_of: string | null };
  // earnings_since: the year the records' earnings lines start (by default the history's year)
  history?: { start: string; through: string | null; stress_year: number; earnings_since?: number };
  notes?: string[];
  warnings?: string[];
}

export type ParamValues = Record<string, string | number>;

interface Column {
  key: string;
  label: string;
  title?: string;
  value: (r: DefensiveRow) => number | null | undefined;
  // which end is "best first": true = highest first
  highFirst: boolean;
}

// One class per engine grade (harness.finance.defensive.GRADES); a test pins the pairing.
export const GRADE_TEXT: Record<string, string> = {
  strong: "Passed every test",
  mixed: "Failed one test",
  weak: "Failed two or more tests",
};

const signed = (v: number, digits = 2) => `${v >= 0 ? "+" : ""}${v.toFixed(digits)}`;
const tone = (v: number | null | undefined) => (v == null ? "" : v >= 0 ? "pos" : "neg");

const TIP_WIDTH = 340;

function NameCard({
  r, rules, corrTo, pos,
}: {
  r: DefensiveRow;
  rules: DefensiveRule[];
  corrTo: string | null | undefined;
  pos: TipPos;
}) {
  const who = r.profile;
  const path = [
    r.corr != null && `Correlation to ${corrTo ?? "the first rule"} ${signed(r.corr)}`,
    r.vol_pct != null && `volatility ${r.vol_pct.toFixed(0)}%`,
    r.from_high_pct != null && (r.from_high_pct >= 0 ? "at the window's high" : `${Math.abs(r.from_high_pct).toFixed(1)}% off the high`),
  ].filter(Boolean);
  return createPortal(
    <div
      className={`item-tip defensive-tip${r.grade ? ` grade-${r.grade}` : ""}`}
      style={{ left: pos.left, top: pos.top }}
      role="tooltip"
    >
      <div className="item-tip-name">{r.symbol}</div>
      {who?.name && <div className="defensive-tip-company">{who.name}</div>}
      {(who?.tags?.length ?? 0) > 0 ? (
        <div className="defensive-tip-tags">
          {who!.tags.map((t) => <span key={t}>{t}</span>)}
        </div>
      ) : who?.industry ? (
        <div className="defensive-tip-industry">{who.industry}</div>
      ) : null}
      {who?.about && <div className="defensive-tip-about">{who.about}</div>}
      {r.record?.note && <div className="item-tip-warn">{r.record.note}</div>}
      {r.falls?.from_why && (
        <div className="item-tip-stat">Prices from {r.falls.from}: {r.falls.from_why}</div>
      )}
      {r.multiple && (
        <div className="item-tip-stat">
          {r.multiple.now}x {r.multiple.basis} earnings ({r.multiple.fiscal_year}) at {r.multiple.price}
          {r.record?.eps_basis?.note && <> · {r.record.eps_basis.note}</>}
        </div>
      )}
      {r.screened_out && (
        <div className="item-tip-screen">⊘ {r.bank?.screen_note ?? "Screened out: shown for the record"}</div>
      )}
      <div className="item-tip-bind">
        <span>{r.grade ? `${GRADE_TEXT[r.grade]} (${r.tests_passed}/${r.tests_total})` : "Not graded"}</span>
        <span className="item-tip-slot">
          {r.held_weight_pct != null ? `Held · ${r.held_weight_pct.toFixed(1)}%` : "Not held"}
        </span>
      </div>
      {r.available ? (
        <table className="item-tip-grid">
          <thead>
            <tr><th>Bad days</th><th>Days</th><th>Avg move</th><th></th></tr>
          </thead>
          <tbody>
            {rules.map((rule) => {
              const t = r.tests[rule.key];
              return (
                <tr key={rule.key}>
                  <td>{rule.label}</td>
                  <td>{t?.days ?? "—"}</td>
                  <td className={tone(t?.avg_pct)}>{t?.avg_pct == null ? "—" : `${signed(t.avg_pct)}%`}</td>
                  <td className={t?.pass == null ? "dim" : t.pass ? "pos" : "neg"}>
                    {t?.verdict ?? (t?.pass == null ? "" : t.pass ? "pass" : "fail")}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      ) : (
        <div className="item-tip-warn">{r.data_note}</div>
      )}
      {path.length > 0 && <div className="item-tip-stat">{path.join(" · ")}</div>}
      {r.bank && (r.bank.low_12mo_pct != null || r.bank.fwd_multiple != null) && (
        <div className="item-tip-stat">
          {r.bank.low_12mo_pct != null && (
            <>12-month model: low <span className={tone(r.bank.low_12mo_pct)}>{signed(r.bank.low_12mo_pct, 1)}%</span></>
          )}
          {r.bank.mid_12mo_pct != null && (
            <> · mid <span className={tone(r.bank.mid_12mo_pct)}>{signed(r.bank.mid_12mo_pct, 1)}%</span></>
          )}
          {r.bank.fwd_multiple != null && <> · {r.bank.fwd_multiple}x forward</>}
        </div>
      )}
      {r.bank?.overtaken && (
        <div className="item-tip-warn">The bank entry predates the company's latest report</div>
      )}
      {r.available && r.data_note && <div className="item-tip-warn">{r.data_note}</div>}
      {r.record?.source ? (
        <div className="item-tip-source">
          {r.record.source.split("/").pop()}{r.record.as_of && ` · read ${r.record.as_of}`}
        </div>
      ) : r.bank?.provenance ? (
        <div className="item-tip-source">
          {r.bank.provenance.split("/").pop()}{r.bank.as_of && ` · as of ${r.bank.as_of}`}
        </div>
      ) : (
        <div className="item-tip-source">No record and no bank entry: prices only</div>
      )}
    </div>,
    document.body,
  );
}

const ALL_COLUMN: Column = {
  key: "tests", label: "Tests", title: "How many of the tests it passed",
  value: (r) => r.tests_passed, highFirst: true,
};

function Controls({
  rules, declared, values, onApply,
}: {
  rules: DefensiveRule[];
  declared: Record<string, WidgetParam>;
  values: ParamValues;
  onApply: (next: ParamValues | null) => void;
}) {
  const [draft, setDraft] = useState<Record<string, string>>({});
  const current = (name: string): string =>
    draft[name] ?? String(values[name] ?? declared[name]?.default ?? "");
  const field = (name: string, label: string) => {
    const spec = declared[name];
    if (!spec) return null;
    const numeric = spec.type !== "ticker";
    return (
      <label className="defensive-field" key={name}>
        <span>{label}</span>
        <input
          aria-label={label}
          className={numeric ? "num" : "sym"}
          inputMode={numeric ? "decimal" : "text"}
          value={current(name)}
          onChange={(e) =>
            setDraft({ ...draft, [name]: numeric ? e.target.value : e.target.value.toUpperCase() })}
        />
      </label>
    );
  };
  const dirty = Object.keys(draft).length > 0;
  const changed = Object.keys(values).length > 0;
  return (
    <form
      className="defensive-controls"
      onSubmit={(e) => {
        e.preventDefault();
        const next: ParamValues = { ...values };
        for (const [name, text] of Object.entries(draft)) {
          const spec = declared[name];
          if (!spec || text.trim() === "") continue;
          next[name] = spec.type === "ticker" ? text.trim() : Number(text);
        }
        setDraft({});
        onApply(next);
      }}
    >
      {rules.map((r) => (
        <fieldset key={r.key} className="defensive-rule">
          <legend>{r.label}</legend>
          {field(`${r.key}_symbol`, `${r.label} symbol`)}
          {field(`${r.key}_pct`, `${r.label} threshold %`)}
        </fieldset>
      ))}
      <fieldset className="defensive-rule">
        <legend>Window and pass line</legend>
        {field("sessions", "Sessions")}
        {field("pass_line", "Pass at ≥ %")}
      </fieldset>
      <div className="defensive-actions">
        <button type="submit" disabled={!dirty}>Apply</button>
        <button
          type="button"
          disabled={!changed && !dirty}
          onClick={() => { setDraft({}); onApply(null); }}
        >
          Defaults
        </button>
      </div>
    </form>
  );
}

export function BadDaysCheck({
  data, params, values, onParams,
}: {
  data: DefensiveData;
  // the widget's declared parameters (types, defaults, bounds); absent = no controls
  params?: Record<string, WidgetParam> | null;
  // the values this run was made with (empty = the widget's defaults)
  values?: ParamValues;
  onParams?: (next: ParamValues | null) => void;
}) {
  const rules = data?.rules ?? [];
  const rows = data?.rows ?? [];
  const columns: Column[] = useMemo(() => [
    ...rules.map((r): Column => ({
      key: r.key, label: r.label, title: `${r.rule} · ${r.days} days`,
      value: (row) => row.tests?.[r.key]?.avg_pct, highFirst: true,
    })),
    { key: "corr", label: `Corr → ${data?.corr_to ?? ""}`, title: "Correlation of daily moves",
      value: (r) => r.corr, highFirst: false },
    { key: "vol", label: "Vol", title: "Annualized volatility", value: (r) => r.vol_pct, highFirst: false },
    { key: "high", label: "Off high", title: "Distance from the window's highest close",
      value: (r) => r.from_high_pct, highFirst: true },
    { key: "low", label: "12mo low", title: "The projections bank's 12-month low corner",
      value: (r) => r.bank?.low_12mo_pct, highFirst: true },
    { key: "fwd", label: "Fwd ×", title: "Price over the bank's forward EPS",
      value: (r) => r.bank?.fwd_multiple, highFirst: false },
    { key: "weight", label: "Held", title: "Share of the account that holds it",
      value: (r) => r.held_weight_pct, highFirst: true },
  ], [rules, data?.corr_to]);
  // null = the engine's order (the 12-month low corner, best first)
  const [sort, setSort] = useState<{ key: string; flip: boolean } | null>(null);
  const tip = useTipCard(TIP_WIDTH);
  const hover = tip.hover;
  // touch: the name the last tap landed on, whose card is up; a second tap opens its note
  const [openDoc, setOpenDoc] = useState<string | null>(null);

  const ordered = (group: DefensiveRow[]) => {
    if (!sort) return group;
    const col = [ALL_COLUMN, ...columns].find((c) => c.key === sort.key);
    if (!col) return group;
    const dir = (col.highFirst ? -1 : 1) * (sort.flip ? -1 : 1);
    return [...group].sort((a, b) => {
      const x = col.value(a), y = col.value(b);
      if (x == null && y == null) return a.symbol.localeCompare(b.symbol);
      if (x == null) return 1; // blanks last, whichever way the column runs
      if (y == null) return -1;
      return (x - y) * dir || a.symbol.localeCompare(b.symbol);
    });
  };
  const clear = ordered(rows.filter((r) => !r.screened_out));
  const gated = ordered(rows.filter((r) => r.screened_out));
  const sleeve = data.sleeve;
  const w = data.window;

  const show = tip.show;
  const body = (group: DefensiveRow[]) => group.map((r) => (
    <tr key={r.symbol} className={[r.grade ? `grade-${r.grade}` : "", r.screened_out ? "screened" : ""].join(" ").trim()}>
      <th
        scope="row"
        onMouseEnter={(e) => show(r.symbol, e.currentTarget)}
        onMouseLeave={tip.hide}
      >
        <button
          type="button"
          className="defensive-name"
          aria-label={[r.symbol, r.profile?.name, r.bank?.provenance && "open the research note"].filter(Boolean).join(", ")}
          onClick={(e) => {
            const th = e.currentTarget.closest("th") as HTMLElement;
            if (tip.armOnTouch(r.symbol, th)) return;
            tip.reset();
            if (r.bank?.provenance) setOpenDoc(r.bank.provenance);
          }}
          onFocus={(e) => show(r.symbol, e.currentTarget.closest("th") as HTMLElement)}
          onBlur={tip.reset}
        >
          {r.symbol}
        </button>
        {r.screened_out && <span className="defensive-mark">⊘</span>}
        {r.held_weight_pct != null && <span className="defensive-held">HELD</span>}
      </th>
      {!r.available ? (
        <td colSpan={columns.length + 1} className="defensive-nodata">{r.data_note}</td>
      ) : (
        <>
          {rules.map((rule) => {
            const t = r.tests[rule.key];
            return (
              <td key={rule.key} className={t?.verdict === "no clear move" ? "dim" : tone(t?.avg_pct)}>
                {t?.avg_pct == null ? "—" : signed(t.avg_pct)}
                {t?.pass != null && <span className={`defensive-verdict ${t.pass ? "ok" : "no"}`}>{t.pass ? "✓" : "✗"}</span>}
                {t?.verdict === "no clear move" && (
                  <span
                    className="defensive-verdict unclear"
                    title={`Inside the noise: ${t.days} days, ±${t.se_pct ?? "?"} standard error`}
                  >
                    no clear move
                  </span>
                )}
              </td>
            );
          })}
          <td className="defensive-all">
            {r.tests_passed == null
              ? "—"
              : <span className="defensive-score" title={GRADE_TEXT[r.grade ?? "weak"]}>{r.tests_passed}/{r.tests_total}</span>}
          </td>
          <td>{r.corr == null ? "—" : signed(r.corr)}</td>
          <td>{r.vol_pct == null ? "—" : `${r.vol_pct.toFixed(0)}%`}</td>
          <td className={tone(r.from_high_pct)}>{r.from_high_pct == null ? "—" : `${signed(r.from_high_pct, 1)}%`}</td>
          <td className={tone(r.bank?.low_12mo_pct)}>
            {r.bank?.low_12mo_pct == null ? "—" : `${signed(r.bank.low_12mo_pct, 1)}%`}
            {r.bank?.overtaken && <em className="stale-chip" title="The bank entry predates the company's latest report">pre-print</em>}
          </td>
          <td>{r.bank?.fwd_multiple == null ? "—" : r.bank.fwd_multiple}</td>
          <td>{r.held_weight_pct == null ? "—" : `${r.held_weight_pct.toFixed(1)}%`}</td>
        </>
      )}
    </tr>
  ));

  return (
    <div className="defensive-check-body">
      <p className="defensive-rules">
        {w && <span>{w.sessions} sessions · {w.start} → {w.end}</span>}
        {rules.map((r) => (
          <span key={r.key}><b>{r.label}</b> {r.rule} · {r.days} days</span>
        ))}
        <span>pass = average move ≥ {data.pass_line ?? 0}%</span>
      </p>
      {sleeve && (
        <p className="defensive-sleeve">
          Of the <b>{sleeve.held_weight_pct.toFixed(1)}%</b> held
          {" · "}<span className="grade-strong"><b>{sleeve.passing_weight_pct.toFixed(1)}%</b> passes every clear test
          {sleeve.passing.length > 0 && <> ({sleeve.passing.join(", ")})</>}</span>
          {sleeve.weight_by_grade && (
            <>
              {" · "}<span className="grade-mixed"><b>{sleeve.weight_by_grade.mixed.toFixed(1)}%</b> fails one</span>
              {" · "}<span className="grade-weak"><b>{sleeve.weight_by_grade.weak.toFixed(1)}%</b> fails two or more</span>
            </>
          )}
        </p>
      )}
      {params && onParams && (
        <Controls rules={rules} declared={params} values={values ?? {}} onApply={onParams} />
      )}
      <div className="defensive-scroll">
        <table className="defensive-table">
          <thead>
            <tr>
              <th scope="col">
                <button type="button" onClick={() => setSort(null)} aria-pressed={sort === null}
                        title="The engine's order: the 12-month low corner, best first">
                  Name
                </button>
              </th>
              {columns.slice(0, rules.length).map((c) => (
                <SortHead key={c.key} col={c} sort={sort} setSort={setSort} />
              ))}
              <SortHead col={ALL_COLUMN} sort={sort} setSort={setSort} />
              {columns.slice(rules.length).map((c) => (
                <SortHead key={c.key} col={c} sort={sort} setSort={setSort} />
              ))}
            </tr>
          </thead>
          <tbody>{body(clear)}</tbody>
          {gated.length > 0 && (
            <tbody className="defensive-gated">
              <tr className="defensive-group">
                <td colSpan={columns.length + 2}>Screened out — shown for the record, not candidates</td>
              </tr>
              {body(gated)}
            </tbody>
          )}
        </table>
      </div>
      {rows.filter((r) => r.available && r.data_note).map((r) => (
        <p key={r.symbol} className="defensive-warn">{r.symbol}: {r.data_note}</p>
      ))}
      {(data.notes ?? []).map((n) => (
        <p key={n} className="defensive-note">{n}</p>
      ))}
      {hover && (() => {
        const r = rows.find((x) => x.symbol === hover.key);
        return r ? <NameCard r={r} rules={rules} corrTo={data.corr_to} pos={hover.pos} /> : null;
      })()}
      {openDoc && <DocPopup doc={openDoc} onClose={() => setOpenDoc(null)} />}
    </div>
  );
}

function SortHead({
  col, sort, setSort,
}: {
  col: Column;
  sort: { key: string; flip: boolean } | null;
  setSort: (s: { key: string; flip: boolean } | null) => void;
}) {
  const active = sort?.key === col.key;
  return (
    <th scope="col" aria-sort={active ? (sort.flip ? "ascending" : "descending") : "none"}>
      <button
        type="button"
        title={col.title}
        aria-pressed={active}
        onClick={() => setSort(active ? { key: col.key, flip: !sort.flip } : { key: col.key, flip: false })}
      >
        {col.label}{active && <span aria-hidden="true">{sort.flip ? " ▴" : " ▾"}</span>}
      </button>
    </th>
  );
}

// --- the criteria table -------------------------------------------------------------------------

const TONE_CLASS: Record<Tone, string> = { good: "tone-good", watch: "tone-watch", bad: "tone-bad", neutral: "tone-neutral" };
const FALL_SCALE = 60; // a fall this deep fills the bar; deeper ones are clipped to it
const minus = (text: string) => text.replace(/-/g, "−");

function Debt({ v }: { v: number | null | undefined }) {
  if (v == null) return <>—</>;
  return <>{v < 0 ? "net cash" : `${v.toFixed(1)}x`}</>;
}

function CoverCell({ c }: { c: DefensiveRecord["dividend_cover"] }) {
  if (!c) return <>—</>;
  const text = c.pct != null ? `${c.pct.toFixed(0)}%${c.text ? `, ${c.text}` : ""}` : c.text || "—";
  return <span className={TONE_CLASS[c.tone]}>{text}</span>;
}

function Fall({ v, title }: { v: number | null | undefined; title?: string }) {
  if (v == null) return <span className="dim" title={title}>—</span>;
  const width = Math.min(Math.abs(v), FALL_SCALE) / FALL_SCALE * 100;
  return (
    <span className="defensive-fall" title={title}>
      <i style={{ width: `${width}%` }} aria-hidden="true" />
      <span>{minus(`${Math.round(v)}%`)}</span>
    </span>
  );
}

// Today's multiple as a tick on a track, with the name's own range shaded; the scale is the row's own.
function Range({ m }: { m: NonNullable<DefensiveRow["multiple"]> }) {
  const { now, low, high } = m;
  const caption = low != null && high != null ? `${now}x · own range ${low}–${high}x` : `${now}x`;
  if (low == null || high == null) return <span className="defensive-range-caption">{caption}</span>;
  const lo = Math.min(low, now) * 0.9;
  const hi = Math.max(high, now) * 1.05;
  const at = (x: number) => `${((x - lo) / (hi - lo)) * 100}%`;
  return (
    <div className="defensive-range" title={`${m.basis} earnings, ${m.fiscal_year}${m.range_from ? `; range from ${m.range_from}` : ""}`}>
      <div className="defensive-range-track" aria-hidden="true">
        <span className="defensive-range-band" style={{ left: at(low), width: `calc(${at(high)} - ${at(low)})` }} />
        <span className="defensive-range-now" style={{ left: at(now) }} />
      </div>
      <span className="defensive-range-caption">{caption}</span>
    </div>
  );
}

export default function DefensiveBoard({
  data, params, values, onParams,
}: {
  data: DefensiveData;
  // the widget's declared parameters (types, defaults, bounds); absent = no controls
  params?: Record<string, WidgetParam> | null;
  // the values this run was made with (empty = the widget's defaults)
  values?: ParamValues;
  onParams?: (next: ParamValues | null) => void;
}) {
  const rows = data?.rows ?? [];
  const bySymbol = useMemo(() => new Map(rows.map((r) => [r.symbol, r])), [rows]);
  const tip = useTipCard(TIP_WIDTH);
  const [openDoc, setOpenDoc] = useState<string | null>(null);

  if (data?.available === false) {
    return (
      <p className="defensive-empty">
        {data.reason ?? "The defensive view is unavailable."}
        {data.hint && <span className="defensive-hint"> {data.hint}</span>}
      </p>
    );
  }

  const hist = data.history;
  const startYear = hist?.start?.slice(0, 4) ?? "the start";
  const earningsYear = hist?.earnings_since ?? startYear;
  const stress = hist?.stress_year;
  // older engines send no groups: one group in the engine's order
  const groups = data.groups ?? [{ kind: "", symbols: rows.map((r) => r.symbol) }];
  const docFor = (r: DefensiveRow) => r.record?.source || r.bank?.provenance || null;
  const show = tip.show;
  const cols = 8;

  const line = (r: DefensiveRow) => {
    const rec = r.record;
    const fallTitle = r.falls?.from_why
      ? `From ${r.falls.from}: ${r.falls.from_why}`
      : r.falls?.short_history ? `Prices only from ${r.falls.from}` : undefined;
    return (
      <tr key={r.symbol} className={r.screened_out ? "screened" : undefined}>
        <th
          scope="row"
          onMouseEnter={(e) => show(r.symbol, e.currentTarget)}
          onMouseLeave={tip.hide}
        >
          <button
            type="button"
            className="defensive-name"
            aria-label={[r.symbol, r.profile?.name, docFor(r) && "open the research note"].filter(Boolean).join(", ")}
            onClick={(e) => {
              const th = e.currentTarget.closest("th") as HTMLElement;
              if (tip.armOnTouch(r.symbol, th)) return;
              tip.reset();
              const doc = docFor(r);
              if (doc) setOpenDoc(doc);
            }}
            onFocus={(e) => show(r.symbol, e.currentTarget.closest("th") as HTMLElement)}
            onBlur={tip.reset}
          >
            {r.symbol}
          </button>
          <span className="defensive-company">
            {r.profile?.name}
            {r.falls?.from_why && <span className="dim"> (since {r.falls.from?.slice(0, 7)})</span>}
          </span>
          {r.screened_out && <span className="defensive-mark">⊘</span>}
          {r.held_weight_pct != null && <span className="defensive-held">HELD</span>}
        </th>
        {rec ? (
          <>
            <td className="defensive-earnings">
              {rec.earnings ? <span className={TONE_CLASS[rec.earnings.tone]}>{minus(rec.earnings.text)}</span> : "—"}
            </td>
            <td className="num"><Debt v={rec.net_debt_ebitda} /></td>
            <td className="num"><CoverCell c={rec.dividend_cover} /></td>
          </>
        ) : (
          <td colSpan={3} className="defensive-unread">not read yet</td>
        )}
        <td className="num">
          <Fall v={r.falls?.since_pct} title={fallTitle} />
          {r.falls?.short_history && <sup className="dim" title={fallTitle}>*</sup>}
        </td>
        <td className="num"><Fall v={r.falls?.year_pct} title={fallTitle} /></td>
        <td>{r.multiple ? <Range m={r.multiple} /> : <span className="dim">{rec ? "—" : ""}</span>}</td>
        <td className="num">{r.held_weight_pct == null ? "—" : `${r.held_weight_pct.toFixed(1)}%`}</td>
      </tr>
    );
  };

  return (
    <div className="defensive">
      {(data.sleeves?.length ?? 0) > 0 && (
        <div className="defensive-sleeves">
          {data.sleeves!.map((s) => (
            <div key={s.key} className="defensive-sleeve-stat">
              <div>
                <b>{s.held_weight_pct.toFixed(1)}%</b> held
                {s.target_pct != null && <> · target {s.target_pct}%</>}
              </div>
              <div className="dim">
                {s.label}{s.held.length > 0 && ` (${s.held.join(", ")})`}
              </div>
            </div>
          ))}
        </div>
      )}
      <div className="defensive-scroll">
        <table className="defensive-table defensive-criteria">
          <thead>
            <tr>
              <th scope="col">Name</th>
              <th scope="col">Earnings since {earningsYear}</th>
              <th scope="col" className="num">Debt / EBITDA</th>
              <th scope="col" className="num">Dividend, share of free cash</th>
              <th scope="col" className="num">Worst fall since {startYear}</th>
              <th scope="col" className="num">Worst fall in {stress ?? "the stress year"}</th>
              <th scope="col">Price against its own history</th>
              <th scope="col" className="num">Held</th>
            </tr>
          </thead>
          {groups.map((g) => {
            const members = g.symbols.map((s) => bySymbol.get(s)).filter((r): r is DefensiveRow => !!r);
            if (members.length === 0) return null;
            return (
              <tbody key={g.kind || "all"} className={g.screened_out ? "defensive-gated" : undefined}>
                {g.kind && (
                  <tr className="defensive-group">
                    <td colSpan={cols}>
                      {g.screened_out ? "Screened out — shown for the record, not candidates" : g.kind}
                    </td>
                  </tr>
                )}
                {members.map(line)}
              </tbody>
            );
          })}
        </table>
      </div>
      <details className="defensive-check" aria-label="Final check: bad days">
        <summary>
          <b>Final check: bad days</b>
          <span className="dim">
            {(data.rules ?? []).map((r) => r.label.replace(/ days$/, "")).join(", ")} days over the last
            {data.window ? ` ${data.window.sessions} sessions` : " year"}
          </span>
        </summary>
        <BadDaysCheck data={data} params={params} values={values} onParams={onParams} />
      </details>
      {(data.warnings ?? []).map((n) => (
        <p key={n} className="defensive-warn">{n}</p>
      ))}
      <p className="defensive-note">
        {data.records?.as_of
          ? `Company figures read from filings ${data.records.as_of}`
          : "No company records yet"}
        {hist?.through && `; price history through ${hist.through}`}. Click a name for its research note.
      </p>
      {tip.hover && (() => {
        const r = bySymbol.get(tip.hover.key);
        return r ? <NameCard r={r} rules={data.rules ?? []} corrTo={data.corr_to} pos={tip.hover.pos} /> : null;
      })()}
      {openDoc && <DocPopup doc={openDoc} onClose={() => setOpenDoc(null)} />}
    </div>
  );
}
