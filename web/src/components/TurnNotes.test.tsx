import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { UiErrorCode } from "../api/types";
import type { Turn } from "../state/conversation";
import { setReducedMotion } from "../test/setup";
import { ErrorNote } from "./ErrorNote";
import { SuggestNote } from "./SuggestNote";
import { Thread, type ThreadProps } from "./Thread";
import { TurnView, type TurnViewProps } from "./TurnView";

function turn(over: Partial<Turn> = {}): Turn {
  return {
    id: "t1", kind: "text", text: "A skateboard helmet under $40?", steps: [], answer: "Two helmets fit under $40.", citations: [], cards: [],
    suggestPartners: null, status: "done", error: null, stopped: null,
    before: { state: null, partnersOn: false, locked: false, report: null, reportTurnId: null, cart: null, cartTurnId: null },
    ...over,
  };
}
const failed = (code: UiErrorCode, over: Partial<Turn> = {}) =>
  turn({ status: "error", answer: "", error: { code, message: `Server says ${code}` }, ...over });

const handlers = () => ({ partnersOn: false, onRetry: vi.fn(), onEdit: vi.fn(), onRestart: vi.fn(), onSearchPartners: vi.fn() });
const view = (t: Turn, over: Partial<TurnViewProps> = {}) => <TurnView turn={t} index={0} latest {...handlers()} {...over} />;
const thread = (turns: Turn[], over: Partial<ThreadProps> = {}) => <Thread turns={turns} {...handlers()} {...over} />;
/** A failed turn's words (the page's live region says them as the turn fails, so the note itself is no alert). */
const words = () => document.querySelector(".note-text") as HTMLElement;
const allWords = () => [...document.querySelectorAll<HTMLElement>(".note-text")];

afterEach(cleanup);

