// The console has one clock (src/clock.ts): the server pins it under a sample pack. A component that
// reads the browser's clock directly would show the real day over a sample persona, so none may.
import { readdirSync, readFileSync, statSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { expect, it } from "vitest";

const src = join(dirname(fileURLToPath(import.meta.url)), "..", "src");
const walk = (dir) =>
  readdirSync(dir).flatMap((name) => {
    const path = join(dir, name);
    return statSync(path).isDirectory() ? walk(path) : [path];
  });

it("no source file outside clock.ts calls `new Date()` or `Date.now()`", () => {
  const offenders = walk(src)
    .filter((f) => /\.tsx?$/.test(f) && !/\.test\.tsx?$/.test(f) && !f.endsWith("clock.ts"))
    .filter((f) => /new Date\(\)|Date\.now\(\)/.test(readFileSync(f, "utf8")));
  expect(offenders).toEqual([]);
});
