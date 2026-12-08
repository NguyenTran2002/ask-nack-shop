import { describe, expect, test } from "vitest";
import { ORDER_ALPHABET, formatOrderDate, makeOrder, orderNumber } from "./order";
import type { Cart } from "../api/types";

describe("order", () => {
  test("orderNumber is FLOW- and six unambiguous characters", () => {
    expect(orderNumber()).toMatch(/^FLOW-[23456789ABCDEFGHJKMNPQRSTUVWXYZ]{6}$/);
    expect(orderNumber(() => 0)).toBe("FLOW-222222");
    expect(orderNumber(() => 0.999999)).toBe("FLOW-ZZZZZZ");
  });

  test("the alphabet has no 0, 1, I, L or O", () => {
    expect(ORDER_ALPHABET).toBe("23456789ABCDEFGHJKMNPQRSTUVWXYZ");
    for (const c of "01ILO") expect(ORDER_ALPHABET).not.toContain(c);
  });

  test("formatOrderDate writes the date and time as the mockup", () => {
    expect(formatOrderDate(new Date(2026, 11, 8, 14, 16))).toBe("December 8, 2026, 2:16 PM");
    expect(formatOrderDate(new Date(2026, 11, 9, 0, 5))).toBe("December 9, 2026, 12:05 AM");
  });

  test("makeOrder copies the cart's lines and its subtotal as given", () => {
    const cart: Cart = {
      lines: [{ card: { product_id: "B1", source: "project-2020", title: "T", listed_year: 2020 }, quantity: 1, unit_price: 33.81, label: "2020 listing" }],
      subtotal: 33.81,
    };
    const now = new Date(2026, 11, 8, 14, 16);
    const order = makeOrder(cart, now, () => 0);
    expect(order.number).toBe("FLOW-222222");
    expect(order.placedAt).toEqual(now);
    expect(order.subtotal).toBe(33.81);
    cart.lines[0].quantity = 5;
    cart.lines[0].card.title = "changed";
    cart.lines.push({ ...cart.lines[0] });
    cart.subtotal = 999;
    expect(order.lines).toHaveLength(1);
    expect(order.lines[0].quantity).toBe(1);
    expect(order.lines[0].card.title).toBe("T");
    expect(order.subtotal).toBe(33.81);
  });
});
