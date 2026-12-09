// The shared step visual (the bench's rows and the opened steps' record), and the timing of a step's words: they come
// no later than its piece, on the working line and in a row's caption alike.
// jsdom runs no animation, so the timing is checked against the page's own stylesheets: every rule that matches a rendered
// caption and sets an animation on it is listed (test/cascade.ts), and only the legible-at-once ink-in, with no delay,
// may be there. A later rule that delayed a caption (`.t-found ~ .t-note { animation-delay: … }`) would fail these tests.
import { cleanup, render } from "@testing-library/react";
import { afterEach, describe, expect, test } from "vitest";
import type { TimedEvent } from "../api/player";
import { checkoutTurn } from "../demo/scripted";
import { initialConversation, reduce, type Step } from "../state/conversation";
import { animationsOn, keyframes, rules } from "../test/cascade";
import { Bench } from "./Bench";
import { StepVisual } from "./StepVisual";

afterEach(cleanup);

const SEARCH: Step = { label: "s", callId: "c", tool: "search", args: { text: "kids helmet" }, summary: "8 products found",
  productIds: ["A", "B", "C", "D", "E", "F", "G", "H"], done: true };
const row = () => document.querySelector<HTMLElement>(".tool")!;
const SHEETS = rules("motion.css", "tools.css", "thread.css");
/** The only animation a step's words may have: legible in their first frame (ink-in), starting at once. */
const AT_ONCE = /^animation: ink-in [\d.]+s var\(--soak\) (backwards|both)$/;
const only = (found: string[], selector: string) => {
  expect(found.map((f) => f.split(" { ")[0])).toEqual([selector]);
  expect(found[0].split(" { ")[1].replace(/ \}$/, "")).toMatch(AT_ONCE);
};

describe("StepVisual", () => {
  test("a step without a tool call draws nothing, unless it is the Partners button's search", () => {
    render(<StepVisual step={{ label: "Double-checking the numbers and sources", done: true }} index={0} />);
    expect(document.querySelector(".tool")).toBeNull();
    render(<StepVisual step={{ label: "Searching partner merchants", done: false }} index={0} />);
    expect(row().dataset.kind).toBe("partners");
  });

  test("the row is for the eye only, as a block or a list item, with its kind, its state and its index's tilt", () => {
    render(<StepVisual step={SEARCH} index={1} />);
    expect([row().tagName, row().getAttribute("aria-hidden"), row().dataset.kind, row().dataset.state]).toEqual(["DIV", "true", "search", "done"]);
    expect(row().style.getPropertyValue("--tilt")).toBe(".45deg");
    cleanup();
    render(<ol><StepVisual as="li" step={{ ...SEARCH, done: false, summary: undefined }} index={4} /></ol>);
    expect([row().tagName, row().dataset.state, row().style.getPropertyValue("--tilt")]).toEqual(["LI", "working", "-.6deg"]);
  });

  test("settled marks the record; the bench's rows are never settled", () => {
    render(<StepVisual step={SEARCH} index={0} settled />);
    expect(row().className).toBe("tool settled");
    cleanup();
    render(<Bench steps={[SEARCH]} />);
    expect(row().classList.contains("settled")).toBe(false);
  });

  test("the bench marks the Partners button's own search as its turn's opening, and nothing else", () => {
    const button: Step = { label: "Searching partner merchants", done: false };
    const typed: Step = { label: "Searching partner merchants", callId: "a", tool: "ask_partners", args: { request: "x" }, done: false };
    render(<Bench steps={[button, typed, SEARCH]} />);
    expect([...document.querySelectorAll<HTMLElement>(".bench .tool")].map((r) => r.dataset.opening ?? null)).toEqual(["true", null, null]);
  });
});

