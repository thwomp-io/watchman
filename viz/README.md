# viz — the static diagram renderer

A small Node project that turns JSON into SVG with D3. The Python engine shells out to it
(`src/harness/viz.py`) and reads the file back; Python never imports JavaScript, and the JavaScript
dependencies stay out of the Python toolchain.

## Set up

```sh
cd viz && npm install        # d3 and jsdom; needs Node on PATH
```

The Python bridge says so plainly when Node or the renderer is missing.

## How it works

```
node render.js <type> <data.json> <out.svg>
```

- It builds the SVG with D3 against a jsdom document and writes a standalone file: version-controlled,
  diffable, no script inside.
- You rarely call it by hand. `hn <lane> viz` and the `make_diagram` MCP tool prepare the data and write
  the result beside the document that uses it.
- Each type here has an interactive twin in the web console (`bus-app/src/`), drawn from the same JSON.
  This renderer is the one for documents and docs.

## Diagram types

Twenty, registered in the `RENDERERS` map at the top of `render.js`. A few:

| Type | What it draws |
|---|---|
| `timeline` | A date window as a day grid: weekend shading, event chips per day by lane, a legend |
| `schedule` | A day planner: day columns against a time axis, availability bands from the data, items at their times, an optional markers rail above the grid |
| `schedule-bank` | `schedule` plus an options panel below the grid, grouped and colored by lane. Both share one grid painter, so they cannot drift |
| `radial` | A drive-time map: home at the center, rings spaced by the square root of travel time, options by bearing |
| `compare` | A radar chart: candidates as overlaid polygons across qualitative axes |

### Add a type

1. Write `function renderMyType(root, d) { … }`. Append one `<svg>` to `root`, and reuse `parseDay`,
   `isWeekend`, `truncate` and `fmtClock`.
2. Register it in `RENDERERS`.
3. Add the name to `KNOWN_TYPES` in `src/harness/viz.py`.
4. Rasterize the output and look at it (`rsvg-convert -w 1600 out.svg -o out.png`). Counting elements is
   not enough: a date-range off-by-one once shifted every day by one, and only the picture showed it.

## Two traps

- `parseDay` uses local noon so a time zone cannot roll the date. `d3.timeDay.range` rounds its start
  up to the next midnight, so floor it first (`d3.timeDay.floor`) or day zero disappears.
- `render()` runs at the top of the file, before any `const` helper below it exists. Shared helpers
  are hoisted `function` declarations, not `const` arrows.
