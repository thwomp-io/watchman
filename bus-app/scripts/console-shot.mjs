#!/usr/bin/env node
// The agent's eye: render the served web console headlessly at any viewport,
// wait for the widgets to settle, and write a screenshot the agent can Read — the self-verifying
// render loop extended to the whole webview. Layout bugs are the machine's job; the operator's
// eyeball is for taste.
//
// Usage:
//   node scripts/console-shot.mjs <url> <out.png> [--viewport phone|tablet|desktop|WxH]
//                                                 [--token-file ~/.config/harness/bus-token]
//                                                 [--tab DASH|INBOX|VIZ|VAULT|SURFACES] [--pack NAME]
//                                                 [--viz-item NAME]  (VIZ rail entry, case-insensitive)
//                                                 [--dash-group Finance] [--dash-lane Global]
//                                                 [--dash-view Defensive]  (a view toggle on that lane)
//                                                 [--settle-ms 4000]
//
// Notes for future readers:
// - The token is read from DISK and injected into localStorage via addInitScript (runs before
//   the app boots) — it never transits argv/env logs or chat. Pass --token-file "" to skip
//   (you'll screenshot the token prompt / degraded state, which is itself a valid test).
// - Settle heuristic: wait for at least one .widget, then for all ACQUIRING markers to clear
//   (bounded), then a short paint delay. networkidle is useless here — the 30s bus poll keeps
//   the connection warm forever.
// - Covers everything EXCEPT Rust-native surfaces (tray/notifications/TCC) — those stay
//   "worked = the operator saw it".

import { readFileSync } from "node:fs";
import { homedir } from "node:os";
import { chromium } from "playwright";
import { SANDBOXED } from "./browser.mjs";
import { horizontalOverflow, layoutFindings, watchErrors } from "./page-checks.mjs";

const VIEWPORTS = {
  phone: { width: 390, height: 844 }, // iPhone-class viewport
  tablet: { width: 820, height: 1180 },
  desktop: { width: 1600, height: 1000 },
};

function arg(flag, dflt) {
  const i = process.argv.indexOf(flag);
  return i > -1 ? process.argv[i + 1] : dflt;
}

let [url, out] = process.argv.slice(2);
// A bare filename (no slash) lands in the operator's reviewable shot dropzone when one is
// configured (CONSOLE_SHOT_DIR) — the operator can then eyeball any shot the agent took, and the
// dir can live outside the repo (gitignored / skipped by the vault browser). Unset, bare names
// resolve against the CWD like any other relative path.
const SHOT_DIR = process.env.CONSOLE_SHOT_DIR;
if (out && !out.includes("/") && SHOT_DIR) out = `${SHOT_DIR}/${out}`;
if (!url || !out) {
  console.error("usage: console-shot.mjs <url> <out.png> [--viewport phone|desktop|WxH] " +
    "[--token-file PATH] [--tab NAME] [--viz-item NAME] [--settle-ms N]");
  process.exit(2);
}
const vpArg = arg("--viewport", "desktop");
const viewport = VIEWPORTS[vpArg] ??
  (() => {
    const [w, h] = vpArg.split("x").map(Number);
    return { width: w || 1600, height: h || 1000 };
  })();
const tokenFile = arg("--token-file", `${homedir()}/.config/harness/bus-token`);
const tab = arg("--tab", "");
const dashGroup = arg("--dash-group", "");
const dashLane = arg("--dash-lane", "");
const dashView = arg("--dash-view", ""); // a dashboard view's toggle text (a lane whose widgets name views)
const vizItem = arg("--viz-item", "");
const hoverSel = arg("--hover", ""); // CSS selector to hover before capture (tooltip verification)
const clickSel = arg("--click", ""); // CSS selector(s), comma-separated, clicked in order (modal/popup + tab verification)
const settleMs = Number(arg("--settle-ms", "4000"));
const pack = arg("--pack", ""); // the demo's sample persona to switch to before navigating
// --strict: fail the shot on a page error, a console error or sideways overflow (always reported)
const strict = process.argv.includes("--strict");

