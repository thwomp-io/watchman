// Checks a headless screenshot can run on the page it captured, so reading the image is not the
// only test. Plain functions over a Playwright page, with no imports: this file is kept identical
// in every project that screenshots its own console.

/** Collect uncaught page errors and console errors from now on. Returns the live list. */
export function watchErrors(page) {
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  page.on("console", (m) => {
    if (m.type() === "error") errors.push(m.text());
  });
  return errors;
}

/** The widest sideways overflow, in px, of the document and of any scrolling pane named by
 *  `scrollers` (a pane that scrolls on its own hides a clipped child from the document). */
export async function horizontalOverflow(page, scrollers = []) {
  return page.evaluate((selectors) => {
    const els = [document.documentElement, ...selectors.map((s) => document.querySelector(s))].filter(Boolean);
    return Math.max(0, ...els.map((el) => el.scrollWidth - el.clientWidth));
  }, scrollers);
}

/** How many pairs of elements matching `selector` overlap each other. */
export async function overlappingPairs(page, selector) {
  return page.evaluate((sel) => {
    const r = [...document.querySelectorAll(sel)].map((c) => c.getBoundingClientRect());
    let n = 0;
    for (let i = 0; i < r.length; i++)
      for (let j = i + 1; j < r.length; j++)
        if (r[i].left < r[j].right && r[j].left < r[i].right && r[i].top < r[j].bottom && r[j].top < r[i].bottom) n++;
    return n;
  }, selector);
}

/** A named size ("phone", "desktop") from `sizes`, or "WxH" parsed. */
export function viewportSize(name, sizes) {
  if (sizes[name]) return sizes[name];
  const [width, height] = String(name).split("x").map(Number);
  return { width, height };
}

/** The layout findings as sentences, added to `errors`. */
export function layoutFindings({ overflow = 0, overlaps = 0, what = "elements" } = {}) {
  const out = [];
  if (overflow > 0) out.push(`page overflows horizontally by ${overflow}px`);
  if (overlaps) out.push(`${overlaps} pairs of ${what} overlap`);
  return out;
}
