import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, test, vi } from "vitest";
import { DECKLE_LARGE, deckle } from "./deckle";
import { Paper } from "./Paper";

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe("Paper", () => {
  test("renders its element as a papered piece with a deckled edge for its seed", () => {
    render(
      <Paper as="aside" seed={54} large className="sheet" aria-label="Your cart" style={{ width: 440 }}>
        Cart
      </Paper>,
    );
    const el = screen.getByRole("complementary", { name: "Your cart" });
    expect(el.tagName).toBe("ASIDE");
    expect(el.className).toBe("papered sheet");
    expect(el.style.getPropertyValue("--deckle")).toBe(deckle(54, DECKLE_LARGE));
    expect(el.style.width).toBe("440px");
  });

  test("is a div with the small deckle by default, and passes button attributes through", () => {
    const { container } = render(<Paper seed={17}>Slip</Paper>);
    const div = container.firstElementChild as HTMLElement;
    expect(div.tagName).toBe("DIV");
    expect(div.className).toBe("papered");
    expect(div.style.getPropertyValue("--deckle")).toBe(deckle(17));

    render(<Paper as="button" seed={3} type="button" disabled>Example</Paper>);
    const button = screen.getByRole("button", { name: "Example" }) as HTMLButtonElement;
    expect(button.type).toBe("button");
    expect(button.disabled).toBe(true);
  });

  test("a large piece measures itself and adds points along its long sides; a small one keeps 64 a side", () => {
    vi.spyOn(HTMLElement.prototype, "offsetWidth", "get").mockReturnValue(440);
    vi.spyOn(HTMLElement.prototype, "offsetHeight", "get").mockReturnValue(868);
    render(
      <>
        <Paper as="aside" seed={461} large aria-label="Partner offers">Sheet</Paper>
        <Paper seed={17}>Slip</Paper>
      </>,
    );
    expect(screen.getByRole("complementary").style.getPropertyValue("--deckle")).toBe(deckle(461, DECKLE_LARGE, 64, 126));
    expect((screen.getByText("Slip") as HTMLElement).style.getPropertyValue("--deckle")).toBe(deckle(17));
  });

  test("passes a ref through to its element", () => {
    const ref = { current: null as HTMLElement | null };
    render(<Paper as="aside" seed={1} ref={ref} aria-label="Sheet">Sheet</Paper>);
    expect(ref.current).toBe(screen.getByRole("complementary"));
  });
});
