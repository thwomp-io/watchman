# bus-app — the Watchman console and its desktop shell

Two things live here:

| | Where | What it is |
|---|---|---|
| **The web console** | `src/` | React, Vite and TypeScript. The dashboards, Inbox, VIZ, VAULT and CHAT. The engine serves the built page (`hn bus serve --console --ui dist`), and every device opens the same one |
| **The desktop shell** | `src-tauri/` | A thin Tauri v2 wrapper. It starts a loopback server, shows that console in a window, and adds what a browser cannot: a tray inbox, native notifications, launch at login and self-update |

No model runs anywhere in either. How the console talks to the engine:
[`../ARCHITECTURE.md`](../ARCHITECTURE.md) → *The console*. Serving it, tokens and phones:
[`../docs/WEB-CONSOLE.md`](../docs/WEB-CONSOLE.md).

## Work on the console

```bash
npm install
npm run build         # typecheck, then the production build into dist/
npm test              # vitest: components and models
npm run e2e           # Playwright against a sealed serve of the sample packs
```

Then look at it on fictional data, from the repository root:

```bash
uv run hn console demo
```

- `npm run gen:types` regenerates `src/generated/` from the engine's contract models. Both test suites
  fail when the two drift.
- `npm run shot -- <url> <out.png> --tab DASH --dash-group Finance --dash-lane Core` takes a headless
  screenshot of a served console. `scripts/console-tour.mjs` records the clips in the docs.
- A new widget kind is a branch in `src/Dash.tsx`, a component, its tests, and a packaged default
  dashboard that uses it. Ship sample-pack data with it so the demo and the end-to-end run can show it.

## Work on the desktop shell

```bash
npm run tauri dev     # needs Rust (rustup) and the platform's build tools
npm run tauri build   # the installable bundle under src-tauri/target/release/bundle/
```

What the shell does, and nothing more:

- **Server.** Starts `hn bus serve --console` on loopback from its bundled engine and stops it on exit,
  or opens a remote console instead (**⚙ Settings → Connection**).
- **Poller.** Every 30 seconds it reads the bus and posts a native notification for each unread event
  that lacks this device's marker, then records the marker. Delivery state lives in the bus, so a
  reinstall cannot replay old notifications.
- **Tray.** The unread count, the five newest unread events, Open, Refresh, Quit. Closing the window
  hides it; Quit exits.
- **Updates.** Release builds check the project's releases and verify the download's signature
  ([`../docs/UPDATER.md`](../docs/UPDATER.md)). Development builds never check.

On macOS a development build posts notifications under the launching terminal's identity. Judge
notification behavior from an installed bundle, which asks for its own permission as "Watchman". Set its
notification style to **Alerts** if you want them to stay on screen until dismissed.

## Configuration

`~/.config/harness/bus-app.json` (the directory follows `HARNESS_CONFIG_DIR`). The console's **⚙ Settings**
writes it; hand-editing is the fallback.

```json
{
  "producers": [
    { "id": "finance.pulse", "label": "Finance pulse", "cmd": "uv",
      "args": ["run", "hn", "finance", "pulse", "--notify", "--json"], "cwd": "." }
  ],
  "active_pack": null,
  "bus_url": null,
  "bus_token": null
}
```

- `producers` are the read-only commands **Run producers** re-runs. Adding one is a config edit.
- `active_pack` is the sample persona on show; `null` means your own corpus.
- `bus_url` and `bus_token` point the app at a served console on another machine. The remote-mode
  details are in [`../docs/BUS.md`](../docs/BUS.md) → *The watchman in remote mode*.
