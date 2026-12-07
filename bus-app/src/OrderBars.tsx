// OrderBars — `hn finance orders --json` as one row per resting order: the live price at one end
// of a track, the limit as a mark, and the gap between them filled, so how close each order is to
// filling reads at a glance. Nearest first. A table of the same rows makes the reader subtract.

import { useTipCard } from "./tips";
import TipNote, { TIP_NOTE_HEIGHT, TIP_NOTE_WIDTH } from "./TipNote";
import { signedPct, tone } from "./heat";

export interface Order {
  symbol: string; side: string; qty: number; limit: number; price: number | null;
  distance_pct: number | null; day_pct?: number | null; expires?: string | null; note?: string | null;
}

export const FULL_DISTANCE = 15;  // percent from the price at which the track is full

const usd = (v: number): string => `$${v.toLocaleString("en-US", { maximumFractionDigits: 0 })}`;
const px = (v: number | null | undefined): string =>
  v == null ? "—" : v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const qty = (v: number): string => String(Math.round(v * 1000) / 1000);

// two orders can share a symbol and a limit (a ladder re-entered): the position keeps them apart
const orderKey = (o: Order, i: number): string => `${i}:${o.symbol}:${o.limit}`;

/** Nearest to filling first; an order with no live price goes last. */
export function byDistance(orders: Order[]): Order[] {
  return [...orders].sort((a, b) => Math.abs(a.distance_pct ?? Infinity) - Math.abs(b.distance_pct ?? Infinity));
}

/** The filled share of the track, 0 to 100: the gap as a share of the full distance. */
export const gapShare = (distance: number | null | undefined): number =>
  distance == null ? 0 : (Math.min(Math.abs(distance), FULL_DISTANCE) / FULL_DISTANCE) * 100;

export default function OrderBars({ data }: { data: Order[] }) {
  const tip = useTipCard(TIP_NOTE_WIDTH, TIP_NOTE_HEIGHT);
  const orders = byDistance(Array.isArray(data) ? data : []);
  if (!orders.length) return <div className="empty">No resting orders.</div>;
  const hovered = tip.hover && orders.find((o, i) => orderKey(o, i) === tip.hover!.key);
  return (
    <div className="order-bars" role="list">
      {orders.map((o, i) => {
        const key = orderKey(o, i);
        const share = gapShare(o.distance_pct);
        // a buy rests below the price (the price is the right end); a sell rests above it
        const buy = o.side.toLowerCase() !== "sell";
        return (
          <div key={key} className="order-row" role="listitem" tabIndex={0} data-symbol={o.symbol} {...tip.bind(key, () => {})}>
            <div className="order-what">
              <b>{o.symbol}</b>
              <span>{o.side} {qty(o.qty)} @ {px(o.limit)}</span>
            </div>
            <div className={`order-track${buy ? "" : " sell"}`}>
              {o.distance_pct != null && <i style={buy ? { right: 0, width: `${share}%` } : { left: 0, width: `${share}%` }} />}
              {o.distance_pct != null && <u style={buy ? { right: `${share}%` } : { left: `${share}%` }} />}
            </div>
            <div className="order-gap">
              <b>{o.distance_pct == null ? "no price" : `${Math.abs(o.distance_pct).toFixed(1)}% away`}</b>
              <span>{px(o.price)}{o.day_pct != null && <em className={tone(o.day_pct)}> {signedPct(o.day_pct)}</em>}</span>
            </div>
            <div className="order-meta">
              <b>{usd(o.qty * o.limit)}</b>
              <span>{o.expires ? `to ${o.expires}` : ""}</span>
            </div>
          </div>
        );
      })}
      <div className="order-scale">the mark is the limit · the bar runs to the live price · a full track is {FULL_DISTANCE}% away</div>
      {tip.hover && hovered && (
        <TipNote name={`${hovered.symbol} · ${hovered.side} ${qty(hovered.qty)} @ ${px(hovered.limit)}`} pos={tip.hover.pos}
                 lines={[hovered.note, `${usd(hovered.qty * hovered.limit)} committed`, hovered.expires && `good until ${hovered.expires}`]} />
      )}
    </div>
  );
}
