// One question and NACK's reply to it: the shopper's slip (or the stamp of a pressed button), the working line while
// NACK works, then the folded steps, the answer and its products. (The answer, tags, nudge and note get their look
// in later tasks.)
import { errorCopy } from "../state/errors";
import { priceText, priceYear, rangeLabel } from "../format";
import { PressedStamp } from "./PressedStamp";
import { ShopperSlip } from "./ShopperSlip";
import { Steps } from "./Steps";
import type { ThreadProps } from "./Thread";
import { WorkingLine } from "./WorkingLine";

export interface TurnViewProps extends Omit<ThreadProps, "turns"> {
  turn: ThreadProps["turns"][number]; index: number;
  /** Added by Task 5 (ruling R2): this is the thread's last turn, the only one that offers Retry and the partner nudge. */
  latest: boolean;
}

/** The mockup's deckle seed for its question slip (the fourth torn piece, `17 + 3 * 37`); later slips tear differently. */
const slipSeed = (index: number) => 128 + index * 53;

export function TurnView({ turn, index, latest, partnersOn, stepsOpen, onRetry, onEdit, onRestart, onSearchPartners }: TurnViewProps) {
  const failure = turn.error ? errorCopy(turn.error.code, turn.error.message) : null;
  return (
    <article className="turn" data-turn-id={turn.id} data-status={turn.status} data-index={index}>
      {turn.kind === "text"
        ? <ShopperSlip text={turn.text} photo={turn.photo} seed={slipSeed(index)} />
        : <PressedStamp kind={turn.kind} seed={index} />}
      {/* While NACK works, the working line; once it is done, the line folds into the steps (none, nothing). */}
      {turn.status === "working" && <WorkingLine turn={turn} />}
      {turn.status === "done" && turn.steps.length > 0 && <Steps steps={turn.steps} initiallyOpen={stepsOpen} />}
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
