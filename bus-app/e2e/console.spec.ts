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
      // the House tab is one long scrolling page; its own test below walks to the end of it
      const rows = w.classList.contains("kind-house") ? [] : [...w.querySelectorAll("tbody tr")];
      if (!rows.length) return [];
      const box = w.getBoundingClientRect();
      const visible = rows.filter((r) => { const b = r.getBoundingClientRect(); return b.top >= box.top && b.bottom <= box.bottom + 1; }).length;
      const want = Math.min(3, rows.length);
      return visible < want ? [`${w.querySelector("header")?.textContent?.slice(0, 40)}: ${visible}/${rows.length} rows visible`] : [];
    }));
    expect(clipped, "clipped tables").toEqual([]);
    // no panel's text sits on its own border: a kind that forgets its inset reads as broken
    const flush = await page.$$eval(".widget", (ws) => ws.flatMap((w) => {
      const box = w.getBoundingClientRect();
      for (const root of w.querySelectorAll(":scope > :not(header)")) {
        const walk = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
        for (let n = walk.nextNode(); n; n = walk.nextNode()) {
          if (!n.textContent?.trim()) continue;
          const range = document.createRange();
          range.selectNodeContents(n);  // the glyphs, not the element: a centered caption spans its panel
          const b = range.getBoundingClientRect();
          if (b.width && b.top < box.bottom && b.left >= box.left - 1 && b.left - box.left < 6) {
            return [`${w.className.match(/kind-[\w-]+/)?.[0]}: "${n.textContent.trim().slice(0, 30)}"`];
          }
        }
      }
      return [];
    }));
    expect(flush, "text on a panel's border").toEqual([]);
  });
}

test("Finance ▸ Core shows every position of the day, the largest gain included", async ({ page }) => {
  await open(page, "Finance", "Core");
  const rows = page.locator(".day-bar-row");
  await expect(rows.first()).toBeVisible({ timeout: 60_000 });
  const cut = await page.$eval(".day-board", (board) => {
    const box = board.getBoundingClientRect();
    return [...board.querySelectorAll(".day-bar-row")]
      .filter((r) => r.getBoundingClientRect().bottom > box.bottom + 1).map((r) => r.getAttribute("data-symbol"));
  });
  expect(cut, "rows below the panel's edge").toEqual([]);
});

test("Finance ▸ Tickets shows the first rung of each ladder", async ({ page }) => {
  await open(page, "Finance", "Tickets");
  await expect(page.locator(".ladder-bank").first()).toBeVisible({ timeout: 60_000 });
  const hidden = await page.$eval(".ladder-bank", (bank) => {
    const floor = bank.closest(".widget")!.getBoundingClientRect().bottom;
    return [...bank.querySelectorAll(".ladder-col")].filter((c) => {
      const rung = c.querySelector(".ladder-rung-row");
      return rung && rung.getBoundingClientRect().bottom > floor;
    }).length;
  });
  expect(hidden, "ladders with no rung in view").toBe(0);
});

// Editing a layout is the grid library's whole job here, and only a real pointer exercises it. It runs on
// the Market tab and writes to the sealed serve's scratch config.
test("Finance ▸ Market: an unlocked panel drags, resizes and keeps its place after a reload", async ({ page }) => {
  const settled = async () => {
    await expect(page.locator(".studio-grid .widget").first()).toBeVisible({ timeout: 60_000 });
    await page.waitForTimeout(600);  // the grid animates to its place
  };
  const boxOf = async () => (await page.locator(".react-grid-item").first().boundingBox())!;
  await open(page, "Finance", "Market");
  await page.locator(".unlock-toggle").click();
  await settled();
  const start = await boxOf();
  const head = (await page.locator(".react-grid-item").first().locator("header .widget-title").boundingBox())!;
  await page.mouse.move(head.x + 20, head.y + head.height / 2);
  await page.mouse.down();
  await page.mouse.move(head.x + 24, head.y + 700, { steps: 12 });
  await page.mouse.up();
  await page.waitForTimeout(600);
  const dragged = await boxOf();
  expect(dragged.y).toBeGreaterThan(start.y + 100);
  await page.evaluate(() => document.querySelector(".react-grid-item")!.scrollIntoView({ block: "center" }));
  const grip = (await page.locator(".react-grid-item").first().locator(".react-resizable-handle").first().boundingBox())!;
  await page.mouse.move(grip.x + grip.width / 2, grip.y + grip.height / 2);
  await page.mouse.down();
  await page.mouse.move(grip.x + grip.width / 2, grip.y + 160, { steps: 10 });
  await page.mouse.up();
  await page.waitForTimeout(600);
  const resized = await boxOf();
  expect(resized.height).toBeGreaterThan(dragged.height + 80);
  await open(page, "Finance", "Market");
  await settled();
  expect(Math.abs((await boxOf()).height - resized.height)).toBeLessThan(3);
});

