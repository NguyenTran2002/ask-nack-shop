import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";
import { EXAMPLES } from "../state/examples";
import { rules } from "../test/cascade";
import { Start } from "./Start";

afterEach(cleanup);

const slips = () => within(screen.getByRole("list")).getAllByRole("button");

describe("Start", () => {
  test("the start page shows the wordmark, tagline, hint and three example slips", () => {
    render(<Start examples={EXAMPLES} onExample={vi.fn()} />);
    expect(screen.getByRole("heading", { level: 1, name: "Flow" })).toBeTruthy();
    expect(screen.getByText("The store where you simply ask")).toBeTruthy();
    expect(screen.getByText("Ask NACK about anything we sell. A photo works too.")).toBeTruthy();
    expect(slips().map((b) => b.textContent)).toEqual([
      "Do you carry this?",
      "What’s a fair price for a Triple Eight Sweatsaver helmet?",
      "A 1000-piece puzzle under $20",
    ]);
  });

  test("clicking an example slip calls onExample with it", async () => {
    const onExample = vi.fn();
    render(<Start examples={EXAMPLES} onExample={onExample} />);
    await userEvent.setup().click(screen.getByRole("button", { name: "What’s a fair price for a Triple Eight Sweatsaver helmet?" }));
    expect(onExample).toHaveBeenCalledTimes(1);
    expect(onExample).toHaveBeenCalledWith(EXAMPLES[1]);
  });

  test("a locked start page disables its example slips, not the film line", async () => {
    const onExample = vi.fn();
    const onFilm = vi.fn();
    render(<Start examples={EXAMPLES} onExample={onExample} locked film="line" onFilm={onFilm} />);
    const examples = slips() as HTMLButtonElement[];
    expect(examples.length).toBeGreaterThan(0);
    for (const slip of examples) expect(slip.disabled).toBe(true);
    const user = userEvent.setup();
    await user.click(examples[0]);
    expect(onExample).not.toHaveBeenCalled();
    const line = screen.getByRole("button", { name: /A minute with Flow/ }) as HTMLButtonElement;
    expect(line.disabled).toBe(false);
    await user.click(line);
    expect(onFilm).toHaveBeenCalledTimes(1);
  });

  test("the photo example shows its thumbnail", () => {
    render(<Start examples={EXAMPLES} onExample={vi.fn()} />);
    const [photoSlip, plain] = slips();
    expect(photoSlip.querySelector("img")?.getAttribute("src")).toMatch(/examples\/horse\.jpg$/);
    expect(plain.querySelector("img")).toBeNull();
    // The thumbnail is decoration: the slip's name is its question alone.
    expect(screen.getByRole("button", { name: "Do you carry this?" })).toBe(photoSlip);
  });

  test("a thumbnail that fails to load is hidden", () => {
    render(<Start examples={EXAMPLES} onExample={vi.fn()} />);
    fireEvent.error(slips()[0].querySelector("img")!);
    expect(slips()[0].querySelector("img")).toBeNull();
    expect(slips()[0].textContent).toBe("Do you carry this?");
  });

  test("the film line is a button named for the film, after the examples", async () => {
    const onFilm = vi.fn();
    render(<Start examples={EXAMPLES} onExample={vi.fn()} film="line" onFilm={onFilm} />);
    const line = screen.getByRole("button", { name: /A minute with Flow/ });
    expect(line.textContent).toContain("· sound on");
    // After the examples, and not one of the slips.
    const list = screen.getByRole("list");
    expect(list.compareDocumentPosition(line) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    expect(list.contains(line)).toBe(false);
    await userEvent.setup().click(line);
    expect(onFilm).toHaveBeenCalledTimes(1);
  });

  test("the pointer or keyboard focus reaching the film line says so ahead of the click", () => {
    const onFilmNear = vi.fn();
    render(<Start examples={EXAMPLES} onExample={vi.fn()} film="line" onFilm={vi.fn()} onFilmNear={onFilmNear} />);
    const line = screen.getByRole("button", { name: /A minute with Flow/ });
    fireEvent.pointerEnter(line);
    expect(onFilmNear).toHaveBeenCalledTimes(1);
    fireEvent.focus(line);
    expect(onFilmNear).toHaveBeenCalledTimes(2);
  });

  test("no film prop, no line", () => {
    render(<Start examples={EXAMPLES} onExample={vi.fn()} />);
    expect(screen.queryByRole("button", { name: /A minute with Flow/ })).toBeNull();
  });

  test("the film line is a tap target about 36 px tall, in the place the note takes", () => {
    const decl = (selector: string, prop: string) => {
      const d = rules("start.css").filter((r) => r.selector === selector).flatMap((r) => r.declarations)
        .filter((x) => x.startsWith(`${prop}:`)).at(-1)!;
      return d.slice(prop.length + 1).trim();
    };
    const px = (v: string) => parseFloat(v);
    const [padY] = decl(".start-film", "padding").split(/\s+/).map(px);
    const mark = px(decl(".start-film-play", "height"));
    expect(mark + 2 * padY).toBeGreaterThanOrEqual(36);
    // The padding comes out of the margin: the line's words start where they did, and where the note's do.
    expect(px(decl(".start-film", "margin-top")) + padY).toBe(px(decl(".start-film-note", "margin-top")));
  });

  test("the phone note and the failure note are text, not buttons", () => {
    const { rerender } = render(<Start examples={EXAMPLES} onExample={vi.fn()} film="note" />);
    expect(screen.getByText("A minute with Flow plays on a laptop, desktop or iPad.")).toBeTruthy();
    rerender(<Start examples={EXAMPLES} onExample={vi.fn()} film="failed" />);
    expect(screen.getByText("The film couldn’t load just now.")).toBeTruthy();
    expect(screen.queryByRole("button", { name: /A minute with Flow/ })).toBeNull();
  });
});
