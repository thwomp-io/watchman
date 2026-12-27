// What the Pay and Openings tabs share: the money format, the option rows, and one level's pay as a bar.

export const money = (n: number | null | undefined) =>
  n == null ? "—" : n >= 999_500 ? `$${(n / 1e6).toFixed(2)}M` : `$${Math.round(n / 1e3)}k`;
export const at = (n: number, max: number) => `${(n / max) * 100}%`;

export function Pick({ label, options, value, onChange }: {
  label: string; options: { key: string; label: string }[]; value: string; onChange: (key: string) => void;
}) {
  return (
    <div className="pay-pick" role="group" aria-label={label}>
      <span>{label}</span>
      <div>
        {options.map((o) => (
          <button key={o.key} type="button" aria-pressed={o.key === value} onClick={() => onChange(o.key)}>{o.label}</button>
        ))}
      </div>
    </div>
  );
}

interface BarPay { total: number; cash: number; stock: number; p10?: number | null; p90?: number | null }

/** One level's pay on a shared scale: cash, then stock (hatched when it can't be sold), then the range. */
export function PayBar({ pay, listed, max }: { pay: BarPay; listed: boolean; max: number }) {
  const { p10, p90 } = pay;
  return (
    <span className="pay-track">
      <span className="pay-bar" style={{ width: at(pay.total, max) }}>
        <i className="cash" style={{ flexGrow: pay.cash }} />
        {pay.stock > 0 && <i className={listed ? "stock" : "private"} style={{ flexGrow: pay.stock }} />}
      </span>
      {p10 != null && p90 != null && <span className="pay-range" style={{ left: at(p10, max), width: at(p90 - p10, max) }} />}
    </span>
  );
}
