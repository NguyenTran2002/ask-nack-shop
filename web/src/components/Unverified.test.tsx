import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";
import { hasUnverifiedTag, stripUnverified } from "../unverified";
import { Answer, keepTogether } from "./Answer";
import { GAP, placeOf, Unverified, UNVERIFIED_NOTE } from "./Unverified";

afterEach(cleanup);

const FLAGGED = "The medium was <unverified>$35.99</unverified> (2020 listing).";

const figure = (text = "$35.99") => screen.getByText(text, { selector: ".unverified-figure" });
/** The drawn slip of the figure (the only one on the page in these tests). */
const slip = () => document.querySelector<HTMLElement>(".unverified-tip")!;
const isOpen = () => slip().hasAttribute("data-open");

describe("a figure the checks couldn't verify", () => {
  test("renders as the answer's own text with the cue, never as a tag or a placeholder", () => {
    render(<Answer text={FLAGGED} />);
    const fig = figure();
    expect(fig.className).toBe("unverified-figure");
    expect(fig.tabIndex).toBe(0); // reachable by keyboard
    expect(fig.closest(".unverified")).not.toBeNull();
    const p = document.querySelector(".answer p") as HTMLElement;
    // What the shopper reads: the figure itself (the price keeps its "(" on the same line), and no tag.
    expect(p.textContent).toContain("The medium was $35.99");
    expect(document.body.innerHTML).not.toContain("&lt;unverified");
    expect(document.body.textContent).not.toMatch(/unverified|not verified/);
    expect(keepTogether(FLAGGED)).toBe("The medium was <unverified>$35.99</unverified> (2020 listing).");
  });

  test("its slip is closed until asked for, and drawn on the answer, out of the line", () => {
    render(<Answer text={FLAGGED} />);
    expect(isOpen()).toBe(false);
    expect(slip().textContent).toBe(UNVERIFIED_NOTE);
    expect(slip().parentElement).toBe(document.querySelector(".answer")); // not inside the paragraph's line
    expect(slip().getAttribute("aria-hidden")).toBe("true");
  });

  test("a mouse over the figure opens the slip, and leaving closes it", async () => {
    const user = userEvent.setup();
    render(<Answer text={FLAGGED} />);
    await user.hover(figure());
    expect(isOpen()).toBe(true);
    expect(figure().closest(".unverified")!.hasAttribute("data-open")).toBe(true);
    await user.hover(slip()); // onto the slip: it stays (WCAG 1.4.13)
    expect(isOpen()).toBe(true);
    await user.unhover(slip());
    expect(isOpen()).toBe(false);
    await user.hover(figure());
    await user.click(figure()); // a mouse click neither pins nor closes it: hover rules
    await user.unhover(figure());
    expect(isOpen()).toBe(false);
  });

  test("keyboard focus opens the slip, Escape puts it away, and leaving resets it", async () => {
    const user = userEvent.setup();
    render(<><button type="button">before</button><Answer text={FLAGGED} /><button type="button">after</button></>);
    await user.tab();
    await user.tab();
    expect(document.activeElement).toBe(figure());
    expect(isOpen()).toBe(true);
    await user.keyboard("{Escape}");
    expect(isOpen()).toBe(false);
    await user.tab();
    expect(isOpen()).toBe(false);
    await user.tab({ shift: true });
    expect(isOpen()).toBe(true); // a fresh focus opens it again
  });

  test("Escape on an open slip goes no further, so an open sheet stays open", async () => {
    const user = userEvent.setup();
    const page = vi.fn();
    document.addEventListener("keydown", page);
    try {
      render(<Answer text={FLAGGED} />);
      await user.hover(figure());
      await user.keyboard("{Escape}"); // no focus needed: a hovered slip goes too
      expect(isOpen()).toBe(false);
      expect(page).not.toHaveBeenCalled();
      await user.keyboard("{Escape}"); // closed: the page hears it again
      expect(page).toHaveBeenCalledTimes(1);
    } finally {
      document.removeEventListener("keydown", page);
    }
  });

  test("where a tap doesn't focus the figure, the second tap still puts the slip away", () => {
    render(<Answer text={FLAGGED} />);
    const tap = () => {
      fireEvent.pointerDown(figure(), { pointerType: "touch" });
      fireEvent.click(figure()); // no focus in between: this browser doesn't focus on tap
    };
    tap();
    expect(document.activeElement).toBe(figure()); // focused by the tap's own fallback, as a press
    expect(isOpen()).toBe(true);
    tap();
    expect(isOpen()).toBe(false);
  });

  test("a press that turns into a scroll doesn't stop the next keyboard focus opening the slip", () => {
    render(<Answer text={FLAGGED} />);
    fireEvent.pointerDown(figure(), { pointerType: "touch" });
    fireEvent.pointerCancel(figure(), { pointerType: "touch" });
    act(() => figure().focus());
    expect(isOpen()).toBe(true);
  });

  test("a tap opens the slip, a second tap puts it away, and a tap elsewhere closes it", async () => {
    const user = userEvent.setup();
    render(<><Answer text={FLAGGED} /><button type="button">elsewhere</button></>);
    await user.pointer({ keys: "[TouchA]", target: figure() });
    expect(isOpen()).toBe(true);
    await user.pointer({ keys: "[TouchA]", target: figure() });
    expect(isOpen()).toBe(false);
    await user.pointer({ keys: "[TouchA]", target: figure() });
    expect(isOpen()).toBe(true);
    await user.pointer({ keys: "[TouchA]", target: screen.getByRole("button", { name: "elsewhere" }) });
    expect(isOpen()).toBe(false);
  });

  test("a screen reader hears the figure, then the warning, which is also its description", () => {
    render(<Answer text={FLAGGED} />);
    const fig = figure();
    // Its accessible description, as Testing Library computes it (dom-accessibility-api).
    expect(screen.getByRole("generic", { description: UNVERIFIED_NOTE })).toBe(fig);
    const note = document.getElementById(fig.getAttribute("aria-describedby")!)!;
    expect(note.textContent).toBe(UNVERIFIED_NOTE);
    expect(note.getAttribute("role")).toBe("tooltip");
    // In the reading order right after the figure, read aloud but never drawn (the drawn slip is aria-hidden).
    expect(fig.nextElementSibling).toBe(note);
    expect(note.classList.contains("visually-hidden")).toBe(true);
    expect(screen.getByRole("tooltip").textContent).toBe(UNVERIFIED_NOTE);
  });

  test("Markdown around the figure still renders: bold, lists, tables, inline code", () => {
    render(
      <Answer
        text={[
          "It is **<unverified>$34.00</unverified>** today.",
          "",
          "- the Zest at $33.81",
          "- the medium at <unverified>$35.99</unverified>",
          "",
          "| Helmet | Price |",
          "| --- | --- |",
          "| Zest M | <unverified>$35.99</unverified> |",
          "",
          "Its code: `<unverified>12.5%</unverified> off`.",
        ].join("\n")}
      />,
    );
    const answer = document.querySelector(".answer") as HTMLElement;
    const bold = within(answer).getByText("$34.00", { selector: ".unverified-figure" });
    expect(bold.closest("strong")).not.toBeNull();
    const items = within(answer).getAllByRole("listitem");
    expect(items.map((li) => li.textContent)).toEqual(["the Zest at $33.81", `the medium at $35.99${UNVERIFIED_NOTE}`]);
    expect(items[1].querySelector(".unverified-figure")?.textContent).toBe("$35.99");
    const cell = within(answer).getAllByRole("cell")[1];
    expect(cell.querySelector(".unverified-figure")?.textContent).toBe("$35.99");
    const code = within(answer).getByText("12.5%", { selector: ".unverified-figure code" });
    expect(code.tagName).toBe("CODE");
    expect(answer.querySelectorAll(".unverified-figure")).toHaveLength(4);
    expect(answer.querySelectorAll(".unverified-tip")).toHaveLength(4);
    expect(answer.textContent).not.toContain("<unverified>");
  });

  test("a flagged figure in a code block keeps its cue and warning, and the block keeps its spaces", () => {
    render(<Answer text={"Prices:\n\n```text\nZest S   $33.81\nZest M   <unverified>$35.99</unverified>\n```"} />);
    const code = document.querySelector(".answer pre > code") as HTMLElement;
    expect(code.className).toBe("language-text");
    const fig = within(code).getByText("$35.99", { selector: ".unverified-figure" });
    expect(fig.tabIndex).toBe(0);
    expect(document.getElementById(fig.getAttribute("aria-describedby")!)?.textContent).toBe(UNVERIFIED_NOTE);
    expect(slip().parentElement).toBe(document.querySelector(".answer")); // drawn on the answer, never clipped by <pre>
    expect(code.textContent).toBe(`Zest S   $33.81\nZest M   $35.99${UNVERIFIED_NOTE}\n`);
    expect(document.querySelector(".answer")!.textContent).not.toContain("<unverified");
  });

  test("a tag left unpaired shows the figure plain, and other raw HTML is still dropped", () => {
    render(<Answer text={"Partly in: <unverified>$35.99 and <b>bold</b>"} />);
    expect(document.querySelector(".unverified-figure, b")).toBeNull();
    expect((document.querySelector(".answer p") as HTMLElement).textContent).toBe("Partly in: $35.99 and bold");
  });

  test("outside an answer the slip sits on the figure", () => {
    render(<p><Unverified>$5.00</Unverified></p>);
    expect(slip().parentElement).toBe(figure("$5.00").parentElement);
    act(() => figure("$5.00").focus());
    expect(isOpen()).toBe(true);
    fireEvent.blur(figure("$5.00"));
    expect(isOpen()).toBe(false);
  });
});

