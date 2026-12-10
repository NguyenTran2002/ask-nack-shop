import { act, cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { TimedEvent } from "../api/player";
import type { Cart } from "../api/types";
import { cartChangeTurn, checkoutTurn } from "../demo/scripted";
import { DetailContext, type DetailTarget } from "../state/detail";
import { setReducedMotion } from "../test/setup";
import { installPress } from "../motion/press";
import { CartView } from "./CartView";

afterEach(() => {
  cleanup();
  vi.useRealTimers();
});

const cartsOf = (events: TimedEvent[]): Cart[] => events.flatMap(({ event }) => (event.type === "cart" ? [event.cart] : []));
/** The scripted Checkout turn's carts: the Zest helmet alone, then with the Ramp Life one ($73.76). */
const [firstCart, checkoutCart] = cartsOf(checkoutTurn());
/** "Make it two of the Zest one": two Zest helmets and the Ramp Life one ($107.57). */
const changedCart = cartsOf(cartChangeTurn()).at(-1)!;

const ZEST = "Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small";
const RAMP = "Triple Eight Sweatsaver Helmet - Black Rubber (Small)";
const LEDE = "NACK filled this from your conversation. Ask NACK to add or remove anything.";

const view = (cart: Cart, props: { busy?: boolean; onPlaceOrder?: () => void } = {}) =>
  <CartView cart={cart} busy={props.busy ?? false} onPlaceOrder={props.onPlaceOrder ?? (() => {})} />;
const place = () => screen.getByRole("button", { name: "Place order" }) as HTMLButtonElement;

describe("CartView", () => {
  test("the cart lists each line with its quantity and unit price, a partner's merchant, and the total", () => {
    const { container } = render(view(checkoutCart));
    expect(screen.getByText(LEDE)).toBeTruthy();
    const lines = screen.getAllByRole("listitem");
    expect(lines).toHaveLength(2);
    const [zest, ramp] = lines;
    expect(within(zest).getByText(ZEST)).toBeTruthy();
    // A store line says nothing about where its price comes from: the store's price is simply its price.
    expect(zest.querySelector(".line-src")).toBeNull();
    expect(within(zest).getByText("$33.81")).toBeTruthy();
    expect(within(ramp).getByText(RAMP)).toBeTruthy();
    expect(within(ramp).getByText("Sold by Ramp Life").className).toBe("line-src partner");
    expect(within(ramp).getByText("$39.95")).toBeTruthy();
    expect(screen.getByText("Total")).toBeTruthy();
    expect(screen.getByText("$73.76").className).toBe("total-num");
    // No hedging and no source labels anywhere in the cart.
    expect(container.querySelector(".total-note")).toBeNull();
    expect(container.textContent).not.toMatch(/simulated|listing|today|charged|quote/i);
    // Each line's photo, on its mount: the card's own URL, decorative beside the title.
    const photos = [...container.querySelectorAll<HTMLImageElement>("img.line-photo")];
    expect(photos.map((img) => img.getAttribute("src"))).toEqual(checkoutCart.lines.map((l) => l.card.image_url));
    expect(photos.every((img) => img.alt === "")).toBe(true);
  });

  test("a press on a cart line's title rings the line (the tap), like a tag", () => {
    const stop = installPress(document);
    try {
      render(view(checkoutCart));
      const [zest] = screen.getAllByRole("listitem");
      screen.getByText(ZEST).dispatchEvent(new PointerEvent("pointerdown", { bubbles: true, button: 0, clientX: 4, clientY: 4 }));
      expect(zest.classList.contains("is-tapped")).toBe(true);
    } finally {
      stop();
    }
  });

  test("a quantity change shows '2 × $33.81' and the new total", () => {
    const { rerender } = render(view(checkoutCart));
    const [zestBefore] = screen.getAllByRole("listitem");
    rerender(view(changedCart));
    const [zest, ramp] = screen.getAllByRole("listitem");
    expect(zest).toBe(zestBefore); // lines are kept by product: only what changed inks in again
    const price = within(zest).getByText("2 × $33.81");
    expect(screen.getByText("$107.57")).toBeTruthy();
    expect(screen.queryByText("$73.76")).toBeNull();
    expect(price.hasAttribute("data-ink")).toBe(true);
    expect(screen.getByText("$107.57").hasAttribute("data-ink")).toBe(true);
    expect(within(ramp).getByText("$39.95").hasAttribute("data-ink")).toBe(false);
    expect(zest.hasAttribute("data-enter")).toBe(false);
  });

  test("the total is the cart's subtotal as given, never a sum the UI makes", () => {
    render(view({ ...checkoutCart, subtotal: 1 }));
    expect(screen.getByText("$1.00")).toBeTruthy();
    expect(screen.queryByText("$73.76")).toBeNull();
  });

  test("an empty cart says so and Place order is disabled", () => {
    render(view({ lines: [], subtotal: 0 }));
    expect(screen.getByText("Your cart is empty. Ask NACK to add something.")).toBeTruthy();
    expect(screen.queryByText(LEDE)).toBeNull();
    expect(screen.queryByRole("list")).toBeNull();
    expect(screen.queryByText("Total")).toBeNull();
    expect(place().disabled).toBe(true);
    expect(place().getAttribute("aria-disabled")).toBe("true");
  });

  test("Place order is disabled while NACK is working", async () => {
    const onPlaceOrder = vi.fn();
    const { rerender } = render(view(checkoutCart, { busy: true, onPlaceOrder }));
    expect(place().disabled).toBe(true);
    expect(place().getAttribute("aria-disabled")).toBe("true");
    expect(place().title).toBe("NACK is still working");
    await userEvent.setup().click(place());
    expect(onPlaceOrder).not.toHaveBeenCalled();

    rerender(view(checkoutCart, { onPlaceOrder }));
    expect(place().disabled).toBe(false);
    expect(place().hasAttribute("aria-disabled")).toBe(false);
    expect(place().hasAttribute("title")).toBe(false);
  });

  test("Place order calls back", async () => {
    const onPlaceOrder = vi.fn();
    render(view(checkoutCart, { onPlaceOrder }));
    await userEvent.setup().click(place());
    expect(onPlaceOrder).toHaveBeenCalledOnce();
  });

  test("a line NACK adds soaks in and the total inks in again; the lines there when the cart opened arrive with the sheet", () => {
    const { rerender } = render(view(firstCart));
    const [zest] = screen.getAllByRole("listitem");
    expect(zest.hasAttribute("data-enter")).toBe(false);
    expect(screen.getByText("$33.81", { selector: ".total-num" }).hasAttribute("data-ink")).toBe(false);

    rerender(view(checkoutCart));
    const [, ramp] = screen.getAllByRole("listitem");
    expect(ramp.hasAttribute("data-enter")).toBe(true);
    expect(zest.hasAttribute("data-enter")).toBe(false);
    expect(within(zest).getByText("$33.81").hasAttribute("data-ink")).toBe(false); // unchanged: no ink, a new line soaks whole
    expect(within(ramp).getByText("$39.95").hasAttribute("data-ink")).toBe(false);
    expect(screen.getByText("$73.76").hasAttribute("data-ink")).toBe(true);

    // A render with the same cart (NACK finishing its turn) keeps the marks, so nothing it started is cut short.
    rerender(view(checkoutCart, { busy: true }));
    expect(ramp.hasAttribute("data-enter")).toBe(true);
  });

  test("a line NACK removes fades out, hidden from screen readers, then leaves", () => {
    vi.useFakeTimers();
    const { container, rerender } = render(view(checkoutCart));
    const onlyRamp: Cart = { lines: checkoutCart.lines.slice(1), subtotal: 39.95 };
    rerender(view(onlyRamp));
    const all = container.querySelectorAll("li.line");
    expect(all).toHaveLength(2);
    const leaving = all[0] as HTMLElement;
    expect(within(leaving).getByText(ZEST)).toBeTruthy();
    expect(leaving.hasAttribute("data-leaving")).toBe(true);
    expect(leaving.getAttribute("aria-hidden")).toBe("true");
    expect(screen.getAllByRole("listitem")).toHaveLength(1);
    expect(screen.getByText("$39.95", { selector: ".total-num" })).toBeTruthy();

    // It fades for 0.4 s (then its space closes, where the browser can animate that), and is gone by 0.75 s.
    act(() => { vi.advanceTimersByTime(399); });
    expect(container.querySelectorAll("li.line")).toHaveLength(2);
    act(() => { vi.advanceTimersByTime(351); });
    expect(container.querySelectorAll("li.line")).toHaveLength(1);
  });

  test("a line put back while it is still leaving is simply there again, and soaks in", () => {
    vi.useFakeTimers();
    const { container, rerender } = render(view(checkoutCart));
    rerender(view({ lines: checkoutCart.lines.slice(1), subtotal: 39.95 }));
    act(() => { vi.advanceTimersByTime(200); });
    rerender(view(checkoutCart));
    const lines = [...container.querySelectorAll<HTMLElement>("li.line")];
    expect(lines).toHaveLength(2);
    expect(lines.some((li) => li.hasAttribute("data-leaving") || li.hasAttribute("aria-hidden"))).toBe(false);
    expect(within(lines[0]).getByText(ZEST)).toBeTruthy();
    expect(lines[0].hasAttribute("data-enter")).toBe(true);
    act(() => { vi.advanceTimersByTime(1000); });
    expect(container.querySelectorAll("li.line")).toHaveLength(2);
  });

  test("with reduced motion, a removed line leaves at once", () => {
    setReducedMotion(true);
    const { container, rerender } = render(view(checkoutCart));
    rerender(view({ lines: [], subtotal: 0 }));
    expect(container.querySelectorAll("li.line")).toHaveLength(0);
    expect(screen.getByText("Your cart is empty. Ask NACK to add something.")).toBeTruthy();
  });

  test("a line's title is the button that opens its product's detail view", async () => {
    const open = vi.fn<(t: DetailTarget) => void>();
    render(<DetailContext value={open}>{view(checkoutCart)}</DetailContext>);
    const zest = screen.getByRole("button", { name: ZEST });
    expect(zest.getAttribute("aria-haspopup")).toBe("dialog");
    await userEvent.setup().click(zest);
    expect(open).toHaveBeenCalledWith({ kind: "card", card: checkoutCart.lines[0].card });
    await userEvent.setup().click(screen.getByRole("button", { name: RAMP }));
    expect(open).toHaveBeenLastCalledWith({ kind: "card", card: checkoutCart.lines[1].card });
  });
});
