// The hand-off's geometry and clock: how the film's end-card words become the Start page's wordmark and tagline
// (components/Handoff.tsx). Pure functions and numbers, no DOM work. All times in ms from the moment Flow takes the
// end card (the film's `handoff`), all lengths in CSS px of the window.
import type { Box } from "./film";

/** The tagline's words before the film's own two: they grow in, letter by letter, right to left. */
export const PREFIX = "The store where you ";
/** The film's "Simply ask", as the tagline ends it. */
export const TAIL = "simply ask";

/** The film's last shot fades into the page. */
export const FRAME_FADE_MS = 1700;
export const FRAME_FADE_EASE = "ease-in-out";
/** The wordmark and "Simply ask" travel to their places. */
export const TRAVEL_MS = 2400;
export const TRAVEL_EASE = "cubic-bezier(.5, 0, .2, 1)";
/** "Simply ask" dissolves into the tagline's "simply ask", starting a little before it lands. */
export const DISSOLVE_MS = 450;
export const DISSOLVE_LEAD_MS = 100;
/** The prefix's letters: the first starts this long after landing, the next this much later, each soaking in for. */
export const LETTERS_AFTER_MS = 250;
export const LETTER_GAP_MS = 38;
export const LETTER_MS = 900;
/** Flow's `soak` (tokens.css). */
export const SOAK = "cubic-bezier(.16, 1, .3, 1)";
/** How a letter starts: no ink yet, a little blurred, a little to the right. */
export const LETTER_FROM = { opacity: 0, blur: 3, shift: 6 };
/** The page is the visitor's this long after the last letter starts. */
export const LANDED_AFTER_MS = 300;
/** With reduced motion there is no travel: the film's last shot cross-fades into the page. */
export const REDUCED_FADE_MS = 800;

/** When the prefix's letter `i` (left to right) starts: right to left, so the last letter goes first. */
export function letterStart(i: number): number {
  return TRAVEL_MS + LETTERS_AFTER_MS + (PREFIX.length - 1 - i) * LETTER_GAP_MS;
}

/** The page lands: the rest of the Start page enters and the ask box takes focus. */
export const LANDED_MS = letterStart(0) + LANDED_AFTER_MS;
/** The tagline has grown in full: its copy gives way to the page's own. */
export const GROWN_MS = letterStart(0) + LETTER_MS;

/** Translate, then scale from the top-left corner, so `from` lies on `to`; the scale is the ratio of their heights. */
export function flip(from: { x: number; y: number; w: number; h: number }, to: { left: number; top: number; width: number; height: number }): { dx: number; dy: number; k: number } {
  return { dx: to.left - from.x, dy: to.top - from.y, k: to.height / from.h };
}

/** `flip`, lining up the right edges instead: "Simply ask" onto the tagline's "simply ask" (the S and the s differ). */
export function flipRight(from: Box, to: { left: number; top: number; right: number; height: number }): { dx: number; dy: number; k: number } {
  const k = to.height / from.h;
  return { dx: to.right - from.w * k - from.x, dy: to.top - from.y, k };
}

/**
 * Where a mover is laid out over the film's words: their left edge, at their font size and weight, its line box (in
 * Flow's own line height, `lineHeight` times the size) centred on the film's. The film's box is centred on its words,
 * so the two baselines meet even where the film sets a different line height (its tagline is at 1.25, Flow's at 1.4),
 * and the mover's line box is in the same proportion as its target's, so the ratio of their heights is the ratio of
 * their font sizes.
 */
export function moverAt(b: Box, lineHeight: number): { left: number; top: number; fontSize: number; fontWeight: number; lineHeight: number } {
  const lh = b.fontSize * lineHeight;
  return { left: b.x, top: b.y + b.h / 2 - lh / 2, fontSize: b.fontSize, fontWeight: b.fontWeight, lineHeight: lh };
}

/**
 * The spacing to add after each of `letters` letters so words laid out `natural` px wide fill the film's `target` px
 * (the film may space its letters otherwise: its tagline is set at 0.012 em). Nothing when the gap is more than
 * 0.05 em a letter: another font drew one of them (a font still loading), and spacing would not make them alike.
 */
export function spacingToFit(target: number, natural: number, letters: number, fontSize: number): number {
  if (letters <= 0) return 0;
  const each = (target - natural) / letters;
  return Math.abs(each) > 0.05 * fontSize ? 0 : each;
}
