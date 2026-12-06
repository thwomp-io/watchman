# Contributing

Thanks for looking. Watchman is a personal project developed in the open. The design is opinionated;
[`ARCHITECTURE.md`](ARCHITECTURE.md) states the three rules it holds to. Issues, ideas and focused pull
requests are welcome.

## Ground rules (the ones that matter)

- **Never commit real personal data.** Only the bundled **fictional** sample personas
  (`samples/packs/`) ship in the repo. Real corpora live outside it (config-pointed). A PR that adds real
  holdings, locations, or identities won't be merged.
- **Read-only by default.** Don't add execution (trading, booking, account writes) to a lane. A verb that
  changes state is separate, gated, and never runs by itself.
- **Keep the core deterministic.** No model call belongs in a dashboard's render loop or an alert path. An
  agent is a separate consumer of the same commands.
- **Outbound requests identify the tool, never a person.** A tool-only `User-Agent`, no name or email.
- **Numbers come from structured files.** Read figures from YAML and JSON, never by parsing prose.
- **A feature ships with sample data.** If it reads something new, the sample packs gain a fictional
  version of it in the same change, so `hn console demo` and the end-to-end tests can show the feature
  with no keys ([`samples/README.md`](samples/README.md)).

## Dev setup

```bash
uv sync                          # Python env + deps
cd viz && npm install && cd ..   # the D3 SVG renderer (needs Node)
cd bus-app && npm install        # the console UI (the desktop app also needs Rust + platform build tools)
```

Run a lane against a bundled persona to sanity-check:

```bash
uv run hn finance networth --pack samples/packs/demo-investor
```

## Gates (green before a PR)

Python (from the repo root):

```bash
uv run ruff check .
uv run mypy
uv run pytest
```

The console (`bus-app/`):

```bash
npm run build      # typecheck, then the production build
npm test           # vitest
npm run e2e        # Playwright against a sealed serve of the sample packs
```

The desktop shell (`bus-app/src-tauri/`), if you touched it: `cargo clippy -- -D warnings` and `cargo test`.

Behavior changes need a test. Mirror the existing style — small, focused, and assert the behavior, not the
implementation. (A regression test should go red without the fix.)

## Extending it

- **A new lane** is a Typer command group and an MCP tool set over the shared core, registered in one
  line in `src/harness/cli.py`. [`ARCHITECTURE.md`](ARCHITECTURE.md) → *A lane* has the layers.
- **A new diagram type** is added by registering a renderer in `viz/render.js`'s `RENDERERS` map and adding
  its name to `KNOWN_TYPES` in `src/harness/viz.py`. Rasterize the SVG and look at it before shipping
  ([`viz/README.md`](viz/README.md)).
- **A new dashboard widget** is a kind branch in `bus-app/src/Dash.tsx`, a component with tests, and a
  packaged default dashboard that uses it ([`bus-app/README.md`](bus-app/README.md)).
- **A new pack** is a directory shaped like the bundled ones; a pack is a complete persona across the
  lanes it covers.

## Commit / PR style

Keep commits focused and messages descriptive (what changed and why). One logical change per PR where you
can. Don't bundle unrelated reformatting.
