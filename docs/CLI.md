# The engine CLI — lanes, packs and keys from the shell

The served web console is the first-class way to use Watchman (README → *Run it*). This page is for
running the engine directly: development, scripting, a headless box, or building the console from source.

## Run any lane against a bundled sample persona

No personal data required: the repo ships **fictional sample personas** so a fresh clone runs
immediately.

```bash
uv sync                                      # Python env + deps
cp .env.example .env                         # optional — every API key is independently optional

# a fictional ~$1M household:
uv run hn finance networth --pack samples/packs/demo-investor
uv run hn finance positions --pack samples/packs/demo-investor
uv run hn career openings   --pack samples/packs/demo-growth   # an early-career job hunter

# or set it once for the session:
export WEIGHTS_PACK=samples/packs/demo-investor
uv run hn finance networth
```

On Windows (PowerShell), the env-var syntax is the only difference:

```powershell
uv sync
uv run hn finance networth --pack samples/packs/demo-investor
# or for the session:
$env:WEIGHTS_PACK = "samples/packs/demo-investor"
uv run hn finance networth
```

## Keys — each independently optional

Many senses are **keyless** (weather, air quality, earthquakes, geocoding; finance
**fundamentals** via SEC EDGAR) and need no setup. Lanes that call keyed providers (SerpAPI
flights/hotels/restaurant ratings + reviews, Alpaca market data, Ticketmaster events) only
activate when you add their key to `.env`.

### `HARNESS_SEC_CONTACT` — required for the filing reader

Verbs that fetch documents from the EDGAR **Archives** (`www.sec.gov`) — `hn finance filing` and
the fund N-PORT path — must send a contact address in the User-Agent per SEC fair-access policy.
Set it in `.env`:

```
HARNESS_SEC_CONTACT=you@example.com
```

- Unset, these verbs **fail loud** with instructions — there is no anonymous-UA fallback.
- Discovery calls (`fundamentals`, the submissions JSON) stay on the open `data.sec.gov` host and
  need no contact.

## When a command fails

Every failure is a short report on stderr, and stdout stays empty:

```
error: nasdaq: HTTP 403 for ABC
hint: Usually temporary. Try again in a minute.
```

| Exit | Meaning |
|---|---|
| 1 | A failure the command understood: a source that didn't answer, a missing key, bad input |
| 2 | The command was called wrong: an unknown flag or a malformed argument |
| 70 | A bug. One line names the exception; `HARNESS_DEBUG=1` shows the traceback |

A program driving the CLI can set `HARNESS_ERROR_FORMAT=json` to get the same report as one JSON line:
`{"error": {"kind": "source", "message": "…", "hint": "…"}}`. `kind` is `source` (something outside didn't
answer), `internal` (a bug) or `error`. The web console does this for every widget, which is where its error
state's sentence, hint and Details come from.

## The verbs worth knowing

`hn --help` lists the lanes and `hn <lane> --help` every verb. Almost all of them take `--json`, which is
the contract the console's widgets read, and `--pack <dir>` to run against a sample persona.

### Finance

| Verb | What it gives you | Needs |
|---|---|---|
| `networth` · `positions` · `daygl` | The book across accounts. After the bell, quoted holdings are valued at the official close; `daygl --after-hours` is the separate read of later prints | — |
| `projections` | Scenario bands per name for 6, 12, 24 and 36 months, from the registry you author (`finance/reference/projection-params.yaml`: forward EPS, a growth band, a multiple band, provenance). Horizons past a year are marked `sketch`. An entry whose company has reported since it was written is marked overtaken. A lens, never a forecast | — |
| `holdings-view` | What you decided about each position, in your words, with its share of the money and the risk, planned moves and dates to check. Reads `finance/reference/holdings-decisions.yaml` | — |
| `risk` | Each holding's share of the account's money against its share of the past year's swings, and the account's beta | Alpaca keys, or a sample pack |
| `holdings` | The held book through the same registry: the modeled 12-month return at the live price and at your average cost | — |
| `defensive` | What each name on a defensive roster is, grouped by kind of business: earnings record, debt, dividend cover, its worst falls, today's multiple against its own range, and held weight against each sleeve's target. The company figures come from a records file you write from filings (`records`). The bad-day tests follow as a final check, adjustable with `--rule key=SYM:PCT`, `--sessions` and `--pass-line`. The Projections tab's Defensive view | market data, or a sample pack |
| `shorts SYM…` | FINRA short interest and daily short-sale volume: days to cover, the change between settlements, percent of shares outstanding, and when the next figure is published. `--groups` adds medians | — |
| `bank check` · `bank queue` | Which registry entries a company's own results have overtaken (an 8-K with item 2.02; a foreign filer's quarterly 6-K), oldest filing first | — |
| `bank propose` · `bank apply` | Checks a proposed registry entry from a research file, shows the field diff, and writes it: comments kept, the file re-read, restored on any failure | — |
| `scorecards` | The earnings reports you have graded, newest first (`finance/reference/print-scorecards.yaml`). The verb only reads | — |
| `gates` | Upcoming earnings dates for held names (confirmed where the calendar has them, estimates labeled `est`) and your macro events inside a horizon | — |
| `filing SYM` | A filing's content from SEC EDGAR. Default: the newest 8-K's press-release exhibit. `--list` shows the document inventory, `--accession` picks an older filing, `--doc` one document | `HARNESS_SEC_CONTACT` |
| `gauges SYM` | Options positioning: put/call ratios, 30-day implied and realized volatility and their spread. Thermometers, not signals; the output names its own limits | Alpaca keys |
| `moves SYM… --from DATE` · `crashdays SYM` | Event studies: each name's move per session after a shock, with cumulative and group means; and every day at or below a threshold with the returns that followed | Alpaca keys |
| `session SYM…` | One session's intraday shape: high and low with their times, the last 15 and 30 minutes, volume into the close, the closing auction | Alpaca keys |
| `bars SYM` | Daily bars and support levels. `--days` counts calendar days; `--sessions` counts trading days | Alpaca keys, or a sample pack |
| `wire read URL` · `--match TEXT` | The body behind a wire headline. A PDF comes back page-numbered (needs poppler), and `--grep` cites matches by page | — |
| `log-fill SYM --qty N --price P` | One broker fill applied to your `portfolio.yaml` as a line edit that keeps your comments, parsed after writing and restored on failure. Sample packs are refused | — |

