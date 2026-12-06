import { expect, test, type Page } from "@playwright/test";
import { readFileSync } from "node:fs";

// Every DASH lane of the sealed demo console renders: no error walls, loading settles, and table
// tiles show real rows (the grid's min-height clamp once left them one row tall).

const run = JSON.parse(readFileSync(new URL("./.run.json", import.meta.url), "utf8")) as { token: string };

interface Dash { lane: string; title: string; group?: string; widgets: { id: string; kind: string; view?: string }[] }

async function dashboards(baseURL: string): Promise<Dash[]> {
  const r = await fetch(`${baseURL}api/invoke/list_dashboards`, {
    method: "POST", headers: { Authorization: `Bearer ${run.token}`, "Content-Type": "application/json" }, body: "{}",
  });
  const body = await r.json();
  return (typeof body === "string" ? JSON.parse(body) : body) as Dash[];
}

async function open(page: Page, group: string, title: string) {
  await page.addInitScript((t) => window.localStorage.setItem("watchman.token", t), run.token);
  await page.goto("/");
  await page.locator("nav.zones button", { hasText: "DASH" }).click();
  await page.locator(".strip button", { hasText: new RegExp(`^\\s*${group}\\s*$`) }).first().click();
  const sub = page.locator(".substrip button", { hasText: new RegExp(`^\\s*${title}\\s*$`) });
  if (await sub.count()) await sub.first().click();
}

// one lane per test, discovered from the console's own dashboard list
const lanes: Dash[] = await dashboards(`http://127.0.0.1:${process.env.E2E_PORT ?? 8899}/`);

for (const d of lanes) {
  test(`${d.group ?? d.title} ▸ ${d.title} renders`, async ({ page }) => {
    await open(page, d.group ?? d.title, d.title);
    // the lane really switched: its widget count is on screen (a lane with views shows its first)
    const views = [...new Set(d.widgets.map((w) => w.view).filter(Boolean))];
    const first = views.length >= 2 ? d.widgets.filter((w) => !w.view || w.view === views[0]) : d.widgets;
    await expect(page.locator(".dash-grid > .widget, .studio-grid .widget")).toHaveCount(first.length);
    // every widget reaches a terminal state (AS OF … or FAILED), not just "not acquiring yet"
    const pending = page.locator(".widget .surface-when").filter({ hasNotText: /AS OF|FAILED|\d+ \/ \d+|NO TAKES YET/ });
    await expect(pending).toHaveCount(0, { timeout: 90_000 });
    // a keyless demo names its missing key (an honest setup state); any other error is a bug
    const errors = (await page.locator(".surface-error").allTextContents())
      .filter((e) => !/_KEY is not set|keys? (are |is )?not set/i.test(e));
    expect(errors, "error walls").toEqual([]);
    // table tiles show at least min(3, rows) data rows inside their visible box
    const clipped = await page.$$eval(".widget", (ws) => ws.flatMap((w) => {
      const rows = [...w.querySelectorAll("tbody tr")];
      if (!rows.length) return [];
      const box = w.getBoundingClientRect();
      const visible = rows.filter((r) => { const b = r.getBoundingClientRect(); return b.top >= box.top && b.bottom <= box.bottom + 1; }).length;
      const want = Math.min(3, rows.length);
      return visible < want ? [`${w.querySelector("header")?.textContent?.slice(0, 40)}: ${visible}/${rows.length} rows visible`] : [];
    }));
    expect(clipped, "clipped tables").toEqual([]);
  });
}

// The bank tile's photo arrows page the gallery in a real browser. A transform-centred arrow once
// jumped off the pointer on mousedown (the global button:active nudge), so the click landed on the
// photo and opened the popup instead of paging — jsdom cannot see that; a real click can.
test("Travel ▸ Visits bank tile pages its photos without opening the popup", async ({ page }) => {
  await open(page, "Travel", "Visits");
  const tile = page.locator(".bank-tile", { hasText: "Sample History Museum" });
  await expect(tile.locator(".bank-count")).toHaveText("1/3", { timeout: 60_000 });
  await tile.hover();
  await tile.locator(".bank-nav.next").click();
  await expect(tile.locator(".bank-count")).toHaveText("2/3");
  await expect(page.locator("[role=dialog]")).toHaveCount(0);
  await tile.locator(".bank-tile-label").click();
  const dialog = page.locator("[role=dialog]", { hasText: "Sample History Museum" });
  await expect(dialog).toBeVisible();
  await page.keyboard.press("ArrowRight");
  await expect(dialog.locator(".bank-count")).toHaveText("2/3");
});

