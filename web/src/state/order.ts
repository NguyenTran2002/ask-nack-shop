// The simulated order: client-side only, nothing is sent anywhere.
import type { Cart, CartLine } from "../api/types";

export interface Order { number: string; placedAt: Date; lines: CartLine[]; subtotal: number }

/** No 0, 1, I, L or O: nothing to misread when the number is read aloud. */
export const ORDER_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ";

const secureRandom = (): number => crypto.getRandomValues(new Uint32Array(1))[0] / 2 ** 32;

export function orderNumber(rand: () => number = secureRandom): string {
  let tail = "";
  for (let i = 0; i < 6; i++) tail += ORDER_ALPHABET[Math.floor(rand() * ORDER_ALPHABET.length)];
  return `FLOW-${tail}`;
}

export function formatOrderDate(d: Date): string {
  const parts = Object.fromEntries(
    new Intl.DateTimeFormat("en-US", {
      month: "long", day: "numeric", year: "numeric", hour: "numeric", minute: "2-digit", hour12: true,
    }).formatToParts(d).map((p) => [p.type, p.value]),
  );
  return `${parts.month} ${parts.day}, ${parts.year}, ${parts.hour}:${parts.minute} ${parts.dayPeriod}`;
}

/** The subtotal is the server's, as given: the UI adds nothing up. */
export function makeOrder(cart: Cart, now: Date = new Date(), rand?: () => number): Order {
  return { number: orderNumber(rand), placedAt: now, lines: structuredClone(cart.lines), subtotal: cart.subtotal };
}