describe("the tag patterns stay linear", () => {
  // The first patterns backtracked: a long run of spaces after "<" took time growing with its square.
  test.each([
    ["< and spaces", "<" + " ".repeat(200_000)],
    ["</ and spaces", "</" + " ".repeat(200_000)],
    ["a tag's name and spaces", "<unverified" + " ".repeat(200_000)],
    ["many <", "< ".repeat(100_000)],
  ])("%s", (_name, attack) => {
    const started = performance.now();
    expect(stripUnverified(attack)).toBe(attack);
    expect(hasUnverifiedTag(attack)).toBe(false);
    expect(performance.now() - started).toBeLessThan(1000);
  });

  test("every spelling the server strips, attributes included; lookalikes stay", () => {
    for (const tag of ["<unverified>", "</unverified>", "< /unverified >", "<UNVERIFIED/>", "< unverified / >", '<unverified class="x">'])
      expect(stripUnverified(`a${tag}b`)).toBe("ab");
    expect(stripUnverified("<unverified-note> <unverifiedx>")).toBe("<unverified-note> <unverifiedx>");
  });
});

describe("where the slip goes", () => {
  /** A figure at `figure` (x, y, width, height) in a thread (the scroller) at `area`, inside an answer at `answer`; the
   *  slip is 300 × 34. jsdom lays nothing out, so the boxes are given. */
  function lay(figure: number[], area: number[], answer = [0, 0, 1000, 1000]) {
    const { container } = render(
      <div className="scroller"><div className="answer"><p><Unverified>$35.99</Unverified></p></div></div>,
    );
    const rect = ([x, y, w, h]: number[]) => () => new DOMRect(x, y, w, h);
    const fig = container.querySelector<HTMLElement>(".unverified-figure")!;
    const tip = container.querySelector<HTMLElement>(".unverified-tip")!;
    fig.getBoundingClientRect = rect(figure);
    (container.querySelector(".scroller") as HTMLElement).getBoundingClientRect = rect(area);
    const answerEl = container.querySelector<HTMLElement>(".answer")!;
    answerEl.getBoundingClientRect = rect(answer);
    Object.defineProperties(tip, {
      offsetParent: { get: () => answerEl }, offsetWidth: { get: () => 300 }, offsetHeight: { get: () => 34 },
    });
    return placeOf(fig, tip);
  }

  test("centered above the figure, clear of it by the gap", () => {
    // The figure's middle is at 530: the slip's left edge at 380, which is 80 into the answer.
    expect(lay([500, 400, 60, 30], [0, 78, 1280, 600], [300, 300, 680, 200])).toEqual({ x: 80, y: 400 - GAP - 34 - 300, below: false });
  });

  test("under the figure when there is no room above it in the thread", () => {
    expect(lay([500, 100, 60, 30], [0, 78, 1280, 600])).toEqual({ x: 380, y: 100 + 30 + GAP, below: true });
  });

  test("slid along the line to stay 12 px inside the thread's edges, as on a phone", () => {
    expect(lay([20, 400, 60, 30], [0, 60, 390, 700])?.x).toBe(12);
    expect(lay([330, 400, 50, 30], [0, 60, 390, 700])?.x).toBe(390 - 12 - 300);
  });

  test("the slip's gap is the bridge's height, and no answer margin moves it", () => {
    render(<Answer text={FLAGGED} />);
    expect(slip().style.getPropertyValue("--tip-gap")).toBe(`${GAP}px`);
    // jsdom applies no CSS, so the rules themselves are checked: `.answer > * + *` must not add its margin to the slip.
    const css = readFileSync(join(dirname(fileURLToPath(import.meta.url)), "../styles/answer.css"), "utf8");
    expect(css).toMatch(/\.unverified-tip\.papered \{[^}]*\bmargin: 0;/);
    expect(css).toMatch(/\.unverified-tip::after \{[^}]*height: var\(--tip-gap/);
  });

  test("nothing laid out, nothing placed", () => {
    render(<Unverified>$1.00</Unverified>);
    expect(placeOf(figure("$1.00"), slip())).toBeNull();
  });
});
