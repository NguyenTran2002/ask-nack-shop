// One question and NACK's reply to it. Minimal body: the look comes later.
import { errorCopy } from "../state/errors";
import { priceText, priceYear, rangeLabel, stepLabel, stepsCount, workingLabel } from "../format";
import type { ThreadProps } from "./Thread";

export interface TurnViewProps extends Omit<ThreadProps, "turns"> {
  turn: ThreadProps["turns"][number]; index: number;
  /** Added by Task 5 (ruling R2): this is the thread's last turn, the only one that offers Retry and the partner nudge. */
  latest: boolean;
}

const SLIP = { partners: "Search partner merchants", checkout: "Checkout" } as const;

export function TurnView({ turn, index, latest, partnersOn, stepsOpen, onRetry, onEdit, onRestart, onSearchPartners }: TurnViewProps) {
  const slip = turn.kind === "text" ? turn.text : SLIP[turn.kind];
  const failure = turn.error ? errorCopy(turn.error.code, turn.error.message) : null;
  const working = turn.status === "working";
  const lastStep = turn.steps.at(-1);
  return (
    <article className="turn" data-status={turn.status} data-index={index}>
      <p className="q">
        {turn.photo && <img src={turn.photo.preview} alt="Your photo" width={56} height={56} />}
        {slip}
      </p>
      {working && <p className="ticker">{lastStep ? workingLabel(lastStep.label) : "NACK is working…"}</p>}
      {turn.status === "done" && turn.steps.length > 0 && (
        <details className="steps" open={stepsOpen}>
          <summary>{stepsCount(turn.steps.length)}</summary>
          <ol>
            {turn.steps.map((s, i) => (
              <li key={i}>{stepLabel(s.label)}{s.summary ? `: ${s.summary}` : ""}</li>
            ))}
          </ol>
        </details>
      )}
      {turn.answer && <div className="answer"><p>{turn.answer}</p></div>}
      {turn.cards.length > 0 && (
        <ul className="cards">
          {turn.cards.map((card) => (
            <li key={card.product_id} className="tag">
              <p className="title">{card.title}</p>
              <p className="price">
                {priceText(card) ?? "Price not listed"} · {priceYear(card)}
                {rangeLabel(card) ? ` · ${rangeLabel(card)}` : ""}
              </p>
            </li>
          ))}
        </ul>
      )}
      {latest && turn.status === "done" && turn.suggestPartners && !partnersOn && (
        <p className="nudge">
          {turn.suggestPartners}{" "}
          <button type="button" onClick={onSearchPartners}>Search partners</button>
        </p>
      )}
      {failure && (
        <div className="note" role="note">
          <p>{failure.text}</p>
          {latest && failure.action === "retry" && <button type="button" onClick={() => onRetry(turn.id)}>Retry</button>}
          {latest && failure.action === "edit" && <button type="button" onClick={() => onEdit(turn.id)}>Edit</button>}
          {latest && failure.action === "restart" && <button type="button" onClick={onRestart}>Start over</button>}
        </div>
      )}
    </article>
  );
}