const browser = await chromium.launch(SANDBOXED); // trusted page (our console); sandbox on
const page = await browser.newPage({ viewport, deviceScaleFactor: 2 });
const problems = watchErrors(page);
if (tokenFile) {
  const token = readFileSync(tokenFile, "utf8").trim();
  await page.addInitScript((t) => window.localStorage.setItem("watchman.token", t), token);
  // --theme dark|light pins the console theme for the shot (the theme layer honors an explicit
  // stored choice over prefers-color-scheme, so this beats headless Chromium's ambient scheme).
  const themeArg = process.argv.find((a) => a.startsWith("--theme="))?.split("=")[1]
    ?? (process.argv.includes("--theme") ? process.argv[process.argv.indexOf("--theme") + 1] : null);
  if (themeArg) {
    await page.addInitScript((th) => window.localStorage.setItem("watchman.theme", th), themeArg);
  }
}
await page.goto(url, { waitUntil: "domcontentloaded" });
// --standalone: emulate the installed-PWA media state (display-mode: standalone) via CDP —
// Playwright's emulateMedia doesn't expose display-mode, but the DevTools protocol does. Sent
// AFTER navigation (pre-goto it didn't stick against the fresh document). Notch insets still
// can't be emulated — safe-area env() reads 0 headlessly: verify GEOMETRY here, notch on-device.
if (process.argv.includes("--standalone")) {
  // force the installed-app root class (headless Chromium can't emulate display-mode; the app
  // keys its standalone CSS off html.pwa, set from real matchMedia in production — main.tsx)
  await page.evaluate(() => document.documentElement.classList.add("pwa"));
}
await page.waitForSelector(".widget, .inbox, .vault, .viz-rail", { timeout: 30_000 }).catch(() => {});
if (pack) {
  await page.selectOption(".demo-pack select", { label: pack }).catch(() => {});
  await page.waitForTimeout(1500);
}
if (tab) await page.click(`nav.zones button:has-text("${tab}")`).catch(() => {});
// DASH is 2-level (group row → lane subtabs) — navigate both when asked, waiting for each
// row to exist so a fresh config-discovered lane (no rebuild) is reachable the same session.
// Click a nav button by name, EXACT text first — `has-text` is substring-based, so a lane
// named "Calendar" would otherwise match "Big Calendar" first (hit live on the
// Travel group's Calendar / Big Calendar pair). Falls back to substring for partial names.
// A name from the command line is matched as text: every pattern character in it is escaped.
function escapeRe(text) {
  return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

async function clickNav(name) {
  const exact = page.locator("button", { hasText: new RegExp(`^\\s*${escapeRe(name)}\\s*$`) }).first();
  if ((await exact.count()) > 0) return exact.click().catch(() => {});
  return page.click(`button:has-text("${name}")`).catch(() => {});
}

if (dashGroup) {
  await page.waitForTimeout(400);
  await clickNav(dashGroup);
}
if (dashLane) {
  await page.waitForTimeout(400);
  await clickNav(dashLane);
}
if (dashView) {
  // the toggle exists once the lane's dashboard has loaded
  const toggle = page.locator(".viewstrip button", { hasText: new RegExp(`^\\s*${escapeRe(dashView)}\\s*$`, "i") }).first();
  await toggle.waitFor({ timeout: 8000 }).catch(() => {});
  await toggle.click().catch(() => {});
}
// VIZ rail is grouped (top toggle → doc → item) — --viz-item selects a rail entry by
// case-insensitive name, expanding collapsed top groups (chev "▸") first so fresh vault
// discoveries are reachable in a cold headless session (the eye extended to the
// VIZ rail; the DASH lanes got the same treatment earlier).
if (vizItem) {
  await page.waitForTimeout(600);
  // expand collapsed top groups ONE AT A TIME, re-querying between clicks — each expansion
  // re-renders the rail, so a batch of pre-collected handles goes stale after the first click
  // (observed: the first group expanded, the rest silently didn't)
  for (let i = 0; i < 12; i++) {
    const t = page.locator('.viz-top-toggle:has-text("▸")').first();
    if ((await t.count()) === 0) break;
    await t.click().catch(() => {});
    await page.waitForTimeout(150);
  }
  await page.waitForTimeout(400);
  await page.locator(".viz-rail button", { hasText: vizItem }).first()
    .click().catch(() => {});
}
// bounded settle: let ACQUIRING widgets resolve (cold spawns are ~0.7s each after the perf pass)
async function settle() {
  const deadline = Date.now() + 25_000;
  while (Date.now() < deadline) {
    const busy = await page.getByText("ACQUIRING").count().catch(() => 0);
    if (!busy) break;
    await page.waitForTimeout(500);
  }
}
await settle();
await page.waitForTimeout(settleMs); // paint/chart-animation grace
// --hover: park the cursor on a selector so hover-born UI (tooltips, relationship cards) is IN
// the capture — the agent's eye can now verify what only exists under the pointer.
if (hoverSel) {
  await page.locator(hoverSel).first().hover({ force: true }).catch(() => {});
  await page.waitForTimeout(500);
}
if (clickSel) {
  // comma-separated selectors click in ORDER (open the Settings modal, then pick a tab) —
  // a single selector is the degenerate case, fully backward compatible.
  for (const sel of clickSel.split(",").map((c) => c.trim()).filter(Boolean)) {
    await page.locator(sel).first().click({ force: true }).catch(() => {});
    await page.waitForTimeout(700); // popup/tab content fetch + paint
  }
  // a click can navigate (a deep link into another subtab): its widgets fetch now — settle again
  await settle();
  await page.waitForTimeout(1000);
}
// fullPage captures the whole scrollable document — which mis-renders position:fixed chrome
// (bars paint at scroll-top, not the viewport edge). --standalone implies viewport-true capture
// (that's what the installed app's screen IS); --viewport-only forces it anywhere.
const viewportOnly = process.argv.includes("--standalone") || process.argv.includes("--viewport-only");
await page.screenshot({ path: out, fullPage: !viewportOnly });
problems.push(...layoutFindings({ overflow: await horizontalOverflow(page) }));
await browser.close();
console.log(`wrote ${out} (${viewport.width}x${viewport.height}${tab ? ` · ${tab}` : ""})`);
if (problems.length) {
  console.error(problems.map((p) => `${strict ? "✗" : "⚠"} ${p}`).join("\n"));
  if (strict) process.exit(1);
}
