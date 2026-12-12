// The film's layer: "A minute with Flow" played live over the page, in an iframe of its own build (`film/`), with Flow's
// close mark in the top-right corner (styles/film.css). A modal dialog, as the product detail view is (Modal.tsx): focus
// moves into it (the film itself, whose Escape reaches Flow), Tab stays inside it, Escape closes it. The page behind it
// is App's to make inert, and focus goes back to the film line when App closes it.
//
// The way in, the lights going down (`dim`, 2.5 s): App has started the sound engine in the visitor's click
// (film/audio.ts) and lifts the Start page's pieces off (`data-film="dim"`), while the layer's dusk turns the light down
// under it, Flow's warm paper to a cool dusk to the film's black, edges first. The film loads unseen meanwhile. Once the
// lights are down (App is told, and lets the page rest under the dark) and the film has said it is ready, in either
// order, the frame rises over the black (`rise`) and the film is told to play; its own first picture is black too, and
// it fades up from there. A film not ready by then holds the dark (`hold`); after 1.5 s of holding, Flow's verdigris dot
// breathes in the middle until it is. With reduced motion the dim is a plain 0.6 s fade. The direct link has no click to
// start sound with: it opens dark with one line (`wait`), whose click wakes the engine App lent before the frame
// existed, lifts the line off, and goes on as above.
//
// Escape, the close mark and the film's own close request (Escape inside the film) all close it. Before the film rises,
// the lights come back up (`up`, 0.6 s, from wherever the dim had got to), then App is told and the page inks in again;
// once it has risen, the film is told to fade its sound and the layer fades out (`out`, 0.4 s). A film that never says
// it is ready within 30 s of the page being visible (a hidden tab stops the film's frames, so the wait starts afresh
// whenever the page shows again), or that reports an error, closes it the same way, and App is told it failed. A film
// that plays but never hands the page back closes it as Escape does, a few seconds after its end: it did play, so that
// is no failure. Nor is an error after `playing` (the film can post one late, at its end card): that closes it as Escape
// does too, and the visitor, who watched the film, is not told it failed to load. Messages count only from this layer's
// own frame, on this origin, in the film's contract (film/film.ts).
//
// At the film's end card it hands the page back: `onHandoff` gets the boxes of the film's wordmark and tagline and a way
// to answer the film, and whatever `handoff` draws lies above the film. A close then goes at once, with no fade, so App
// can land the page. Once App has landed (`landed`), the layer is no longer a dialog: it keeps the film's last chord (the
// frame) out of the way, inert and unseen, until `done` takes the frame away.
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type MouseEvent, type ReactNode } from "react";
import { wakeFilmAudio } from "../film/audio";
import { FILM_URL, filmCommand, parseFilmEvent, type Box, type FilmCommand } from "../film/film";
import { isCalm } from "../hooks/useCalm";
import { CloseIcon } from "./Icons";

/** The lights going down (film.css, `.film-dusk`). */
export const FILM_DIM_MS = 2500;
/** With reduced motion: a plain fade to black. */
export const FILM_DIM_CALM_MS = 600;
/** On the direct link, where the dark is already down: its line lifting off after the click. */
export const FILM_LINE_MS = 600;
/** How long the dark holds before the dot shows that the film is still on its way. */
export const FILM_DOT_MS = 1500;
/** The frame rising over the black, as the film is told to play. */
export const FILM_RISE_MS = 400;
/** A close before the film has risen: the lights come back up. */
export const FILM_UP_MS = 600;
/** A close once it has risen: the layer fades out while the film fades its sound (300 ms). */
export const FILM_OUT_MS = 400;
/** How long the film has to say it is ready before it counts as failed, counted while the page is visible. */
export const FILM_READY_MS = 30_000;
/** From the film's `playing`, how long it has to hand the page back: its end (60 s) and a few seconds more. */
export const FILM_BACKSTOP_MS = 66_000;

/** `wait`, the direct link's line on the dark; `dim`, the lights going down (on the direct link, its line lifting off);
 *  `hold`, down, the film not ready yet; `rise`, the frame rising as the film plays; `open`; `handoff`, the film handing
 *  the page back; `up`, the lights coming back up after a close before the film rose; `out`, fading out after a close. */
type Phase = "wait" | "dim" | "hold" | "rise" | "open" | "handoff" | "up" | "out";

/** The phases under which the dusk lies: from the click until the film has risen, and while the lights come back up. */
const DUSK: ReadonlySet<Phase> = new Set(["wait", "dim", "hold", "rise", "up"]);

