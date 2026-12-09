// A figure in NACK's answer that the store's checks couldn't verify (F51). It reads as the answer's own words, with a
// quiet cue: a dotted underline in the ochre warning tone and a help cursor. Pointing at it, reaching it with the
// keyboard or tapping it lays a small slip of washi over the line saying so. Escape or a second tap puts the slip
// away, and the pointer can move onto the slip without losing it (WCAG 1.4.13).
//
// The slip is laid on the answer itself (a portal into `.answer`), out of the flow, so nothing moves when it comes and
// no scrolling box around the figure (a wide table's) can clip it. It keeps inside the thread: above the figure,
// under it when there is no room above, slid along the line near an edge. Outside an answer it sits on the figure.
//
// A screen reader hears the figure, then the warning: a visually hidden copy of the words follows the figure in the
// reading order and is its description when it has focus. The slip itself is only drawn (aria-hidden).
import {
  useEffect, useId, useLayoutEffect, useRef, useState, type CSSProperties, type PointerEvent, type ReactNode,
} from "react";
import { createPortal } from "react-dom";
import { DECKLE_SMALL, deckle } from "../paper/deckle";
import "../styles/paper.css";
import "../styles/answer.css";

export const UNVERIFIED_NOTE = "Flow couldn’t check this figure against its records.";

/** The slip's torn edge (every slip tears alike). */
const EDGE = deckle(733, DECKLE_SMALL);
/** Room kept between the slip and the thread's edges (px). */
const MARGIN = 12;
/** The slip's distance from the figure's box (px): clear of its focus ring (2 px wide, 2 px out). It is also the slip's
 *  `--tip-gap`, the height of the bridge that holds a pointer crossing to it (answer.css), so the two never differ. */
export const GAP = 6;

interface Place { x: number; y: number; below: boolean }

/** Where the slip goes, in its containing block's coordinates: centered above the figure, unless that would leave the
 *  thread (the scroller, else the window). Null where nothing is laid out (no containing block). */
export function placeOf(figure: HTMLElement, slip: HTMLElement): Place | null {
  const holder = slip.offsetParent;
  if (!holder) return null;
  const box = figure.getBoundingClientRect();
  const area = figure.closest(".scroller")?.getBoundingClientRect() ?? new DOMRect(0, 0, window.innerWidth, window.innerHeight);
  const origin = holder.getBoundingClientRect();
  const width = slip.offsetWidth;
  const height = slip.offsetHeight;
  const centered = box.left + box.width / 2 - width / 2;
  const left = Math.max(area.left + MARGIN, Math.min(area.right - MARGIN - width, centered));
  const below = box.top - GAP - height < area.top + MARGIN;
  const top = below ? box.bottom + GAP : box.top - GAP - height;
  return { x: Math.round(left - origin.left), y: Math.round(top - origin.top), below };
}

export function Unverified({ children }: { children: ReactNode }) {
  const noteId = useId();
  const figure = useRef<HTMLSpanElement>(null);
  const slip = useRef<HTMLSpanElement>(null);
  const [host, setHost] = useState<HTMLElement | null>(null);
  const [hovered, setHovered] = useState(false); // a mouse is over the figure or the slip
  const [keyed, setKeyed] = useState(false); // focus that came from the keyboard, not a press
  const [pinned, setPinned] = useState(false); // a tap opened it
  const [dismissed, setDismissed] = useState(false); // Escape
  const [place, setPlace] = useState<Place>({ x: 0, y: 0, below: false });
  const pressing = useRef(false);
  const pointer = useRef("mouse");
  const open = (hovered || keyed || pinned) && !dismissed;

  // The answer the slip is laid on, found before the first paint.
  useLayoutEffect(() => setHost(figure.current?.closest<HTMLElement>(".answer") ?? null), []);

  // Escape holds only while something holds the slip open: the next hover, focus or tap opens it again.
  useEffect(() => {
    if (!hovered && !keyed && !pinned) setDismissed(false);
  }, [hovered, keyed, pinned]);

  // Placed before the frame it opens in, so it never shows in the wrong place first; placed again if the window
  // changes size while it is open.
  useLayoutEffect(() => {
    if (!open) return;
    const lay = () => {
      const next = figure.current && slip.current ? placeOf(figure.current, slip.current) : null;
      if (next) setPlace((p) => (p.x === next.x && p.y === next.y && p.below === next.below ? p : next));
    };
    lay();
    window.addEventListener("resize", lay);
    return () => window.removeEventListener("resize", lay);
  }, [open, host]);

  // Escape puts an open slip away wherever focus is (a hover needs no focus). Caught on the way down, so the page's
  // own Escape (closing a sheet) waits for the next press.
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.isComposing) return;
      e.stopPropagation();
      setDismissed(true);
      setPinned(false);
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [open]);

  const hover = (on: boolean) => (e: PointerEvent) => {
    if (e.pointerType === "mouse") setHovered(on);
  };
  const onPointerDown = (e: PointerEvent) => {
    pressing.current = true;
    pointer.current = e.pointerType;
  };
  // A press that turned into a scroll never focuses or clicks: the next focus may well be the keyboard's.
  const onPointerCancel = () => {
    pressing.current = false;
  };
  const onFocus = () => {
    if (!pressing.current) setKeyed(true);
    pressing.current = false;
  };
  const onBlur = () => {
    pressing.current = false;
    setKeyed(false);
    setPinned(false);
  };
  // A tap (touch or pen) opens the slip and the next one puts it away; a mouse has hover for that. Where a tap doesn't
  // focus the figure, it is focused here, still as a press, so that focus never counts as the keyboard's (which would
  // hold the slip open past the second tap).
  const onClick = () => {
    if (pointer.current !== "mouse") {
      setPinned((p) => !p);
      setDismissed(false);
      if (document.activeElement !== figure.current) {
        pressing.current = true;
        figure.current?.focus({ preventScroll: true });
      }
    }
    pressing.current = false;
  };

  const drawn = (
    <span ref={slip} className="unverified-tip papered" aria-hidden="true" data-open={open || undefined}
      data-below={place.below || undefined}
      style={{ "--deckle": EDGE, "--tip-x": `${place.x}px`, "--tip-y": `${place.y}px`, "--tip-gap": `${GAP}px` } as CSSProperties}>
      <span className="unverified-drop" />{UNVERIFIED_NOTE}
    </span>
  );
  return (
    <span className="unverified" data-open={open || undefined} onPointerEnter={hover(true)} onPointerLeave={hover(false)}>
      <span ref={figure} className="unverified-figure" tabIndex={0} aria-describedby={noteId}
        onPointerDown={onPointerDown} onPointerCancel={onPointerCancel} onFocus={onFocus} onBlur={onBlur} onClick={onClick}>
        {children}
      </span>
      <span id={noteId} role="tooltip" className="visually-hidden unverified-note">{UNVERIFIED_NOTE}</span>
      {host ? createPortal(drawn, host) : drawn}
    </span>
  );
}
