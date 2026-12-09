import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";
import { EXAMPLES } from "../state/examples";
import { Start } from "./Start";

afterEach(cleanup);

const slips = () => within(screen.getByRole("list")).getAllByRole("button");

describe("Start", () => {
  test("the start page shows the wordmark, tagline, hint and three example slips", () => {
    render(<Start examples={EXAMPLES} onExample={vi.fn()} />);
    expect(screen.getByRole("heading", { level: 1, name: "Flow" })).toBeTruthy();
    expect(screen.getByText("A store where you don’t lift a finger")).toBeTruthy();
    expect(screen.getByText("Ask NACK about anything we sell. A photo works too.")).toBeTruthy();
    expect(slips().map((b) => b.textContent)).toEqual([
      "Is this cubby a good price?",
      "A wooden train set under $40",
      "Which kids’ table wipes clean?",
    ]);
  });

  test("clicking an example slip calls onExample with it", async () => {
    const onExample = vi.fn();
    render(<Start examples={EXAMPLES} onExample={onExample} />);
    await userEvent.setup().click(screen.getByRole("button", { name: "A wooden train set under $40" }));
    expect(onExample).toHaveBeenCalledTimes(1);
    expect(onExample).toHaveBeenCalledWith(EXAMPLES[1]);
  });

  test("the photo example shows its thumbnail", () => {
    render(<Start examples={EXAMPLES} onExample={vi.fn()} />);
    const [photoSlip, plain] = slips();
    expect(photoSlip.querySelector("img")?.getAttribute("src")).toMatch(/examples\/cubby\.jpg$/);
    expect(plain.querySelector("img")).toBeNull();
    // The thumbnail is decoration: the slip's name is its question alone.
    expect(screen.getByRole("button", { name: "Is this cubby a good price?" })).toBe(photoSlip);
  });

  test("a thumbnail that fails to load is hidden", () => {
    render(<Start examples={EXAMPLES} onExample={vi.fn()} />);
    fireEvent.error(slips()[0].querySelector("img")!);
    expect(slips()[0].querySelector("img")).toBeNull();
    expect(slips()[0].textContent).toBe("Is this cubby a good price?");
  });
});
