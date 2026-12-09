import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, test, vi } from "vitest";
import type { TimedEvent } from "../api/player";
import type { ProductCard } from "../api/types";
import { extendedTurn, manyCardsTurn, partnersTurn } from "../demo/scripted";
import { buildScene } from "../dev/scenes";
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
  test("a tag shows the price with its listing year and the model-judged color", () => {
    render(<ProductTag card={card("B01MYTOKV8")} index={0} />);
    expect(screen.getByRole("heading", { name: "Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small" })).toBeTruthy();
    expect(screen.getByText("$33.81")).toBeTruthy();
    expect(screen.getByText("2020 listing")).toBeTruthy();
    expect(screen.getByText("Green, judged by a model from the photo")).toBeTruthy();
    expect(tag().querySelectorAll(".swatch")).toHaveLength(1);
    // Named by its title, which carries the whole title for when it is clamped.
    expect(screen.getByRole("article", { name: "Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small" })).toBe(tag());
    expect(screen.getByRole("heading").getAttribute("title")).toBe("Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small");
    // A tag is paper to look at, not a control.
    expect(tag().hasAttribute("tabindex")).toBe(false);
    expect(screen.queryByRole("link")).toBeNull();
  });

  test("two judged colors show two swatches", () => {
    render(<ProductTag card={card("B0714JQV6D")} index={0} />);
    expect(screen.getByText("Purple and gray, judged by a model from the photo")).toBeTruthy();
    expect(tag().querySelectorAll(".swatch")).toHaveLength(2);
  });

  test("a color judged twice shows one swatch", () => {
    render(<ProductTag card={{ ...card("B0039TJYSS"), color_secondary: "blue" }} index={0} />);
    expect(tag().querySelectorAll(".swatch")).toHaveLength(1);
  });

  test("an extended-range tag says 2023 range", () => {
    render(<ProductTag card={card("B09X9XW42H")} index={0} />);
    expect(screen.getByText("$18.99")).toBeTruthy();
    expect(screen.getByText("2023 listing")).toBeTruthy();
    expect(screen.getByText("2023 range")).toBeTruthy();
    expect(screen.getByText("Brown and silver, judged by a model from the photo")).toBeTruthy();
  });

  test("a partner tag shows 'today' and its merchant", () => {
    render(<ProductTag card={card("fx-p2")} index={0} />);
    expect(screen.getByText("$39.95")).toBeTruthy();
    expect(screen.getByText("today")).toBeTruthy();
    expect(screen.getByText("from Ramp Life, 2 offers")).toBeTruthy();
    expect(screen.queryByText("Inferred")).toBeNull();
  });

  test("a partner tag with one offer names only the merchant, and marks inferred fields", () => {
    render(<ProductTag card={{ ...card("fx-p2"), offer_count: 1, inferred_fields: ["price"] }} index={0} />);
    expect(screen.getByText("from Ramp Life")).toBeTruthy();
    expect(screen.getByText("Inferred")).toBeTruthy();
  });

  test("a tag with no price says so", () => {
    render(<ProductTag card={card("B0164GYRBG")} index={0} />);
    expect(screen.getByText("No listed price")).toBeTruthy();
    expect(screen.queryByText("2020 listing")).toBeNull();
  });

  test("a price range shows both ends", () => {
    render(<ProductTag card={card("B07944PNH6")} index={0} />);
    expect(screen.getByText("$29.44–$49.99")).toBeTruthy();
    expect(screen.getByText("2020 listing")).toBeTruthy();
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
    // Focus moves to the first tag revealed (where the button was), and the revealed row is brought into view.
    expect(document.activeElement).toBe(all[6]);
    expect(all[6].getAttribute("tabindex")).toBe("-1");
    expect(vi.mocked(Element.prototype.scrollIntoView).mock.contexts.at(-1)).toBe(all[7]);
  });
});

describe("landing", () => {
  test("each tag carries its landing delay, in citation order", () => {
    render(<Thread turns={buildScene("answer").conv.turns} partnersOn={false} onRetry={vi.fn()} onEdit={vi.fn()} onRestart={vi.fn()} onSearchPartners={vi.fn()} />);
    const delays = [...document.querySelectorAll<HTMLElement>("article.tag")].map((t) => parseFloat(t.style.getPropertyValue("--land-delay")));
    expect(delays).toHaveLength(3);
    // Mounted with the answer, they land after it, each a beat after the one before.
    expect(delays[0]).toBeGreaterThanOrEqual(340);
    expect(Math.abs(delays[1] - delays[0] - 80)).toBeLessThanOrEqual(1);
    expect(Math.abs(delays[2] - delays[1] - 80)).toBeLessThanOrEqual(1);
  });
});
