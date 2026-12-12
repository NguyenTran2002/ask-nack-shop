import { describe, expect, test } from "vitest";
import type { ApiEvent, Cart } from "../api/types";
import { checkoutTurn, partnersTurn } from "../demo/scripted";
import { ANSWERED, CART_UPDATED, hear, news, ORDER_PLACED, PARTNERS_OPEN } from "./announce";
import { initialConversation, reduce, type Conversation } from "./conversation";
import { makeOrder } from "./order";

const sent = (conv: Conversation, id: string) => reduce(conv, { type: "send", turn: { id, kind: "text", text: "A helmet?" } });
const eventOf = (events: { event: ApiEvent }[], type: ApiEvent["type"]) => events.find((e) => e.event.type === type)!.event;
const cartEvent = eventOf(checkoutTurn(), "cart");
const reportEvent = eventOf(partnersTurn(), "partner_report");
const cart = (cartEvent as { cart: Cart }).cart;

describe("news", () => {
  test("a stopped conversation says the server's notice, not that NACK answered", () => {
    const working = sent(initialConversation, "t1");
    const stopped = ["stopped", "state", "done"].reduce((c, type) => reduce(c, { type: "event", id: "t1", event:
      type === "stopped" ? { type: "stopped", message: "Stopped for now." } : type === "state" ? { type: "state", state: "S" } : { type: "done", cost_usd: 0 } }), working);
    expect(news(hear(working, null), stopped, null)).toEqual(["Stopped for now."]);
  });

  test("each change NACK makes to the sheet is news once; the shopper switching tabs is not", () => {
    const working = sent(initialConversation, "t1");
    const opened = reduce(working, { type: "event", id: "t1", event: cartEvent });
    expect(news(hear(working, null), opened, null)).toEqual([CART_UPDATED]);
    const switched = reduce(opened, { type: "sheet", open: true, tab: "partners" });
    expect(news(hear(opened, null), switched, null)).toEqual([]);
  });

  test("a turn that ends is news once, in the order a turn tells it: the sheet, then the answer", () => {
    const working = sent(initialConversation, "t1");
    const reported = reduce(working, { type: "event", id: "t1", event: reportEvent });
    const done = reduce(reported, { type: "event", id: "t1", event: { type: "done", cost_usd: 0 } });
    expect(news(hear(working, null), done, null)).toEqual([PARTNERS_OPEN, ANSWERED]);
    expect(news(hear(done, null), done, null)).toEqual([]);
  });

  test("a failed turn's news is its note's words, never blank", () => {
    const working = sent(initialConversation, "t1");
    const limited = reduce(working, { type: "event", id: "t1", event: { type: "error", code: "rate_limited", message: "" } });
    expect(news(hear(working, null), limited, null)).toEqual(["Flow is resting for a bit; try again in a minute."]);
    const spent = reduce(working, { type: "event", id: "t1", event: { type: "error", code: "budget_exhausted", message: " " } });
    expect(news(hear(working, null), spent, null)).toEqual(["Something went wrong while answering."]);
  });

  test("a note of the page's own is news once, when it appears; its going away is not", () => {
    const note = "The film couldn’t load just now.";
    expect(news(hear(initialConversation, null), initialConversation, null, note)).toEqual([note]);
    expect(news(hear(initialConversation, null, note), initialConversation, null, note)).toEqual([]);
    expect(news(hear(initialConversation, null, note), initialConversation, null, null)).toEqual([]);
  });

  test("what was there before (a dev scene, a fresh conversation after a reset) is not news; the order is, once", () => {
    const done = reduce(sent(initialConversation, "t1"), { type: "event", id: "t1", event: { type: "done", cost_usd: 0 } });
    expect(news(hear(done, null), done, null)).toEqual([]);
    expect(news(hear(done, null), initialConversation, null)).toEqual([]);
    const order = makeOrder(cart);
    expect(news(hear(done, null), done, order)).toEqual([ORDER_PLACED]);
    expect(news(hear(done, order), done, order)).toEqual([]);
  });
});
