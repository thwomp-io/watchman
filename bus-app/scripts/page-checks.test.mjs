import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { layoutFindings, viewportSize, watchErrors } from "./page-checks.mjs";

describe("page-checks", () => {
  it("collects page errors and console errors, and ignores other console output", () => {
    const handlers = {};
    const page = { on: (name, fn) => { handlers[name] = fn; } };
    const errors = watchErrors(page);
    handlers.pageerror({ message: "boom" });
    handlers.console({ type: () => "log", text: () => "fine" });
    handlers.console({ type: () => "error", text: () => "refused by policy" });
    expect(errors).toEqual(["boom", "refused by policy"]);
  });

  it("names a size or parses WxH", () => {
    const sizes = { phone: { width: 390, height: 844 } };
    expect(viewportSize("phone", sizes)).toEqual({ width: 390, height: 844 });
    expect(viewportSize("1280x800", sizes)).toEqual({ width: 1280, height: 800 });
  });

  it("writes layout findings as sentences and stays quiet when there are none", () => {
    expect(layoutFindings({})).toEqual([]);
    expect(layoutFindings({ overflow: 12, overlaps: 2, what: "cards" })).toEqual([
      "page overflows horizontally by 12px", "2 pairs of cards overlap",
    ]);
  });

  // The file is copied, not imported, into sibling projects that publish on their own. Where such
  // a checkout sits beside this one, the copies must match; elsewhere there is nothing to compare.
  it("matches each sibling project's copy", () => {
    const here = readFileSync(join(process.cwd(), "scripts/page-checks.mjs"), "utf8");
    const copies = process.env.PAGE_CHECKS_COPIES ?? join(process.cwd(), "../../debuff/scripts/page-checks.mjs");
    for (const sibling of copies.split(":")) {
      if (existsSync(sibling)) expect(readFileSync(sibling, "utf8"), sibling).toBe(here);
    }
  });
});
