// Dashboard views: widgets tagged with a view are shown one view at a time behind a toggle.

import { describe, expect, it } from "vitest";

import { dashboardViews, inView } from "./Dash";
import type { Dashboard, Widget } from "./types";

const w = (id: string, view?: string): Widget => ({
  id, title: id, kind: "stat", source: { type: "bus" }, refresh: "manual", span: 1, symbols: [], view,
});
const dash = (...widgets: Widget[]): Dashboard => ({ lane: "x", title: "X", widgets });

describe("dashboard views", () => {
  const two = dash(w("tiles", "All names"), w("board", "Defensive"), w("note"));

  it("lists the named views in first-appearance order", () => {
    expect(dashboardViews(two)).toEqual(["All names", "Defensive"]);
  });

  it("has no toggle with fewer than two views", () => {
    expect(dashboardViews(dash(w("a"), w("b")))).toEqual([]);
    expect(dashboardViews(dash(w("a", "Only"), w("b")))).toEqual([]);
  });

  it("shows a view's widgets plus the ones that name none", () => {
    expect(inView(two, "Defensive").widgets.map((x) => x.id)).toEqual(["board", "note"]);
    expect(inView(two, "All names").widgets.map((x) => x.id)).toEqual(["tiles", "note"]);
  });

  it("falls back to the first view for none or an unknown one, and leaves a plain dashboard whole", () => {
    expect(inView(two, null).widgets.map((x) => x.id)).toEqual(["tiles", "note"]);
    expect(inView(two, "Gone").widgets.map((x) => x.id)).toEqual(["tiles", "note"]);
    const plain = dash(w("a"), w("b"));
    expect(inView(plain, "All names")).toBe(plain);
  });
});