### Travel

| Verb | What it gives you | Needs |
|---|---|---|
| `upcoming` | One card per live trip and visit, soonest first; undated ideas are listed apart | — |
| `nudge` | Upcoming weekends scored against your destinations, with the reason assembled from the scored parts. `--lane` picks weekends, game weekends, long-lead blocks, horizon cards or family windows | keyless; `TICKETMASTER_KEY` adds live events |
| `calendar --from D --to D` | The reference almanac merged with live ticketed events, per day. `--variant big` is the one-month wall board | keyless; `TICKETMASTER_KEY` adds live events |
| `weather` · `pulse` | The forecast with feels-like, UV, gusts and daylight, alerts against your thresholds (`travel/weights.yaml`), and the best outdoor window of the day from your comfort bounds | — |
| `typical --city C --window A:B` | Typical conditions for dates past the forecast, from the same calendar days in the last ten years. Repeat either flag to compare places and windows. History, not a forecast | — |
| `destinations` · `destination [SLUG]` | Every destination in your corpus with what is on file, and one destination's dossier: fares by travel window, lodging by window, food banks, each price with its age | — |
| `fares` | Every researched route against every upcoming travel window, from the reports on file | — |
| `options [--trip SLUG]` | A trip's option bank (`options.json`): each candidate with its fare, stays and an all-in cost. `--check` lists the file's problems | — |
| `trip-conditions` | Forecast, air quality and daylight at each place an upcoming trip could be | — |
| `landscape` | The characteristics matrix with a row for every destination page | — |
| `seasonal` | Seasonal and free events from `reference/seasonal.json`; `--check` lists the file's problems | — |
| `food --near PLACE` | Places to eat from OpenStreetMap. `--yelp` adds review snippets and Yelp's own rating, kept apart from Google's | keyless; `SERPAPI_KEY` for `--yelp` |

### Career, house and the rest

| Verb | What it gives you |
|---|---|
| `hn career openings` · `shortlist` | Keyless job-board scans of your watchlist, ranked by fit with the likely level and expected pay |
| `hn career roles --board` | One row per company on your watchlist, its openings by kind of work, beside what its Staff level pays. The Openings tab |
| `hn career comp COMPANY` · `comp --all` | Pay by level from levels.fyi's free agent server: median, 10th to 90th percentile, and the average base, stock and bonus. About 40 large companies answer without an account; `hn career levels-login` signs in through the browser for the rest |
| `hn house refresh` · `view` · `sales` | A home search over an area you draw in `harness.yaml`: home values by zip, the mortgage rate and what a price costs against your own balances, anywhere in the United States. Recorded sales need a module for the county (`src/harness/house/sources/`; King County, Washington ships). `refresh` is the only one that downloads |
| `hn house add-listings FILE` | The homes in a saved listing alert (Redfin's format), added to your listings history with every price since |
| `hn beads board` | A read-only board over a [beads](https://github.com/gastownhall/beads) tracker ([`BEADS.md`](BEADS.md)) |
| `hn calibration add` · `due` · `resolve` · `score` | Predictions logged with a probability and a test before the outcome is known, then scored |
| `hn backup snapshot` · `nightly` · `status` | Encrypted offsite copies: repositories, SQLite databases and directories, sealed with `age` before they reach a synced folder; a nightly holds what changed since the snapshot |
| `hn probe run` · `report` | Availability and latency of the HTTP services your install runs |
| `hn bus …` | The event bus: publish, list, acknowledge, serve; `watchmen` reports scheduled-job health ([`BUS.md`](BUS.md)) |
| `hn pocket …` | The CHAT runner ([`POCKET.md`](POCKET.md)) |
| `hn console demo` | The whole console on the sample personas, sealed |

## Your own corpus + the user overlay

- **`hn init <dir>`** scaffolds a corpus (dirs + template weights, non-destructive); point the
  engine at it with `TRACKER_PATH`.
- **`hn config show`** prints the resolved **user overlay** (`config/harness.yaml` — per-lane
  `global_settings`: display names, fund identity, home city/airports). Precedence: an active
  pack's copy > your corpus-resident file > the packaged neutral template. The overlay renders
  read-only in **⚙ Settings → Personal**; the file is the interface.

## The desktop app from source

The app is a shell over the served console: it starts `hn bus serve --console` from the engine and shows
that page. Working on the console itself needs only the web build (`npm run build`, then
`hn console demo` or `hn bus serve --console --ui bus-app/dist`).

```bash
cd bus-app && npm install
npm run tauri dev          # needs Rust (rustup) + platform build tools
```

**Linux** needs the Tauri v2 system libraries before `npm run tauri dev`/`build`
(Debian/Ubuntu: `libwebkit2gtk-4.1-dev libgtk-3-dev librsvg2-dev libayatana-appindicator3-dev
libsoup-3.0-dev patchelf`; the tray icon wants an appindicator extension on GNOME).
