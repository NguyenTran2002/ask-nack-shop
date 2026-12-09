// A pressed button in the thread: not a typed message but a small verdigris stamp with the button's name, pressed
// onto the page under "You" like the confirmation's seal (thread.css, `.stamp`). Its name says it in full. Each
// stamp rests at its own slight tilt, within a degree of -2°, so a run of them doesn't look cloned.
import type { CSSProperties } from "react";

export interface PressedStampProps { kind: "partners" | "checkout"; seed: number }

const NAME = { partners: "Partners", checkout: "Checkout" } as const;

/** -2° give or take up to 1°, spread evenly over seeds by the golden ratio, the same for a seed on every render. */
export function stampTilt(seed: number): number {
  const spread = ((seed + 1) * 0.6180339887) % 1;
  return Math.round((-2 + (spread * 2 - 1)) * 100) / 100;
}

export function PressedStamp({ kind, seed }: PressedStampProps) {
  const name = NAME[kind];
  return (
    <div className="q q-pressed">
      <span className="who" aria-hidden="true">You</span>
      <span className="stamp" role="img" aria-label={`You pressed ${name}`} style={{ "--tilt": `${stampTilt(seed)}deg` } as CSSProperties}>
        {name}
      </span>
    </div>
  );
}
