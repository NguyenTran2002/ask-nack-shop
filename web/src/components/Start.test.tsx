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
    expect(screen.getByText("The store where you simply ask")).toBeTruthy();
    expect(screen.getByText("Ask NACK about anything we sell. A photo works too.")).toBeTruthy();
    expect(slips().map((b) => b.textContent)).toEqual([
      "Do you carry this?",
      "What’s a fair price for a Triple Eight Sweatsaver helmet?",
      "A 1000-piece puzzle under $20",
    ]);
  });

  test("clicking an example slip calls onExample with it", async () => {
    const onExample = vi.fn();
    render(<Start examples={EXAMPLES} onExample={onExample} />);
    await userEvent.setup().click(screen.getByRole("button", { name: "What’s a fair price for a Triple Eight Sweatsaver helmet?" }));
    expect(onExample).toHaveBeenCalledTimes(1);
    expect(onExample).toHaveBeenCalledWith(EXAMPLES[1]);
  });

  test("a locked start page disables its example slips", async () => {
    const onExample = vi.fn();
    render(<Start examples={EXAMPLES} onExample={onExample} locked />);
    const slips = screen.getAllByRole("button") as HTMLButtonElement[];
    expect(slips.length).toBeGreaterThan(0);
    for (const slip of slips) expect(slip.disabled).toBe(true);
    await userEvent.setup().click(slips[0]);
    expect(onExample).not.toHaveBeenCalled();
  });

  test("the photo example shows its thumbnail", () => {
    render(<Start examples={EXAMPLES} onExample={vi.fn()} />);
    const [photoSlip, plain] = slips();
    expect(photoSlip.querySelector("img")?.getAttribute("src")).toMatch(/examples\/horse\.jpg$/);
    expect(plain.querySelector("img")).toBeNull();
    // The thumbnail is decoration: the slip's name is its question alone.
    expect(screen.getByRole("button", { name: "Do you carry this?" })).toBe(photoSlip);
  });

  test("a thumbnail that fails to load is hidden", () => {
    render(<Start examples={EXAMPLES} onExample={vi.fn()} />);
    fireEvent.error(slips()[0].querySelector("img")!);
    expect(slips()[0].querySelector("img")).toBeNull();
    expect(slips()[0].textContent).toBe("Do you carry this?");
  });
});
