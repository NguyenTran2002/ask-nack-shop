import { describe, expect, test } from "vitest";
import {
  COLOR_PROVENANCE, COLOR_SWATCH, colorNote, conditionLabel, formatArgs, formatMoney, linePrice, lineSource,
  priceText, priceYear, rangeLabel, safeHref, stepLabel, stepsCount, totalNote, visibleCards, workingLabel,
} from "./format";
import type { CartLine, Color, ProductCard } from "./api/types";

const card = (p: Partial<ProductCard> = {}): ProductCard => ({
  product_id: "B0TEST", source: "project-2020", title: "A product", listed_year: 2020,
  price_low: 10, price_high: 10, ...p,
});
const line = (c: ProductCard, quantity: number, label: CartLine["label"]): CartLine =>
  ({ card: c, quantity, unit_price: c.price_low ?? 0, label });

const ZEST = line(card({ price_low: 33.81, price_high: 33.81 }), 1, "2020 listing");
const RAMP = line(card({ source: "partner", listed_year: null, merchant: "Ramp Life", price_low: 39.95, price_high: 39.95 }), 1, "partner, today");
const MOTH = line(card({ source: "extended-2023", listed_year: 2023, price_low: 18.99, price_high: 18.99 }), 1, "2023 listing");

const ALL_COLORS: Color[] = ["black", "white", "gray", "silver", "red", "pink", "orange", "yellow", "gold", "green",
  "blue", "purple", "brown", "beige", "clear", "multicolor"];

