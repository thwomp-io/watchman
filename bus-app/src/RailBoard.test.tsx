import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import RailBoard, { tilesFor, type GlobalPayload } from "./RailBoard";
import type { GlobalQuote } from "./generated/contracts";

const q = (symbol: string, name: string, pct: number, over: Partial<GlobalQuote> = {}): GlobalQuote => ({
  symbol, name, price: 100, change: 1, change_pct: pct, contract: null, contract_month: null, live: true,
  market_state: "", market_time: null, roll_day: false, rolled_from: null, session_date: null,
  session_label: "live", session_note: "", source: "", ...over,
});
const data: GlobalPayload = {
  rails: {
    futures: [q("ES=F", "S&P 500 fut · Dec 26", -0.3, { contract: "ESZ26.CME" }), q("^VIX", "VIX (spot)", 17.4), q("^TNX", "US 10-yr yield", -1.1)],
    asia: [q("^KS11", "KOSPI", 0.9), q("^TWII", "Taiwan TAIEX", -4.2), q("^AXJO", "ASX 200", -0.1, { live: false, session_label: "Mon 12-07 close" })],
    fx: [q("EURUSD=X", "EUR/USD", -0.05), q("BTC-USD", "Bitcoin", 1.3)],
  },
  crypto: [{ symbol: "BTC/USD", name: "Bitcoin", price: 47000, change_24h_pct: 8.2, change_7d_pct: -21 }],
};

describe("RailBoard", () => {
  it("keeps only dated contracts in the futures section", () => {
    expect(tilesFor("futures", data).map((t) => t.key)).toEqual(["ES=F"]);
    expect(tilesFor("futures", data)[0]).toMatchObject({ name: "S&P 500 fut", detail: "Dec 26" });
  });

  it("sorts a section from the weakest to the strongest", () => {
    expect(tilesFor("asia", data).map((t) => t.name)).toEqual(["Taiwan TAIEX", "ASX 200", "KOSPI"]);
  });

  it("maps crypto rows onto the same tile with the week as the second line, and keeps bitcoin out of FX", () => {
    expect(tilesFor("crypto", data)[0]).toMatchObject({ pct: 8.2, sub: "7d −21.0%" });
    expect(tilesFor("fx", data).map((t) => t.key)).toEqual(["EURUSD=X"]);
  });

  it("hatches a venue that is not trading and names the session its number is from", () => {
    const { container } = render(<RailBoard data={data} sections={["asia"]} />);
    const closed = container.querySelector('[data-symbol="^AXJO"]')!;
    expect(closed.className).toContain("closed");
    expect(closed.textContent).toContain("Mon 12-07 close");
    expect(container.querySelector('[data-symbol="^TWII"]')!.className).toContain("strong");  // 4.2% of a 4% scale
    expect(container.querySelector('[data-symbol="^KS11"]')!.className).not.toContain("closed");
  });

  it("shows the named sections in order, skips an empty one, and has a compact form", () => {
    const { container } = render(<RailBoard data={data} sections={["fx", "oil", "crypto"]} compact />);
    expect([...container.querySelectorAll(".rail-group")].map((g) => g.getAttribute("data-section"))).toEqual(["fx", "crypto"]);
    expect(container.querySelector(".rail-board")!.className).toContain("compact");
    expect(render(<RailBoard data={{}} sections={["oil"]} />).container.textContent).toContain("No rows");
  });
});