describe("a step's words come no later than its piece", () => {
  test("calls made together: every running row of the batch carries its words, the last one too, until its result's take over", () => {
    // The live API sends a step's `step` and `tool_call` for every call of a model step at once (the prompt asks for
    // independent calls together), and the working line can name only the last; the reducer marks the batch `together`.
    const read: Step = { label: "Reading 4 product listings", callId: "r", tool: "get_products", args: { ids: ["A", "B", "C", "D"] }, done: false, together: true };
    const prices: Step = { label: "Comparing prices", callId: "p", tool: "price_stats", args: { product_id: "A" }, done: false, together: true };
    const { rerender } = render(<Bench steps={[read, prices]} />);
    const notes = () => [...document.querySelectorAll(".bench .tool")].map((r) => r.querySelector(".t-note")?.textContent ?? null);
    expect(notes()).toEqual(["Reading 4 product listings", "Comparing prices"]);
    // Results come in call order; each swaps its row's words for its own, and the rows still running keep theirs.
    rerender(<Bench steps={[{ ...read, summary: "4 listings read", productIds: ["A", "B", "C", "D"], done: true }, prices]} />);
    expect(notes()).toEqual(["4 listings read", "Comparing prices"]);
    // One call at a time (the common case): the working line says it, so the row adds nothing until its result.
    rerender(<Bench steps={[{ ...read, together: undefined }]} />);
    expect(notes()).toEqual([null]);
  });

  test("a result's caption comes with its pieces: the only animation any rule gives it is ink-in, at once", () => {
    for (const step of [
      SEARCH,
      { label: "r", callId: "r", tool: "get_products", args: { ids: ["A", "B", "C", "D"] }, summary: "4 listings read", productIds: ["A", "B", "C", "D"], done: true },
      { label: "p", callId: "p", tool: "price_stats", args: { product_id: "A" }, summary: "12 comparable listings", productIds: Array.from({ length: 12 }, (_, i) => `P${i}`), done: true },
      { label: "f", callId: "f", tool: "facets", args: { field: "brand" }, summary: "25 values found", done: true },
      { label: "a", callId: "a", tool: "ask_partners", args: { request: "x" }, summary: "3 partner products found", done: true },
      { label: "w", callId: "w", tool: "cart_view", args: {}, summary: "2 products in the cart", done: true },
      { label: "Reading 4 product listings", callId: "d", tool: "get_products", args: { ids: ["A"] }, done: false, together: true },
    ] satisfies Step[]) {
      render(<Bench steps={[step]} />);
      const note = row().querySelector<HTMLElement>(".t-note")!;
      expect(note.textContent).toBe(step.summary ?? step.label);
      // Before, each caption waited out its pieces (`--note-delay`, up to 1.5 s for a full tally) before it soaked in.
      expect(note.getAttribute("style")).toBeNull();
      only(animationsOn(note, SHEETS), ".t-note");
      cleanup();
    }
  });

  test("a cart line's words come with its photo, not after it", () => {
    const events: TimedEvent[] = checkoutTurn();
    const conv = events.reduce((c, { event }) => reduce(c, { type: "event", id: "t", event }),
      reduce(initialConversation, { type: "send", turn: { id: "t", kind: "checkout", text: "" } }));
    render(<Bench steps={conv.turns[0].steps} />);
    only(animationsOn(row().querySelector(".ls-text")!, SHEETS), ".ls-text");
  });

  test("ink-in is legible from its first frame: no transparent or blurred start and no hold before it inks", () => {
    const from = keyframes("motion.css", "ink-in");
    expect(from).not.toMatch(/transparent|opacity|blur|\d+%/);
    expect(from).toMatch(/^ from \{ color: var\(--ink3\); text-shadow: [^}]*\} $/);
  });

  test("the record's captions are still: the settled rule stops every animation in it", () => {
    render(<StepVisual step={SEARCH} index={0} settled />);
    const found = animationsOn(row().querySelector(".t-note")!, SHEETS);
    expect(found).toContain(".tool.settled * { animation: none !important }");
  });
});
