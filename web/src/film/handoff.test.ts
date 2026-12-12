import { expect, test } from "vitest";
import { flip, flipRight, LANDED_MS, letterStart, GROWN_MS, moverAt, PREFIX, spacingToFit, TAIL } from "./handoff";

test("flip scales by height and moves the top-left corner", () =>
  expect(flip({ x: 100, y: 300, w: 760, h: 315 }, { left: 900, top: 400, width: 188, height: 78 })).toEqual({ dx: 800, dy: 100, k: 78 / 315 }));

test("flipRight lines up right edges", () => {
  const r = flipRight({ x: 760, y: 680, w: 400, h: 80, fontSize: 80, fontWeight: 500 }, { left: 1000, top: 500, right: 1100, height: 21 });
  expect(r.k).toBeCloseTo(21 / 80);
  expect(r.dx).toBeCloseTo(1100 - 400 * (21 / 80) - 760);
  expect(r.dy).toBe(-180);
});

test("the tagline is the prefix plus the tail", () => expect(PREFIX + TAIL).toBe("The store where you simply ask"));

test("the letters grow right to left, 38 ms apart, from 250 ms after landing; landed 300 ms after the last one starts", () => {
  const n = PREFIX.length;
  expect(letterStart(n - 1)).toBe(2400 + 250); // the space before "simply" first
  expect(letterStart(n - 2)).toBe(2400 + 250 + 38);
  expect(letterStart(0)).toBe(2400 + 250 + (n - 1) * 38); // the T last
  expect(LANDED_MS).toBe(letterStart(0) + 300);
  expect(GROWN_MS).toBe(letterStart(0) + 900); // the T has soaked in
});

test("a mover lies on the film's words: their left edge, its line box centred on the film's, in Flow's own line height", () => {
  const word = { x: 545, y: 300, w: 350, h: 132, fontSize: 132, fontWeight: 600 };
  expect(moverAt(word, 1)).toEqual({ left: 545, top: 300, fontSize: 132, fontWeight: 600, lineHeight: 132 });
  const tag = { x: 600, y: 470, w: 240, h: 50, fontSize: 40, fontWeight: 500 };
  // The film sets its tagline at 1.25, Flow at 1.4: the same centre, so the same baseline.
  const at = moverAt(tag, 1.4);
  expect(at.top + at.lineHeight / 2).toBeCloseTo(470 + 50 / 2);
  expect(at.lineHeight).toBeCloseTo(56);
});

test("the spacing that makes a mover as wide as the film's words, within reason", () => {
  // 10 letters, 4.8 px short: 0.48 px more after each.
  expect(spacingToFit(240, 235.2, 10, 40)).toBeCloseTo(0.48);
  expect(spacingToFit(240, 240, 10, 40)).toBe(0);
  // A width that far off means another font drew it (a font still loading): no fit at all.
  expect(spacingToFit(300, 240, 10, 40)).toBe(0);
  expect(spacingToFit(240, 240, 0, 40)).toBe(0);
});
