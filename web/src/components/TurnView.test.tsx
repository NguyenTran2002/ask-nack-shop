import { act, cleanup, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { Step, Turn } from "../state/conversation";
import { DetailContext, type DetailTarget } from "../state/detail";
import { animationsOn, keyframes, rules } from "../test/cascade";
import { setReducedMotion } from "../test/setup";
import { Thread, type ThreadProps } from "./Thread";
import { FOLD_ANSWER_MS, FOLD_MS, TurnView, type TurnViewProps } from "./TurnView";

const SEARCH: Step = {
  label: 'Searching the store for "skateboard helmet"', callId: "c1", tool: "search",
  args: { text: "skateboard helmet" }, summary: "6 products found", done: true,
};
const PRICES: Step = {
  label: "Comparing prices…", callId: "c2", tool: "price_stats",
  args: { product_id: "B01MYTOKV8" }, summary: "3 comparable listings", done: true,
};

function turn(over: Partial<Turn> = {}): Turn {
  return {
    id: "t1", kind: "text", text: "A skateboard helmet under $40?", steps: [], answer: "", citations: [], cards: [],
    suggestPartners: null, status: "working", error: null, stopped: null,
    before: { state: null, partnersOn: false, locked: false, report: null, reportTurnId: null, cart: null, cartTurnId: null },
    ...over,
  };
}

const handlers = () => ({ partnersOn: false, onRetry: vi.fn(), onEdit: vi.fn(), onRestart: vi.fn(), onSearchPartners: vi.fn() });

function view(t: Turn, over: Partial<TurnViewProps> = {}) {
  return <TurnView turn={t} index={0} latest {...handlers()} {...over} />;
}
const thread = (turns: Turn[], over: Partial<ThreadProps> = {}) => <Thread turns={turns} {...handlers()} {...over} />;

const SHEETS = rules("motion.css", "tools.css", "thread.css");
const status = () => screen.getByRole("status");
/** The working line as it is drawn (the line itself is hidden from readers; the thread's status region speaks for it). */
const line = () => document.querySelector(".ticker") as HTMLElement;
const lineText = () => line().querySelector(".tick-text") as HTMLElement;

beforeEach(() => setReducedMotion(false));
afterEach(() => {
  cleanup();
  setReducedMotion(false);
});

describe("TurnView", () => {
  test("a working turn shows the latest step label with an ellipsis in a status region", async () => {
    render(thread([turn({ steps: [{ label: "Looking at your photo", done: true }, { ...SEARCH, summary: undefined, done: false }] })]));
    await waitFor(() => expect(status().textContent).toBe('Searching the store for "skateboard helmet"…'));
    expect(lineText().textContent).toBe('Searching the store for "skateboard helmet"…');
    // One voice: the drawn line is hidden from readers, so the label is not read twice.
    expect(line().getAttribute("aria-hidden")).toBe("true");
    expect(screen.getAllByRole("status")).toHaveLength(1);
    // While NACK works, the steps stay folded away.
    expect(screen.queryByRole("button", { name: /steps?$/ })).toBeNull();
  });

  test("before any step, the working line says what NACK is doing for the turn's kind", () => {
    const cases: [Partial<Turn>, string][] = [
      [{ kind: "text" }, "Reading your question…"],
      [{ kind: "text", photo: { preview: "blob:cubby", data: "DATA" } }, "Looking at your photo…"],
      [{ kind: "partners", text: "" }, "Searching partner merchants…"],
      [{ kind: "checkout", text: "" }, "Looking over your conversation…"],
    ];
    for (const [over, words] of cases) {
      render(view(turn(over)));
      expect(lineText().textContent).toBe(words);
      cleanup();
    }
  });

  test("with reduced motion the working line swaps text without the swap class", () => {
    const { rerender } = render(view(turn({ steps: [SEARCH] })));
    // Motion on: each label inks in.
    expect(lineText().classList.contains("swap")).toBe(true);

    act(() => setReducedMotion(true));
    rerender(view(turn({ steps: [SEARCH, { ...PRICES, done: false }] })));
    expect(lineText().textContent).toBe("Comparing prices…");
    expect(lineText().classList.contains("swap")).toBe(false);
    expect(lineText().classList.contains("tick-text")).toBe(true);
  });

  test("a label that repeats the one shown does not ink in again", () => {
    // The partner turn opens with "Searching partner merchants…", and the server's first step says the same.
    const opening = turn({ kind: "partners", text: "" });
    const { rerender } = render(view(opening));
    const shown = lineText();
    rerender(view({ ...opening, steps: [{ label: "Searching partner merchants", done: false }] }));
    expect(lineText()).toBe(shown);

    rerender(view({ ...opening, steps: [{ label: "Searching partner merchants", done: true }, { label: "Comparing prices", done: false }] }));
    expect(lineText()).not.toBe(shown);
    expect(lineText().textContent).toBe("Comparing prices…");
  });

  test("a finished turn folds its steps into 'N steps' and opens them on click", async () => {
    render(view(turn({ status: "done", steps: [SEARCH, PRICES], answer: "Two helmets fit under $40." })));
    expect(document.querySelector(".ticker")).toBeNull();

    const toggle = screen.getByRole("button", { name: "2 steps" });
    expect(toggle.getAttribute("aria-expanded")).toBe("false");
    await userEvent.setup().click(toggle);
    expect(toggle.getAttribute("aria-expanded")).toBe("true");

    const list = document.getElementById(toggle.getAttribute("aria-controls")!)!;
    const [first, second] = within(list).getAllByRole("listitem");
    expect(within(first).getByText('Searching the store for "skateboard helmet"')).toBeTruthy();
    // Under its words, the piece the bench drew for it, at rest: its query slip and caption for the eye only (this step's
    // result brought no cards, so its tags are blank and nothing in the row is a control).
    const row = first.querySelector<HTMLElement>(".tool.settled")!;
    expect(row.dataset.kind).toBe("search");
    expect(row.querySelector(".t-slip")!.getAttribute("aria-hidden")).toBe("true");
    expect(row.querySelector(".t-slip")!.textContent).toBe("skateboard helmet");
    expect(row.querySelector(".t-note")!.textContent).toBe("6 products found");
    expect(within(row).queryAllByRole("button")).toHaveLength(0);
    // A finished step reads without its working ellipsis.
    expect(within(second).getByText("Comparing prices")).toBeTruthy();
    expect(second.querySelector<HTMLElement>(".tool")!.dataset.kind).toBe("prices");
    // No call written out in monospace any more.
    expect(list.querySelector("code")).toBeNull();
    expect(list.textContent).not.toMatch(/search\(|price_stats\(/);
  });

  test("a turn's photo reaches its opened steps, so a search by photo shows it on its slip as the bench did", () => {
    const byPhoto: Step = { label: "Searching by your photo", callId: "c1", tool: "search", args: { use_shopper_photo: true },
      summary: "4 products found", productIds: ["A", "B", "C", "D"], done: true };
    render(view(turn({ status: "done", steps: [byPhoto], answer: "Two fit.", photo: { preview: "blob:cubby", data: "x" } }), { stepsOpen: true }));
    expect(document.querySelector(".steps .t-slip img")!.getAttribute("src")).toBe("blob:cubby");
  });

  test("a step's words reach the working line in the same render as its piece on the bench, legible at once", () => {
    // The live API sends a step's `step` and `tool_call` back to back. Two guards: the label comes in the same render as
    // the row (no dwell timer or deferred label in the components), and the only animation any of the page's rules give
    // the label is ink-in, legible from its first frame, with no delay (jsdom runs no animation, so the stylesheets are
    // matched against the rendered label: test/cascade.ts). Before, ink-in held the words transparent for 330 ms.
    const { rerender } = render(view(turn({ steps: [] })));
    expect(document.querySelector(".bench")).toBeNull();
    rerender(view(turn({ steps: [{ ...SEARCH, summary: undefined, done: false }] })));
    expect(lineText().textContent).toBe('Searching the store for "skateboard helmet"…');
    expect(document.querySelectorAll(".bench .tool")).toHaveLength(1);
    expect(animationsOn(lineText(), SHEETS)).toEqual([".tick-text.swap { animation: ink-in 1.1s var(--soak) both }"]);
    expect(keyframes("motion.css", "ink-in")).not.toMatch(/transparent|opacity|blur|\d+%/);
  });

  test("on a later turn the opening words wait unseen for the scroll, then come in legible, and the Partners row waits with them", () => {
    const first = turn({ status: "done", steps: [SEARCH], answer: "Two fit." });
    const partners = turn({ id: "t2", kind: "partners", text: "", steps: [{ label: "Searching partner merchants", done: false }] });
    render(<>{view(first, { latest: false })}<TurnView turn={partners} index={1} latest {...handlers()} /></>);
    const second = document.querySelectorAll(".turn")[1];
    const words = second.querySelector(".tick-text")!;
    expect(words.textContent).toBe("Searching partner merchants…");
    // Hidden for the wait (a legible start would show them before their stamp), then legible at once.
    expect(animationsOn(words, SHEETS)).toEqual([
      ".tick-text.swap { animation: ink-in 1.1s var(--soak) both }",
      ".turn + .turn .tick-text.swap.opening { animation: appear 1ms .3s backwards, ink-in 1.1s var(--soak) .3s both }",
    ]);
    // The row says the same words: it waits as long, and only then fades in, never before them.
    expect(animationsOn(second.querySelector(".bench .tool")!, SHEETS))
      .toEqual([".turn + .turn .bench:not(.leaving) .tool[data-opening] { animation: appear .5s var(--soak) .3s backwards }"]);
    expect(animationsOn(second.querySelector(".tick-mark")!, SHEETS))
      .toEqual([".tick-mark { animation: soak .6s var(--soak) backwards }", ".turn + .turn .tick-mark { animation-delay: .3s }"]);
  });

  test("a finished turn without steps shows neither a working line nor a steps toggle", () => {
    render(view(turn({ status: "done", answer: "Hello." })));
    expect(document.querySelector(".ticker")).toBeNull();
    expect(screen.queryByRole("button", { name: /steps?$/ })).toBeNull();
  });

  test("pressed turns show a stamp named for the button", () => {
    const { rerender } = render(view(turn({ kind: "partners", text: "", status: "done" })));
    const stamp = screen.getByRole("img", { name: "You pressed Partners" });
    expect(stamp.textContent).toBe("Partners");
    expect(screen.queryByText("Search partner merchants")).toBeNull();

    rerender(view(turn({ kind: "checkout", text: "", status: "done" })));
    expect(screen.getByRole("img", { name: "You pressed Checkout" }).textContent).toBe("Checkout");
  });

  test("stamps tilt a little differently from turn to turn, within a degree of -2°", () => {
    const stamps = [1, 2, 3, 4].map((i) => turn({ id: `t${i}`, kind: i % 2 ? "partners" : "checkout", text: "", status: "done" }));
    render(thread(stamps));
    const tilts = screen.getAllByRole("img", { name: /^You pressed/ }).map((s) => parseFloat(s.style.getPropertyValue("--tilt")));
    for (const tilt of tilts) {
      expect(tilt).toBeGreaterThanOrEqual(-3);
      expect(tilt).toBeLessThanOrEqual(-1);
    }
    expect(new Set(tilts).size).toBe(tilts.length);
  });

  test("the slip shows the shopper's text and photo, as a print that opens it full size", async () => {
    const open = vi.fn<(t: DetailTarget) => void>();
    render(<DetailContext value={open}>{view(turn({ text: "Is this cubby a good price?", photo: { preview: "blob:cubby", data: "DATA" } }))}</DetailContext>);
    expect(screen.getByText("You")).toBeTruthy();
    expect(screen.getByText("Is this cubby a good price?")).toBeTruthy();
    expect(screen.getByRole("img", { name: "Your photo" }).getAttribute("src")).toBe("blob:cubby");
    const print = screen.getByRole("button", { name: "Your photo, open full size" });
    expect(print.className).toBe("q-print");
    await userEvent.setup().click(print);
    expect(open).toHaveBeenCalledWith({ kind: "photo", src: "blob:cubby" });
  });

  test("a photo sent without words shows the photo alone on the slip", () => {
    render(view(turn({ text: "", photo: { preview: "blob:cubby", data: "DATA" } })));
    const slip = screen.getByRole("img", { name: "Your photo" }).closest(".q-body")!;
    expect(slip.querySelector("p")).toBeNull();
    expect(lineText().textContent).toBe("Looking at your photo…");
  });
});

describe("the working visuals (Task 17)", () => {
  const CARD = {
    product_id: "B01MYTOKV8", source: "project-2020" as const, title: "Zest Rubber", price_low: 33.81, price_high: 33.81,
    listed_year: 2020, image_url: null, inferred_fields: [],
  };
  const working = () => turn({ steps: [SEARCH, { ...PRICES, done: false }] });
  const bench = () => document.querySelector<HTMLElement>(".bench");
  const article = () => document.querySelector<HTMLElement>("article.turn")!;

  afterEach(() => vi.useRealTimers());

  test("while NACK works, its tool calls lie on the bench under the working line, in one block", () => {
    render(view(working()));
    const work = document.querySelector(".work")!;
    expect(work.firstElementChild!.classList.contains("ticker")).toBe(true);
    expect(work.lastElementChild).toBe(bench());
    expect(bench()!.classList.contains("leaving")).toBe(false);
  });

  test("when the answer lands, the bench lifts away in place, the answer takes its place, then the bench is gone", () => {
    vi.useFakeTimers();
    const { rerender } = render(view(working()));
    rerender(view({ ...working(), answer: "Two fit." }));
    // Out of the flow, so the answer sits where the bench began; the working line stays until NACK is done.
    expect(bench()!.classList.contains("leaving")).toBe(true);
    expect(document.querySelector(".work .ticker")).not.toBeNull();
    expect(article().dataset.folded).toBe("true");
    expect(document.querySelector(".answer")).not.toBeNull();

    rerender(view({ ...working(), status: "done", answer: "Two fit." }));
    expect(bench()!.classList.contains("leaving")).toBe(true);
    expect(screen.getByRole("button", { name: "2 steps" })).toBeTruthy();
    act(() => vi.advanceTimersByTime(FOLD_MS));
    expect(bench()).toBeNull();
    // The answer keeps its late start: the fold mark stays.
    expect(article().dataset.folded).toBe("true");
  });

  test("an answer that arrives with done in one go folds the bench the same way", () => {
    vi.useFakeTimers();
    const { rerender } = render(view(working()));
    rerender(view({ ...working(), status: "done", steps: [SEARCH, PRICES], answer: "Two fit." }));
    expect(bench()!.classList.contains("leaving")).toBe(true);
    act(() => vi.advanceTimersByTime(FOLD_MS));
    expect(bench()).toBeNull();
  });

  test("after a fold, the answer's tags land later, by the fold's beat", () => {
    const now = vi.spyOn(performance, "now").mockReturnValue(10_000);
    const { rerender } = render(view(working()));
    rerender(view({ ...working(), answer: "Two fit.", cards: [CARD] }));
    expect(document.querySelector<HTMLElement>(".tag")!.style.getPropertyValue("--land-delay")).toBe(`${FOLD_ANSWER_MS + 350}ms`);
    cleanup();
    // A turn already answered when it appears has nothing to fold.
    render(view(turn({ status: "done", steps: [SEARCH, PRICES], answer: "Two fit.", cards: [CARD] })));
    expect(document.querySelector<HTMLElement>(".tag")!.style.getPropertyValue("--land-delay")).toBe("350ms");
    expect(bench()).toBeNull();
    expect(article().dataset.folded).toBeUndefined();
    now.mockRestore();
  });

  test("calm, the bench goes at once with no fold", () => {
    setReducedMotion(true);
    const { rerender } = render(view(working()));
    rerender(view({ ...working(), status: "done", answer: "Two fit." }));
    expect(bench()).toBeNull();
    expect(article().dataset.folded).toBeUndefined();
  });

  test("a turn that fails lifts its bench away in place, as a fold does, and its note waits for the rows to go", () => {
    vi.useFakeTimers();
    const failed = { ...working(), status: "error" as const, error: { code: "rate_limited" as const, message: "" } };
    const { rerender } = render(view(working()));
    rerender(view(failed));
    // The working line goes; the bench leaves the flow where it lay, and the note lands under the question, late.
    expect(document.querySelector(".ticker")).toBeNull();
    expect(bench()!.classList.contains("leaving")).toBe(true);
    expect(document.querySelector(".work")!.children).toHaveLength(1);
    expect(article().dataset.folded).toBe("true");
    expect(document.querySelector(".note-text")).toBeTruthy();
    act(() => vi.advanceTimersByTime(FOLD_MS));
    expect(bench()).toBeNull();
    expect(document.querySelector(".work")).toBeNull();
    cleanup();

    // Calm: the bench goes at once, and the note doesn't wait.
    setReducedMotion(true);
    const calm = render(view(working()));
    calm.rerender(view(failed));
    expect(bench()).toBeNull();
    expect(article().dataset.folded).toBeUndefined();
  });

  test("a turn that fails after its answer started keeps the working line's room, so its dimmed answer stays put", () => {
    const streaming = turn({ steps: [SEARCH], answer: "Two Triple Eight helmets fit" });
    const { rerender } = render(view(streaming));
    expect(document.querySelector(".work > .ticker")).not.toBeNull();
    rerender(view({ ...streaming, status: "error", error: { code: "network", message: "" } }));
    // The line goes, but its block stays, holding the line's box (thread.css), with the dimmed answer under it.
    expect(document.querySelector(".ticker")).toBeNull();
    const work = document.querySelector(".work") as HTMLElement;
    expect(work.dataset.held).toBe("true");
    expect(work.nextElementSibling!.classList.contains("stale")).toBe(true);
    cleanup();

    // A failure before any words keeps no room: its note lands under the question, as before.
    render(view({ ...turn(), status: "error", error: { code: "network", message: "" } }));
    expect(document.querySelector(".work")).toBeNull();
  });

  test("the working line keeps to one line; its opening words are marked, so a later turn's can wait for the scroll", () => {
    const { rerender } = render(view(turn()));
    expect(lineText().classList.contains("opening")).toBe(true);
    rerender(view(working()));
    expect(lineText().classList.contains("opening")).toBe(false);
  });
});

describe("Thread", () => {
  const scroll = vi.mocked(Element.prototype.scrollIntoView);

  beforeEach(() => scroll.mockClear());

  test("a new turn scrolls its slip to the top of the conversation, smoothly unless calm", () => {
    const first = turn({ status: "done" });
    const second = turn({ id: "t2", text: "And in blue?" });
    const { rerender } = render(thread([first]));
    expect(scroll).not.toHaveBeenCalled(); // the turns already there when the thread appears stay put

    rerender(thread([first, second]));
    expect(scroll).toHaveBeenCalledTimes(1);
    expect(scroll).toHaveBeenCalledWith({ block: "start", behavior: "smooth" });
    expect((scroll.mock.contexts[0] as HTMLElement).textContent).toContain("And in blue?");

    rerender(thread([first, { ...second, status: "done", answer: "Yes." }])); // the same turn changing: no scroll
    expect(scroll).toHaveBeenCalledTimes(1);

    act(() => setReducedMotion(true));
    rerender(thread([first, { ...second, status: "done" }, turn({ id: "t3", text: "Thanks" })]));
    expect(scroll).toHaveBeenLastCalledWith({ block: "start", behavior: "auto" });
  });

  test("removing a turn scrolls nowhere; the next one added scrolls to its own slip", () => {
    const first = turn({ status: "done", text: "A skateboard helmet under $40?" });
    const failed = turn({ id: "t2", text: "!too_long", status: "error", error: { code: "too_long", message: "" } });
    const { rerender } = render(thread([first, failed]));
    rerender(thread([first])); // the shopper edits the failed question away
    expect(scroll).not.toHaveBeenCalled();

    rerender(thread([first, turn({ id: "t3", text: "A shorter question" })]));
    expect(scroll).toHaveBeenCalledTimes(1);
    expect((scroll.mock.contexts[0] as HTMLElement).textContent).toContain("A shorter question");
  });

  test("one status region, there from the start, announces each step, then falls silent once NACK has answered", async () => {
    const working = turn({ steps: [{ ...SEARCH, done: false }] });
    const { rerender } = render(thread([working]));
    const region = status();
    expect(region.getAttribute("aria-live")).toBe("polite");
    // It is on the page empty first, so its first words are a change that readers announce.
    expect(region.textContent).toBe("");
    await waitFor(() => expect(region.textContent).toBe('Searching the store for "skateboard helmet"…'));

    rerender(thread([{ ...working, steps: [SEARCH, { ...PRICES, done: false }] }]));
    expect(status()).toBe(region);
    await waitFor(() => expect(region.textContent).toBe("Comparing prices…"));

    // What happened next is the page's live region's to say (App): this one says nothing more, so nothing is said twice.
    rerender(thread([{ ...working, steps: [SEARCH, PRICES], status: "done", answer: "Two fit." }]));
    expect(status()).toBe(region);
    await waitFor(() => expect(region.textContent).toBe(""));
  });
});
