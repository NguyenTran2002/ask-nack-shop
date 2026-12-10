import { cleanup, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { TimedEvent } from "../api/player";
import type { MessageKind } from "../api/types";
import { checkoutTurn, compareTurn, figuresTurn, partnersTurn, photoTurn } from "../demo/scripted";
import { initialConversation, reduce, turnCards, type Step, type Turn } from "../state/conversation";
import { DetailContext, type DetailTarget } from "../state/detail";
import { Bench } from "./Bench";
import { Steps } from "./Steps";

afterEach(cleanup);

const STEPS: Step[] = [
  { label: "Searching partner merchants", done: true },
  { label: "Adding to your cart", callId: "c1", tool: "cart_add", args: { product_id: "B01MYTOKV8", quantity: 1 }, summary: "Added", done: true },
];

/** A whole scripted turn, as the reducer leaves it once it is done. */
function turnOf(events: TimedEvent[], kind: MessageKind = "text"): Turn {
  const conv = events.reduce((c, { event }) => reduce(c, { type: "event", id: "t", event }),
    reduce(initialConversation, { type: "send", turn: { id: "t", kind, text: "q" } }));
  return conv.turns[0];
}
const stepsOf = (events: TimedEvent[], kind: MessageKind = "text"): Step[] => turnOf(events, kind).steps;
/** A row's pieces, less what differs on purpose between the bench and the record: a product is a Tab stop named by its
 *  title only in the record. */
const pieces = (row: HTMLElement) => row.innerHTML.replace(/ (tabindex="-1"|aria-label="[^"]*"|aria-haspopup="dialog")/g, "");

const toggle = () => screen.getByRole("button", { name: /^\d+ steps?$/ });
const body = () => document.getElementById(toggle().getAttribute("aria-controls")!)!;
const items = () => within(body()).getAllByRole("listitem");
const sheet = (name: string) => readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), "../styles", name), "utf8");

