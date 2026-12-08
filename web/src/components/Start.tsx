// The empty-conversation page: the wordmark, the tagline and a few questions to start from.
import type { Example } from "../state/examples";

export interface StartProps { examples: Example[]; onExample: (ex: Example) => void }

export function Start({ examples, onExample }: StartProps) {
  return (
    <section className="start" aria-label="Start">
      <h1 className="wordmark">Flow</h1>
      <p className="tagline">A store where you don’t lift a finger</p>
      <ul className="examples">
        {examples.map((ex) => (
          <li key={ex.text}>
            <button type="button" className="example" onClick={() => onExample(ex)}>{ex.text}</button>
          </li>
        ))}
      </ul>
    </section>
  );
}
