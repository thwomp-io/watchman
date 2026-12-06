#!/usr/bin/env node
// Every capture the docs use, from one recipe file: `docs-media.json` lists each image (a still or a
// GIF) with the steps that produce it, and this script records them all from a running demo. A
// release's docs sweep is one command, and changing a capture is an edit to its recipe.
//
//   hn console demo --port 8799          # prints the URL with its token
//   node scripts/docs-media.mjs "<that URL>" [--only name,name] [--out ../docs/assets] [--keep DIR]
//
// GIFs are recorded with console-tour.mjs and converted with ffmpeg and gifsicle; stills are taken
// with console-shot.mjs. Every capture is in the bright theme, on sample data. `--keep DIR` saves a
// contact sheet per GIF there, for reviewing frames before the files are committed.

import { execFileSync, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, statSync } from "node:fs";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const arg = (flag, dflt) => {
  const i = process.argv.indexOf(flag);
  return i > -1 ? process.argv[i + 1] : dflt;
};
const url = process.argv[2];
if (!url || url.startsWith("--")) {
  console.error('usage: docs-media.mjs "<demo URL with ?token=>" [--only a,b] [--out DIR] [--keep DIR]');
  process.exit(2);
}
const only = (arg("--only", "") || "").split(",").filter(Boolean);
const outDir = resolve(arg("--out", join(here, "../../docs/assets")));
const keep = arg("--keep", "");
const recipes = JSON.parse(readFileSync(join(here, "docs-media.json"), "utf8"));
const work = mkdtempSync(join(tmpdir(), "docs-media-"));
mkdirSync(outDir, { recursive: true });
if (keep) mkdirSync(keep, { recursive: true });

const run = (cmd, args) => {
  const r = spawnSync(cmd, args, { encoding: "utf8" });
  if (r.status !== 0) throw new Error(`${cmd} exited ${r.status}: ${(r.stderr || r.stdout).trim().slice(-400)}`);
  return r.stdout;
};
const mb = (p) => `${(statSync(p).size / 1048576).toFixed(2)} MB`;
const common = ["--token-file", "/dev/null", "--theme", "bright"];

// The demo's persona is server state: a recipe that switches it leaves it switched for the next one.
// So the runner tracks the persona and puts it back (a throwaway screenshot does the switch).
const DEFAULT_PACK = "demo-investor";
let currentPack = null;
function setPack(name) {
  if (currentPack === name) return;
  run("node", [join(here, "console-shot.mjs"), url, join(work, "pack.png"), "--viewport-only", ...common,
    "--settle-ms", "1500", "--pack", name]);
  currentPack = name;
}

function gif(r) {
  const webm = join(work, `${r.name}.webm`);
  const tour = [join(here, "console-tour.mjs"), url, webm, "--viewport", r.viewport ?? "1440x900", ...common,
    "--steps", JSON.stringify(r.steps)];
  if (r.standalone) tour.push("--standalone");
  run("node", tour);
  const filter = `fps=${r.fps ?? 3},scale=${r.width ?? 960}:-1:flags=lanczos`;
  const palette = join(work, `${r.name}-palette.png`);
  const raw = join(work, `${r.name}-raw.gif`);
  const trim = ["-ss", String(r.trim ?? 0)];
  run("ffmpeg", ["-loglevel", "error", "-y", ...trim, "-i", webm, "-vf",
    `${filter},palettegen=max_colors=${r.colors ?? 96}:stats_mode=diff`, palette]);
  run("ffmpeg", ["-loglevel", "error", "-y", ...trim, "-i", webm, "-i", palette, "-lavfi",
    `${filter}[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=5:diff_mode=rectangle`, raw]);
  const out = join(outDir, `${r.name}.gif`);
  run("gifsicle", ["-O3", `--lossy=${r.lossy ?? 140}`, raw, "-o", out]);
  if (keep) {
    run("ffmpeg", ["-loglevel", "error", "-y", "-i", out, "-vf", `fps=1/${r.sheet ?? 4},scale=640:-1,tile=3x3`,
      "-frames:v", "1", join(keep, `${r.name}-sheet.png`)]);
  }
  return out;
}

function png(r) {
  const shot = join(work, `${r.name}.png`);
  run("node", [join(here, "console-shot.mjs"), url, shot, "--viewport", r.viewport ?? "1440x900",
    "--viewport-only", ...common, "--settle-ms", String(r.settle ?? 6000), "--strict",
    ...(r.pack ? ["--pack", r.pack] : []), ...(r.flags ?? [])]);
  const out = join(outDir, `${r.name}.png`);
  run("ffmpeg", ["-loglevel", "error", "-y", "-i", shot, "-vf", `scale=${r.width ?? 1440}:-1:flags=lanczos`, out]);
  if (keep) execFileSync("cp", [out, join(keep, `${r.name}.png`)]);
  return out;
}

let failed = 0;
for (const r of recipes) {
  if (only.length && !only.includes(r.name)) continue;
  try {
    setPack(r.pack ?? DEFAULT_PACK);
    const out = r.kind === "gif" ? gif(r) : png(r);
    if (r.kind === "gif" && r.steps.some((s) => s.startsWith("pack:"))) currentPack = null;
    console.log(`✓ ${r.name}.${r.kind}  ${mb(out)}`);
  } catch (e) {
    failed += 1;
    console.error(`✗ ${r.name}: ${e.message}`);
  }
}
rmSync(work, { recursive: true, force: true });
if (existsSync(outDir) && failed) process.exit(1);