// Two tabs on the panel grid, one straight after the other: each must lay its panels out over the whole
// width. A width still read from the tab just left is zero, and stacks every panel at the left edge.
test("Finance: switching between two tabs with saved layouts keeps the panels apart", async ({ page }) => {
  const sub = (title: string) => page.locator(".substrip button", { hasText: new RegExp(`^\\s*${title}\\s*$`) }).first();
  const check = async (title: string) => {
    await expect(page.locator(".studio-grid .react-grid-item").first()).toBeVisible({ timeout: 60_000 });
    await page.waitForTimeout(800);  // the stale reading lands a frame late, then the grid animates
    const bad = await page.$eval(".studio-grid", (grid) => {
      const g = grid.getBoundingClientRect();
      const boxes = [...grid.querySelectorAll(".react-grid-item")].map((e) => e.getBoundingClientRect());
      const over = boxes.flatMap((a, i) => boxes.slice(i + 1).filter((b) =>
        Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1)).length;
      return { overlaps: over, reach: Math.max(...boxes.map((b) => b.right)) > g.left + g.width * 0.9 };
    });
    expect(bad, `${title}: overlapping panels, and whether they reach the right edge`).toEqual({ overlaps: 0, reach: true });
  };
  await open(page, "Finance", "Core");
  // the first unlock of a tab saves its layout, which is what puts it on the grid
  for (const title of ["Core", "Market"]) {
    await sub(title).click();
    await page.locator(".unlock-toggle").click();
    await expect(page.locator(".studio-grid.editing")).toBeVisible({ timeout: 60_000 });
  }
  for (const title of ["Core", "Market", "Core"]) {
    await sub(title).click();
    await check(title);
  }
});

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
// key, so every number here comes from the pack's fixture bars and fictional records: the view must
// work fully offline.
test("Finance ▸ Projections toggles to the Defensive view: the criteria table, then the bad-day check", async ({ page }) => {
  await open(page, "Finance", "Projections");
  await expect(page.locator(".viewstrip button")).toHaveText(["All names", "Defensive"]);
  await expect(page.locator(".projection-tile").first()).toBeVisible();
  await page.locator(".viewstrip button", { hasText: "Defensive" }).click();
  await expect(page.locator(".projection-tile")).toHaveCount(0);
  // the lead table: sleeves against their own targets, groups, records, falls, multiples; no grades
  const lead = page.locator(".defensive-criteria");
  await expect(lead.locator("tbody th").first()).toBeVisible({ timeout: 90_000 });
  await expect(page.locator(".defensive-sleeve-stat").first()).toContainText(/[\d.]+% held · target \d+%/);
  await expect(lead.locator("tr[class*='grade-']")).toHaveCount(0);
  expect(await lead.locator(".defensive-group").count()).toBeGreaterThan(1);
  await expect(lead.locator(".defensive-unread").first()).toHaveText("not read yet");
  expect(await lead.locator(".defensive-range").count()).toBeGreaterThan(0);
  expect(await lead.locator(".defensive-fall").count()).toBeGreaterThan(0);
  // the name card: the pack's roster entry says what the company is, and a bare symbol still has a name
  await lead.locator("tbody th", { hasText: /^KO/ }).hover();
  const card = page.locator(".defensive-tip");
  await expect(card).toContainText("Coca Cola Co");
  await expect(card.locator(".defensive-tip-tags span")).toHaveText(["Consumer staples", "Beverages"]);
  await expect(card.locator(".defensive-tip-about")).toContainText("beverage concentrate");
  await lead.locator("tbody th", { hasText: /^GIS/ }).hover();
  await expect(card).toContainText("General Mills Inc");
  await expect(card.locator(".defensive-tip-about")).toHaveCount(0);
  await page.mouse.move(0, 0);
  // the final check is closed until asked for, and keeps the grades and every control
  const check = page.locator("details.defensive-check");
  await expect(check).not.toHaveAttribute("open", "");
  await check.locator("summary").click();
  const rows = check.locator(".defensive-table tbody tr[class*='grade-']");
  await expect(rows.first()).toBeVisible();
  for (const g of ["strong", "mixed", "weak"]) {
    expect(await check.locator(`.defensive-table tr.grade-${g}`).count(), `${g} rows`).toBeGreaterThan(0);
  }
  await expect(check.locator(".defensive-rules")).toContainText(/AI days SOXX -4% or worse · \d+ days/);
  await expect(check.locator(".defensive-sleeve")).toContainText(/Of the [\d.]+% held · [\d.]+% passes every clear test/);
  await expect(check.locator(".defensive-table tr.screened")).toHaveCount(1);
  // a rule change goes through the door and comes back with a different day count
  const before = await check.locator(".defensive-rules").textContent();
  await page.getByLabel("AI days threshold %").fill("-6");
  await page.getByRole("button", { name: "Apply" }).click();
  await expect(check.locator(".defensive-rules")).toContainText("SOXX -6% or worse", { timeout: 90_000 });
  expect(await check.locator(".defensive-rules").textContent()).not.toEqual(before);
  await expect(check).toHaveAttribute("open", "");  // the re-run leaves the check open where it was
  await page.locator(".viewstrip button", { hasText: "All names" }).click();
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

test("Finance ▸ Holdings: a pinned position is marked in every panel and opens its details", async ({ page }) => {
  await open(page, "Finance", "Holdings");
  const card = page.locator(".hv-card[data-symbol=ORCL]");
  await expect(card).toBeVisible({ timeout: 60_000 });
  await expect(page.locator(".hv-card")).toHaveCount(7);
  await card.locator(".hv-face").click();
  await page.mouse.move(0, 0);
  await expect(card).toContainText("Entry appraisal");
  await expect(page.locator(".hv-risk-row[data-symbol=VTI]")).toHaveClass(/hv-dim/);
  await expect(page.locator(".hv-risk-row[data-symbol=ORCL]")).not.toHaveClass(/hv-dim/);
  await card.getByRole("button", { name: "Your note, Aug 18" }).click();
  await expect(page.locator(".doc-popup")).toContainText("diversification plan");
  await page.keyboard.press("Escape");
  // at every width: no words outside their panel, and no date label over another
  for (const width of [2560, 1600, 1100, 820]) {
    await page.setViewportSize({ width, height: 1200 });
    await page.waitForTimeout(300);
    const bad = await page.$eval(".hv", (hv) => {
      const out: string[] = [];
      for (const p of hv.querySelectorAll(".hv-panel, .hv-card")) {
        if (p.scrollWidth > p.clientWidth + 1) out.push(`${p.className} is wider than itself`);
      }
      const labels = [...hv.querySelectorAll(".hv-checks b")].map((b) => b.getBoundingClientRect());
      labels.forEach((a, i) => labels.slice(i + 1).forEach((b) => {
        if (a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom) out.push("two date labels overlap");
      }));
      return out;
    });
    expect(bad, `at ${width}px`).toEqual([]);
  }
});

test("House: the price moves every panel, and a zip on the map filters the sales", async ({ page }) => {
  await open(page, "House", "House");
  const panel = (title: string) => page.locator(".house-panel", { has: page.getByRole("heading", { name: title, exact: true }) });
  const cash = panel("Cash to close").locator(".house-big"), sold = panel("What sold in the past year").locator(".house-sub");
  await expect(cash).toHaveText("$105,600");
  const before = await sold.textContent();
  const price = page.getByRole("slider", { name: "Price" });
  await price.focus();
  await price.press("ArrowRight");
  await expect(cash).not.toHaveText("$105,600");
  await expect(sold).not.toHaveText(before ?? "");
  // the homes: every photo loads from the pack, and a filter narrows them
  const homes = page.locator(".house-home");
  await expect(homes).toHaveCount(6);
  await homes.last().scrollIntoViewIfNeeded();
  await expect.poll(() => page.$$eval(".house-photo img", (i) => i.filter((x) => (x as HTMLImageElement).naturalWidth > 0).length)).toBe(6);
  await page.locator(".house-homes button", { hasText: "Open house ahead" }).click();
  await expect(homes).toHaveCount(2);
  const zip = page.locator(".house-zip").nth(12);
  await zip.click();
  await expect(zip).toHaveAttribute("aria-pressed", "true");
  await expect(page.getByRole("tooltip")).toContainText("Typical value");
  await expect(sold).toContainText(/\d+ sales? match/);
  // every panel is reachable by scrolling the tab
  await panel("Monthly payment on the typical home in your area").scrollIntoViewIfNeeded();
  await expect(panel("Monthly payment on the typical home in your area")).toBeInViewport();
});

test("Career ▸ Openings draws companies, and a square opens its company with that opening marked", async ({ page }) => {
  await open(page, "Career", "Openings");
  await page.getByRole("button", { name: "Anywhere" }).click();
  await page.locator(".pay-pick", { hasText: "Level" }).getByRole("button", { name: "All" }).click();
  const square = page.locator(".op-cell button").first();
  await expect(square).toBeVisible();
  const title = await square.getAttribute("title");
  await square.click();
  await expect(page.locator(".op-side li.hot a")).toHaveText(title!);
  await expect(page.locator(".op-side li.hot a")).toHaveAttribute("href", /^https?:/);
});

test("Career ▸ Pay draws companies at a level and place, and keeps them on another place", async ({ page }) => {
  await open(page, "Career", "Pay");
  const rows = page.locator("button.pay-row");
  await expect(rows.first()).toBeVisible();
  await expect(page.locator('.pay-pick button[aria-pressed="true"]')).toHaveCount(4);
  const before = await rows.first().textContent();
  await page.getByRole("button", { name: "Lakeport Metro Area" }).click();
  await expect(page.getByRole("heading", { name: "Staff pay by company, Lakeport Metro Area" })).toBeVisible();
  expect(await rows.first().textContent()).not.toBe(before);
});
