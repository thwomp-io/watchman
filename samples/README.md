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

## The sample market data

- Both files are generated: `scripts/gen_demo_quotes.py` writes the quotes, and
  `python3 scripts/gen_sample_bars.py` rebuilds the closes deterministically (`--check` verifies the
  committed files, and a test runs it).
- The closes carry no dates. With no market-data key, the engine lays them on the weekdays ending today,
  so the history always ends now and its last close is the pack's quote.
- The year contains three kinds of bad day (a chip index, long bonds and a software index each falling
  hard), which is what the Projections tab's Defensive view scores a roster against.

## The sample destinations

- `travel/destinations/` in each pack is generated: `python3 scripts/gen_sample_destinations.py --today
  YYYY-MM-DD` writes a page, fare and lodging reports with their JSON sidecars, and a food bank for the
  destinations the pack's travel weights name (`--check` verifies the committed files, and a test runs it).
- The places are real. Every fare, hotel, restaurant and rating is made up, and hotels say `(sample)`.
- Report dates are relative to `--today`, which the run records in `destinations/_generated.json`.
  Re-run it before a release, so the demo's travel windows are upcoming and its snapshots read as recent.
- One destination per pack is left as a page with no research, which is what an unresearched place
  looks like on the Destinations tab.

## Your own pack

Point the engine at a directory of the same shape with `--pack`, `WEIGHTS_PACK`, or the console's
**⚙ Settings → Weight packs**. `hn init <dir>` scaffolds one, and the
[`corpus-operator` skill](../skills/corpus-operator/SKILL.md) teaches an agent to build and maintain it
with you from conversation.
