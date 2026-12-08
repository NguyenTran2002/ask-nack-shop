import { describe, expect, test } from "vitest";
import { DECKLE_LARGE, DECKLE_SMALL, deckle } from "./deckle";

describe("deckle", () => {
  test("deckle has 65 points per side and is stable for a seed", () => {
    const d = deckle(17);
    expect(d.startsWith("polygon(")).toBe(true);
    expect(d.slice(8, -1).split(",").length).toBe(4 * 65);
    expect(deckle(17)).toBe(d);
    expect(deckle(54)).not.toBe(d);
  });

  test("jitter never exceeds the amplitude", () => {
    const px = [...deckle(9, DECKLE_LARGE).matchAll(/(-?[\d.]+)px/g)].map((m) => Number(m[1]));
    expect(px.length).toBe(4 * 65);
    for (const v of px) {
      expect(v).toBeGreaterThanOrEqual(0);
      expect(v).toBeLessThanOrEqual(DECKLE_LARGE);
    }
    expect(DECKLE_SMALL).toBe(1.7);
    expect(DECKLE_LARGE).toBe(2.6);
  });
});
