// What NACK did for an answer, folded into "N steps" once it is done. Open, each step in its words (its label), and under
// them the very piece the bench drew for it while NACK worked (StepVisual.tsx), at rest: a record, not a replay. Each
// product in it opens the product detail view. A step the bench drew nothing for (a repair round) is its words alone.
// Never cost or tokens.
import { useId, useState, type CSSProperties } from "react";
import type { ProductCard } from "../api/types";
import { stepLabel, stepsCount } from "../format";
import type { Step } from "../state/conversation";
import { drawnIndex, resultWords } from "../tools";
import { StepVisual } from "./StepVisual";

export interface StepsProps {
  steps: Step[]; initiallyOpen?: boolean;
  /** The shopper's photo for this turn (its slip's preview), for a search by photo, as the bench showed it. */
  photo?: string;
  /** The products the turn has cards for, by ID (`turnCards`), as the bench showed them. */
  cards?: ReadonlyMap<string, ProductCard>;
}

export function Steps({ steps, initiallyOpen = false, photo, cards }: StepsProps) {
  const [open, setOpen] = useState(initiallyOpen);
  const bodyId = useId();
  const drawn = drawnIndex(steps); // the bench's own rule and index for each row (tools.ts)
  return (
    <div className={open ? "steps open" : "steps"}>
      <button type="button" className="steps-toggle" aria-expanded={open} aria-controls={bodyId} onClick={() => setOpen((o) => !o)}>
        <span className="chev" aria-hidden="true">
          <svg width="9.27" height="9" viewBox="0 0 9.27 9" fill="currentColor" focusable="false"><path d="M1.8 1 7.5 5 1.8 9z" /></svg>
        </span>
        <span>{stepsCount(steps.length)}</span>
      </button>
      {/* Folded, the list is still laid out (its row animates from 0fr), so `inert` keeps it from readers and focus. */}
      <div className="steps-body" id={bodyId} inert={!open}>
        <ol className="steps-list">
          {steps.map((step, i) => {
            // The row draws its result for the eye; readers get it here in words, after the step's own (a calculation as
            // its figures and result, as drawn).
            const result = resultWords(step);
            return (
              <li key={i} style={{ "--i": i } as CSSProperties}>
                <span className="s-label">{stepLabel(step.label)}</span>
                {result && <span className="visually-hidden">: {result}</span>}
                {drawn[i] !== null && <StepVisual step={step} index={drawn[i]!} photo={photo} cards={cards} settled />}
              </li>
            );
          })}
        </ol>
      </div>
    </div>
  );
}
