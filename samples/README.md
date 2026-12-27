# Sample packs

A **pack** is one persona as plain files: holdings, a job search, trips, preferences and thresholds.
The engine and the console read whichever pack is loaded, so swapping packs re-renders everything.

The four here are **fiction**. They exist so a fresh clone runs with no setup and no keys, and so every
feature has something to show. Your own data lives outside this repository.

## The personas

Each one covers every lane, so loading it swaps the whole console.

| Persona | Finance | Career | Travel |
|---|---|---|---|
| `demo-investor` *(default)* | An established household of about $1M: index funds and a few single-stock convictions | A passive watch on senior roles | A premium trip pipeline from Minneapolis |
| `demo-growth` | An early-career engineer's growth-tilted book of about $250k | An active platform and SRE search | A budget pipeline from Denver |
| `college-grad` | A first brokerage account | An entry-level search | Couch-surfing trips from Austin |
| `early-retiree` | A large dividend and index book in drawdown | An optional watch | A leisurely pipeline from Scottsdale |

```sh
hn console demo                                            # the whole console; switch personas in the header
hn finance networth   --pack samples/packs/demo-investor
hn finance defensive    --pack samples/packs/early-retiree   # the defensive view, scored on sample closes
hn career  shortlist  --pack samples/packs/demo-growth
hn travel  trips      --pack samples/packs/demo-investor
```

## What a pack holds

```
samples/packs/<persona>/
  pack.yaml             name, title, the lanes it provides, whether it is the default
  config/harness.yaml   the persona's settings: display names, home city, a comp anchor, a defensive roster
  finance/              portfolio.yaml, projection-params.yaml, plans, market takes
    quotes.json         last prices, so quotes and net worth work with no market-data key
    bars.json           about a year of daily closes per symbol, for charts and anything scored on history
  career/               watchlist.yml, applications, company notes, pay ladders
  travel/               weights.yaml, trips, visits, an almanac
  ops/                  a backlog for the beads board
  bus/inbox.json        the events its Inbox opens with
  pocket/replay.json    the scripted conversation its CHAT tab plays
  dashboards/           its console, one JSON file per tab
```

A pack needs a directory only for the lanes it covers. The bundled ones cover all of them, because a
lane a pack omits would fall back to a real corpus on the machine, and the demo must never do that.

## The pack's moment

- Each bundled pack states the moment its made-up data describes: `as_of` in `pack.yaml`, an ISO
  instant with an offset (`2026-08-24T12:30:00-04:00`).
- Loading the pack pins the clock to that moment (`--pack`, `WEIGHTS_PACK`, or the console's persona
  switch). Every verb and the console read "today" as that day: open orders have not expired, the next
  trip is still ahead, "days until" does not drift, and a screenshot taken next year matches one taken
  today. The console's header says `SAMPLE DATA · AS OF …` in place of the time.
- A pinned clock asks no live source for what only the present can answer. Upcoming print dates are
  estimated from the pack's own scored prints, and conditions come from `travel/weather.json`.
- All four packs share one moment (a test checks it), so a persona switch never jumps the date.
- Your own pack may state `as_of` too. A pack without one runs on the real clock.
- To move the moment: change `as_of`, re-run the generators below, and re-date what was written by hand
  (the conditions report, the Inbox wording, the plans). `HARNESS_NOW` pins the clock for one command.

## The sample market data

- Both files are generated: `scripts/gen_demo_quotes.py` writes the quotes, and
  `python3 scripts/gen_sample_bars.py` rebuilds the closes deterministically (`--check` verifies the
  committed files, and a test runs it).
- The closes carry no dates. With no market-data key, the engine lays them on the weekdays ending today,
  so the history always ends now and its last close is the pack's quote.
- The year contains three kinds of bad day (a chip index, long bonds and a software index each falling
  hard), which is what the Projections tab's Defensive view scores a roster against.

## The sample dividends

