// What NACK did for an answer, folded into "N steps" once it is done: open, each step's label, and for a tool call
// the call itself and its result in small monospace (the transparent layer). Never cost or tokens.
import { useId, useState, type CSSProperties } from "react";
import { formatArgs, stepLabel, stepsCount } from "../format";
import type { Step } from "../state/conversation";

export interface StepsProps { steps: Step[]; initiallyOpen?: boolean }

export function Steps({ steps, initiallyOpen = false }: StepsProps) {
  const [open, setOpen] = useState(initiallyOpen);
  const bodyId = useId();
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
          {steps.map((step, i) => (
            <li key={i} style={{ "--i": i } as CSSProperties}>
              <span className="s-label">{stepLabel(step.label)}</span>
              {step.tool && <code className="s-call">{formatArgs(step.tool, step.args ?? {})}</code>}
              {step.tool && step.summary && <span className="s-result">→{"\u00a0"}{step.summary}</span>}
            </li>
          ))}
        </ol>
      </div>
    </div>
  );
}