test("Travel ▸ Visits schedule draws the days and opens a linked item's bank card", async ({ page }) => {
  await open(page, "Travel", "Visits");
  const grid = page.locator(".vsched-grid");
  await expect(grid.locator(".vsched-dayhead")).toHaveCount(6, { timeout: 60_000 });
  await expect(grid.locator(".vsched-item")).toHaveCount(5);
  await grid.locator(".vsched-item", { hasText: "Sample History Museum" }).click();
  await expect(page.locator("[role=dialog]", { hasText: "Sample History Museum" })).toBeVisible();
});

test("Travel ▸ Visits picker switches the bank to another visit", async ({ page }) => {
  await open(page, "Travel", "Visits");
  const picker = page.locator(".picker-strip");
  await expect(picker.locator(".picker-tile")).toHaveCount(2, { timeout: 60_000 });
  await expect(picker.locator(".picker-tile.active")).toContainText("Thanksgiving");
  await picker.locator(".picker-tile", { hasText: "Cousins" }).click();
  const bank = page.locator(".widget.kind-bank");
  await bank.locator(".bank-kind", { hasText: "Restaurants" }).click();
  await expect(bank.locator(".bank-tile", { hasText: "Sample Lakeside Grill" })).toBeVisible({ timeout: 60_000 });
  // the schedule follows too: this visit planned nothing, so its two days show open
  await expect(page.locator(".widget.kind-schedule .vsched-dayhead")).toHaveCount(2, { timeout: 60_000 });
});

test("Travel ▸ Trips tab renders the picker", async ({ page }) => {
  await open(page, "Travel", "Trips");
  await expect(page.locator(".widget.kind-picker")).toBeVisible({ timeout: 60_000 });
});

// The demo's option-bank trip is the picker's default: every candidate is a tile, the drive filter narrows
// them, and a tile's star adds it to the shortlist without opening the tile.
test("Travel ▸ Trips opens on the option bank and builds a shortlist", async ({ page }) => {
  await open(page, "Travel", "Trips");
  const tiles = page.locator(".widget.kind-options .option-tile");
  await expect(tiles).toHaveCount(6, { timeout: 60_000 });
  await expect(tiles.first().locator(".option-allin b")).toHaveText(/^\$[\d,]+$/);
  await page.locator(".widget.kind-options .projection-chip", { hasText: "Drive" }).click();
  await expect(tiles).toHaveCount(1);
  await tiles.first().getByRole("button", { name: "Add to the shortlist" }).click();
  await expect(page.locator(".doc-popup")).toHaveCount(0);
  await expect(page.locator(".widget.kind-options .projection-chip", { hasText: "shortlist" })).toContainText("2");
});

// The calendars carry the plans and the default layers; the league slate starts off and turns on from its chip.
test("Travel ▸ Calendar shows the trips, personal dates and followed team, with layer chips", async ({ page }) => {
  await open(page, "Travel", "Calendar");
  const chips = page.locator(".cal-layers .cal-layer");
  await expect(chips.first()).toBeVisible({ timeout: 60_000 });
  await expect(page.locator(".cal-layers")).toContainText("trips + visits");
  await expect(page.locator(".cal-plans i").first()).toBeVisible();
  await expect(page.locator(".cal-layer", { hasText: "league slate" })).toHaveAttribute("aria-pressed", "false");
  await open(page, "Travel", "Big Calendar");
  await expect(page.locator(".calbig-grid")).toBeVisible({ timeout: 60_000 });
});

