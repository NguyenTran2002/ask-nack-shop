// The hand-off: the film's last shot becomes the Start page (App.tsx draws it in the film's layer, FilmLayer.tsx). At the
// film's end card Flow lays its own wordmark ("Flow" and its dot) and "Simply ask" exactly over the film's, in the Start
// page's own typography at the film's size, and the film drops its own. Then the film's picture fades into the page
// while the two travel to their places (scaled down from the film's size, so they stay sharp), "Simply ask" dissolves
// into the tagline's "simply ask", and the tagline grows leftward, letter by letter, out of a copy laid over the page's
// own. Where the wordmark comes to rest it is laid out again as the page's own is (its size, its place, no transform),
// so the page's own can take its place unseen. The page lands 300 ms after the last letter starts: the wordmark is the
// page's own from then, the rest of the Start page enters as on any visit, and App puts the cursor in the ask box. The
// copy gives way to the page's tagline once its last letter has soaked in (film.css keeps the page's own under it until
// then). Timings: film/handoff.ts.
//
// A resize or a rotation lands it at once: the places it travels to have moved. With reduced motion there is no travel:
// the page lands at once under the film's last shot, which cross-fades into it.
import { useLayoutEffect, useRef, useState, type CSSProperties } from "react";
import { flushSync } from "react-dom";
import type { Box } from "../film/film";
import {
  DISSOLVE_LEAD_MS, DISSOLVE_MS, FRAME_FADE_EASE, FRAME_FADE_MS, flip, flipRight, GROWN_MS, LANDED_MS, LETTER_FROM, LETTER_MS,
  letterStart, moverAt, PREFIX, REDUCED_FADE_MS, SOAK, spacingToFit, TAIL, TRAVEL_EASE, TRAVEL_MS,
} from "../film/handoff";
import { BrandDot } from "./BrandDot";

/** After landing, the film's frame is kept for its last chord until the film is done, and this long at most. */
export const FILM_KEEP_MS = 10_000;

/** The Start page's line heights (start.css: the wordmark 78px/1, the tagline 21px/1.4), for the movers' line boxes. */
export const WORD_LINE = 1;
export const TAG_LINE = 1.4;

/** The film's tagline, as its end card sets it. */
const SAY = "Simply ask";

export interface HandoffProps {
  /** The film's wordmark and tagline on screen. */
  word: Box;
  tag: Box;
  /** Where the Start page's wordmark and tagline lie. */
  targets: () => { word: DOMRect; tag: DOMRect };
  /** The film's frame, which fades into the page. */
  frame: HTMLIFrameElement | null;
  reduced: boolean;
  /** The page is the visitor's. */
  onLanded: () => void;
}

/** `moving`: the two travel, then rest; `landed`: the page's own wordmark is up, the tagline's copy finishes growing;
 *  `gone`. */
type Stage = "moving" | "landed" | "gone";

