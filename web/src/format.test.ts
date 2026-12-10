import { describe, expect, test } from "vitest";
import {
  COLOR_PROVENANCE, COLOR_SWATCH, colorNames, conditionLabel, formatMoney, linePrice, lineSource, priceOf,
  priceText, ratingText, safeHref, sourceText, stepLabel, stepsCount, visibleCards, workingLabel,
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

  test("priceOf writes a detail's price as priceText writes a card's", () => {
    expect(priceOf(33.81, 33.81)).toBe("$33.81");
    expect(priceOf(29.44, 49.99)).toBe("$29.44–$49.99");
    expect(priceOf(null, null)).toBeNull();
  });

  test("sourceText names the catalog and its listing year, or Shopify's catalog for a partner", () => {
    expect(sourceText("project-2020")).toEqual({ name: "2020 catalog", note: "Listed in 2020" });
    expect(sourceText("extended-2023")).toEqual({ name: "2023 range", note: "Listed in 2023" });
    expect(sourceText("partner")).toEqual({ name: "Shopify catalog", note: "Offers from partner merchants" });
  });

  test("colorNames names one or two colors; the provenance is said beside them", () => {
    expect(colorNames("green", null)).toBe("Green");
    expect(colorNames("purple", "gray")).toBe("Purple and gray");
    expect(colorNames(null, null)).toBeNull();
    expect(COLOR_PROVENANCE).toBe("judged by a model from the photo");
  });

  test("ratingText: a score out of 5 and a count of ratings, never reviews", () => {
    expect(ratingText(4.8, 90121)).toEqual({ score: "4.8 out of 5", count: "90,121 ratings" });
    expect(ratingText(4, 1)).toEqual({ score: "4.0 out of 5", count: "1 rating" });
    expect(ratingText(3.25, null)).toEqual({ score: "3.3 out of 5", count: null });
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
    expect(workingLabel("Searching the store…")).toBe("Searching the store…");
    expect(stepLabel("Searching the store…")).toBe("Searching the store");
    expect(stepLabel("Comparing prices")).toBe("Comparing prices");
  });

  test("stepsCount", () => {
    expect(stepsCount(1)).toBe("1 step");
    expect(stepsCount(4)).toBe("4 steps");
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
    // A store line names no source (its price is simply the store's); a partner line names who sells it.
    expect(lineSource(ZEST)).toBeNull();
    expect(lineSource(MOTH)).toBeNull();
    expect(lineSource(RAMP)).toBe("Sold by Ramp Life");
    expect(lineSource({ ...RAMP, card: { ...RAMP.card, merchant: null } })).toBeNull();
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
