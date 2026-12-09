import { describe, expect, test } from "vitest";
import { DECKLE_LARGE, DECKLE_SMALL, deckle, decklePoints } from "./deckle";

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

  test("a long side gets more points, so it tears as finely as the large sheet's top edge", () => {
    expect(decklePoints(440, 868)).toEqual({ x: 64, y: 126 }); // the partner sheet at 900 px: 6.9 px apart all round
    expect(decklePoints(440, 560)).toEqual({ x: 64, y: 81 });
    expect(decklePoints(200, 60)).toEqual({ x: 64, y: 64 }); // short sides keep the mockup's 64
    expect(decklePoints(0, 0)).toEqual({ x: 64, y: 64 });

    const d = deckle(461, DECKLE_LARGE, 64, 126);
    expect(d.slice(8, -1).split(",").length).toBe(2 * 65 + 2 * 127);
    expect(deckle(17, DECKLE_SMALL, 64, 64)).toBe(deckle(17)); // the same edge as before for 64 a side
  });
});
