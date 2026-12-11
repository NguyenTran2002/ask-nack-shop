// The empty-conversation page: the big wordmark, the tagline, a hint and three example questions laid on
// the page as washi slips. Its ink-in (start.css) plays each time it mounts: on first load, and when
// Continue chatting brings a fresh page back.
import { useState } from "react";
import { Paper } from "../paper/Paper";
import type { Example } from "../state/examples";
import "../styles/start.css";
import { BrandDot } from "./BrandDot";

export interface StartProps { examples: Example[]; onExample: (ex: Example) => void; locked?: boolean }

/** The mockup's deckle seeds for its three slips (`17 + i * 37`, its first three torn pieces). */
const slipSeed = (i: number) => 17 + i * 37;

export function Start({ examples, onExample, locked = false }: StartProps) {
  return (
    <section className="start" aria-label="Start a conversation">
      <h1 className="start-word" aria-label="Flow">Flow<BrandDot /></h1>
      <p className="start-tag">The store where you simply ask</p>
      <p className="start-hint">Ask NACK about anything we sell. A photo works too.</p>
      <ul className="examples">
        {examples.map((ex, i) => (
          <li key={ex.text}>
            <Paper as="button" type="button" seed={slipSeed(i)} disabled={locked} onClick={() => onExample(ex)}>
              {ex.photo && <Thumb src={`${import.meta.env.BASE_URL}${ex.photo}`} />}
              {ex.text}
            </Paper>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** The example's photo, small, in a white mount. Decoration only (the slip's name is its question);
 *  a photo that fails to load leaves a plain slip. */
function Thumb({ src }: { src: string }) {
  const [broken, setBroken] = useState(false);
  if (broken) return null;
  return <img className="start-thumb" src={src} alt="" decoding="async" onError={() => setBroken(true)} />;
}
