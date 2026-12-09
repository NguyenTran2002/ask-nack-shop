import { describe, expect, test } from "vitest";
import { landingClock } from "./landing";

describe("landingClock", () => {
  test("tags that arrive with the answer land 350 ms after it, 80 ms apart; later ones land at once, never bunched", () => {
    let now = 1000;
    const claim = landingClock(1000, () => now);
    expect(["a", "b", "c"].map(claim)).toEqual([350, 430, 510]);
    expect(claim("a")).toBe(350); // the same piece keeps its delay on every render
    now = 3000; // long after the answer: no wait at all
    expect(claim("d")).toBe(0);
    expect(claim("e")).toBe(80); // arriving together, they still land one after the other
  });
});
