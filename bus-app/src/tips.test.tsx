import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useTipCard } from "./tips";

function Tiles({ onAct }: { onAct: (key: string) => void }) {
  const tip = useTipCard(300, 200);
  return (
    <div>
      {["a", "b"].map((k) => (
        <button key={k} type="button" {...tip.bind(k, () => onAct(k))}>tile {k}</button>
      ))}
      <output>{tip.hover ? `card ${tip.hover.key}` : "no card"}</output>
    </div>
  );
}

const pointer = (coarse: boolean) =>
  vi.stubGlobal("matchMedia", (q: string) => ({ matches: coarse && q.includes("coarse") }));

describe("useTipCard", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("fine pointer: hover and focus show the card, click acts at once, leaving hides it", () => {
    pointer(false);
    const onAct = vi.fn();
    render(<Tiles onAct={onAct} />);
    fireEvent.mouseEnter(screen.getByText("tile a"));
    expect(screen.getByRole("status")).toHaveTextContent("card a");
    fireEvent.mouseLeave(screen.getByText("tile a"));
    expect(screen.getByRole("status")).toHaveTextContent("no card");
    fireEvent.focus(screen.getByText("tile b"));
    expect(screen.getByRole("status")).toHaveTextContent("card b");
    fireEvent.click(screen.getByText("tile b"));
    expect(onAct).toHaveBeenCalledWith("b");
  });

  it("touch: the first tap shows the card, the second on the same tile acts", () => {
    pointer(true);
    const onAct = vi.fn();
    render(<Tiles onAct={onAct} />);
    fireEvent.click(screen.getByText("tile a"));
    expect(screen.getByRole("status")).toHaveTextContent("card a");
    expect(onAct).not.toHaveBeenCalled();
    fireEvent.click(screen.getByText("tile a"));
    expect(onAct).toHaveBeenCalledWith("a");
  });

  it("touch: tapping another tile moves the card instead of acting, and blur disarms", () => {
    pointer(true);
    const onAct = vi.fn();
    render(<Tiles onAct={onAct} />);
    fireEvent.click(screen.getByText("tile a"));
    fireEvent.click(screen.getByText("tile b"));
    expect(screen.getByRole("status")).toHaveTextContent("card b");
    expect(onAct).not.toHaveBeenCalled();
    fireEvent.blur(screen.getByText("tile b"));
    expect(screen.getByRole("status")).toHaveTextContent("no card");
    fireEvent.click(screen.getByText("tile b")); // disarmed: this tap only shows the card again
    expect(onAct).not.toHaveBeenCalled();
  });
});
