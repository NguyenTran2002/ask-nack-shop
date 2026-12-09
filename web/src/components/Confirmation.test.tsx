import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { Cart } from "../api/types";
import { checkoutTurn } from "../demo/scripted";
import { makeOrder } from "../state/order";
import { Confirmation } from "./Confirmation";

afterEach(cleanup);

/** The scripted Checkout turn's last cart: the Zest helmet (2020 listing) and the Ramp Life one (partner), $73.76. */
const checkoutCart = checkoutTurn().flatMap(({ event }) => (event.type === "cart" ? [event.cart] : [])).at(-1) as Cart;
const order = makeOrder(checkoutCart, new Date(2026, 11, 8, 14, 16), () => 0);

const ZEST = "Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small";
const RAMP = "Triple Eight Sweatsaver Helmet - Black Rubber (Small)";

const view = (props: { leaving?: boolean; onContinue?: () => void } = {}) =>
  <Confirmation order={order} leaving={props.leaving ?? false} onContinue={props.onContinue ?? (() => {})} />;

describe("Confirmation", () => {
  test("the confirmation shows the order number, date, every line with its label, the simulated total and the no-payment note", () => {
    render(view());
    const receipt = screen.getByRole("region", { name: "Order confirmation" });
    expect(within(receipt).getByText("Flow", { selector: "p" })).toBeTruthy(); // the seal reads "Flow" too
    expect(within(receipt).getByRole("heading", { name: "Order placed" })).toBeTruthy();
    expect(within(receipt).getByText("A simulated order")).toBeTruthy();
    expect(within(receipt).getByText("FLOW-222222")).toBeTruthy();
    expect(within(receipt).getByText("December 8, 2026, 2:16 PM")).toBeTruthy();
    const lines = within(receipt).getAllByRole("listitem");
    expect(lines).toHaveLength(2);
    const [zest, ramp] = lines;
    expect(within(zest).getByText(ZEST)).toBeTruthy();
    expect(within(zest).getByText("$33.81")).toBeTruthy();
    expect(within(zest).getByText("2020 listing").classList.contains("partner")).toBe(false);
    expect(within(ramp).getByText(RAMP)).toBeTruthy();
    expect(within(ramp).getByText("$39.95")).toBeTruthy();
    // A partner line's label is in the accent, as in the cart.
    expect(within(ramp).getByText("partner, today, from Ramp Life").classList.contains("partner")).toBe(true);
    expect(within(receipt).getByText("Simulated total")).toBeTruthy();
    expect(within(receipt).getByText("$73.76")).toBeTruthy();
    expect(within(receipt).getByText("No payment taken. Nothing was sent to any merchant.")).toBeTruthy();
  });

  test("a line with more than one of a product shows the quantity with its unit price", () => {
    const two = makeOrder({ ...checkoutCart, lines: [{ ...checkoutCart.lines[0], quantity: 2 }], subtotal: 67.62 }, new Date(2026, 11, 8, 14, 16), () => 0);
    render(<Confirmation order={two} leaving={false} onContinue={() => {}} />);
    expect(screen.getByText("2 × $33.81")).toBeTruthy();
    expect(screen.getByText("$67.62")).toBeTruthy(); // the order's subtotal as given
  });

  test("its heading takes focus when it appears", () => {
    render(view());
    const heading = screen.getByRole("heading", { name: "Order placed" });
    expect(document.activeElement).toBe(heading);
    expect(heading.getAttribute("tabindex")).toBe("-1"); // a place to start reading, not a stop for Tab
  });

  test("the seal is labelled for screen readers", () => {
    const { container } = render(view());
    const seal = screen.getByRole("img", { name: "Flow seal, simulated" });
    expect(seal.className).toBe("seal");
    // Its ink bloom is decoration only.
    expect(container.querySelector(".seal-bloom")?.getAttribute("aria-hidden")).toBe("true");
  });

  test("Continue chatting calls back, and is disabled while the sheet leaves", async () => {
    const onContinue = vi.fn();
    const { rerender, container } = render(view({ onContinue }));
    const button = screen.getByRole("button", { name: "Continue chatting" }) as HTMLButtonElement;
    expect(button.className).toBe("continue");
    await userEvent.setup().click(button);
    expect(onContinue).toHaveBeenCalledTimes(1);
    rerender(view({ onContinue, leaving: true }));
    expect(button.disabled).toBe(true);
    expect(container.querySelector(".receipt")?.hasAttribute("data-leaving")).toBe(true);
  });
});
