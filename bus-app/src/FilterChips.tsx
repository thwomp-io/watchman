// One filter as a run of chips: an "all" chip, then one per option, single-select. Clicking the
// active option returns to all. It renders the buttons only, so a view can put several filters,
// separators or its own toggles in the same row.

export interface ChipOption {
  key: string;
  label?: string; // defaults to the key
  count?: number;
  className?: string;
  title?: string;
}

export function FilterChips({ options, value, onChange, all, chipClass = "" }: {
  options: ChipOption[];
  value: string | null; // null = all
  onChange: (next: string | null) => void;
  all: { label: string; count?: number; className?: string };
  chipClass?: string; // a class every chip of this filter carries
}) {
  const cls = (extra: string | undefined, active: boolean) =>
    ["projection-chip", chipClass, extra, active ? "active" : ""].filter(Boolean).join(" ");
  return (
    <>
      <button type="button" className={cls(all.className, value === null)}
              aria-pressed={value === null} onClick={() => onChange(null)}>
        {all.label}{all.count !== undefined && <> <b>{all.count}</b></>}
      </button>
      {options.map((o) => (
        <button type="button" key={o.key} className={cls(o.className, value === o.key)} title={o.title}
                aria-pressed={value === o.key} onClick={() => onChange(value === o.key ? null : o.key)}>
          {o.label ?? o.key}{o.count !== undefined && <> <b>{o.count}</b></>}
        </button>
      ))}
    </>
  );
}
