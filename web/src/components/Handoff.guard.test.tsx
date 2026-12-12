// The hand-off's defensive path, in a file of its own because it blinds React's element refs (a mock of `useRef`): with
// nothing to travel with, the page still lands, at once, and nothing is drawn over it.
import { cleanup, render } from "@testing-library/react";
import { afterEach, expect, test, vi } from "vitest";
import type { Box } from "../film/film";
import { Handoff } from "./Handoff";

vi.mock("react", async (importOriginal) => {
  const react = await importOriginal<typeof import("react")>();
  // A ref made for an element (`useRef(null)`) never gets it, as if the movers were not on the page. The real hook still
  // runs, so the hooks keep their order.
  const useRef = ((initial: unknown) => {
    const ref = react.useRef(initial);
    if (initial !== null) return ref;
    return { get current() { return null; }, set current(_: unknown) { /* blind */ } };
  }) as typeof react.useRef;
  return { ...react, useRef };
});

afterEach(cleanup);

const WORD: Box = { x: 545, y: 300, w: 350, h: 132, fontSize: 132, fontWeight: 600 };
const TAG: Box = { x: 600, y: 470, w: 240, h: 50, fontSize: 40, fontWeight: 500 };

test("with nothing to travel with, the page lands at once and nothing is drawn over it", () => {
  const onLanded = vi.fn();
  const targets = vi.fn(() => ({ word: new DOMRect(), tag: new DOMRect() }));
  render(<Handoff word={WORD} tag={TAG} targets={targets} frame={null} reduced={false} onLanded={onLanded} />);
  expect(onLanded).toHaveBeenCalledTimes(1);
  expect(targets).not.toHaveBeenCalled();
  expect(document.querySelectorAll(".handoff-word, .handoff-say, .handoff-tag")).toHaveLength(0);
});
