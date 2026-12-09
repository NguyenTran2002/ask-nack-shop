// jsdom lacks these browser APIs; the UI tests need harmless stand-ins.
import { afterEach, vi } from "vitest";

let reduced = false;
const listeners = new Set<{ query: string; fn: (e: MediaQueryListEvent) => void }>();

const isReducedQuery = (query: string) => query.includes("prefers-reduced-motion") && query.includes("reduce");

function matches(query: string): boolean {
  return isReducedQuery(query) ? reduced : false;
}

/** Make `(prefers-reduced-motion: reduce)` match (or not) and notify listeners. */
export function setReducedMotion(on: boolean): void {
  reduced = on;
  for (const l of listeners) {
    if (isReducedQuery(l.query)) l.fn({ matches: on, media: l.query } as MediaQueryListEvent);
  }
}

// Each test starts with motion allowed; the reset is silent, as the browser setting is not touched mid-test.
afterEach(() => {
  reduced = false;
});

type Listener = (e: MediaQueryListEvent) => void;

window.matchMedia = ((query: string) => {
  const handles = new Map<Listener, { query: string; fn: Listener }>();
  return {
    get matches() {
      return matches(query);
    },
    media: query,
    onchange: null,
    addEventListener: (_: string, fn: Listener) => {
      const h = { query, fn };
      handles.set(fn, h);
      listeners.add(h);
    },
    removeEventListener: (_: string, fn: Listener) => {
      const h = handles.get(fn);
      if (h) listeners.delete(h);
      handles.delete(fn);
    },
    addListener: () => {},
    removeListener: () => {},
    dispatchEvent: () => false,
  } as unknown as MediaQueryList;
}) as typeof window.matchMedia;

Element.prototype.scrollIntoView = vi.fn();
URL.createObjectURL = vi.fn(() => "blob:flow-test");
URL.revokeObjectURL = vi.fn();
globalThis.ResizeObserver = class {
  observe() {}
  unobserve() {}
  disconnect() {}
} as unknown as typeof ResizeObserver;
