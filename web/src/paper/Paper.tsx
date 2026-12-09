// A piece of washi laid on the page: the element casts the soft shadow and its ::before is the
// deckled sheet (paper.css, `.papered`). The edge comes from `deckle(seed)`, so it never changes
// between renders; `large` tears it a little rougher, for the big sheets. A large piece also measures
// itself, so its long sides get as many points as they need to tear as finely as its top edge
// (`decklePoints`); small pieces keep the mockup's 64 a side.
import {
  createElement, useCallback, useLayoutEffect, useMemo, useRef, useState, type ComponentPropsWithRef, type CSSProperties,
  type Ref,
} from "react";
import { DECKLE_LARGE, DECKLE_SMALL, deckle, decklePoints } from "./deckle";

export type PaperTag = "div" | "form" | "aside" | "article" | "section" | "button";

export type PaperProps<T extends PaperTag = "div"> = {
  as?: T;
  seed: number;
  large?: boolean;
} & Omit<ComponentPropsWithRef<T>, "as">;

export function Paper<T extends PaperTag = "div">({ as, seed, large = false, className, style, ref, ...rest }: PaperProps<T>) {
  const own = useRef<HTMLElement | null>(null);
  const setRef = useCallback((el: HTMLElement | null) => {
    own.current = el;
    const outer = ref as Ref<HTMLElement> | undefined;
    if (typeof outer === "function") outer(el);
    else if (outer) outer.current = el;
  }, [ref]);

  // Measured before the first paint (and again on resize), so a large piece never shows a coarser edge first.
  const [points, setPoints] = useState(() => decklePoints(0, 0)); // the mockup's 64 a side, until measured
  useLayoutEffect(() => {
    const el = own.current;
    if (!large || !el) return;
    const measure = () => {
      const next = decklePoints(el.offsetWidth, el.offsetHeight);
      setPoints((p) => (p.x === next.x && p.y === next.y ? p : next));
    };
    measure();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [large]);

  const edge = useMemo(
    () => (large ? deckle(seed, DECKLE_LARGE, points.x, points.y) : deckle(seed, DECKLE_SMALL)),
    [seed, large, points],
  );
  const merged = useMemo(() => ({ "--deckle": edge, ...style }) as CSSProperties, [edge, style]);
  // createElement, because JSX would check `rest` against every tag at once; PaperProps<T> already
  // checked it against the one tag at the call site.
  return createElement(as ?? "div", {
    ...rest, ref: setRef, className: className ? `papered ${className}` : "papered", style: merged,
  });
}
