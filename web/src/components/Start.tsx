// The empty-conversation page: the big wordmark, the tagline, a hint and three example questions laid on
// the page as washi slips, and under them, where the film is offered, a quiet line that opens it. Its ink-in
// (start.css) plays each time it mounts: on first load, and when Continue chatting brings a fresh page back.
import { useState } from "react";
import { Paper } from "../paper/Paper";
import type { Example } from "../state/examples";
import "../styles/start.css";
import { BrandDot } from "./BrandDot";

/** `film`: what the page says about the film, as App decides it. `"line"`, the line that opens it (`onFilm`); `"note"`,
 *  on a screen too small for it, that it plays on larger ones; `"failed"`, after it failed to load. Absent, nothing.
 *  `onFilmNear`: the pointer or keyboard focus has reached the line, ahead of a click (App readies the film's sound). */
export interface StartProps {
  examples: Example[];
  onExample: (ex: Example) => void;
  locked?: boolean;
  film?: "line" | "note" | "failed";
  onFilm?: () => void;
  onFilmNear?: () => void;
}

/** The film's failure note, also said aloud once by the page's live region (App). */
export const FILM_FAILED = "The film couldn’t load just now.";

/** The mockup's deckle seeds for its three slips (`17 + i * 37`, its first three torn pieces). */
const slipSeed = (i: number) => 17 + i * 37;

export function Start({ examples, onExample, locked = false, film, onFilm, onFilmNear }: StartProps) {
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
      <FilmLine film={film} onFilm={onFilm} onFilmNear={onFilmNear} />
    </section>
  );
}

/** The line under the slips. It stays enabled on a locked page: the film is not part of the conversation. The play
 *  mark is decoration (its text-style selector keeps it from being drawn as an emoji); the line's name is its words. */
function FilmLine({ film, onFilm, onFilmNear }: Pick<StartProps, "film" | "onFilm" | "onFilmNear">) {
  if (film === "line") {
    return (
      <button type="button" className="start-film" onClick={onFilm} onPointerEnter={onFilmNear} onFocus={onFilmNear}>
        <span className="start-film-play" aria-hidden="true">{"\u25B6\uFE0E"}</span>
        A minute with Flow <span className="start-film-sound">· sound on</span>
      </button>
    );
  }
  if (film === "note") return <p className="start-film-note">A minute with Flow plays on a laptop, desktop or iPad.</p>;
  if (film === "failed") return <p className="start-film-note">{FILM_FAILED}</p>;
  return null;
}

/** The example's photo, small, in a white mount. Decoration only (the slip's name is its question);
 *  a photo that fails to load leaves a plain slip. */
function Thumb({ src }: { src: string }) {
  const [broken, setBroken] = useState(false);
  if (broken) return null;
  return <img className="start-thumb" src={src} alt="" decoding="async" onError={() => setBroken(true)} />;
}