/** The lights coming back up: the dusk's sheets lift in the reverse of their fall (film.css), the black first and the
 *  edges last, each from wherever it is, overlapping, within `FILM_UP_MS`: [sheet, delay, duration] in ms. So the light
 *  comes back through the night and the dusk to the paper, never through a flat grey. */
const LIFT: readonly (readonly [string, number, number])[] = [
  ["dusk-black", 0, 260], ["dusk-night", 80, 300], ["dusk-cool", 180, 320], ["dusk-edge", 260, 340],
];
/** With reduced motion only the black is there: a plain fade. */
const LIFT_CALM: readonly (readonly [string, number, number])[] = [["dusk-black", 0, FILM_UP_MS]];
const LIFT_EASE = "cubic-bezier(.3, 0, .3, 1)";

/** Lifts the dusk's sheets, each from its opacity now, by the Web Animations API (which outranks their own animations,
 *  and holds each where it is until its turn). Every sheet is taken over, one not yet fallen too (still in its own
 *  delay, at 0): held at 0, so it can't go on falling while the lights come up and then vanish with the dusk. False where
 *  the browser lacks the API: the dusk then clears as one (film.css). */
function liftDusk(dusk: HTMLElement | null, calm: boolean): boolean {
  if (!dusk || typeof dusk.animate !== "function") return false;
  for (const [sheet, delay, duration] of calm ? LIFT_CALM : LIFT) {
    const el = dusk.querySelector<HTMLElement>(`.${sheet}`);
    if (!el) continue;
    const now = parseFloat(getComputedStyle(el).opacity);
    const from = Number.isFinite(now) ? Math.max(now, 0) : 1;
    el.animate([{ opacity: from }, { opacity: 0 }], { delay, duration, easing: LIFT_EASE, fill: "both" });
  }
  return true;
}

export interface FilmLayerProps {
  /** It has gone: after the lights have come back up or its fade-out, or at once during the hand-off. */
  onClosed: () => void;
  /** The film failed to load or broke: it is closing. */
  onFailed: () => void;
  /** The film reached its end card: where its wordmark and tagline are, and a way to answer it (`took` or `close`). */
  onHandoff: (e: { word: Box; tag: Box }, post: (c: "took" | "close") => void) => void;
  /** What the hand-off draws above the film, given the frame (null once it is gone). */
  handoff?: (frame: HTMLIFrameElement | null) => ReactNode;
  /** The film has finished: its frame goes. */
  done: boolean;
  /** The film says it has finished (its music has ended). */
  onDone?: () => void;
  /** The lights are down: the page is out of sight. Not called when `direct`. */
  onShown?: () => void;
  /** The direct link opened it: dark from the first frame, waiting for a click. */
  direct?: boolean;
  /** The page has landed: no longer a dialog, only the frame kept until `done`. */
  landed?: boolean;
}