describe("format", () => {
  test("formatMoney writes US dollars to the cent", () => {
    expect(formatMoney(33.81)).toBe("$33.81");
    expect(formatMoney(1299.9)).toBe("$1,299.90");
    expect(formatMoney(33.81 + 39.95)).toBe("$73.76");
    expect(formatMoney(12, "CAD")).toBe("CA$12.00");
  });

  test("priceText shows one price, a range with an en dash, or nothing", () => {
    expect(priceText(card({ price_low: 33.81, price_high: 33.81 }))).toBe("$33.81");
    expect(priceText(card({ price_low: 29.44, price_high: 49.99 }))).toBe("$29.44–$49.99");
    expect(priceText(card({ price_low: null, price_high: null }))).toBeNull();
    expect(priceText(card({ price_low: 12, price_high: null }))).toBe("$12.00");
  });

  test("priceYear and rangeLabel follow the source", () => {
    expect(priceYear(card({ listed_year: 2020 }))).toBe("2020 listing");
    expect(priceYear(card({ source: "partner", listed_year: null }))).toBe("today");
    expect(priceYear(card({ source: "project-2020", listed_year: null }))).toBe("2020 listing");
    expect(priceYear(card({ source: "extended-2023", listed_year: null }))).toBe("2023 listing");
    expect(priceYear(card({ source: "extended-2023", listed_year: 2023 }))).toBe("2023 listing");
    expect(rangeLabel(card({ source: "extended-2023" }))).toBe("2023 range");
    expect(rangeLabel(card({ source: "project-2020" }))).toBeNull();
    expect(rangeLabel(card({ source: "partner" }))).toBeNull();
  });

  test("colorNote names one or two colors with their provenance", () => {
    expect(colorNote(card({ color_primary: "green" }))).toBe("Green, judged by a model from the photo");
    expect(colorNote(card({ color_primary: "purple", color_secondary: "gray" })))
      .toBe("Purple and gray, judged by a model from the photo");
    expect(colorNote(card({}))).toBeNull();
    expect(COLOR_PROVENANCE).toBe("judged by a model from the photo");
  });

  test("COLOR_SWATCH covers every color", () => {
    expect(Object.keys(COLOR_SWATCH).sort()).toEqual([...ALL_COLORS].sort());
    expect(COLOR_SWATCH.black).toBe("#222222");
    expect(COLOR_SWATCH.blue).toBe("#3F68A8");
    expect(COLOR_SWATCH.clear).toBe("linear-gradient(135deg, #fff 45%, #cfd8dc 55%)");
    expect(COLOR_SWATCH.multicolor).toBe("conic-gradient(#B23A3A, #E5C547, #5E8B4A, #3F68A8, #7A5A9E, #B23A3A)");
  });

  test("workingLabel and stepLabel add or strip one ellipsis", () => {
    expect(workingLabel("Comparing prices")).toBe("Comparing prices…");
    expect(workingLabel("Searching our extended range…")).toBe("Searching our extended range…");
    expect(stepLabel("Searching our extended range…")).toBe("Searching our extended range");
    expect(stepLabel("Comparing prices")).toBe("Comparing prices");
  });

  test("stepsCount", () => {
    expect(stepsCount(1)).toBe("1 step");
    expect(stepsCount(4)).toBe("4 steps");
  });

  test("formatArgs writes a compact call and cuts long ones", () => {
    expect(formatArgs("search", { text: "skateboard helmet", filters: { price_max: 40 } }))
      .toBe('search(text: "skateboard helmet", filters: {"price_max":40})');
    expect(formatArgs("load_page", {})).toBe("load_page()");
    const long = formatArgs("search", { text: "x".repeat(500) });
    expect(long.length).toBeLessThanOrEqual(160);
    expect(long.endsWith("…")).toBe(true);
    // a cut that would land between the halves of a surrogate pair drops the whole pair
    for (const pad of [0, 1]) {
      const emoji = formatArgs("s", { t: "a".repeat(140 + pad) + "😀".repeat(20) });
      expect(emoji.length).toBeLessThanOrEqual(160);
      expect(emoji).not.toMatch(/[\uD800-\uDBFF]…$/);
      expect(emoji).not.toMatch(/[\uD800-\uDBFF](?![\uDC00-\uDFFF])/);
    }
  });

  test("visibleCards shows six and counts the rest", () => {
    const eight = Array.from({ length: 8 }, (_, i) => i);
    expect(visibleCards(eight)).toEqual({ shown: [0, 1, 2, 3, 4, 5], more: 2 });
    expect(visibleCards([1, 2, 3])).toEqual({ shown: [1, 2, 3], more: 0 });
    expect(visibleCards(eight, 3).more).toBe(5);
  });

  test("linePrice and lineSource", () => {
    expect(linePrice(ZEST)).toBe("$33.81");
    expect(linePrice({ ...ZEST, quantity: 2 })).toBe("2 × $33.81");
    expect(lineSource(ZEST)).toBe("2020 listing");
    expect(lineSource(RAMP)).toBe("partner, today, from Ramp Life");
  });

  test("totalNote names the kinds of price the cart mixes", () => {
    const tail = "so it isn’t a quote. Nothing is charged or sent to a merchant.";
    expect(totalNote({ lines: [ZEST, RAMP], subtotal: 73.76 }))
      .toBe(`Simulated. It mixes 2020 listing and today’s partner prices, ${tail}`);
    expect(totalNote({ lines: [ZEST, MOTH, RAMP], subtotal: 92.75 }))
      .toBe(`Simulated. It mixes 2020 listing, 2023 listing and today’s partner prices, ${tail}`);
    expect(totalNote({ lines: [ZEST], subtotal: 33.81 })).toBe(`Simulated, from 2020 listing prices, ${tail}`);
    expect(totalNote({ lines: [], subtotal: 0 })).toBe("");
  });

  test("conditionLabel", () => {
    expect([conditionLabel("new"), conditionLabel("used"), conditionLabel("refurbished"), conditionLabel("unknown")])
      .toEqual(["New", "Used", "Refurbished", null]);
  });

  test("safeHref accepts only http and https", () => {
    expect(safeHref("https://shop.example/p/1")).toBe("https://shop.example/p/1");
    expect(safeHref("http://shop.example/p/1")).toBe("http://shop.example/p/1");
    expect(safeHref("https://shop.example/a b")).toBe("https://shop.example/a%20b"); // the normalized href
    expect(safeHref("HTTPS://Shop.Example")).toBe("https://shop.example/");
    for (const bad of ["javascript:alert(1)", "data:text/html,x", "//evil.example", "not a url", "", "ftp://x.example/f"]) {
      expect(safeHref(bad)).toBeNull();
    }
  });
});
