import { render } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Cover, datePlate } from "./TripPicker";

describe("a cover with no image", () => {
  it("writes a date as a short plate", () => {
    expect(datePlate("2030-01-16")).toBe("JAN 16");
    expect(datePlate("2030-12-05T10:00:00")).toBe("DEC 5");
    expect(datePlate(null)).toBe("");
    expect(datePlate("someday")).toBe("");
  });

  it("shows the plate when it has one, and the placeholder only when it has none", () => {
    const plated = render(<Cover path={null} plate="JAN 16" />);
    expect(plated.container.querySelector(".dest-plate")).toHaveTextContent("JAN 16");
    expect(plated.container).not.toHaveTextContent("no photo");
    const bare = render(<Cover path={null} />);
    expect(bare.container).toHaveTextContent("no photo");
  });
});