- `finance/corporate-actions.json` in each pack holds a few made-up dividends in the market-data
  provider's own shape, dated around the pack's `as_of`. `hn finance dividends` reads it offline.

## The sample destinations

- `travel/destinations/` in each pack is generated: `python3 scripts/gen_sample_destinations.py` writes a
  page, fare and lodging reports with their JSON sidecars, and a food bank for the destinations the
  pack's travel weights name (`--check` verifies the committed files, and a test runs it).
- The places are real. Every fare, hotel, restaurant and rating is made up, and hotels say `(sample)`.
- Report dates are relative to the pack's `as_of` date: travel windows on the weekends about eight and
  thirteen weeks out, researched a few days before. `--check` fails when `as_of` moves without a regen.
- One destination per pack is left as a page with no research, which is what an unresearched place
  looks like on the Destinations tab.

## The sample fundamentals

- `house/` in demo-investor is generated: `python3 scripts/gen_sample_house.py` (`--check` verifies it) writes
  an invented town, its values, sales and listings, for the House tab, and a drawing for each home's photo.
- `finance/fundamentals.json` in each pack is generated: `python3 scripts/gen_sample_fundamentals.py`
  (`--check` verifies the committed files, and a test runs it). It holds made-up reported figures for
  the companies on that pack's own Compare tab, in the shape of the public filings data: three quarters
  and a fiscal year for 2025, two quarters of 2026 and a balance sheet dated 2026-06-30.
- A pack with this file reads valuation multiples from it and makes no request to the filings host. The
  Compare table's first note says the figures are sample data.
- A fund on a Compare tab files no reports and has no entry (its multiples read `—`). A new company on
  a pack's Compare tab needs a row in the script's `FILERS` table; the script stops and says so.

## The sample holding decisions

- `finance/holdings-decisions.yaml` in each pack is written by hand: what the persona decided about each
  holding, in made-up words, with planned moves and dates to check. The Holdings tab reads it.
- Its dates sit around the pack's `as_of`; a check whose date has passed drops off the tab. Every symbol in
  it is one the pack's `portfolio.yaml` holds, and a test says so.

## The sample conditions

- `travel/weather.json` in each pack is generated: `python3 scripts/gen_sample_weather.py` (`--check`
  verifies the committed files, and a test runs it). It holds one place and four made-up days with no
  dates, laid on the calendar from today, plus the hours of the first day.
- The four days are the ones the pack's written conditions report describes, and each pack's
  `conditions.thresholds` are set so the engine raises the flags that report lists (a test checks it).
- A pack with this file reads weather and air quality from it and makes no forecast request.

## The sample events

- `travel/events.json` in each pack is generated: `python3 scripts/gen_sample_events.py` (`--check`
  verifies the committed files, and a test runs it). It holds made-up events in the pack's home city,
  each placed a number of days after today, so the Calendar tab's list stays upcoming.
- A pack with this file reads what is on from it and needs no ticketing key.

## The sample global read

- `finance/global.json` in each pack is generated: `python3 scripts/gen_sample_global.py` (`--check`
  verifies the committed files, and a test runs it). It holds a made-up answer for each source
  `hn finance global` asks: quotes by section, the exchange-calendar rows, the Treasury curve, the
  priced Fed path and the crypto rows.
- It is written for the packs' moment (a Monday at 12:30 New York time: New York open, Asia and Europe
  closed for the day), so its contract months, session labels and times belong to that moment. The
  script stops if a pack's `as_of` has moved; its tables are rewritten by hand for a new moment.
- A pack with this file answers the global read from it and requests nothing. The Global tab draws it.

## Your own pack

Point the engine at a directory of the same shape with `--pack`, `WEIGHTS_PACK`, or the console's
**⚙ Settings → Weight packs**. `hn init <dir>` scaffolds one, and the
[`corpus-operator` skill](../skills/corpus-operator/SKILL.md) teaches an agent to build and maintain it
with you from conversation.
