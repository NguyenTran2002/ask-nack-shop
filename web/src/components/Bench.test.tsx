import { cleanup, fireEvent, render } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { TimedEvent } from "../api/player";
import type { MessageKind } from "../api/types";
import {
  askPartnersTurn, cartChangeTurn, cartCheckTurn, checkoutTurn, colorsTurn, compareTurn, extendedTurn, figuresTurn, helmetTurn, partnersTurn, photoTurn,
} from "../demo/scripted";
import { initialConversation, reduce, turnCards, type Conversation, type Step } from "../state/conversation";
import { DetailContext, type DetailTarget } from "../state/detail";
import { Bench } from "./Bench";

afterEach(cleanup);

/** A stylesheet's text (Vitest blanks CSS imports, even `?raw`). */
const sheet = (name: string) => readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), "../styles", name), "utf8");

/** Play a scripted stream's first `upTo` events (all by default) into a fresh turn after `conv`; returns the conversation. */
function play(events: TimedEvent[], upTo = events.length, kind: MessageKind = "text", conv: Conversation = initialConversation): Conversation {
  const id = `t${conv.turns.length + 1}`;
  return events.slice(0, upTo).reduce(
    (c, { event }) => reduce(c, { type: "event", id, event }),
    reduce(conv, { type: "send", turn: { id, kind, text: "q" } }),
  );
}
const stepsOf = (conv: Conversation): Step[] => conv.turns.at(-1)!.steps;
/** The products the conversation's last turn has cards for, as TurnView gives them to the bench. */
const cardsOf = (conv: Conversation) => turnCards(conv.turns.at(-1)!);
/** A stream as an older recording made it, before tool results carried cards. */
const withoutCards = (events: TimedEvent[]): TimedEvent[] =>
  events.map((e) => (e.event.type === "tool_result" ? { ...e, event: { ...e.event, cards: undefined } } : e));
/** The index just after the `n`th event of `type` (1-based) in a stream. */
function after(events: TimedEvent[], type: string, n = 1): number {
  let seen = 0;
  const i = events.findIndex(({ event }) => event.type === type && ++seen === n);
  if (i < 0) throw new Error(`no ${type} #${n}`);
  return i + 1;
}

const rows = () => [...document.querySelectorAll<HTMLElement>(".bench .tool")];
const row = (i: number) => rows()[i];
const all = (el: Element, sel: string) => [...el.querySelectorAll<HTMLElement>(sel)];
const note = (el: Element) => el.querySelector(".t-note")?.textContent ?? null;

