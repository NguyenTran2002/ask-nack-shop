// A piece of washi laid on the page: the element casts the soft shadow and its ::before is the
// deckled sheet (paper.css, `.papered`). The edge comes from `deckle(seed)`, so it never changes
// between renders; `large` tears it a little rougher, for the big sheets.
import { createElement, useMemo, type ComponentPropsWithRef, type CSSProperties } from "react";
import { DECKLE_LARGE, DECKLE_SMALL, deckle } from "./deckle";

export type PaperTag = "div" | "form" | "aside" | "article" | "section" | "button";

export type PaperProps<T extends PaperTag = "div"> = {
  as?: T;
  seed: number;
  large?: boolean;
} & Omit<ComponentPropsWithRef<T>, "as">;

export function Paper<T extends PaperTag = "div">({ as, seed, large = false, className, style, ...rest }: PaperProps<T>) {
  const edge = useMemo(() => deckle(seed, large ? DECKLE_LARGE : DECKLE_SMALL), [seed, large]);
  const merged = useMemo(() => ({ "--deckle": edge, ...style }) as CSSProperties, [edge, style]);
  // createElement, because JSX would check `rest` against every tag at once; PaperProps<T> already
  // checked it against the one tag at the call site.
  return createElement(as ?? "div", { ...rest, className: className ? `papered ${className}` : "papered", style: merged });
}
