import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { TimedEvent } from "../api/player";
import type { ProductCard } from "../api/types";
import { extendedTurn, manyCardsTurn, partnersTurn } from "../demo/scripted";
import { buildScene } from "../dev/scenes";
import { LAND_AFTER_MS, LAND_APART_MS } from "../motion/landing";
import { DetailContext, type DetailTarget } from "../state/detail";
import { ProductTag } from "./ProductTag";
import { Thread } from "./Thread";

/** The cards a scripted stream cites, in citation order. */
const cardsOf = (events: TimedEvent[]): ProductCard[] =>
  events.flatMap(({ event }) => (event.type === "citation" && event.card ? [event.card] : []));
const catalog = cardsOf(manyCardsTurn());
const card = (id: string): ProductCard => [...catalog, ...cardsOf(extendedTurn()), ...cardsOf(partnersTurn())].find((c) => c.product_id === id)!;

const tag = () => document.querySelector("article.tag") as HTMLElement;

afterEach(cleanup);

describe("ProductTag", () => {
  test("a tag shows the photo, the title and the price, with no listing year, catalog or judged color (F54)", () => {
    render(<ProductTag card={card("B01MYTOKV8")} index={0} />);
    expect(screen.getByRole("heading", { name: "Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small" })).toBeTruthy();
    expect(screen.getByText("$33.81")).toBeTruthy();
    expect(tag().textContent).not.toMatch(/listing|range|judged|2020|2023|today|Inferred/);
    expect(tag().querySelectorAll(".swatch")).toHaveLength(0);
    // Named by its title, which carries the whole title for when it is clamped.
    expect(screen.getByRole("article", { name: "Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small" })).toBe(tag());
    expect(screen.getByRole("heading").getAttribute("title")).toBe("Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small");
    // Never a link out (F1).
    expect(screen.queryByRole("link")).toBeNull();
  });

  test("the tag's title is the button that opens the product detail view", async () => {
    const open = vi.fn<(t: DetailTarget) => void>();
    const zest = card("B01MYTOKV8");
    render(<DetailContext value={open}><ProductTag card={zest} index={0} /></DetailContext>);
    const button = screen.getByRole("button", { name: zest.title });
    expect(button.getAttribute("aria-haspopup")).toBe("dialog");
    expect(button.closest("h3")).toBe(screen.getByRole("heading"));
    await userEvent.setup().click(button);
    expect(open).toHaveBeenCalledWith({ kind: "card", card: zest });
  });

  test("an extended-range tag reads like any other: no range or year", () => {
    render(<ProductTag card={card("B09X9XW42H")} index={0} />);
    expect(screen.getByText("$18.99")).toBeTruthy();
    expect(tag().textContent).not.toMatch(/2023|range|listing|judged/);
  });

  test("a partner tag names its merchant and offer count, never 'today' or Inferred", () => {
    render(<ProductTag card={card("fx-p2")} index={0} />);
    expect(screen.getByText("$39.95")).toBeTruthy();
    expect(screen.getByText("from Ramp Life, 2 offers")).toBeTruthy();
    expect(tag().textContent).not.toMatch(/today|Inferred/);
  });

  test("a partner tag with one offer names only the merchant; inferred fields are the detail view's to say", () => {
    render(<ProductTag card={{ ...card("fx-p2"), offer_count: 1, inferred_fields: ["condition"] }} index={0} />);
    expect(screen.getByText("from Ramp Life")).toBeTruthy();
    expect(screen.queryByText(/Inferred/)).toBeNull();
  });

  test("a tag with no price says so", () => {
    render(<ProductTag card={card("B0164GYRBG")} index={0} />);
    expect(screen.getByText("No listed price")).toBeTruthy();
  });

  test("a price range shows both ends", () => {
    render(<ProductTag card={card("B07944PNH6")} index={0} />);
    expect(screen.getByText("$29.44–$49.99")).toBeTruthy();
  });

  test("a photo that fails to load becomes the paper placeholder", () => {
    render(<ProductTag card={card("B01MYTOKV8")} index={0} />);
    const img = tag().querySelector("img") as HTMLImageElement;
    expect(img.getAttribute("src")).toBe(card("B01MYTOKV8").image_url);
    expect(img.getAttribute("loading")).toBe("lazy");
    expect(img.getAttribute("referrerpolicy")).toBe("no-referrer");
    expect(img.hasAttribute("data-loaded")).toBe(false);
    fireEvent.error(img);
    expect(tag().querySelector("img")).toBeNull();
    // The tag's photo is decoration (its title says what it is), so the placeholder is silent.
    expect(tag().querySelector(".photo-missing")?.getAttribute("aria-hidden")).toBe("true");
  });

  test("a photo that arrives is marked loaded, so it can soak in", () => {
    render(<ProductTag card={card("B01MYTOKV8")} index={0} />);
    const img = tag().querySelector("img") as HTMLImageElement;
    fireEvent.load(img);
    expect(img.getAttribute("data-loaded")).toBe("true");
  });

  test("a card without a photo shows the placeholder at once", () => {
    render(<ProductTag card={{ ...card("B01MYTOKV8"), image_url: null }} index={0} />);
    expect(tag().querySelector("img")).toBeNull();
    expect(tag().querySelector(".photo-missing")?.getAttribute("aria-hidden")).toBe("true");
  });

  test("tags rest at hand-placed angles that cycle every three", () => {
    const ids = ["B01MYTOKV8", "B00M553N6G", "B0714JQV6D", "B0039TJYSS"];
    render(<>{ids.map((id, i) => <ProductTag key={id} card={card(id)} index={i} />)}</>);
    const rests = [...document.querySelectorAll<HTMLElement>("article.tag")].map((t) => t.style.getPropertyValue("--rest"));
    expect(rests).toEqual(["rotate(-.6deg)", "rotate(.4deg) translateY(3px)", "rotate(-.2deg)", "rotate(-.6deg)"]);
  });

  test("at most six tags show, with a '+N more' button that reveals the rest", async () => {
    render(<Thread turns={buildScene("many").conv.turns} partnersOn={false} onRetry={vi.fn()} onEdit={vi.fn()} onRestart={vi.fn()} onSearchPartners={vi.fn()} />);
    const cards = document.querySelector(".cards") as HTMLElement;
    expect(within(cards).getAllByRole("article")).toHaveLength(6);
    // Its name starts with the words it shows (label in name), then says what it does.
    const more = screen.getByRole("button", { name: "+2 more: show 2 more products" });
    expect(more.textContent).toBe("+2 more");
    await userEvent.setup().click(more);
    const all = within(cards).getAllByRole("article");
    expect(all).toHaveLength(8);
    expect(all.map((a) => a.querySelector("h3")!.textContent)).toEqual(catalog.map((c) => c.title));
    // The two revealed tags soak in, one after the other; the button has done its work.
    expect(all.slice(6).every((a) => a.classList.contains("revealed"))).toBe(true);
    expect(screen.queryByRole("button", { name: /more products$/ })).toBeNull();
    // Focus moves to the first tag revealed (its button, where "+N more" was), and the revealed row is brought into view.
    expect(document.activeElement).toBe(within(all[6]).getByRole("button"));
    expect(vi.mocked(Element.prototype.scrollIntoView).mock.contexts.at(-1)).toBe(all[7]);
  });
});