describe("the bench", () => {
  test("it draws one row per tool call, for the eye only, and nothing for a step without a tool", () => {
    render(<Bench steps={[{ label: "Double-checking the numbers and sources", done: false }]} />);
    expect(document.querySelector(".bench")).toBeNull();
    cleanup();
    render(<Bench steps={stepsOf(play(helmetTurn()))} />);
    expect(rows().map((r) => r.dataset.kind)).toEqual(["search", "prices"]);
    expect(document.querySelector(".bench")!.getAttribute("aria-hidden")).toBe("true");
  });

  test("a search lays its query as a slip; while it runs, faint tags wait; then each product found lands as itself", () => {
    const ev = helmetTurn();
    const at = (n: number) => play(ev, n);
    const { rerender } = render(<Bench steps={stepsOf(at(after(ev, "tool_call")))} cards={cardsOf(at(after(ev, "tool_call")))} />);
    const search = row(0);
    expect(search.dataset.state).toBe("working");
    expect(search.querySelector(".t-slip")!.textContent).toBe("skateboard helmet");
    expect(all(search, ".mini.ghost")).toHaveLength(3);
    expect(note(search)).toBeNull();

    const done = at(after(ev, "tool_result"));
    rerender(<Bench steps={stepsOf(done)} cards={cardsOf(done)} />);
    expect(row(0)).toBe(search); // the same row, now done: nothing is laid twice
    expect(search.dataset.state).toBe("done");
    expect(all(search, ".mini.ghost")).toHaveLength(0);
    const tags = all(search, ".t-found .mini");
    // At most four tags, then "+N".
    expect(tags).toHaveLength(4);
    expect(search.querySelector(".t-more")!.textContent).toBe("+2");
    // Each is the product its result's card names: its photo and its title, in the result's order.
    const result = done.turns[0].steps[0].cards!;
    expect(tags.map((t) => t.classList.contains("real"))).toEqual([true, true, true, true]);
    expect(tags.map((t) => t.querySelector(".mini-title")!.textContent)).toEqual(result.slice(0, 4).map((c) => c.title));
    expect(tags.map((t) => t.querySelector("img")!.getAttribute("src"))).toEqual(result.slice(0, 4).map((c) => c.image_url));
    expect(note(search)).toBe("6 products found");
  });

  test("a result without cards (an older recording) lands blank tags: never invented", () => {
    const ev = withoutCards(helmetTurn());
    const done = play(ev, after(ev, "tool_result"));
    render(<Bench steps={stepsOf(done)} cards={cardsOf(done)} />);
    const tags = all(row(0), ".t-found .mini");
    expect(tags).toHaveLength(4);
    expect(tags.every((t) => !t.classList.contains("real") && t.textContent === "" && !t.querySelector("img"))).toBe(true);
  });

  test("a product on the bench opens the detail view with a click, but is never a Tab stop (the bench is for the eye)", () => {
    const open = vi.fn<(t: DetailTarget) => void>();
    const done = play(helmetTurn());
    render(<DetailContext value={open}><Bench steps={stepsOf(done)} cards={cardsOf(done)} /></DetailContext>);
    const first = all(row(0), ".t-found .mini")[0];
    expect(first.tagName).toBe("BUTTON");
    expect(first.getAttribute("tabindex")).toBe("-1");
    expect(first.hasAttribute("aria-label")).toBe(false); // the bench is hidden from readers as a whole
    fireEvent.click(first);
    expect(open).toHaveBeenCalledWith({ kind: "card", card: done.turns[0].steps[0].cards![0] });
  });

  test("the listings a step reads and the product a comparison is about show as themselves while they run", () => {
    const ev = compareTurn();
    const reading = play(ev, after(ev, "tool_call", 2));
    const { rerender } = render(<Bench steps={stepsOf(reading)} cards={cardsOf(reading)} />);
    // The search found them first, so the cards being read are already the products, before their result.
    const fan = all(row(1), ".fan .card");
    expect(fan.map((c) => c.querySelector(".mini-title")?.textContent)).toEqual([
      "Mongoose Kids Mountain Bike Helmet Zone Collection",
      "Hornit Mini Lids Multi-Sport Helmet with Rear Light | CPSC Certified for Biking, Skateboarding, and Skating | Fully Adjustable for Comfort and Safety",
      "Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small",
    ]);
    const comparing = play(ev, after(ev, "tool_call", 3));
    rerender(<Bench steps={stepsOf(comparing)} cards={cardsOf(comparing)} />);
    expect(row(2).querySelector(".subject .mini-title")!.textContent).toBe("Mongoose Kids Mountain Bike Helmet Zone Collection");
  });

  test("a search by the shopper's photo shows that photo on its slip", () => {
    const ev = photoTurn();
    render(<Bench steps={stepsOf(play(ev, after(ev, "tool_call")))} photo="blob:cubby" />);
    const slip = row(0).querySelector(".t-slip")!;
    expect(slip.querySelector("img")!.getAttribute("src")).toBe("blob:cubby");
    expect(slip.textContent).toBe("");
  });

  test("a search that finds nothing says so, and a search of the extended range names no range", () => {
    render(<Bench steps={stepsOf(play(extendedTurn()))} />);
    expect(all(row(0), ".t-found .mini")).toHaveLength(0);
    expect(note(row(0))).toBe("No products found");
    expect(row(1).querySelector(".t-slip")!.textContent).toBe("mothman plush");
    expect(all(row(1), ".t-found .mini")).toHaveLength(1);
  });

  test("more products than tags show '+N'", () => {
    const step: Step = { label: "s", callId: "c", tool: "search", args: { text: "x" }, summary: "14 products found", done: true,
      productIds: Array.from({ length: 14 }, (_, i) => `P${i}`) };
    render(<Bench steps={[step]} />);
    expect(all(row(0), ".t-found .mini")).toHaveLength(4);
    expect(row(0).querySelector(".t-more")!.textContent).toBe("+10");
  });

  test("reading listings turns one card per listing asked for, and marks the ones read", () => {
    const ev = compareTurn();
    const { rerender } = render(<Bench steps={stepsOf(play(ev, after(ev, "tool_call", 2)))} />);
    const read = row(1);
    expect(read.dataset.kind).toBe("read");
    expect(all(read, ".fan .card")).toHaveLength(3);
    expect(all(read, ".card.read")).toHaveLength(0);
    rerender(<Bench steps={stepsOf(play(ev, after(ev, "tool_result", 2)))} />);
    expect(all(read, ".card.read")).toHaveLength(3);
    expect(note(read)).toBe("3 listings read");
    // A listing the store doesn't have stays unread and pale.
    const missing: Step = { label: "r", callId: "r", tool: "get_products", args: { ids: ["A", "B"] }, summary: "1 listing read, 1 not found", productIds: ["A"], done: true };
    rerender(<Bench steps={[missing]} />);
    expect(all(row(0), ".card.read")).toHaveLength(1);
    expect(all(row(0), ".card.missing")).toHaveLength(1);
  });

  test("a price comparison seeks along a quiet scale, then gathers a dot for each comparable listing", () => {
    const ev = compareTurn();
    const { rerender } = render(<Bench steps={stepsOf(play(ev, after(ev, "tool_call", 3)))} />);
    const prices = row(2);
    expect(prices.dataset.kind).toBe("prices");
    expect(prices.querySelector(".scale-seek")).not.toBeNull();
    expect(all(prices, ".scale-dot")).toHaveLength(0);
    rerender(<Bench steps={stepsOf(play(ev, after(ev, "tool_result", 3)))} />);
    expect(prices.querySelector(".scale-seek")).toBeNull();
    expect(all(prices, ".scale-dot")).toHaveLength(3);
    expect(note(prices)).toBe("3 comparable listings");
    // No figures on the scale: it has no axis and no prices, only one dot per listing.
    expect(prices.querySelector(".scale")!.textContent).toBe("");
  });

  test("a refused comparison draws no dots and says why", () => {
    const refused: Step = { label: "p", callId: "p", tool: "price_stats", args: { product_id: "B01MYTOKV8" }, summary: "No price comparison: no other listing of it", done: true };
    render(<Bench steps={[refused]} />);
    expect(all(row(0), ".scale-dot")).toHaveLength(0);
    expect(note(row(0))).toBe("No price comparison: no other listing of it");
  });

  test("calculate and convert_units ink in the call's figures, then the result from the summary", () => {
    const ev = figuresTurn();
    const { rerender } = render(<Bench steps={stepsOf(play(ev, after(ev, "tool_call", 2)))} />);
    const [convert, calc] = rows();
    expect(convert.dataset.kind).toBe("convert");
    expect(convert.querySelector(".fig-n")!.textContent).toBe("22 in");
    expect(convert.querySelector(".fig-arrow")).not.toBeNull(); // a drawn hairline arrow
    expect(convert.querySelector(".fig-unit")!.textContent).toBe("cm");
    expect(convert.querySelector(".blot")).not.toBeNull();
    expect(calc.querySelector(".figures")!.textContent).toBe("41.92−33.81=");
    expect(calc.querySelector(".blot")).not.toBeNull();

    rerender(<Bench steps={stepsOf(play(ev, after(ev, "tool_result", 2)))} />);
    expect(convert.querySelector(".figures")!.textContent).toBe("22 in55.88 cm");
    expect(convert.querySelector(".fig-result")!.textContent).toBe("55.88 cm");
    expect(convert.querySelector(".fig-unit")).toBeNull();
    expect(calc.querySelector(".figures")!.textContent).toBe("41.92−33.81=8.11");
    expect(calc.querySelector(".fig-result")!.textContent).toBe("8.11");
    expect(calc.querySelector(".blot")).toBeNull();
  });

  test("a calculation the tool refused shows its reason instead of a result", () => {
    const failed: Step = { label: "c", callId: "c", tool: "calculate", args: { op: "ratio", values: [3, 0] }, summary: "ratio cannot divide by zero: b (the second value) is 0.", done: true };
    render(<Bench steps={[failed]} />);
    expect(row(0).querySelector(".fig-result")).toBeNull();
    expect(note(row(0))).toBe("ratio cannot divide by zero: b (the second value) is 0.");
  });

  test("counting values draws a tally mark for each value found", () => {
    const ev = colorsTurn();
    const { rerender } = render(<Bench steps={stepsOf(play(ev, after(ev, "tool_call")))} />);
    const facets = row(0);
    expect(facets.dataset.kind).toBe("facets");
    expect(facets.querySelector(".t-slip")!.textContent).toBe("helmet");
    expect(all(facets, ".stroke.ghost").length).toBeGreaterThan(0);
    rerender(<Bench steps={stepsOf(play(ev, after(ev, "tool_result")))} />);
    expect(all(facets, ".stroke:not(.ghost)")).toHaveLength(6);
    expect(note(facets)).toBe("6 values found");
  });

  test("a partner search visits blank storefronts, then names the merchants its report found", () => {
    const ev = partnersTurn();
    const { rerender } = render(<Bench steps={stepsOf(play(ev, 1, "partners"))} />);
    const partners = row(0);
    expect(partners.dataset.kind).toBe("partners");
    expect(all(partners, ".shop.ghost")).toHaveLength(3);
    expect(partners.querySelector(".hop")).not.toBeNull();
    rerender(<Bench steps={stepsOf(play(ev, 2, "partners"))} />);
    expect(partners.dataset.state).toBe("done");
    expect(all(partners, ".shop:not(.ghost)").map((s) => s.textContent)).toEqual(["Skate Supply Co", "Second Lap Sports", "Ramp Life", "Board Swap"]);
    expect(partners.querySelector(".t-more")!.textContent).toBe("+1");
    expect(partners.querySelector(".hop")).toBeNull();
  });

  test("a refused partner search stops visiting: its storefronts rest and the drop is gone", () => {
    const refused: Step = { label: "Searching partner merchants", callId: "p", tool: "ask_partners", args: { request: "a helmet" },
      summary: "Partner search is off. Only the shopper can turn it on, with the Partners button.", done: true };
    render(<Bench steps={[refused]} />);
    expect(row(0).dataset.state).toBe("done");
    expect(all(row(0), ".shop.ghost")).toHaveLength(3);
    expect(all(row(0), ".shop.ghost.still")).toHaveLength(3);
    expect(row(0).querySelector(".hop")).toBeNull();
    expect(note(row(0))).toMatch(/^Partner search is off/);
  });

  test("a partner report with no merchants says so, instead of leaving a bare row", () => {
    const empty: Step = { label: "Searching partner merchants", done: false, merchants: [] };
    render(<Bench steps={[empty]} />);
    expect(row(0).dataset.state).toBe("done");
    expect(all(row(0), ".shop")).toHaveLength(0);
    expect(row(0).querySelector(".t-more")).toBeNull();
    expect(note(row(0))).toBe("No partner offers found");
    cleanup();
    // ask_partners says it in its own summary: no second note.
    const typed: Step = { label: "Searching partner merchants", callId: "a", tool: "ask_partners", args: { request: "a helmet" },
      summary: "No partner products found", done: true, merchants: [] };
    render(<Bench steps={[typed]} />);
    expect(all(row(0), ".t-note").map((n) => n.textContent)).toEqual(["No partner products found"]);
  });

  test("reading listings with no ids named lays one card, not a made-up hand", () => {
    const read: Step = { label: "Reading listings", callId: "r", tool: "get_products", args: {}, done: false };
    render(<Bench steps={[read]} />);
    expect(all(row(0), ".fan .card")).toHaveLength(1);
  });

  test("past their caps, the tally and the scale say how many more", () => {
    const facets: Step = { label: "f", callId: "f", tool: "facets", args: { field: "brand" }, summary: "31 values found", done: true };
    const prices: Step = { label: "p", callId: "p", tool: "price_stats", args: { product_id: "A" }, summary: "15 comparable listings",
      productIds: Array.from({ length: 15 }, (_, i) => `P${i}`), done: true };
    render(<Bench steps={[facets, prices]} />);
    expect(all(row(0), ".stroke")).toHaveLength(25);
    expect(row(0).querySelector(".t-more")!.textContent).toBe("+6");
    expect(all(row(1), ".scale-dot")).toHaveLength(12);
    expect(row(1).querySelector(".t-more")!.textContent).toBe("+3");
  });

  test("ask_partners shows its request as a slip and its summary", () => {
    render(<Bench steps={stepsOf(play(askPartnersTurn(), 4))} />);
    expect(row(0).querySelector(".t-slip")!.textContent).toBe("a blue kids helmet");
    // After a request slip, two merchants fit the row beside the caption, then "+N".
    expect(all(row(0), ".shop:not(.ghost)").map((s) => s.textContent)).toEqual(["Skate Supply Co", "Second Lap Sports"]);
    expect(row(0).querySelector(".t-more")!.textContent).toBe("+3");
    expect(note(row(0))).toBe("3 partner products found");
  });

  test("adding to the cart slides the product's line into the cart slip, with its photo, price and listing year", () => {
    const ev = checkoutTurn();
    const { rerender } = render(<Bench steps={stepsOf(play(ev, after(ev, "tool_call", 2), "checkout"))} />);
    const [first, second] = rows();
    expect(first.dataset.kind).toBe("cart");
    expect(first.querySelector(".cart-slip")).not.toBeNull();
    // Before the cart arrives, the line is blank paper: no title, price or photo.
    expect(first.querySelector(".line-slip.blank")).not.toBeNull();
    expect(first.querySelector(".line-slip")!.textContent).toBe("");

    rerender(<Bench steps={stepsOf(play(ev, after(ev, "cart", 2), "checkout"))} />);
    const line = first.querySelector(".line-slip")!;
    expect(line.classList.contains("blank")).toBe(false);
    expect(line.querySelector(".ls-title")!.textContent).toBe("Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small");
    // "× 1" and the price: no listing year beside a store line's price.
    expect(line.querySelector(".ls-meta")!.textContent).toBe("× 1 $33.81");
    expect(line.querySelector(".ls-price")!.textContent).toBe("$33.81");
    expect(line.classList.contains("out")).toBe(false);
    expect(line.querySelector("img")!.getAttribute("src")).toBe("https://images-na.ssl-images-amazon.com/images/I/41NMWCDiVtL.jpg");
    expect(second.querySelector(".ls-meta")!.textContent).toBe("× 1 $39.95 Sold by Ramp Life");
  });

  test("the bench's cart line and the cart sheet's lines share no class, so neither sheet restyles the other", () => {
    // tools.css loads after cart.css, so a shared class name at equal specificity would restyle the cart's lines.
    const classes = (css: string) => new Set(css.replace(/\/\*[\s\S]*?\*\//g, "").match(/\.[a-z][\w-]*/gi) ?? []);
    const bench = classes(sheet("tools.css"));
    expect([...classes(sheet("cart.css"))].filter((c) => bench.has(c))).toEqual([]);
    const checkout = play(checkoutTurn(), undefined, "checkout");
    render(<Bench steps={stepsOf(checkout)} />);
    const slip = row(0).querySelector(".line-slip")!;
    expect(all(slip, "[class]").map((el) => el.className).filter((c) => /^line-(photo|title|price)$/.test(c))).toEqual([]);
    expect(slip.querySelector(".ls-photo img")).not.toBeNull();
  });

  test("removing a line slides it out; checking the cart shows its summary", () => {
    const checkout = play(checkoutTurn(), undefined, "checkout");
    render(<Bench steps={stepsOf(play(cartCheckTurn(), undefined, "text", checkout))} />);
    const [view, remove] = rows();
    expect(view.querySelector(".line-slip")).toBeNull();
    expect(note(view)).toBe("2 products in the cart; cart total $73.76");
    expect(remove.querySelector(".line-slip.gone .ls-title")!.textContent).toBe("Triple Eight Sweatsaver Helmet - Black Rubber (Small)");
  });

  test("a removal that leaves the line slides it out of the cart with what is left, never in like an add", () => {
    const checkout = play(checkoutTurn(), undefined, "checkout");
    const two = play(cartChangeTurn(), undefined, "text", checkout); // the Zest one is now × 2
    const one = { ...two.cart!, lines: two.cart!.lines.map((l) => (l.card.product_id === "B01MYTOKV8" ? { ...l, quantity: 1 } : l)) };
    const removed = play([
      { t: 300, event: { type: "step", label: "Removing from your cart" } },
      { t: 600, event: { type: "tool_call", call_id: "r1", name: "cart_remove", arguments: { product_id: "B01MYTOKV8", quantity: 1 } } },
      { t: 900, event: { type: "tool_result", call_id: "r1", name: "cart_remove", summary: "Removed one", product_ids: ["B01MYTOKV8", "fx-p2"] } },
      { t: 900, event: { type: "cart", cart: one } },
    ], undefined, "text", two);
    render(<Bench steps={stepsOf(removed)} />);
    const line = row(0).querySelector(".line-slip")!;
    expect(line.classList.contains("out")).toBe(true);
    expect(line.classList.contains("gone")).toBe(false); // still in the cart: not struck through
    expect(line.querySelector(".ls-meta")!.textContent).toBe("× 1 $33.81");
  });

  test("a cart call refused without a line keeps its blank slip and shows the reason", () => {
    const refused: Step = { label: "a", callId: "a", tool: "cart_add", args: { product_id: "B07944PNH6" }, summary: "That listing has a price range", done: true };
    render(<Bench steps={[refused]} />);
    expect(row(0).querySelector(".line-slip.blank")).not.toBeNull();
    expect(note(row(0))).toBe("That listing has a price range");
  });

  test("a tool the page doesn't know still gets a calm piece and its summary", () => {
    const step: Step = { label: "Working on it", callId: "w", tool: "lookup_weather", args: { city: "Chicago" }, done: false };
    const { rerender } = render(<Bench steps={[step]} />);
    expect(row(0).dataset.kind).toBe("other");
    expect(row(0).querySelector(".blot")).not.toBeNull();
    rerender(<Bench steps={[{ ...step, summary: "Sunny", done: true }]} />);
    expect(row(0).querySelector(".blot")).toBeNull();
    expect(note(row(0))).toBe("Sunny");
  });

  test("past four rows, the bench keeps its height and the oldest rows slip out of view", () => {
    const steps: Step[] = Array.from({ length: 6 }, (_, i) => ({ label: "s", callId: `c${i}`, tool: "calculate", args: { op: "sum", values: [i, 1] }, done: false }));
    const { rerender } = render(<Bench steps={steps.slice(0, 3)} />);
    const bench = document.querySelector<HTMLElement>(".bench")!;
    expect([bench.style.getPropertyValue("--rows"), bench.style.getPropertyValue("--off")]).toEqual(["3", "0"]);
    expect(bench.dataset.over).toBeUndefined();
    rerender(<Bench steps={steps} />);
    expect([bench.style.getPropertyValue("--rows"), bench.style.getPropertyValue("--off")]).toEqual(["4", "2"]);
    // Overflowing, the old rows fade out under the bench's top edge (a mask), not through the working line.
    expect(bench.dataset.over).toBe("true");
    expect(rows().map((r) => r.classList.contains("gone"))).toEqual([true, true, false, false, false, false]);
  });

  test("leaving, the bench lifts its visible rows away one after another", () => {
    render(<Bench steps={stepsOf(play(helmetTurn()))} leaving />);
    expect(document.querySelector(".bench")!.classList.contains("leaving")).toBe(true);
    expect(rows().map((r) => r.style.getPropertyValue("--j"))).toEqual(["0", "1"]);
  });
});

describe("rows scrolled off the bench (fix round 1)", () => {
  test("are gone for the pointer and the Tab key too: no click meant for the print or the working line lands on them", () => {
    const steps: Step[] = Array.from({ length: 6 }, (_, i) => ({
      label: "s", callId: `c${i}`, tool: "search", args: { text: `q${i}` }, summary: "1 product found", done: true, productIds: ["B01MYTOKV8"],
    }));
    render(<Bench steps={steps} />);
    expect(rows().map((r) => r.classList.contains("gone"))).toEqual([true, true, false, false, false, false]);
    const rule = /\.bench \.tool\.gone \{([^}]*)\}/.exec(sheet("tools.css").replace(/\/\*[\s\S]*?\*\//g, ""))?.[1] ?? "";
    expect(rule).toMatch(/opacity: 0/);
    expect(rule).toMatch(/visibility: hidden/); // out of hit-testing and focus, once faded
    expect(rule).toMatch(/pointer-events: none/);
    expect(rule).toMatch(/visibility 0s linear \.35s/);
  });
});