describe("Steps", () => {
  test("open, each step is its words, then the piece the bench drew for it; a step the bench drew nothing for is its words alone", () => {
    const repair: Step = { label: "Double-checking the numbers and sources", done: true };
    render(<Steps steps={[...stepsOf(compareTurn()), repair]} initiallyOpen />);
    const [search, read, prices, words] = items();
    expect(search.querySelector(".s-label")!.textContent).toBe('Searching the store for "kids helmet"');
    expect(search.querySelector(".tool")!.getAttribute("data-kind")).toBe("search");
    expect(read.querySelector(".tool")!.getAttribute("data-kind")).toBe("read");
    expect(prices.querySelector(".tool")!.getAttribute("data-kind")).toBe("prices");
    // The repair round has no piece on the bench, so here it is its words alone, in the list's own type.
    expect(words.querySelector(".tool")).toBeNull();
    expect(words.textContent).toBe("Double-checking the numbers and sources");
  });

  test("no monospace anywhere: no code, no call written out, no JSON", () => {
    render(<Steps steps={[...stepsOf(compareTurn()), ...STEPS]} initiallyOpen />);
    expect(body().querySelector("code, pre, kbd, samp")).toBeNull();
    expect(body().textContent).not.toMatch(/[a-z_]+\(|[{}[\]]|→/);
    expect(sheet("thread.css")).not.toMatch(/--mono/);
  });

  test("the words are text for readers, the result's included; the pieces are hidden from them, as the bench's are", () => {
    render(<Steps steps={stepsOf(compareTurn())} initiallyOpen />);
    const [search] = items();
    const row = search.querySelector<HTMLElement>(".tool")!;
    // The row draws "5 products found" for the eye; readers get the same words beside the step's own.
    expect(row.querySelector(".t-note")!.textContent).toBe("5 products found");
    expect(row.querySelector(".t-note")!.getAttribute("aria-hidden")).toBe("true");
    const heard = (el: Node): string => (el.nodeType === Node.TEXT_NODE ? el.textContent ?? ""
      : (el as Element).closest("[aria-hidden]") || (el as Element).tagName === "BUTTON" ? "" : [...el.childNodes].map(heard).join(""));
    expect([...search.childNodes].map(heard).join("")).toBe('Searching the store for "kids helmet": 5 products found');
  });

  test("each product in the record is a button named by its title that opens the product detail view", async () => {
    const open = vi.fn<(t: DetailTarget) => void>();
    const turn = turnOf(compareTurn());
    render(<DetailContext value={open}><Steps steps={turn.steps} cards={turnCards(turn)} initiallyOpen /></DetailContext>);
    const [search, read, prices] = items();
    const names = (li: HTMLElement) => within(li).queryAllByRole("button").map((b) => b.getAttribute("aria-label"));
    const found = turn.steps[0].cards!.slice(0, 4).map((c) => c.title);
    expect(names(search)).toEqual(found);
    expect(names(read)).toHaveLength(3);
    expect(names(prices)).toEqual(["Mongoose Kids Mountain Bike Helmet Zone Collection"]);
    const first = within(search).getAllByRole("button")[0];
    expect(first.hasAttribute("tabindex")).toBe(false);
    expect(first.getAttribute("aria-haspopup")).toBe("dialog");
    await userEvent.setup().click(first);
    expect(open).toHaveBeenCalledWith({ kind: "card", card: turn.steps[0].cards![0] });
  });

  test("a calculation reads its numbers, as drawn, not just its result", () => {
    const refused: Step = { label: "Calculating", callId: "x", tool: "calculate", args: { op: "ratio", values: [3, 0] },
      summary: "ratio cannot divide by zero: b (the second value) is 0.", done: true };
    render(<Steps steps={[...stepsOf(figuresTurn()), refused]} initiallyOpen />);
    const heard = (li: HTMLElement) => li.querySelector(".visually-hidden")!.textContent;
    const [convert, calc, failed] = items();
    expect(heard(convert)).toBe(": 22 in = 55.88 cm");
    expect(heard(calc)).toBe(": 41.92 − 33.81 = 8.11");
    expect(calc.querySelector(".figures")!.textContent).toBe("41.92−33.81=8.11"); // what the eye sees, the same figures
    // A refused calculation has no result to draw: readers get its reason.
    expect(heard(failed)).toBe(": ratio cannot divide by zero: b (the second value) is 0.");
  });

  test("each piece is the bench's own, at rest: the same markup, tilt and torn edges as the bench's finished row", () => {
    for (const [events, kind] of [[compareTurn(), "text"], [checkoutTurn(), "checkout"], [partnersTurn(), "partners"]] as const) {
      const turn = turnOf(events, kind);
      render(<Bench steps={turn.steps} cards={turnCards(turn)} />);
      const bench = [...document.querySelectorAll<HTMLElement>(".bench .tool")];
      const benchRows = bench.map((r) => [r.dataset.kind, r.dataset.state, r.style.getPropertyValue("--tilt"), pieces(r)]);
      cleanup();
      render(<Steps steps={turn.steps} cards={turnCards(turn)} initiallyOpen />);
      const rows = [...body().querySelectorAll<HTMLElement>(".tool")];
      expect(rows.map((r) => [r.dataset.kind, r.dataset.state, r.style.getPropertyValue("--tilt"), pieces(r)])).toEqual(benchRows);
      // A record, not a performance: every row is settled (tools.css stills its pieces).
      expect(rows.every((r) => r.classList.contains("settled"))).toBe(true);
      cleanup();
    }
  });

  test("a step keeps its place among the drawn steps, so a step without a piece before it shifts nothing", () => {
    const [search] = stepsOf(compareTurn());
    render(<Steps steps={[{ label: "Double-checking the numbers and sources", done: true }, search]} initiallyOpen />);
    render(<Bench steps={[search]} />);
    const [record, bench] = [...document.querySelectorAll<HTMLElement>(".tool")];
    expect(record.style.getPropertyValue("--tilt")).toBe(bench.style.getPropertyValue("--tilt"));
    expect(pieces(record)).toBe(pieces(bench));
  });

  test("a search by the shopper's photo shows that photo on its slip, as the bench did", () => {
    render(<Steps steps={stepsOf(photoTurn())} initiallyOpen photo="blob:cubby" />);
    const slip = items()[0].querySelector(".t-slip")!;
    expect(slip.querySelector("img")!.getAttribute("src")).toBe("blob:cubby");
  });

  test("the record stills its pieces: nothing lands, inks in or loops again inside a settled row", () => {
    const css = sheet("tools.css").replace(/\/\*[\s\S]*?\*\//g, "");
    const rule = /\.tool\.settled \*, \.tool\.settled \*::before, \.tool\.settled \*::after \{([^}]*)\}/.exec(css);
    expect(rule?.[1]).toMatch(/animation: none !important/);
    expect(rule?.[1]).toMatch(/transition: none !important/);
    // The bench's own drops and thread are the bench's: the steps list strings its rows on its own.
    expect(css).not.toMatch(/(^|\n|\})\s*\.tool::(before|after)/);
  });

  test("the record keeps every word: a row wraps rather than squeezing or cutting its caption, wide and on a phone", () => {
    // jsdom lays nothing out, so the layout's rules are the guard (the screenshots in the report show the result).
    const css = (name: string) => sheet(name).replace(/\/\*[\s\S]*?\*\//g, "");
    expect(css("thread.css")).toMatch(/\.steps-list \.tool \{ flex-wrap: wrap; row-gap: 8px; height: auto; min-height: 60px;/);
    const narrow = css("narrow.css");
    expect(narrow).toMatch(/\.steps-list \.tool \.t-note \{ flex-basis: 100%; max-width: none; \}/);
    expect(narrow).toMatch(/\.steps-list \.tool \.shops, \.steps-list \.tool \.figures, \.steps-list \.tool \.t-found \{ flex: 0 1 auto; flex-wrap: wrap;/);
    // The bench keeps one line a row: on a phone its caption takes a line under the pieces in a wider pitch, and its
    // thread follows the pitch; in a crowded partner row the slips give way before the caption.
    expect(narrow).toMatch(/\.bench \{ --pitch: 96px; \}/);
    expect(narrow).toMatch(/\.bench \.tool \.t-note \{ position: absolute; left: 25px; right: 0; top: calc\(100% \+ 4px\);/);
    const tools = css("tools.css");
    expect(tools).toMatch(/\.bench \.tool \+ \.tool \{ margin-top: calc\(var\(--pitch\) - 60px\); \}/);
    expect(tools).toMatch(/height: calc\(var\(--pitch\) - 13px\)/);
    expect(tools).toMatch(/\.tool\[data-kind="partners"\] \.t-note \{ flex: none; \}/);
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

  test("each item carries its index, so the rows come in one after another", () => {
    render(<Steps steps={STEPS} initiallyOpen />);
    expect(items().map((li) => li.style.getPropertyValue("--i"))).toEqual(["0", "1"]);
  });
});
