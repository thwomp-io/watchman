import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { FilterChips } from "./FilterChips";

function Harness() {
  const [value, setValue] = useState<string | null>(null);
  return (
    <div>
      <FilterChips
        chipClass="demo" all={{ label: "all", count: 5, className: "rarity-all" }} value={value} onChange={setValue}
        options={[{ key: "epic", count: 3, className: "rarity-epic", title: "three of them" }, { key: "rare", label: "Rare ones" }]}
      />
      <output>{value ?? "none"}</output>
    </div>
  );
}

describe("FilterChips", () => {
  it("starts on all, selects an option, and returns to all when the active option is clicked", () => {
    render(<Harness />);
    const all = screen.getByRole("button", { name: /^all/ });
    const epic = screen.getByRole("button", { name: /epic/ });
    expect(all).toHaveAttribute("aria-pressed", "true");
    expect(all).toHaveClass("projection-chip", "demo", "rarity-all", "active");
    expect(all).toHaveTextContent("all 5");
    expect(epic).toHaveTextContent("epic 3");
    expect(epic).toHaveAttribute("title", "three of them");
    fireEvent.click(epic);
    expect(screen.getByRole("status")).toHaveTextContent("epic");
    expect(epic).toHaveClass("active");
    expect(all).toHaveAttribute("aria-pressed", "false");
    fireEvent.click(epic);
    expect(screen.getByRole("status")).toHaveTextContent("none");
  });

  it("shows a label in place of the key, and no count when none is given", () => {
    render(<Harness />);
    const rare = screen.getByRole("button", { name: "Rare ones" });
    expect(rare.querySelector("b")).toBeNull();
    fireEvent.click(rare);
    expect(screen.getByRole("status")).toHaveTextContent("rare");
    fireEvent.click(screen.getByRole("button", { name: /^all/ }));
    expect(screen.getByRole("status")).toHaveTextContent("none");
  });
});
