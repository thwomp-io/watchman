# Examples — a tour of the console

What Watchman looks like in motion, lane by lane. Every clip and screenshot was recorded headlessly
against the sealed demo on the bundled sample personas: fictional data end to end, and reproducible
from a fresh clone with the `console-tour.mjs` script in `bus-app/scripts/`.

## A pack is a persona

Loading a different weight pack swaps the *whole* console — same widgets, same layouts, a
different life. Here the Finance Core view re-renders across the four bundled personas, picked from
the **DEMO** menu in the header: an established index-anchored household, an early-career engineer
with a growth tilt, an early retiree living off the portfolio, and a new grad building their base:

![The same console under four personas](assets/pack-cycle.gif)

## The finance lane

The Finance group is a set of deterministic dashboards over the CLI's `--json` verbs — no model
in the render loop, ever. The tour: **Core** (net worth, trend, indexes, allocation) →
**Market** (regime and breadth, plus the credit-stress rail) → **Tickets** (execution tickets
beside the live GTC ladder) → **Prints** (your graded earnings-print history) → **Projections**
(scenario-grid bands from params you authored, and a Defensive view of each steadier name's record and price history) → **Holdings** (what
you decided about each position, in your words) → **Plans** (the living event plan beside a countdown board of upcoming prints and
macro dates):

![Touring the finance dashboards](assets/demo-finance.gif)

The **Projections** tab up close: the scenario tiles with their item card, then the **Defensive** view,
one table of what makes each name defensive (earnings, debt, dividend, its worst falls, its multiple against
its own range), with the bad-day tests as a closed final check:

![The Projections tab: scenario tiles, then the Defensive view with a card per name](assets/defensive-view.gif)

The **Holdings** tab reads one file you write: each position as build, hold, to decide or leaving, why you own
it, and what would reopen the question. The page puts that beside each holding's share of the money and of the
past year's swings, the moves you have planned and the dates to check. Picking a position marks it in every
panel:

![The Holdings tab: decisions, money against risk, planned moves and next checks](assets/finance-holdings.png)

Two of its visuals, up close. The **trap map** (Tickets) draws every resting GTC buy as a rung
on its symbol's price ladder — live price, distance to fill, committed dollars, support shelves
from recent history:

![The trap map — GTC orders as price ladders](assets/viz-trapmap.png)

The **gates board** (Plans, in the tour above) ranks what's coming — each held name's next print
and each macro date inside the horizon — as bars whose length is imminence, hot within two days,
`est` chips on dates the calendar could only estimate. And the **vest timeline** — vest events sized by value,
wash-sale windows (where selling at a loss would be disallowed) in amber, clean harvest windows in green — lives on the VIZ rail as a
live chart over the concentration-unwind verb:

![The vest timeline — sell-planning calendar](assets/viz-vest-timeline.png)

## The backlog — beads on the console

