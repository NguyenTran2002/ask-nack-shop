// The working line: while NACK works, one quiet line under the question says what it is doing, the latest step's
// label (or, before the first step, what a turn of this kind starts with), beside a drop of ink that keeps bleeding
// into the paper. Each new label inks in legible from its first frame (thread.css, `.tick-text.swap`), so it is never
// later than its step's piece on the bench, which comes in the same render; calm, it just swaps. The line is drawn for
// the eye only: the thread's status region (Thread.tsx) reads the same words aloud.
import { workingLabel } from "../format";
import { useCalm } from "../hooks/useCalm";
import type { Turn } from "../state/conversation";

/** What a working turn is doing now: its latest step's label, or before the first step, what a turn of its kind
 *  starts with (a typed question with a photo starts with the photo). */
export function workingText(turn: Turn): string {
  const last = turn.steps.at(-1);
  return last ? workingLabel(last.label) : openingText(turn);
}

/** What a turn of this kind starts with, before its first step. */
function openingText(turn: Turn): string {
  switch (turn.kind) {
    case "partners": return "Searching partner merchants…";
    case "checkout": return "Looking over your conversation…";
    default: return turn.photo ? "Looking at your photo…" : "Reading your question…";
  }
}

export function WorkingLine({ turn }: { turn: Turn }) {
  const calm = useCalm();
  const label = workingText(turn);
  // The turn's opening words are marked, so on a later turn they can wait for the scroll, as its slip does (thread.css).
  // A first step that says the same (the Partners button's) keeps the mark: it is the same words, still inking in.
  const classes = ["tick-text", calm ? "" : "swap", label === openingText(turn) ? "opening" : ""].filter(Boolean).join(" ");
  return (
    <div className="ticker" aria-hidden="true">
      <span className="tick-mark"><i /><i /><i /></span>
      {/* Keyed by its words: a new label inks in afresh; a step that says what is already shown changes nothing. */}
      <span key={label} className={classes}>{label}</span>
    </div>
  );
}