describe("landing", () => {
  test("each tag carries its landing delay, in citation order", () => {
    // The clock is frozen (a fake performance.now), so a slow render can't move a delay: with the answer's first words
    // at t, the tags land 350 ms after it, 80 ms apart, exactly.
    const now = vi.spyOn(performance, "now").mockReturnValue(1000);
    try {
      render(<Thread turns={buildScene("answer").conv.turns} partnersOn={false} onRetry={vi.fn()} onEdit={vi.fn()} onRestart={vi.fn()} onSearchPartners={vi.fn()} />);
      const delays = [...document.querySelectorAll<HTMLElement>("article.tag")].map((t) => parseFloat(t.style.getPropertyValue("--land-delay")));
      expect(delays).toEqual([LAND_AFTER_MS, LAND_AFTER_MS + LAND_APART_MS, LAND_AFTER_MS + 2 * LAND_APART_MS]);
    } finally {
      now.mockRestore();
    }
  });
});

describe("titles clamp inside their buttons (fix round 1)", () => {
  const css = (name: string) =>
    readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), "../styles", name), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
  const rule = (sheet: string, selector: string) => {
    const m = new RegExp(`(^|\\n|\\})\\s*${selector.replace(/[.>]/g, (c) => `\\${c}`)} \\{([^}]*)\\}`).exec(css(sheet));
    return m?.[2] ?? null;
  };

  test("a button counts no lines, so the span inside it clamps: tags two lines (always two lines' room), partner groups three, cart lines two", () => {
    for (const [sheet, button, lines] of [["tag.css", ".tag-open", 2], ["sheet.css", ".og-open", 3], ["cart.css", ".line-open", 2]] as const) {
      const own = rule(sheet, button)!;
      expect(own).toMatch(/display: block/);
      expect(own).not.toMatch(/line-clamp/);
      const span = rule(sheet, `${button} > span`)!;
      expect(span).toMatch(new RegExp(`display: -webkit-box; -webkit-box-orient: vertical; -webkit-line-clamp: ${lines}; overflow: hidden;`));
    }
    // Two lines' room on a tag, so the prices of a row of tags line up.
    expect(rule("tag.css", ".tag-open > span")).toMatch(/min-height: 2\.8em/);
  });

  test("the tag's title is in a span inside its button", () => {
    render(<ProductTag card={card("B01MYTOKV8")} index={0} />);
    const button = screen.getByRole("button");
    expect(button.firstElementChild?.tagName).toBe("SPAN");
    expect(button.firstElementChild?.textContent).toBe(card("B01MYTOKV8").title);
  });
});