export function Handoff({ word, tag, targets, frame, reduced, onLanded }: HandoffProps) {
  const [stage, setStage] = useState<Stage>(reduced ? "gone" : "moving");
  /** The wordmark at rest, laid out as the page's own. */
  const [rest, setRest] = useState<CSSProperties | null>(null);
  const wordRef = useRef<HTMLSpanElement>(null);
  const sayRef = useRef<HTMLSpanElement>(null);
  const tagRef = useRef<HTMLParagraphElement>(null);
  const tailRef = useRef<HTMLSpanElement>(null);
  const anims = useRef<Animation[]>([]);
  const wordTravel = useRef<Animation | null>(null);
  const landed = useRef(false);
  const latest = useRef({ onLanded, targets });
  useLayoutEffect(() => {
    latest.current = { onLanded, targets };
  });

  // Run once, on the frame Flow takes the end card. Idempotent under StrictMode (setup, cleanup, setup).
  useLayoutEffect(() => {
    const played: Animation[] = [];
    anims.current = played;
    const play = (el: Element | null, keyframes: Keyframe[], options: KeyframeAnimationOptions) => {
      if (!el || typeof el.animate !== "function") return null;
      const a = el.animate(keyframes, options);
      played.push(a);
      return a;
    };
    const land = () => {
      if (landed.current) return;
      landed.current = true;
      latest.current.onLanded();
    };
    const stop = () => {
      for (const a of played) a.cancel();
    };

    if (reduced) {
      play(frame, [{ opacity: 1 }, { opacity: 0 }], { duration: REDUCED_FADE_MS, easing: FRAME_FADE_EASE, fill: "forwards" });
      land();
      return stop;
    }

    const wordEl = wordRef.current, sayEl = sayRef.current, tagEl = tagRef.current, tailEl = tailRef.current;
    // Nothing to travel with (never expected): the page lands at once, so the visitor is never left under the film.
    if (!wordEl || !sayEl || !tagEl || !tailEl) {
      setStage("gone");
      land();
      return stop;
    }
    const to = latest.current.targets();

    // The tagline's copy, over the page's own.
    tagEl.style.left = `${to.tag.left}px`;
    tagEl.style.top = `${to.tag.top}px`;

    // Each mover as wide as the film's words (spaced as the film spaces them), ending in the page's own spacing; the
    // travel is reckoned from that end.
    const fit = (el: HTMLElement, b: Box, letters: number) => {
      el.style.letterSpacing = "";
      const own = parseFloat(getComputedStyle(el).letterSpacing) || 0;
      const r = el.getBoundingClientRect();
      const extra = spacingToFit(b.w, r.width, letters, b.fontSize);
      el.style.letterSpacing = `${own + extra}px`;
      return { from: `${own + extra}px`, end: `${own}px`, box: { ...b, x: r.left, y: r.top, w: r.width, h: r.height } };
    };
    const w = fit(wordEl, word, "Flow".length);
    const s = fit(sayEl, tag, SAY.length);
    const tail = tailEl.getBoundingClientRect();
    const a = flip(w.box, to.word);
    const b = flipRight(s.box, { left: tail.left, top: to.tag.top, right: tail.right, height: to.tag.height });
    const moved = (m: { dx: number; dy: number; k: number }) => `translate(${m.dx}px, ${m.dy}px) scale(${m.k})`;
    const ink = getComputedStyle(sayEl).color, ink2 = getComputedStyle(tagEl).color;

    for (const el of [wordEl, sayEl]) el.style.willChange = "transform";
    play(frame, [{ opacity: 1 }, { opacity: 0 }], { duration: FRAME_FADE_MS, easing: FRAME_FADE_EASE, fill: "forwards" });
    const travel = { duration: TRAVEL_MS, easing: TRAVEL_EASE, fill: "forwards" } as const;
    wordTravel.current = play(wordEl, [{ transform: "none", letterSpacing: w.from }, { transform: moved(a), letterSpacing: w.end }], travel);
    play(sayEl, [{ transform: "none", letterSpacing: s.from, color: ink }, { transform: moved(b), letterSpacing: s.end, color: ink2 }], travel);
    // "Simply ask" softens into "simply ask".
    const dissolve = { duration: DISSOLVE_MS, delay: TRAVEL_MS - DISSOLVE_LEAD_MS, easing: "ease" } as const;
    play(sayEl, [{ opacity: 1 }, { opacity: 0 }], { ...dissolve, fill: "forwards" });
    play(tailEl, [{ opacity: 0 }, { opacity: 1 }], { ...dissolve, fill: "backwards" });
    // The prefix grows leftward. Each letter ends on its own style (no fill forwards), so the copy is plain text by the
    // time it gives way. `left`, not a transform, so the letters stay inline and keep the tagline's own spacing.
    const from = { opacity: LETTER_FROM.opacity, filter: `blur(${LETTER_FROM.blur}px)`, left: `${LETTER_FROM.shift}px` };
    tagEl.querySelectorAll(".handoff-letter").forEach((el, i) =>
      play(el, [from, { opacity: 1, filter: "none", left: "0px" }], { duration: LETTER_MS, delay: letterStart(i), easing: SOAK, fill: "backwards" }));

    // At rest, the wordmark is laid out at the size and place the travel brought it to (the page's own), with no transform.
    const size = to.word.height / WORD_LINE; // the film's size times the travel's scale
    const atRest: CSSProperties = { left: to.word.left, top: to.word.top, fontSize: size, fontWeight: word.fontWeight, lineHeight: `${to.word.height}px` };
    // The clock. Once gone, nothing of the hand-off comes back (a stage never leaves `gone`).
    const timers = [
      window.setTimeout(() => {
        sayEl.style.willChange = "";
        setRest(atRest);
      }, TRAVEL_MS),
      window.setTimeout(() => { setStage((st) => (st === "gone" ? st : "landed")); land(); }, LANDED_MS),
      window.setTimeout(() => setStage("gone"), GROWN_MS),
    ];
    const stopClock = () => timers.forEach((t) => window.clearTimeout(t));
    // The places have moved: land now, in this frame, and stop the clock (the Handoff stays mounted on the landed page).
    const onResize = () => {
      stopClock();
      window.removeEventListener("resize", onResize);
      flushSync(() => { setStage("gone"); land(); });
    };
    window.addEventListener("resize", onResize);
    return () => {
      stopClock();
      window.removeEventListener("resize", onResize);
      stop();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // At rest: the travel's transform and spacing go in the commit that lays the wordmark out in their place.
  useLayoutEffect(() => {
    const el = wordRef.current;
    if (!rest || !el) return;
    wordTravel.current?.cancel();
    el.style.letterSpacing = "";
    el.style.willChange = "";
  }, [rest]);

  // Gone: nothing of the hand-off stays on screen (the frame is out of sight by then, film.css).
  useLayoutEffect(() => {
    if (stage !== "gone" || reduced) return;
    for (const a of anims.current) a.cancel();
  }, [stage, reduced]);

  if (stage === "gone") return null;
  const w = moverAt(word, WORD_LINE);
  const s = moverAt(tag, TAG_LINE);
  const at = (m: ReturnType<typeof moverAt>): CSSProperties =>
    ({ left: m.left, top: m.top, fontSize: m.fontSize, fontWeight: m.fontWeight, lineHeight: `${m.lineHeight}px` });
  // Drawn only (aria-hidden): the page's own wordmark and tagline are what is read.
  return (
    <>
      {stage === "moving" && (
        <>
          <span ref={wordRef} className="start-word handoff-word" aria-hidden="true" style={rest ?? at(w)}>Flow<BrandDot /></span>
          <span ref={sayRef} className="start-tag handoff-say" aria-hidden="true" style={at(s)}>{SAY}</span>
        </>
      )}
      <p ref={tagRef} className="start-tag handoff-tag" aria-hidden="true">
        {[...PREFIX].map((c, i) => <span key={i} className="handoff-letter">{c}</span>)}
        <span ref={tailRef} className="handoff-tail">{TAIL}</span>
      </p>
    </>
  );
}