describe("SuggestNote", () => {
  test("the suggestion note offers Search partners and calls back, and is gone once partners are on", async () => {
    const onSearchPartners = vi.fn();
    const suggested = turn({ suggestPartners: "Partners may have these helmets new." });
    const { rerender } = render(view(suggested, { onSearchPartners }));
    expect(screen.getByText("Partners may have these helmets new.")).toBeTruthy();
    await userEvent.setup().click(screen.getByRole("button", { name: "Search partners" }));
    expect(onSearchPartners).toHaveBeenCalledTimes(1);

    rerender(view(suggested, { onSearchPartners, partnersOn: true }));
    expect(screen.queryByRole("button", { name: "Search partners" })).toBeNull();
    expect(screen.queryByText("Partners may have these helmets new.")).toBeNull();
  });

  test("a suggestion without a reason still says why", () => {
    render(<SuggestNote reason="" onSearchPartners={vi.fn()} />);
    expect(screen.getByText("Partner merchants may carry this.")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Search partners" })).toBeTruthy();
  });

  test("an empty reason from the server still shows the note under the answer", () => {
    render(view(turn({ suggestPartners: "" })));
    expect(screen.getByText("Partner merchants may carry this.")).toBeTruthy();
  });

  test("no suggestion while NACK is still answering", () => {
    render(view(turn({ status: "working", suggestPartners: "Partners may have these helmets new." })));
    expect(screen.queryByRole("button", { name: "Search partners" })).toBeNull();
  });
});

const STOPPED = "This chat has been stopped because the last message tried to change how NACK works. Start a new chat to keep shopping.";

describe("StoppedNote", () => {
  test("a stopped turn shows the server's message under NACK's label, with Start new chat as its only action", async () => {
    const onRestart = vi.fn();
    render(view(turn({ answer: "", stopped: STOPPED }), { onRestart }));
    expect(words().textContent).toBe(STOPPED);
    const failure = words().closest(".failure") as HTMLElement;
    expect(failure.querySelector(".who")!.textContent).toBe("NACK");
    expect(failure.querySelector(".note")).toBeTruthy(); // the error note's own look
    const buttons = within(failure).getAllByRole("button");
    expect(buttons.map((b) => b.textContent)).toEqual(["Start new chat"]);
    expect(screen.queryByRole("button", { name: /Retry|Edit message|Start over/ })).toBeNull();
    expect(screen.queryByRole("alert")).toBeNull();
    // It takes the focus the disabled message box leaves behind.
    expect(document.activeElement).toBe(buttons[0]);
    await userEvent.setup().click(buttons[0]);
    expect(onRestart).toHaveBeenCalledTimes(1);
  });

  test("a turn that was not stopped shows no such note", () => {
    render(view(turn()));
    expect(screen.queryByRole("button", { name: "Start new chat" })).toBeNull();
  });
});

describe("ErrorNote", () => {
  test("an error note shows the copy and its action", async () => {
    const u = userEvent.setup();
    const cases: [UiErrorCode, string, string, "onRetry" | "onEdit" | "onRestart"][] = [
      ["rate_limited", "Flow is resting for a bit; try again in a minute.", "Retry", "onRetry"],
      ["bad_state", "This conversation got out of step. Start a new one to keep going.", "Start over", "onRestart"],
      ["too_long", "That message is too long for NACK. Try a shorter one.", "Edit message", "onEdit"],
    ];
    for (const [code, copy, label, handler] of cases) {
      const h = { onRetry: vi.fn(), onEdit: vi.fn(), onRestart: vi.fn() };
      render(<ErrorNote code={code} message={`Server says ${code}`} {...h} />);
      // The words stand on their own, the button beside them, and neither is a second alert.
      const text = words();
      expect(text.textContent).toBe(copy);
      expect(within(text).queryByRole("button")).toBeNull();
      expect(screen.queryByRole("alert")).toBeNull();
      const note = text.closest(".note") as HTMLElement;
      expect(within(note).getAllByRole("button")).toHaveLength(1);
      await u.click(within(note).getByRole("button", { name: label }));
      expect(h[handler]).toHaveBeenCalledTimes(1);
      cleanup();
    }
  });

  test("an error with no action shows the server's words and no button", () => {
    render(<ErrorNote code="budget_exhausted" message="Flow has used today’s budget." onRetry={vi.fn()} onEdit={vi.fn()} onRestart={vi.fn()} />);
    expect(words().textContent).toBe("Flow has used today’s budget.");
    expect(screen.queryByRole("button")).toBeNull();
  });

  test("the note sits under NACK's quiet label, like an answer", () => {
    render(view(failed("rate_limited")));
    const failure = words().closest(".failure") as HTMLElement;
    expect(failure.querySelector(".who")!.textContent).toBe("NACK");
  });

  test("words that arrived before the stream failed stay, dimmed: they are not part of the conversation", () => {
    const { rerender } = render(view(failed("network", { answer: "Two helmets fit under $40." })));
    expect(screen.getByText("Two helmets fit under $40.")).toBeTruthy();
    expect(document.querySelector(".reply")!.classList.contains("stale")).toBe(true);
    expect(words()).toBeTruthy();
    rerender(view(turn()));
    expect(document.querySelector(".reply")!.classList.contains("stale")).toBe(false);
  });

  test("a failed turn passes its own id to Retry and Edit message", async () => {
    const u = userEvent.setup();
    const h = handlers();
    const { rerender } = render(view(failed("network", { id: "t9" }), h));
    await u.click(screen.getByRole("button", { name: "Retry" }));
    expect(h.onRetry).toHaveBeenCalledWith("t9");
    rerender(view(failed("too_long", { id: "t9" }), h));
    await u.click(screen.getByRole("button", { name: "Edit message" }));
    expect(h.onEdit).toHaveBeenCalledWith("t9");
  });
});

describe("Thread: only the latest turn offers actions", () => {
  test("Retry shows only on the latest turn; an earlier failure keeps its words", () => {
    const h = handlers();
    render(thread([failed("rate_limited"), turn({ id: "t2", text: "And in blue?" }), failed("network", { id: "t3", text: "Thanks" })], h));
    const notes = allWords().map((a) => a.closest(".note") as HTMLElement);
    expect(notes).toHaveLength(2);
    expect(within(notes[0]).getByText("Flow is resting for a bit; try again in a minute.")).toBeTruthy();
    expect(within(notes[0]).queryByRole("button")).toBeNull();
    expect(within(notes[1]).getByRole("button", { name: "Retry" })).toBeTruthy();
    expect(screen.getAllByRole("button", { name: "Retry" })).toHaveLength(1);
  });

  test("the partner suggestion shows only on the latest turn", () => {
    const reason = "Partners may have these helmets new.";
    const { rerender } = render(thread([turn({ suggestPartners: reason }), turn({ id: "t2", text: "And in blue?" })]));
    expect(screen.queryByText(reason)).toBeNull();
    expect(screen.queryByRole("button", { name: "Search partners" })).toBeNull();

    rerender(thread([turn({ suggestPartners: reason }), turn({ id: "t2", text: "And in blue?", suggestPartners: reason })]));
    expect(screen.getAllByRole("button", { name: "Search partners" })).toHaveLength(1);
    const latest = document.querySelector('[data-turn-id="t2"]') as HTMLElement;
    expect(within(latest).getByRole("button", { name: "Search partners" })).toBeTruthy();
  });
});

describe("Thread: the partner suggestion comes into view", () => {
  const scroll = vi.mocked(Element.prototype.scrollIntoView);
  const reason = "Partners may have these helmets new.";
  const working = turn({ status: "working", answer: "" });
  const answered = turn({ suggestPartners: reason });

  beforeEach(() => {
    vi.useFakeTimers();
    scroll.mockClear();
  });
  afterEach(() => vi.useRealTimers());

  const suggestion = () => screen.getByText(reason).closest(".suggest");

  test("once it has settled, when the shopper has not scrolled since sending", () => {
    const { rerender } = render(thread([working]));
    rerender(thread([answered]));
    act(() => vi.advanceTimersByTime(1000));
    expect(scroll).not.toHaveBeenCalled(); // the tags and the note are still landing
    act(() => vi.advanceTimersByTime(1000));
    expect(scroll).toHaveBeenCalledTimes(1);
    expect(scroll.mock.contexts[0]).toBe(suggestion());
    expect(scroll).toHaveBeenCalledWith({ block: "nearest", behavior: "smooth" });
  });

  test("at once and without a glide, with reduced motion", () => {
    setReducedMotion(true);
    try {
      const { rerender } = render(thread([working]));
      rerender(thread([answered]));
      act(() => vi.advanceTimersByTime(0));
      expect(scroll).toHaveBeenCalledWith({ block: "nearest", behavior: "auto" });
    } finally {
      setReducedMotion(false);
    }
  });

  test("never after the shopper has scrolled the conversation themselves", () => {
    const { rerender } = render(thread([working]));
    fireEvent.wheel(document.querySelector(".scroller")!);
    rerender(thread([answered]));
    act(() => vi.advanceTimersByTime(3000));
    expect(scroll).not.toHaveBeenCalled();
  });

  test("a newly sent turn follows again, even after the shopper scrolled an earlier one", () => {
    const first = turn({ id: "t0" });
    const { rerender } = render(thread([first]));
    fireEvent.keyDown(document.querySelector(".scroller")!, { key: "PageDown" });
    rerender(thread([first, { ...working, id: "t2" }]));
    scroll.mockClear(); // the new slip scrolling to the top
    rerender(thread([first, { ...answered, id: "t2" }]));
    act(() => vi.advanceTimersByTime(3000));
    expect(scroll.mock.contexts.at(-1)).toBe(suggestion());
  });

  test("not for a conversation already on the page when the thread appears", () => {
    render(thread([answered]));
    act(() => vi.advanceTimersByTime(3000));
    expect(scroll).not.toHaveBeenCalled();
  });
});
