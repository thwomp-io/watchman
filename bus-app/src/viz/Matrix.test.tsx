// The characteristics matrix: a scored row's cells, an unscored row listed dimmed, the reach column's
// nonstop badge and fare. All data is made up.

import { render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import Matrix from "./Matrix";

vi.mock("../nav", () => ({ useNav: () => ({ navigate: vi.fn() }) }));

describe("Matrix", () => {
  it("lists an unscored row and shows the nonstop flag and fare in reach", () => {
    const { container } = render(<Matrix data={{
      axes: ["Food", "Beach"], max: 5, reachLabel: "Reach",
      rows: [
        { label: "Sampleton", group: "Coast", values: [4, 5], reach: "short hop", direct: true, fare: "from $252 · HOM · Apr 10" },
        { label: "Plainville", group: "Inland", values: null, unscored: true, reach: "PLN" },
      ],
    }} />);
    expect(screen.getByText("nonstop")).toBeInTheDocument();
    expect(screen.getByText("from $252 · HOM · Apr 10")).toBeInTheDocument();
    expect(screen.getByText("unscored")).toBeInTheDocument();
    expect(container.querySelectorAll("tr.unscored")).toHaveLength(1);
  });
});
