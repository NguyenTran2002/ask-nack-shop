// The bench: while NACK works, each tool call lays its own piece on the page under the working line, one row a call,
// strung on a thread of verdigris ink from the working line's drop (the open steps list's drops and thread, so the bench
// is visibly what folds into "N steps"). Each row is the step's own visual (StepVisual.tsx: the query as a slip, blank
// tags landing, a hand of cards, a washi ruler, a tally, figures, storefronts, a cart slip), the very piece the opened
// steps show again, at rest, once the answer is in. At the fold the blank tags lift away and the real tags land, so the
// hand-off reads as the blanks coming true.
// The working line names only the latest step, and calls made together lay their rows at once (state/conversation.ts,
// `together`), so every running row of such a batch carries its own words in its caption's place, the last one too, until
// its result's words take over: no row works wordless. One call at a time, the working line says it.
// It is drawn for the eye only: the thread's status region says what NACK is doing. Past four rows the bench keeps its
// height and the oldest rows slip up and fade under its top edge. When the answer lands, TurnView takes the bench out of
// the flow (`leaving`): its rows lift away and the answer inks in where they were.
import type { CSSProperties } from "react";
import { stepLabel } from "../format";
import type { Step } from "../state/conversation";
import { benchSteps, isPartnerSearch } from "../tools";
import { StepVisual } from "./StepVisual";

/** Rows in view at once; older ones slip up out of it. */
export const BENCH_ROWS = 4;

const css = (vars: Record<string, string | number>) => vars as CSSProperties;

export interface BenchProps {
  steps: Step[];
  /** The shopper's photo for this turn (its slip's preview), for a search by photo. */
  photo?: string;
  /** The answer has landed: the bench is out of the flow and its rows lift away. */
  leaving?: boolean;
}

export function Bench({ steps, photo, leaving = false }: BenchProps) {
  const items = benchSteps(steps);
  if (items.length === 0) return null;
  const off = Math.max(0, items.length - BENCH_ROWS);
  return (
    <div className={leaving ? "bench leaving" : "bench"} aria-hidden="true" data-over={off > 0 || undefined}
      style={css({ "--rows": Math.min(items.length, BENCH_ROWS), "--off": off })}>
      <div className="bench-view">
        <ol className="bench-list">
          {items.map((step, i) => {
            const gone = i < off;
            return (
              <StepVisual key={step.callId ?? `step-${i}`} as="li" step={step} index={i} photo={photo}
                className={gone ? "gone" : undefined} style={gone ? undefined : { "--j": i - off }} opening={isPartnerSearch(step)}
                doing={step.together ? stepLabel(step.label) : undefined} />
            );
          })}
        </ol>
      </div>
    </div>
  );
}