export function FilmLayer({ handoff, done, direct = false, landed = false, ...callbacks }: FilmLayerProps) {
  const [phase, setPhase] = useState<Phase>(direct ? "wait" : "dim");
  /** Reduced motion, as it was when the layer opened: the dim is a plain fade. */
  const [calm] = useState(isCalm);
  /** The breathing dot of a long hold. */
  const [dot, setDot] = useState(false);
  /** The direct link's line has lifted off. */
  const [lineGone, setLineGone] = useState(false);
  /** How the lights come back up after a close before the film rose: the dusk's sheets lifting in turn, or the dusk
   *  clearing as one where the browser can't animate them from script. */
  const [upBy, setUpBy] = useState<"lift" | "fade" | null>(null);
  const duskRef = useRef<HTMLDivElement>(null);
  const [frame, setFrame] = useState<HTMLIFrameElement | null>(null);
  const frameRef = useRef<HTMLIFrameElement | null>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const startRef = useRef<HTMLButtonElement>(null);
  const timers = useRef<{ dim?: number; dot?: number; rise?: number; ready?: number; backstop?: number; out?: number }>({});
  // What the listeners read: the latest callbacks, and where the layer stands.
  const latest = useRef(callbacks);
  /** The film has said something: it has loaded. */
  const heard = useRef(false);
  /** The film has said it is ready to play. */
  const ready = useRef(false);
  /** The lights are down (on the direct link, its line has lifted off). */
  const dimmed = useRef(false);
  /** The direct link's click has come. */
  const started = useRef(false);
  /** The film has been told to play. */
  const risen = useRef(false);
  /** The film has said it is playing: from then on an error from it is no failure to load. */
  const played = useRef(false);
  const leaving = useRef(false);
  const handingOff = useRef(false);
  const landedNow = useRef(landed);
  useLayoutEffect(() => {
    latest.current = callbacks;
    landedNow.current = landed;
  });

  const attachFrame = useCallback((el: HTMLIFrameElement | null) => {
    frameRef.current = el;
    setFrame(el);
  }, []);

  /** Tell the film, on this origin only. */
  const post = useCallback((c: FilmCommand) => {
    frameRef.current?.contentWindow?.postMessage(filmCommand(c), window.location.origin);
  }, []);

  /** The film rises, once the lights are down and it is ready, whichever comes last. */
  const rise = useCallback(() => {
    if (!dimmed.current || !ready.current || risen.current || leaving.current || handingOff.current || landedNow.current) return;
    risen.current = true;
    const t = timers.current;
    window.clearTimeout(t.dot);
    post("play");
    setPhase((p) => (p === "dim" || p === "hold" ? "rise" : p));
    t.rise = window.setTimeout(() => {
      setPhase((p) => (p === "rise" ? "open" : p));
      setDot(false); // under the risen frame by now
    }, FILM_RISE_MS);
  }, [post]);

  /** The lights go down for `ms`; then the film rises if it is ready, or the dark holds until it is. */
  const dimFor = useCallback((ms: number) => {
    const t = timers.current;
    window.clearTimeout(t.dim);
    t.dim = window.setTimeout(() => {
      if (leaving.current || landedNow.current) return;
      dimmed.current = true;
      if (direct) setLineGone(true);
      else latest.current.onShown?.();
      if (ready.current) {
        rise();
        return;
      }
      setPhase((p) => (p === "dim" ? "hold" : p));
      t.dot = window.setTimeout(() => setDot(true), FILM_DOT_MS);
    }, ms);
  }, [direct, rise]);

  const close = useCallback((failed: boolean) => {
    if (leaving.current || landedNow.current) return;
    leaving.current = true;
    const t = timers.current;
    for (const k of ["dim", "dot", "rise", "ready", "backstop"] as const) window.clearTimeout(t[k]);
    post("close");
    if (failed) latest.current.onFailed();
    if (handingOff.current) {
      latest.current.onClosed();
      return;
    }
    // Before the film has risen the lights come back up from wherever the dim had got to, the way they went down; after,
    // the layer fades out with the film's sound.
    const up = !risen.current;
    if (up) setUpBy(liftDusk(duskRef.current, calm) ? "lift" : "fade");
    setPhase(up ? "up" : "out");
    t.out = window.setTimeout(() => latest.current.onClosed(), up ? FILM_UP_MS : FILM_OUT_MS);
  }, [post, calm]);

  /** The direct link's click (on its line, or anywhere on the dark): the lent engine wakes in it, and the line lifts off. */
  const begin = useCallback(() => {
    if (started.current || leaving.current || landedNow.current) return;
    started.current = true;
    wakeFilmAudio();
    frameRef.current?.focus({ preventScroll: true });
    setPhase("dim");
    dimFor(FILM_LINE_MS);
  }, [dimFor]);
  const onDark = (e: MouseEvent<HTMLDivElement>) => {
    if (!(e.target instanceof Element) || !e.target.closest(".film-close")) begin();
  };

  // In on open: the film takes focus, or on the direct link its line.
  useLayoutEffect(() => {
    if (!landedNow.current) (direct ? startRef.current : frameRef.current)?.focus({ preventScroll: true });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The lights going down (not on the direct link: it waits for its click), and the wait for the film to say it is
  // ready: 30 s of the page being visible. A hidden tab stops the film's frames, so the film can't get ready there: the
  // wait stops while the page is hidden, and starts afresh, in full, when it shows again. Idempotent under StrictMode
  // (setup, cleanup, setup).
  useEffect(() => {
    const t = timers.current;
    if (leaving.current || landedNow.current) return;
    if (!direct) dimFor(calm ? FILM_DIM_CALM_MS : FILM_DIM_MS);
    const wait = () => {
      window.clearTimeout(t.ready);
      if (document.hidden || heard.current || leaving.current || landedNow.current) return;
      t.ready = window.setTimeout(() => close(true), FILM_READY_MS);
    };
    wait();
    document.addEventListener("visibilitychange", wait);
    return () => {
      document.removeEventListener("visibilitychange", wait);
      for (const k of ["dim", "dot", "rise", "ready", "backstop", "out"] as const) window.clearTimeout(t[k]);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // The film's messages: from this layer's frame, on this origin, in the contract; anything else is ignored.
  useEffect(() => {
    const onMessage = (e: MessageEvent) => {
      const win = frameRef.current?.contentWindow;
      if (!win || e.source !== win || e.origin !== window.location.origin) return;
      const ev = parseFilmEvent(e.data);
      if (!ev) return;
      const t = timers.current;
      heard.current = true; // a word from the film: it has loaded
      window.clearTimeout(t.ready);
      switch (ev.event) {
        case "ready":
          ready.current = true;
          rise();
          return;
        case "playing":
          played.current = true;
          // It has until a little after its end to hand the page back; if it never does, the layer closes as Escape
          // closes it, not as a failure (the film did play).
          if (handingOff.current || leaving.current || landedNow.current) return;
          window.clearTimeout(t.backstop);
          t.backstop = window.setTimeout(() => close(false), FILM_BACKSTOP_MS);
          return;
        case "close":
          close(false);
          return;
        case "error":
          // Before it played, the film failed to load; after, it did play, and the layer closes as the backstop's does.
          close(!played.current);
          return;
        case "handoff":
          if (handingOff.current || leaving.current || landedNow.current) return;
          window.clearTimeout(t.backstop);
          handingOff.current = true;
          setPhase("handoff");
          latest.current.onHandoff({ word: ev.word, tag: ev.tag }, post);
          return;
        case "done":
          latest.current.onDone?.();
          return;
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [close, post, rise]);

  // Escape closes it, caught on the way down so nothing on the page behind hears it (while the lights come back up too).
  useEffect(() => {
    if (landed) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape" || e.isComposing) return;
      e.stopPropagation();
      e.preventDefault();
      close(false);
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [landed, close]);

  // Tab and Shift+Tab wrap between the film (on the direct link, before its click, its line) and the close mark. Keys
  // pressed inside the film never reach this page, so Shift+Tab out of the film lands on the guard before it, which
  // passes focus on to the close mark.
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "Tab") return;
    const items = [phase === "wait" ? startRef.current : frameRef.current, closeRef.current]
      .filter((el): el is HTMLIFrameElement | HTMLButtonElement => el !== null);
    if (items.length === 0) return;
    const first = items[0];
    const last = items[items.length - 1];
    const at = document.activeElement;
    if (e.shiftKey ? at === first : at === last) {
      e.preventDefault();
      (e.shiftKey ? last : first).focus();
    }
  };

  const live = !landed;
  const shown = landed ? "landed" : phase;
  return (
    <>
      {/* The light on the page, going down: drawn over the page, under the layer (film.css). */}
      {live && DUSK.has(phase) && (
        <div ref={duskRef} className="film-dusk" data-phase={phase} data-up={upBy ?? undefined} data-direct={direct || undefined}
          data-calm={calm || undefined} aria-hidden="true">
          <span className="dusk-edge" />
          <span className="dusk-cool" />
          <span className="dusk-night" />
          <span className="dusk-black" />
        </div>
      )}
      <div
        className="film-layer"
        data-phase={shown}
        role={live ? "dialog" : undefined}
        aria-modal={live || undefined}
        aria-label={live ? "A minute with Flow" : undefined}
        aria-hidden={landed || undefined}
        inert={landed || undefined}
        onKeyDown={live ? onKeyDown : undefined}
        onClick={live && phase === "wait" ? onDark : undefined}
      >
        {live && <span className="film-guard" tabIndex={0} onFocus={() => closeRef.current?.focus()} />}
        {/* Under the frame, so the rising film covers it. */}
        {dot && <span className="film-dot" aria-hidden="true" />}
        {!done && (
          <iframe ref={attachFrame} className="film-frame" src={FILM_URL} title="A minute with Flow" allow="autoplay; fullscreen"
            tabIndex={phase === "wait" ? -1 : undefined} />
        )}
        {direct && !lineGone && live && (
          <button ref={startRef} type="button" className="film-start" inert={phase !== "wait" || undefined} onClick={begin}>
            <span className="film-start-play" aria-hidden="true">{"\u25B6\uFE0E"}</span>
            A minute with Flow <span className="film-start-quiet">· click to start · sound on</span>
          </button>
        )}
        {handoff?.(frame)}
        {live && (
          <button ref={closeRef} type="button" className="film-close" aria-label="Close the film" onClick={() => close(false)}>
            <CloseIcon size={18} />
          </button>
        )}
      </div>
    </>
  );
}