// The Defensive view runs a year of daily closes through the scoreboard. The demo has no market-data
// key, so every number here comes from the pack's fixture bars: the view must work fully offline.
test("Finance ▸ Projections toggles to the Defensive view and grades the roster", async ({ page }) => {
  await open(page, "Finance", "Projections");
  await expect(page.locator(".viewstrip button")).toHaveText(["Growth", "Defensive"]);
  await expect(page.locator(".projection-tile").first()).toBeVisible();
  await page.locator(".viewstrip button", { hasText: "Defensive" }).click();
  await expect(page.locator(".projection-tile")).toHaveCount(0);
  const rows = page.locator(".defensive-table tbody tr[class*='grade-']");
  await expect(rows.first()).toBeVisible({ timeout: 90_000 });
  for (const g of ["strong", "mixed", "weak"]) {
    expect(await page.locator(`.defensive-table tr.grade-${g}`).count(), `${g} rows`).toBeGreaterThan(0);
  }
  await expect(page.locator(".defensive-rules")).toContainText(/AI days SOXX -4% or worse · \d+ days/);
  await expect(page.locator(".defensive-sleeve")).toContainText(/Defensive sleeve [\d.]+% held against a target of \d+%/);
  await expect(page.locator(".defensive-table tr.screened")).toHaveCount(1);
  // the name card: the pack's roster entry says what the company is, and a bare symbol still has a name
  await page.locator(".defensive-table tbody th", { hasText: /^KO/ }).hover();
  const card = page.locator(".defensive-tip");
  await expect(card).toContainText("Coca Cola Co");
  await expect(card.locator(".defensive-tip-tags span")).toHaveText(["Consumer staples", "Beverages"]);
  await expect(card.locator(".defensive-tip-about")).toContainText("beverage concentrate");
  await page.locator(".defensive-table tbody th", { hasText: /^GIS/ }).hover();
  await expect(card).toContainText("General Mills Inc");
  await expect(card.locator(".defensive-tip-about")).toHaveCount(0);
  await page.mouse.move(0, 0);
  // a rule change goes through the door and comes back with a different day count
  const before = await page.locator(".defensive-rules").textContent();
  await page.getByLabel("AI days threshold %").fill("-6");
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(page.locator(".defensive-rules")).toContainText("SOXX -6% or worse", { timeout: 90_000 });
  expect(await page.locator(".defensive-rules").textContent()).not.toEqual(before);
  await page.locator(".viewstrip button", { hasText: "Growth" }).click();
  await expect(page.locator(".projection-tile").first()).toBeVisible();
});

// The Destinations tab reads a pack's destination folders: pages, fare and lodging sidecars, food
// banks. Picking a tile drives the dossier through the door's slug grammar.
test("Travel ▸ Destinations lists the corpus and opens a dossier with dated prices", async ({ page }) => {
  await open(page, "Travel", "Destinations");
  const tiles = page.locator(".dest-tile");
  await expect(tiles).toHaveCount(6, { timeout: 60_000 });
  await expect(page.locator(".dest-tile.bare")).toHaveCount(1); // one page with nothing researched
  await expect(tiles.first().locator(".dest-fare")).toContainText(/from \$[\d,]+ [A-Z]{3}/);
  const dossier = page.locator(".dossier");
  await expect(dossier.locator("h3")).toBeVisible({ timeout: 60_000 });
  await expect(dossier.locator(".dest-table").first()).toContainText(/\$[\d,]+/);
  await expect(dossier.locator(".dest-chip.band-in-band").first()).toBeVisible();
  await expect(dossier.locator(".dest-chip.label-institution")).toBeVisible();
  await expect(dossier.locator(".dest-stamp").first()).toContainText(/day|today/);
  // a pick changes the dossier; the unresearched page says so
  const bare = page.locator(".dest-tile.bare");
  const name = (await bare.locator("strong").textContent()) ?? "";
  await bare.click();
  await expect(dossier.locator("h3")).toHaveText(name, { timeout: 60_000 });
  await expect(dossier).toContainText("Nothing researched for");
  await page.getByLabel("researched").check();
  await expect(tiles).toHaveCount(5);
});
