import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test } from "vitest";
import type { Step } from "../state/conversation";
import { Steps } from "./Steps";

afterEach(cleanup);

const STEPS: Step[] = [
  { label: "Searching partner merchants", done: true },
  { label: "Adding to your cart", callId: "c1", tool: "cart_add", args: { product_id: "B01MYTOKV8", quantity: 1 }, summary: "Added", done: true },
];

const toggle = () => screen.getByRole("button", { name: "2 steps" });
const body = () => document.getElementById(toggle().getAttribute("aria-controls")!)!;
const items = () => within(body()).getAllByRole("listitem");

describe("Steps", () => {
  test("a step without a tool shows its label only", () => {
    render(<Steps steps={STEPS} initiallyOpen />);
    const [plain, withTool] = items();
    expect(plain.textContent).toBe("Searching partner merchants");
    expect(plain.querySelector("code")).toBeNull();
    // The arrow is bound to the summary by a no-break space, so it never ends a line alone.
    expect(withTool.textContent).toBe('Adding to your cartcart_add(product_id: "B01MYTOKV8", quantity: 1)→\u00a0Added');
  });

  test("one step reads '1 step'", () => {
    render(<Steps steps={STEPS.slice(0, 1)} />);
    expect(screen.getByRole("button", { name: "1 step" })).toBeTruthy();
  });

  test("the toggle opens and closes the list; a closed list is inert", async () => {
    render(<Steps steps={STEPS} />);
    expect(toggle().getAttribute("aria-expanded")).toBe("false");
    expect(body().hasAttribute("inert")).toBe(true);

    const user = userEvent.setup();
    await user.click(toggle());
    expect(toggle().getAttribute("aria-expanded")).toBe("true");
    expect(body().hasAttribute("inert")).toBe(false);

    await user.click(toggle());
    expect(toggle().getAttribute("aria-expanded")).toBe("false");
    expect(body().hasAttribute("inert")).toBe(true);
  });

  test("initiallyOpen starts the list open", () => {
    render(<Steps steps={STEPS} initiallyOpen />);
    expect(toggle().getAttribute("aria-expanded")).toBe("true");
    expect(body().hasAttribute("inert")).toBe(false);
  });

  test("each item carries its index, so the rows soak in one after another", () => {
    render(<Steps steps={STEPS} initiallyOpen />);
    expect(items().map((li) => li.style.getPropertyValue("--i"))).toEqual(["0", "1"]);
  });
});
