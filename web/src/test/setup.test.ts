import { expect, test, vi } from "vitest";
import { setReducedMotion } from "./setup";

const QUERY = "(prefers-reduced-motion: reduce)";

test("setReducedMotion notifies listeners when it turns on and when it turns off", () => {
  const mql = window.matchMedia(QUERY);
  const fn = vi.fn();
  mql.addEventListener("change", fn);
  setReducedMotion(true);
  expect(fn).toHaveBeenLastCalledWith(expect.objectContaining({ matches: true }));
  expect(mql.matches).toBe(true);
  setReducedMotion(false);
  expect(fn).toHaveBeenCalledTimes(2);
  expect(fn).toHaveBeenLastCalledWith(expect.objectContaining({ matches: false }));
  expect(mql.matches).toBe(false);
  mql.removeEventListener("change", fn);
});

test("setReducedMotion does not notify listeners of other queries", () => {
  const fn = vi.fn();
  window.matchMedia("(min-width: 600px)").addEventListener("change", fn);
  setReducedMotion(true);
  setReducedMotion(false);
  expect(fn).not.toHaveBeenCalled();
});

test("leaves reduced motion on at the end of a test...", () => {
  setReducedMotion(true);
  expect(window.matchMedia(QUERY).matches).toBe(true);
});

test("...and it is back off for the next test", () => {
  expect(window.matchMedia(QUERY).matches).toBe(false);
});
