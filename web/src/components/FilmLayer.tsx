// The film's layer: "A minute with Flow" played live over the page, in an iframe of its own build (`film/`), with Flow's
// close mark in the top-right corner (styles/film.css). A modal dialog, as the product detail view is (Modal.tsx): focus
// moves into it (the film itself, so Space or Enter reach its title screen), Tab stays inside it, Escape closes it. The
// page behind it is App's to make inert, and focus goes back to the film line when App closes it.
//
// It fades in over the page (600 ms; at once when the direct link opened it, as there is no page to fade from) and says
// so, so App lets the page sink under it only then. Escape, the close mark and the film's own close request (Escape
// inside the film) all close it: the film is told to fade its sound, the layer fades out (400 ms) from the opacity it
// has (a close during the fade-in starts from where the fade-in had got to, not from full dark), then App is told.
// A film that never says it is ready within 30 s of the page being visible (a hidden tab stops the film's frames, so the
// wait starts afresh whenever the page shows again), or that reports an error, closes it the same way, and App is told
// it failed. A film that plays but never hands the page back closes it as Escape does, a few seconds after its end: it
// did play, so that is no failure. Messages count only from this layer's own frame, on this origin, in the film's
// contract (film/film.ts).
//
// At the film's end card it hands the page back: `onHandoff` gets the boxes of the film's wordmark and tagline and a way
// to answer the film, and whatever `handoff` draws lies above the film. A close then goes at once, with no fade, so App
// can land the page. Once App has landed (`landed`), the layer is no longer a dialog: it keeps the film's last chord (the
// frame) out of the way, inert and unseen, until `done` takes the frame away.
import { useCallback, useEffect, useLayoutEffect, useRef, useState, type KeyboardEvent, type ReactNode } from "react";
import { FILM_URL, filmCommand, parseFilmEvent, type Box } from "../film/film";
import { CloseIcon } from "./Icons";

/** The layer's fade-in over the page (film.css). */
export const FILM_IN_MS = 600;
/** Its fade-out on a close mid-film, while the film fades its sound (300 ms). */
export const FILM_OUT_MS = 400;
/** How long the film has to say it is ready before it counts as failed, counted while the page is visible. */
export const FILM_READY_MS = 30_000;
/** From the film's `playing`, how long it has to hand the page back: its end (60 s) and a few seconds more. */
export const FILM_BACKSTOP_MS = 66_000;

type Command = "took" | "close";
/** `in`, fading in; `open`; `handoff`, the film handing the page back; `out`, fading out after a close. */
type Phase = "in" | "open" | "handoff" | "out";

export interface FilmLayerProps {
  /** It has gone: after its fade-out, or at once during the hand-off. */
  onClosed: () => void;
  /** The film failed to load or broke: it is closing. */
  onFailed: () => void;
  /** The film reached its end card: where its wordmark and tagline are, and a way to answer it (`took` or `close`). */
  onHandoff: (e: { word: Box; tag: Box }, post: (c: Command) => void) => void;
  /** What the hand-off draws above the film, given the frame (null once it is gone). */
  handoff?: (frame: HTMLIFrameElement | null) => ReactNode;
  /** The film has finished: its frame goes. */
  done: boolean;
  /** The film says it has finished (its music has ended). */
  onDone?: () => void;
  /** The fade-in has ended: the page is out of sight. Not called when `direct`. */
  onShown?: () => void;
  /** The direct link opened it: dark from the first frame. */
  direct?: boolean;
  /** The page has landed: no longer a dialog, only the frame kept until `done`. */
  landed?: boolean;
}

