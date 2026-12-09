import { describe, expect, test } from "vitest";
import { initialConversation, reduce, type Conversation } from "./conversation";
import { canCheckout, checkoutAction, isBusy, lastTypedPhoto, nudgePartners, partnersAction } from "./rules";
import { cartChangeTurn, checkoutTurn, partnersTurn } from "../demo/scripted";
import type { ApiEvent } from "../api/types";

const play = (c: Conversation, id: string, events: ApiEvent[]) => events.reduce((x, event) => reduce(x, { type: "event", id, event }), c);
const typed = (c: Conversation, id: string, text = "Q", photo?: { preview: string; data: string }, extra: ApiEvent[] = []) =>
  play(play(reduce(c, { type: "send", turn: { id, kind: "text", text, photo } }), id, extra), id, [{ type: "text", delta: "A" }, { type: "done", cost_usd: 0 }]);
const card = (id: string): ApiEvent => ({ type: "citation", product_id: id, catalog: "project-2020", card: { product_id: id, source: "project-2020", title: "T", listed_year: 2020 } });

describe("rules", () => {
  test("isBusy is true while the last turn works", () => {
    const c = reduce(initialConversation, { type: "send", turn: { id: "t1", kind: "text", text: "Q" } });
    expect(isBusy(initialConversation)).toBe(false);
    expect(isBusy(c)).toBe(true);
    expect(isBusy(typed(initialConversation, "t1"))).toBe(false);
  });

  test("canCheckout is false until a product has been cited", () => {
    expect(canCheckout(initialConversation)).toBe(false);
    expect(canCheckout(typed(initialConversation, "t1"))).toBe(false);
    expect(canCheckout(typed(initialConversation, "t1", "Q", undefined, [card("B1")]))).toBe(true);
  });

  test("canCheckout is true when a cart exists", () => {
    const cart = checkoutTurn().map((e) => e.event).find((e) => e.type === "cart")!;
    const c = play(reduce(initialConversation, { type: "send", turn: { id: "k", kind: "checkout", text: "" } }), "k", [cart]);
    expect(canCheckout(c)).toBe(true);
  });

  test("canCheckout counts only a finished turn's products: a failed turn's cards never joined the conversation", () => {
    const failed = play(reduce(initialConversation, { type: "send", turn: { id: "t1", kind: "text", text: "Q" } }), "t1",
      [card("B1"), { type: "error", code: "internal", message: "x" }]);
    expect(failed.turns[0].cards).toHaveLength(1);
    expect(canCheckout(failed)).toBe(false);
    const working = play(reduce(initialConversation, { type: "send", turn: { id: "t1", kind: "text", text: "Q" } }), "t1", [card("B1")]);
    expect(canCheckout(working)).toBe(false);
    expect(canCheckout(play(working, "t1", [{ type: "done", cost_usd: 0 }]))).toBe(true);
  });

  test("partnersAction runs the first time, opens while the report is current, and runs again after a new typed question", () => {
    const report = partnersTurn().map((e) => e.event).find((e) => e.type === "partner_report")!;
    let c = typed(initialConversation, "t1");
    expect(partnersAction(c)).toBe("run");
    c = play(reduce(c, { type: "send", turn: { id: "p1", kind: "partners", text: "" } }), "p1", [report, { type: "done", cost_usd: 0 }]);
    expect(partnersAction(c)).toBe("open");
    c = typed(c, "t2", "another");
    expect(partnersAction(c)).toBe("run");
  });

  test("a failed typed question does not make the report stale", () => {
    const report = partnersTurn().map((e) => e.event).find((e) => e.type === "partner_report")!;
    let c = play(reduce(typed(initialConversation, "t1"), { type: "send", turn: { id: "p1", kind: "partners", text: "" } }), "p1", [report, { type: "done", cost_usd: 0 }]);
    c = play(reduce(c, { type: "send", turn: { id: "t2", kind: "text", text: "x" } }), "t2", [{ type: "error", code: "internal", message: "x" }]);
    expect(partnersAction(c)).toBe("open");
  });

  test("checkoutAction opens the cart while it is current, else runs a checkout turn", () => {
    const cart = cartChangeTurn().map((e) => e.event).find((e) => e.type === "cart")!;
    let c = typed(initialConversation, "t1", "Q", undefined, [card("B1")]);
    expect(checkoutAction(c)).toBe("run");
    c = play(reduce(c, { type: "send", turn: { id: "k1", kind: "checkout", text: "" } }), "k1", [cart, { type: "done", cost_usd: 0 }]);
    expect(checkoutAction(c)).toBe("open");
    c = typed(c, "t2", "change it");
    expect(checkoutAction(c)).toBe("run");
  });

  test("checkoutAction runs when the cart is empty", () => {
    const empty: ApiEvent = { type: "cart", cart: { lines: [], subtotal: 0 } };
    const c = play(reduce(initialConversation, { type: "send", turn: { id: "k1", kind: "checkout", text: "" } }), "k1", [empty, { type: "done", cost_usd: 0 }]);
    expect(checkoutAction(c)).toBe("run");
  });

  test("nudgePartners follows the latest finished turn and stops once partners are on", () => {
    const suggest: ApiEvent = { type: "suggest_partners", reason: "r" };
    let c = typed(initialConversation, "t1", "Q", undefined, [suggest]);
    expect(nudgePartners(c)).toBe(true);
    c = typed(c, "t2");
    expect(nudgePartners(c)).toBe(false);
    c = typed(c, "t3", "Q", undefined, [suggest]);
    expect(nudgePartners(c)).toBe(true);
    c = play(c, "t3", [{ type: "state", state: "s" }]);
    c = { ...c, partnersOn: true };
    expect(nudgePartners(c)).toBe(false);
  });

  test("lastTypedPhoto finds the latest typed turn's photo", () => {
    const photo = { preview: "blob:1", data: "AA" };
    let c = typed(initialConversation, "t1", "Q", photo);
    expect(lastTypedPhoto(c)).toEqual(photo);
    c = play(reduce(c, { type: "send", turn: { id: "p1", kind: "partners", text: "" } }), "p1", [{ type: "done", cost_usd: 0 }]);
    expect(lastTypedPhoto(c)).toEqual(photo);
    c = typed(c, "t2");
    expect(lastTypedPhoto(c)).toBeUndefined();
  });

  test("lastTypedPhoto skips a failed typed turn: Partners never re-sends a photo NACK didn't answer", () => {
    const answered = { preview: "blob:1", data: "AA" };
    const refused = { preview: "blob:2", data: "BB" };
    let c = typed(initialConversation, "t1", "Q", answered);
    c = play(reduce(c, { type: "send", turn: { id: "t2", kind: "text", text: "this?", photo: refused } }), "t2",
      [{ type: "error", code: "bad_photo", message: "x" }]);
    expect(lastTypedPhoto(c)).toEqual(answered);
  });
});
