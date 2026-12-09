// NACK's suggestion to look further: a small slip of washi under the tags saying why partner merchants may help, with
// a quiet "Search partners" that does what the Partners pill does (the pill itself breathes meanwhile, Composer). The
// arrow points down toward the pill. TurnView shows it on the latest answer only, and only while partners are off.
import { useEffect, useRef, type CSSProperties } from "react";
import { isCalm } from "../hooks/useCalm";
import { SETTLE_MS } from "../motion/landing";
import { Paper } from "../paper/Paper";
import "../styles/answer.css";

export const SUGGEST_FALLBACK = "Partner merchants may carry this today.";

export interface SuggestNoteProps {
  reason: string; onSearchPartners: () => void;
  /** ms before it lands, after the tags above it. */
  delay?: number;
  /** Called with the note once it has landed and settled (at once, calm): the thread may bring it into view. */
  onSettled?: (note: HTMLElement) => void;
}

export function SuggestNote({ reason, onSearchPartners, delay = 0, onSettled }: SuggestNoteProps) {
  const note = useRef<HTMLDivElement>(null);
  const settled = useRef(onSettled);
  useEffect(() => {
    settled.current = onSettled;
  });
  // Timed once, from when it first appears: its landing was fixed then (the latest callback is the one called).
  useEffect(() => {
    const timer = window.setTimeout(() => note.current && settled.current?.(note.current), isCalm() ? 0 : delay + SETTLE_MS);
    return () => window.clearTimeout(timer);
  }, []);
  return (
    <Paper ref={note} className="suggest" seed={461} style={{ "--land-delay": `${delay}ms` } as CSSProperties}>
      <p className="suggest-text">
        {reason.trim() || SUGGEST_FALLBACK}{" "}
        <button type="button" className="suggest-go" onClick={onSearchPartners}>
          Search partners
          <svg width="11" height="11" viewBox="0 0 12 12" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round"
            strokeLinejoin="round" aria-hidden="true" focusable="false">
            <path d="M2.5 2.5 9.5 9.5M4.6 9.5h4.9V4.6" />
          </svg>
        </button>
      </p>
    </Paper>
  );
}