export function FilmLayer({ handoff, done, direct = false, landed = false, ...callbacks }: FilmLayerProps) {
  const [phase, setPhase] = useState<Phase>(direct ? "open" : "in");
  const [frame, setFrame] = useState<HTMLIFrameElement | null>(null);
  /** The opacity the fade-out starts from: the layer's own at the close. */
  const [outFrom, setOutFrom] = useState<number | null>(null);
  const layerRef = useRef<HTMLDivElement>(null);
  const frameRef = useRef<HTMLIFrameElement | null>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const timers = useRef<{ shown?: number; ready?: number; backstop?: number; out?: number }>({});
  // What the listeners read: the latest callbacks, and where the layer stands.
  const latest = useRef(callbacks);
  /** The film has said something: it has loaded. */
  const heard = useRef(false);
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
  const post = useCallback((c: Command) => {
    frameRef.current?.contentWindow?.postMessage(filmCommand(c), window.location.origin);
  }, []);

  const close = useCallback((failed: boolean) => {
    if (leaving.current || landedNow.current) return;
    leaving.current = true;
    const t = timers.current;
    window.clearTimeout(t.shown);
    window.clearTimeout(t.ready);
    window.clearTimeout(t.backstop);
    post("close");
    if (failed) latest.current.onFailed();
    if (handingOff.current) {
      latest.current.onClosed();
      return;
    }
    const now = layerRef.current ? parseFloat(getComputedStyle(layerRef.current).opacity) : NaN;
    setOutFrom(Number.isFinite(now) ? now : null);
    setPhase("out");
    t.out = window.setTimeout(() => latest.current.onClosed(), FILM_OUT_MS);
  }, [post]);

  // In on open: the film takes focus.
  useLayoutEffect(() => {
    if (!landedNow.current) frameRef.current?.focus({ preventScroll: true });
  }, []);

  // The fade-in's end, and the wait for the film to say it is ready: 30 s of the page being visible. A hidden tab stops
  // the film's frames, so the film can't get ready there: the wait stops while the page is hidden, and starts afresh,
  // in full, when it shows again. Idempotent under StrictMode (setup, cleanup, setup).
  useEffect(() => {
    const t = timers.current;
    if (leaving.current || landedNow.current) return;
    if (!direct) {
      t.shown = window.setTimeout(() => {
        setPhase((p) => (p === "in" ? "open" : p));
        latest.current.onShown?.();
      }, FILM_IN_MS);
    }
    const wait = () => {
      window.clearTimeout(t.ready);
      if (document.hidden || heard.current || leaving.current || landedNow.current) return;
      t.ready = window.setTimeout(() => close(true), FILM_READY_MS);
    };
    wait();
    document.addEventListener("visibilitychange", wait);
    return () => {
      document.removeEventListener("visibilitychange", wait);
      window.clearTimeout(t.shown);
      window.clearTimeout(t.ready);
      window.clearTimeout(t.backstop);
      window.clearTimeout(t.out);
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
        case "playing":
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
          close(true);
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
        default:
          return; // ready
      }
    };
    window.addEventListener("message", onMessage);
    return () => window.removeEventListener("message", onMessage);
  }, [close, post]);

  // Escape closes it, caught on the way down so nothing on the page behind hears it (through the fade-out too).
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

  // Tab and Shift+Tab wrap between the film and the close mark. Keys pressed inside the film never reach this page, so
  // Shift+Tab out of the film lands on the guard before it, which passes focus on to the close mark.
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "Tab") return;
    const items = [frameRef.current, closeRef.current].filter((el): el is HTMLIFrameElement | HTMLButtonElement => el !== null);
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
  return (
    <div
      ref={layerRef}
      className="film-layer"
      data-phase={landed ? "landed" : phase}
      style={phase === "out" && outFrom !== null ? { opacity: outFrom } : undefined}
      role={live ? "dialog" : undefined}
      aria-modal={live || undefined}
      aria-label={live ? "A minute with Flow" : undefined}
      aria-hidden={landed || undefined}
      inert={landed || undefined}
      onKeyDown={live ? onKeyDown : undefined}
    >
      {live && <span className="film-guard" tabIndex={0} onFocus={() => closeRef.current?.focus()} />}
      {!done && <iframe ref={attachFrame} className="film-frame" src={FILM_URL} title="A minute with Flow" allow="autoplay; fullscreen" />}
      {handoff?.(frame)}
      {live && (
        <button ref={closeRef} type="button" className="film-close" aria-label="Close the film" onClick={() => close(false)}>
          <CloseIcon size={18} />
        </button>
      )}
    </div>
  );
}
