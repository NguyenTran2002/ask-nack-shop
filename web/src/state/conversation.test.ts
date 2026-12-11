import { describe, expect, test } from "vitest";
import type { ApiEvent } from "../api/types";
import { askPartnersTurn, cartChangeTurn, cartCheckTurn, checkoutTurn, extendedTurn, HELMET_ANSWER, HELMET_Q, helmetTurn, partnersTurn } from "../demo/scripted";
import { initialConversation, reduce, turnCards, type Conversation } from "./conversation";

const evs = (turn: { event: ApiEvent }[]) => turn.map((e) => e.event);
function play(conv: Conversation, id: string, events: ApiEvent[]): Conversation {
  return events.reduce((c, event) => reduce(c, { type: "event", id, event }), conv);
}
const send = (conv: Conversation, id: string, kind: "text" | "partners" | "checkout" = "text", text = "") =>
  reduce(conv, { type: "send", turn: { id, kind, text } });
const sent = send(initialConversation, "t1", "text", HELMET_Q);

describe("the reducer", () => {
  test("the scripted helmet turn ends done with its answer, cards in citation order and folded steps", () => {
    const c = play(sent, "t1", evs(helmetTurn()));
    const t = c.turns[0];
    expect(t.status).toBe("done");
    expect(t.steps.map((s) => [s.label, s.tool, s.summary, s.done])[0]).toEqual([
      'Searching the store for "skateboard helmet"', "search", "6 products found", true,
    ]);
    expect(t.answer).toBe(HELMET_ANSWER);
    expect(t.cards.map((k) => k.product_id)).toEqual(["B01MYTOKV8", "B00M553N6G", "B0714JQV6D"]);
    expect(t.citations).toEqual(["B01MYTOKV8", "B00M553N6G", "B0714JQV6D"]);
    expect(t.suggestPartners).toBe("Partners may have these helmets new.");
    expect(c.state).toBe("scripted-helmet");
    expect(JSON.stringify(c)).not.toContain("cost");
  });

  test("a repeated citation adds its card once", () => {
    const card = helmetTurn().flatMap((e) => (e.event.type === "citation" ? [e.event] : []))[0];
    const c = play(sent, "t1", [card, card]);
    expect(c.turns[0].citations).toEqual([card.product_id]);
    expect(c.turns[0].cards).toHaveLength(1);
  });

  test("a citation without a card still counts as a citation", () => {
    const c = play(sent, "t1", [{ type: "citation", product_id: "B01MYTOKV8", catalog: "project-2020" }]);
    expect(c.turns[0].citations).toEqual(["B01MYTOKV8"]);
    expect(c.turns[0].cards).toEqual([]);
  });

  test("a step without a tool call stays a label-only step", () => {
    const c = play(sent, "t1", [
      { type: "step", label: "Double-checking the numbers and sources" },
      { type: "text", delta: "Fine." },
      { type: "done", cost_usd: 0.002 },
    ]);
    expect(c.turns[0].steps).toEqual([{ label: "Double-checking the numbers and sources", done: true }]);
  });

  test("each tool call attaches to the step announced just before it", () => {
    const c = play(sent, "t1", [
      { type: "step", label: "A" },
      { type: "tool_call", call_id: "a", name: "search", arguments: { text: "x" } },
      { type: "step", label: "B" },
      { type: "tool_call", call_id: "b", name: "price_stats", arguments: { product_id: "P" } },
      { type: "tool_result", call_id: "b", name: "price_stats", summary: "3 comparable listings", product_ids: [] },
      { type: "tool_result", call_id: "a", name: "search", summary: "2 products found", product_ids: [] },
    ]);
    // B started while A was still running: calls made together, both marked.
    expect(c.turns[0].steps).toEqual([
      { label: "A", callId: "a", tool: "search", args: { text: "x" }, summary: "2 products found", done: true, together: true },
      { label: "B", callId: "b", tool: "price_stats", args: { product_id: "P" }, summary: "3 comparable listings", done: true, together: true },
    ]);
  });

  test("calls made together are marked; a step after the calls before it have answered, or after a step without a call, is not", () => {
    const c = play(sent, "t1", [
      { type: "step", label: "A" },
      { type: "tool_call", call_id: "a", name: "search", arguments: {} },
      { type: "tool_result", call_id: "a", name: "search", summary: "2 products found", product_ids: [] },
      { type: "step", label: "B" },                                   // one call at a time: A had answered
      { type: "tool_call", call_id: "b", name: "get_products", arguments: {} },
      { type: "step", label: "C" },                                   // made together with B
      { type: "tool_call", call_id: "c", name: "price_stats", arguments: {} },
      { type: "step", label: "D" },                                   // and with C
      { type: "tool_call", call_id: "d", name: "price_stats", arguments: {} },
      { type: "tool_result", call_id: "b", name: "get_products", summary: "1 listing read", product_ids: [] },
      { type: "tool_result", call_id: "c", name: "price_stats", summary: "3 comparable listings", product_ids: [] },
      { type: "tool_result", call_id: "d", name: "price_stats", summary: "3 comparable listings", product_ids: [] },
      { type: "step", label: "Double-checking the numbers and sources" },
    ]);
    expect(c.turns[0].steps.map((s) => [s.label, s.together ?? false])).toEqual([
      ["A", false], ["B", true], ["C", true], ["D", true], ["Double-checking the numbers and sources", false],
    ]);
    // The Partners button's search has no call to wait on: a step after it is not part of a batch.
    const p = play(send(initialConversation, "p", "partners"), "p", [{ type: "step", label: "Searching partner merchants" }, { type: "step", label: "X" }]);
    expect(p.turns[0].steps.map((s) => s.together ?? false)).toEqual([false, false]);
  });

  test("a tool call with no open step pushes a step labelled with the tool name", () => {
    const c = play(sent, "t1", [
      { type: "step", label: "A" },
      { type: "tool_call", call_id: "a", name: "search", arguments: {} },
      { type: "tool_call", call_id: "b", name: "facets", arguments: {} },
    ]);
    expect(c.turns[0].steps.map((s) => [s.label, s.callId])).toEqual([["A", "a"], ["facets", "b"]]);
  });

  test("a partners turn opens the partner sheet, turns partners on at its state event and keeps the follow-up as its answer", () => {
    const c0 = send(initialConversation, "p1", "partners");
    expect(c0.partnersOn).toBe(false);
    const mid = play(c0, "p1", evs(partnersTurn()).slice(0, 2));
    expect(mid.report).not.toBeNull();
    expect(mid.reportTurnId).toBe("p1");
    expect(mid.sheet).toEqual({ open: true, tab: "partners" });
    expect(mid.partnersOn).toBe(false);
    const c = play(c0, "p1", evs(partnersTurn()));
    expect(c.partnersOn).toBe(true);
    expect(c.turns[0].answer).toMatch(/^Partners have the All Black Sweatsaver/);
    expect(c.turns[0].status).toBe("done");
  });

  test("a report from ask_partners inside a typed turn also opens the partner sheet", () => {
    const report = evs(partnersTurn()).find((e) => e.type === "partner_report")!;
    const c = play(sent, "t1", [report]);
    expect(c.sheet).toEqual({ open: true, tab: "partners" });
    expect(c.reportTurnId).toBe("t1");
    expect(c.partnersOn).toBe(false);
  });

  test("a cart event replaces the cart and opens the sheet on the cart tab", () => {
    const carts = evs(checkoutTurn()).filter((e) => e.type === "cart");
    const c1 = send(initialConversation, "k1", "checkout");
    const first = play(c1, "k1", [carts[0]]);
    expect(first.sheet).toEqual({ open: true, tab: "cart" });
    expect(first.cartTurnId).toBe("k1");
    const second = play(first, "k1", [carts[1]]);
    expect(second.cart?.lines).toHaveLength(2);
    expect(second.cart?.subtotal).toBe(73.76);
  });

  test("with a report and a cart, the sheet opens on whichever changed last", () => {
    const report = evs(partnersTurn()).find((e) => e.type === "partner_report")!;
    const cart = evs(cartChangeTurn()).find((e) => e.type === "cart")!;
    const a = play(play(sent, "t1", [report]), "t1", [cart]);
    expect(a.sheet.tab).toBe("cart");
    const b = play(play(sent, "t1", [cart]), "t1", [report]);
    expect(b.sheet.tab).toBe("partners");
    expect(b.cart).not.toBeNull();
    expect(b.report).not.toBeNull();
  });

  test("a sheet NACK opens or changes is marked as NACK's and counted as news; one the shopper opens is theirs", () => {
    expect(initialConversation.sheetNews).toBe(0);
    const report = evs(partnersTurn()).find((e) => e.type === "partner_report")!;
    const carts = evs(checkoutTurn()).filter((e) => e.type === "cart");
    const a = play(sent, "t1", [report]);
    expect([a.sheetBy, a.sheetNews, a.sheet.tab]).toEqual(["nack", 1, "partners"]);
    const b = play(a, "t1", carts);
    expect([b.sheetBy, b.sheetNews, b.sheet.tab]).toEqual(["nack", 3, "cart"]);
    // The shopper closes it, then opens a tab: theirs, and no news.
    const closed = reduce(b, { type: "sheet", open: false });
    const reopened = reduce(closed, { type: "sheet", open: true, tab: "partners" });
    expect([reopened.sheetBy, reopened.sheetNews, reopened.sheet]).toEqual(["shopper", 3, { open: true, tab: "partners" }]);
    expect(reduce(reopened, { type: "reset" }).sheetNews).toBe(0);
  });

  test("an error event ends the turn with its code and leaves the state token unchanged", () => {
    const withState = play(sent, "t1", evs(helmetTurn()));
    const c = send(withState, "t2", "text", "again");
    const failed = play(c, "t2", [{ type: "error", code: "rate_limited", message: "slow down" }]);
    expect(failed.turns[1].status).toBe("error");
    expect(failed.turns[1].error).toEqual({ code: "rate_limited", message: "slow down" });
    expect(failed.state).toBe("scripted-helmet");
  });

  test("a turn that fails after its state event puts back the token, the partners flag, the cart and the report", () => {
    // A helmet turn, done: its token, partners off, no cart, no report.
    const helmet = play(sent, "t1", evs(helmetTurn()));
    // Partners, cut after its state event: the report and the token arrived, then the stream died.
    const partners = evs(partnersTurn());
    const cutPartners = partners.slice(0, partners.findIndex((e) => e.type === "state") + 1);
    const p = play(send(helmet, "p1", "partners"), "p1", cutPartners);
    expect([p.state, p.partnersOn, p.report]).toEqual(["scripted-partners", true, expect.anything()]);
    const pFailed = reduce(p, { type: "end", id: "p1" });
    expect([pFailed.state, pFailed.partnersOn, pFailed.report, pFailed.reportTurnId]).toEqual(["scripted-helmet", false, null, null]);

    // Checkout, cut the same way, then an error event: the token goes back with the cart it was signed with.
    const checkout = evs(checkoutTurn());
    const cutCheckout = checkout.slice(0, checkout.findIndex((e) => e.type === "state") + 1);
    const k = play(send(helmet, "k1", "checkout"), "k1", cutCheckout);
    expect([k.state, k.cart?.lines.length]).toEqual(["scripted-checkout", 2]);
    const kFailed = play(k, "k1", [{ type: "error", code: "internal", message: "boom" }]);
    expect([kFailed.state, kFailed.partnersOn, kFailed.cart, kFailed.cartTurnId]).toEqual(["scripted-helmet", false, null, null]);
  });

  test("a failed turn keeps a token and partners flag an earlier turn set", () => {
    const report = evs(partnersTurn()).find((e) => e.type === "partner_report")!;
    const on = play(send(initialConversation, "p1", "partners"), "p1", [report, { type: "state", state: "s1" }, { type: "done", cost_usd: 0 }]);
    const failed = play(send(on, "t2", "text", "again"), "t2", [{ type: "error", code: "rate_limited", message: "x" }]);
    expect([failed.state, failed.partnersOn]).toEqual(["s1", true]);
  });

  test("a turn that fails after a cart event puts the cart back as it was", () => {
    const upToFirstCart = evs(checkoutTurn());
    const cut = upToFirstCart.slice(0, upToFirstCart.findIndex((e) => e.type === "cart") + 1);
    const c = play(send(initialConversation, "k1", "checkout"), "k1", cut);
    expect(c.cart).not.toBeNull();
    const failed = play(c, "k1", [{ type: "error", code: "internal", message: "boom" }]);
    expect(failed.cart).toBeNull();
    expect(failed.cartTurnId).toBeNull();
    expect(failed.sheet.open).toBe(false);
  });

  test("a failed turn restores an earlier report and cart, and keeps the sheet open on a tab that still has content", () => {
    const report = evs(partnersTurn()).find((e) => e.type === "partner_report")!;
    const cart = evs(cartChangeTurn()).find((e) => e.type === "cart")!;
    const base = play(send(initialConversation, "p1", "partners"), "p1", [report, { type: "state", state: "s" }, { type: "done", cost_usd: 0 }]);
    const next = send(base, "k1", "checkout");
    const failed = play(next, "k1", [cart, { type: "error", code: "internal", message: "x" }]);
    expect(failed.cart).toBeNull();
    expect(failed.report).toBe(base.report);
    expect(failed.reportTurnId).toBe("p1");
  });

  test("a stream that ends without done or error becomes an internal error", () => {
    const mid = play(sent, "t1", [{ type: "text", delta: "Two" }]);
    const c = reduce(mid, { type: "end", id: "t1" });
    expect(c.turns[0].status).toBe("error");
    expect(c.turns[0].error).toEqual({ code: "internal", message: "The answer was cut off." });
  });

  test("an end after done changes nothing", () => {
    const done = play(sent, "t1", evs(helmetTurn()));
    expect(reduce(done, { type: "end", id: "t1" })).toBe(done);
  });

  test("a stream that ends after a cart event and nothing else puts the cart back", () => {
    const cart = evs(cartChangeTurn()).find((e) => e.type === "cart")!;
    const c = reduce(play(sent, "t1", [cart]), { type: "end", id: "t1" });
    expect(c.cart).toBeNull();
    expect(c.sheet.open).toBe(false);
  });

  test("events for a turn that no longer exists are ignored", () => {
    const c = reduce(sent, { type: "reset" });
    expect(play(c, "t1", evs(helmetTurn()))).toEqual(c);
    expect(reduce(c, { type: "end", id: "t1" })).toEqual(c);
  });

  test("unknown event types are ignored", () => {
    const c = reduce(sent, { type: "event", id: "t1", event: { type: "mystery" } as unknown as ApiEvent });
    expect(c).toEqual(sent);
  });

  test("a stopped turn keeps the server's notice and locks the conversation; its state token is kept; reset clears the lock", () => {
    const MESSAGE = "This chat has been stopped because the last message tried to change how NACK works. Start a new chat to keep shopping.";
    const c = play(sent, "t1", [
      { type: "stopped", message: MESSAGE },
      { type: "state", state: "LOCKED.SIG" },
      { type: "done", cost_usd: 0.0002, trace_id: "x" },
    ]);
    expect(c.locked).toBe(true);
    expect(c.state).toBe("LOCKED.SIG");
    expect(c.turns[0]).toMatchObject({ status: "done", stopped: MESSAGE, answer: "", error: null });
    const fresh = reduce(c, { type: "reset" });
    expect(fresh.locked).toBe(false);
    expect(fresh).toEqual(initialConversation);
  });

  test("a stopped turn is locked at once, before its state and done events", () => {
    const c = play(sent, "t1", [{ type: "stopped", message: "Stopped." }]);
    expect(c.locked).toBe(true);
    expect(c.turns[0].status).toBe("working");
  });

  test("a stopped turn whose stream is then cut off is an ordinary failure: the lock and notice are put back", () => {
    const c = reduce(play(sent, "t1", [{ type: "stopped", message: "Stopped." }]), { type: "end", id: "t1" });
    expect(c.locked).toBe(false);
    expect(c.turns[0]).toMatchObject({ status: "error", stopped: null });
  });

  test("a conversation is not locked unless the server said so", () => {
    expect(initialConversation.locked).toBe(false);
    expect(play(sent, "t1", evs(helmetTurn())).locked).toBe(false);
  });

  test("retry clears the failed turn and sets it working again", () => {
    const failed = play(sent, "t1", [
      { type: "step", label: "A" },
      { type: "text", delta: "partial" },
      { type: "suggest_partners", reason: "r" },
      { type: "error", code: "internal", message: "x" },
    ]);
    const c = reduce(failed, { type: "retry", id: "t1" });
    expect(c.turns[0]).toMatchObject({ status: "working", steps: [], answer: "", citations: [], cards: [], suggestPartners: null, error: null, stopped: null, text: HELMET_Q });
  });

  test("a state event's record is kept on its turn as received; a state without one, or a retry, leaves none (F77)", () => {
    let c = play(sent, "t1", [{ type: "state", state: "S1", record: "REC.SIG" }, { type: "done", cost_usd: 0 }]);
    expect(c.turns[0].record).toBe("REC.SIG");
    expect(c.state).toBe("S1");
    c = play(send(c, "t2"), "t2", [{ type: "state", state: "S2" }, { type: "error", code: "internal", message: "x" }]);
    expect(c.turns[1].record).toBeUndefined();
    c = play(send(c, "t3"), "t3", [{ type: "state", state: "S3", record: "R3" }, { type: "error", code: "internal", message: "x" }]);
    expect(c.turns[2].record).toBe("R3");
    c = reduce(c, { type: "retry", id: "t3" });
    expect(c.turns[2].record).toBeUndefined();
  });

  test("forgetRecords takes every record away and nothing else; with none, it changes nothing", () => {
    const c = play(sent, "t1", [{ type: "state", state: "S1", record: "R1" }, { type: "done", cost_usd: 0 }]);
    const forgot = reduce(c, { type: "forgetRecords" });
    expect(forgot.turns[0]).not.toHaveProperty("record");
    expect({ ...forgot.turns[0], record: "R1" }).toEqual(c.turns[0]);
    expect(forgot.state).toBe("S1");
    expect(reduce(forgot, { type: "forgetRecords" })).toBe(forgot);
  });

  test("remove drops the turn", () => {
    expect(reduce(sent, { type: "remove", id: "t1" }).turns).toEqual([]);
  });

  test("sheet opens and closes, keeping the tab unless a new one is named", () => {
    const open = reduce(initialConversation, { type: "sheet", open: true, tab: "cart" });
    expect(open.sheet).toEqual({ open: true, tab: "cart" });
    expect(reduce(open, { type: "sheet", open: false }).sheet).toEqual({ open: false, tab: "cart" });
  });

  test("the extended-range turn labels its second step and cites a 2023 card", () => {
    const c = play(send(initialConversation, "t1", "text", "mothman plush"), "t1", evs(extendedTurn()));
    expect(c.turns[0].steps.map((s) => s.summary)).toEqual(["No products found", "1 product found"]);
    expect(c.turns[0].cards[0].source).toBe("extended-2023");
  });

  // What the working visuals draw from (Task 17): only what the events carried.
  test("a tool result that names products keeps their ids on its step; one that names none adds nothing", () => {
    const c = play(sent, "t1", evs(helmetTurn()));
    expect(c.turns[0].steps[0].productIds).toEqual(["B01MYTOKV8", "B00M553N6G", "B0714JQV6D", "B0039TJYSS", "B07944PNH6", "B0164GYRBG"]);
    expect(c.turns[0].steps[1].productIds).toEqual(["B01MYTOKV8", "B00M553N6G", "B0039TJYSS"]);
    const none = play(sent, "t1", evs(extendedTurn()).slice(0, 3));
    expect(none.turns[0].steps[0]).not.toHaveProperty("productIds");
  });

  test("a tool result's cards ride on its step, in its order; a result without the field (an older recording) adds none", () => {
    const c = play(sent, "t1", evs(helmetTurn()));
    expect(c.turns[0].steps[0].cards?.map((k) => k.product_id)).toEqual(c.turns[0].steps[0].productIds);
    const old = evs(helmetTurn()).map((e) => (e.type === "tool_result" ? { ...e, cards: undefined } : e));
    const legacy = play(sent, "t1", old);
    expect(legacy.turns[0].steps.every((s) => !("cards" in s))).toBe(true);
    const empty = play(sent, "t1", evs(helmetTurn()).map((e) => (e.type === "tool_result" ? { ...e, cards: [] } : e)));
    expect(empty.turns[0].steps.every((s) => !("cards" in s))).toBe(true);
  });

  test("turnCards: every store card the turn has seen, by ID, steps first, then citations; never a partner's", () => {
    const helmet = play(sent, "t1", evs(helmetTurn())).turns[0];
    expect([...turnCards(helmet).keys()]).toEqual(["B01MYTOKV8", "B00M553N6G", "B0714JQV6D", "B0039TJYSS", "B07944PNH6", "B0164GYRBG"]);
    const partners = play(send(initialConversation, "p1", "partners"), "p1", evs(partnersTurn())).turns[0];
    expect([...turnCards(partners).keys()]).toEqual(["B00M553N6G"]); // the store product it cited, not fx-p2
  });

  test("a partner report lists its merchants, once each, on the partner search's step", () => {
    const merchants = ["Skate Supply Co", "Second Lap Sports", "Ramp Life", "Board Swap", "Little Riders"];
    // The Partners button: a step with no tool call, then the report.
    const button = play(send(initialConversation, "p1", "partners"), "p1", evs(partnersTurn()).slice(0, 2));
    expect(button.turns[0].steps).toEqual([{ label: "Searching partner merchants", done: false, merchants }]);
    // ask_partners in a typed turn: the report follows the call's result.
    const typed = play(send(initialConversation, "t1", "text", "Ask partners for a blue one"), "t1", evs(askPartnersTurn()).slice(0, 4));
    expect(typed.turns[0].steps[0]).toMatchObject({ tool: "ask_partners", summary: "3 partner products found", merchants });
  });

  test("a cart change gives the cart call it answers that product's line", () => {
    const c = play(send(initialConversation, "k1", "checkout"), "k1", evs(checkoutTurn()));
    const [first, second] = c.turns[0].steps;
    expect(first.line).toMatchObject({ card: { product_id: "B01MYTOKV8" }, quantity: 1, unit_price: 33.81, label: "2020 listing" });
    expect(second.line).toMatchObject({ card: { product_id: "fx-p2", merchant: "Ramp Life" }, unit_price: 39.95, label: "partner, today" });
    expect(first.lineGone ?? false).toBe(false);
    // Before its cart arrives, a call has no line.
    const mid = play(send(initialConversation, "k1", "checkout"), "k1", evs(checkoutTurn()).slice(0, 6));
    expect(mid.turns[0].steps[0].line).toBeDefined();
    expect(mid.turns[0].steps[1].line).toBeUndefined();
  });

  test("a removal that leaves the line keeps the line as it is now, not taken out", () => {
    const checkout = play(send(initialConversation, "k1", "checkout"), "k1", evs(checkoutTurn()));
    const two = play(send(checkout, "t2", "text", "Make it two"), "t2", evs(cartChangeTurn()));
    const one = { ...two.cart!, lines: two.cart!.lines.map((l) => (l.card.product_id === "B01MYTOKV8" ? { ...l, quantity: 1 } : l)) };
    const c = play(send(two, "t3", "text", "Just one"), "t3", [
      { type: "step", label: "Removing from your cart" },
      { type: "tool_call", call_id: "r1", name: "cart_remove", arguments: { product_id: "B01MYTOKV8", quantity: 1 } },
      { type: "tool_result", call_id: "r1", name: "cart_remove", summary: "Removed one", product_ids: ["B01MYTOKV8", "fx-p2"] },
      { type: "cart", cart: one },
    ]);
    expect(c.turns[2].steps[0].line).toMatchObject({ quantity: 1, card: { product_id: "B01MYTOKV8" } });
    expect(c.turns[2].steps[0].lineGone ?? false).toBe(false);
  });

  test("a removal keeps the line it took out, from the cart before the change", () => {
    const checkout = play(send(initialConversation, "k1", "checkout"), "k1", evs(checkoutTurn()));
    const c = play(send(checkout, "t2", "text", "Take the partner one out of my cart"), "t2", evs(cartCheckTurn()));
    const [view, remove] = c.turns[1].steps;
    expect(view.line).toBeUndefined();
    expect(remove.line).toMatchObject({ card: { product_id: "fx-p2" }, unit_price: 39.95 });
    expect(remove.lineGone).toBe(true);
  });

  test("the reducer never mutates its input", () => {
    const before = JSON.stringify(sent);
    play(sent, "t1", evs(helmetTurn()));
    expect(JSON.stringify(sent)).toBe(before);
  });
});
