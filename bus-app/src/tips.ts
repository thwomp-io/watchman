// Shared hover-card helpers for the tile widgets (a tooltip portal anchored beside a tile).

import { useState } from "react";
import type { FocusEvent, MouseEvent } from "react";

export interface TipPos {
  left: number;
  top: number;
}

// Beside the tile like an inventory hover: right side by default, flipped left near the viewport
// edge, clamped vertically. Fixed positioning keeps it clear of any ancestor overflow.
export function tipPosition(rect: DOMRect, width = 320, height = 380): TipPos {
  const pad = 10;
  let left = rect.right + pad;
  if (left + width > window.innerWidth - pad) left = Math.max(pad, rect.left - width - pad);
  const top = Math.min(rect.top, Math.max(pad, window.innerHeight - height));
  return { left, top };
}

// Touch has no hover. Queried per call so a desktop touchscreen flip mid-session behaves.
export function coarsePointer(): boolean {
  return typeof window !== "undefined" && window.matchMedia?.("(pointer: coarse)")?.matches === true;
}

/** Which element's card is showing, and where. */
export interface TipHover {
  key: string;
  pos: TipPos;
}

/** One view's hover card, with the touch rule built in.
 *
 *  A fine pointer shows the card on hover or focus and acts on click. Touch has no hover, so a
 *  first tap shows the card (it "arms" the element) and a second tap on the same element acts.
 *  `bind(key, act)` returns the props for the element the card belongs to. `width` and `height`
 *  are the card's, so it flips and clamps against the viewport correctly. */
export function useTipCard(width?: number, height?: number) {
  const [hover, setHover] = useState<TipHover | null>(null);
  const [armed, setArmed] = useState<string | null>(null);
  const show = (key: string, el: HTMLElement) =>
    setHover({ key, pos: tipPosition(el.getBoundingClientRect(), width, height) });
  const hide = () => setHover(null);
  const reset = () => {
    setHover(null);
    setArmed(null);
  };
  /** True when this tap only showed the card, and the caller should not act yet. */
  const armOnTouch = (key: string, el: HTMLElement): boolean => {
    if (coarsePointer() && armed !== key) {
      setArmed(key);
      show(key, el);
      return true;
    }
    return false;
  };
  const bind = (key: string, act: () => void) => ({
    onClick: (e: MouseEvent<HTMLElement>) => {
      if (!armOnTouch(key, e.currentTarget)) act();
    },
    onMouseEnter: (e: MouseEvent<HTMLElement>) => show(key, e.currentTarget),
    onMouseLeave: hide,
    onFocus: (e: FocusEvent<HTMLElement>) => show(key, e.currentTarget),
    onBlur: reset,
  });
  return { hover, show, hide, reset, armOnTouch, bind };
}
