// TipNote — the plain hover card: a name and a few lines, drawn beside the element it belongs to
// through the shared tip hook (so touch gets the two-tap rule). For views whose detail is a
// sentence or two; a view with its own card layout draws its own.

import { createPortal } from "react-dom";
import type { TipPos } from "./tips";

export const TIP_NOTE_WIDTH = 300;
export const TIP_NOTE_HEIGHT = 160;

export default function TipNote({ name, lines, pos }: { name: string; lines: (string | false | null | undefined)[]; pos: TipPos }) {
  return createPortal(
    <div className="item-tip tip-note" style={{ left: pos.left, top: pos.top, width: TIP_NOTE_WIDTH }} role="tooltip">
      <div className="item-tip-name">{name}</div>
      {lines.filter(Boolean).map((l, i) => <div key={i} className="item-tip-stat">{l}</div>)}
    </div>,
    document.body,
  );
}