If your project tracks work with [beads](https://github.com/gastownhall/beads), the console
renders it: counts, the presence board (which agent is on what), an honest ready queue, and the
**beads board** — the backlog as a dependency graph:

![The Backlog tab](assets/backlog-tour.gif)

The graph is fully interactive: hover a block for its metadata card, hover a dashed edge and
the relationship explains itself (blocker and blocked, side by side), click a tile and the full
ticket opens in a quick-look popup:

![Hover cards, the relationship card, and the ticket quick-look](assets/beads-interact.gif)

The full walkthrough lives in [`BEADS.md`](BEADS.md).

## The career lane

Four tabs over keyless job-board scans: **Campaign** (the conversations in flight, next steps,
milestones), **Openings** (one row per company beside what its Staff level pays, a square per opening),
**Pool** (the companies on your list) and **Pay** (pay by company at your level: cash, stock you can sell and
private stock on one scale):

![The career tabs](assets/demo-career.gif)

**Openings** and **Pay** up close. Pay ranks by what you could spend: stock counts once it trades, and private
stock is drawn hatched. A level no source names is listed apart as a guess:

![Openings: a row per company, a square per opening](assets/career-openings.png)

![Pay by company at one level](assets/career-pay.png)

## The house lane

One page for a home search, over an area you draw. Three sliders (price, down payment, rate) move every panel:
cash to close and where it would come from, the monthly cost, a year of sales by price and lot size, and the
homes your listing emails sent. A zip picked on the map filters the sales. Home values,
the mortgage rate and the zip shapes come from public sources and work for any area in the United States. Recorded
sales come from a module per county, so a county without one shows everything but its sales. The town here is
invented:

![The House tab: the sliders, the map and the homes](assets/house-tour.gif)

## The travel lane

Eight tabs over the trips, visits and research a corpus holds. Nothing is fetched to draw them: every
price is a snapshot from a report on file, shown with its age.

| Tab | What it shows |
|---|---|
| **Planning** | The calendar, the decision in play with a cost line per option, a fare matrix of every researched route against every travel window, and scored nudges for upcoming weekends |
| **Destinations** | A picker over every destination page, and one destination's dossier: fares by window per origin, lodging by window with nightly prices, food banks |
| **Trips** · **Visits** | A picker, then the picked entry's option bank (the candidates for a trip still being decided, each with an all-in cost), its schedule and its bank of things to do |
| **Calendar** · **Big Calendar** | The reference almanac with trips and visits drawn on it, in layers you switch: personal dates, followed teams, holidays, events near home, seasonal and free events |
| **Landscape** | Every destination scored on the same characteristics |
| **Conditions** | Weather, air and daylight at home, and at each place an upcoming trip could be |

The tour: Planning with its fare matrix, a destination's dossier, a trip's option bank filtered and
opened, and the month board with its layers:

![The travel board](assets/travel-tour.gif)

## The inbox — the notification bus

Standing agents publish durable events to a local bus; the inbox triages them into **ACT**
(needs you), **WATCH**, and the **CATALYST WIRE** (a skim-stream that never drives the urgent
badge). Click a signal to inspect its payload. Each sample persona ships its own inbox, so switching
personas switches the signals:

![Triage bands and the payload inspector](assets/inbox-tour.gif)

## The VIZ gallery

Every visual the console renders is browsable in the big panel — live command-backed entries
(refresh on demand) alongside vault-discovered diagrams:

![Walking the VIZ rail](assets/viz-gallery.gif)

## The vault, and deep links everywhere

The corpus browser renders the markdown vault the agent maintains — and every surface links
into it. Here a Backlog table row jumps straight to its ticket page, and the masthead back
button returns:

![A board row deep-linking into the vault](assets/vault-deeplink.gif)

## Eleven themes

Three utilitarian daily drivers (NIGHT, BRIGHT, PAPER) and a creative fleet (phosphor,
redwatch, fjord, abyss, dusk, outrun, solar, mono) — one toggle in the footer:

![Cycling the theme fleet](assets/themes-cycle.gif)

## CHAT — your agent, from anywhere

A conversation with the agent on your always-on machine, sealed read-only by the runner (see
[`POCKET.md`](POCKET.md)). Replies stream; tool steps fold into one row, with refusals marked; the status
pill carries the model, context and plan limits. Every sample pack ships a scripted conversation
(`hn pocket replay`), so the tab works without an agent:

<img src="assets/pocket-chat.gif" alt="The CHAT tab on a phone" width="360">

![The CHAT tab on a desktop, status card open](assets/pocket-desktop.png)

## On your phone

**Mobile-first below 600px** — rebuilt for a one-column glance surface, not a shrunken desktop:

- Dashboards render in **reading order** (custom Dashboard-Studio layouts yield to reading order on a phone)
- Tables **swipe** at natural column widths — never truncate
- Charts and viz keep an **honest height** — no collapsing to slivers
- Chrome compresses to essentials

**To unlock it**: serve the console ([`WEB-CONSOLE.md`](WEB-CONSOLE.md)) → browse from your phone →
**install as a PWA**. Native satellites connect via **⚙ Settings → Connection**.

<p>
<img src="assets/phone-core.png" alt="Finance Core on a phone" width="330">
&nbsp;&nbsp;
<img src="assets/phone-tickets.png" alt="An execution ticket on a phone" width="330">
</p>

_Left: the Finance Core board. Right: a (fictional) execution ticket in the full-width phone reader
(VAULT is a master-detail flow below 600px — the tree is the page, a doc opens with a ◀ back control)._


### ⚙ Settings — one home for the console's configuration

![Touring the Settings modal](assets/settings-tour.gif)

The settings modal: grouped tabs for the console (General · Connection · Weight
packs · Producers & surfaces) and a **Personal** group rendering the active `harness.yaml` user
overlay — this persona's fictional one, here. Connection writes are native-console-only; the
served browser renders the panel read-only.

<img src="assets/settings-personal.png" alt="Personal settings from the user overlay" width="720">

---

*Every asset on this page was produced by the repo's own tooling against sample data. The recipes are
in `bus-app/scripts/docs-media.json`, one entry per image, and `node bus-app/scripts/docs-media.mjs
"<demo URL>"` records them all from a running `hn console demo` (GIFs through `console-tour.mjs`,
stills through `console-shot.mjs`, converted with ffmpeg and gifsicle). If you change the console, you
can re-record the docs.*
