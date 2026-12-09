// One question and NACK's reply to it: the shopper's slip (or the stamp of a pressed button), the working line while
// NACK works, then the folded steps, the answer, its products as paper tags, NACK's partner suggestion, or the note
// of a turn that failed.
import { useEffect, useRef, useState, type CSSProperties } from "react";
import { visibleCards } from "../format";
import { isCalm } from "../hooks/useCalm";
import { landingClock, LAND_APART_MS } from "../motion/landing";
import type { Turn } from "../state/conversation";
import { Answer } from "./Answer";
import { ErrorNote } from "./ErrorNote";
import { PressedStamp } from "./PressedStamp";
import { ProductTag } from "./ProductTag";
import { ShopperSlip } from "./ShopperSlip";
import { Steps } from "./Steps";
import { SuggestNote } from "./SuggestNote";
import type { ThreadProps } from "./Thread";
import { WorkingLine } from "./WorkingLine";
import "../styles/answer.css";

export interface TurnViewProps extends Omit<ThreadProps, "turns"> {
  turn: Turn; index: number;
  /** Added by Task 5 (ruling R2): this is the thread's last turn, the only one that offers Retry and the partner nudge. */
  latest: boolean;
  /** From the Thread, for the latest turn: bring this element into view, unless the shopper has scrolled since sending. */
  reveal?: (el: HTMLElement) => void;
}

/** The mockup's deckle seed for its question slip (the fourth torn piece, `17 + 3 * 37`); later slips tear differently. */
const slipSeed = (index: number) => 128 + index * 53;

const MAX_TAGS = 6;

interface ReplyProps { turn: Turn; suggestion: string | null; onSearchPartners: () => void; reveal?: (el: HTMLElement) => void }

/**
 * Everything NACK lays under the question once it starts answering: the answer, at most six tags (then "+N more"),
 * and the partner suggestion. It mounts with the answer's first words, which start the landing clock: the tags, the
 * "+N more" and the suggestion land after the answer, one after another (motion/landing.ts). Words that arrived before
 * the stream failed stay, dimmed (`stale`): they never joined the conversation.
 */
function Reply({ turn, suggestion, onSearchPartners, reveal }: ReplyProps) {
  const [claim] = useState(() => landingClock(performance.now()));
  const [everything, setEverything] = useState(false);
  const { shown, more } = visibleCards(turn.cards, everything ? Infinity : MAX_TAGS);
  const grid = useRef<HTMLDivElement>(null);
  // "+N more" sits at the foot of the answer: focus moves to the first tag it revealed (the button is gone), and the
  // revealed row, which may land below the fold, is brought into view.
  useEffect(() => {
    if (!everything) return;
    (grid.current?.children[MAX_TAGS] as HTMLElement | undefined)?.focus({ preventScroll: true });
    grid.current?.lastElementChild?.scrollIntoView({ block: "nearest", behavior: isCalm() ? "auto" : "smooth" });
  }, [everything]);
  // Claimed in reading order (the tags, "+N more", the suggestion), so each lands after the one above it.
  return (
    <div className={turn.status === "error" ? "reply stale" : "reply"}>
      {turn.answer && <Answer text={turn.answer} />}
      {shown.length > 0 && (
        <div className="cards" ref={grid}>
          {shown.map((card, i) => i < MAX_TAGS
            ? <ProductTag key={card.product_id} card={card} index={i} delay={claim(card.product_id)} />
            : <ProductTag key={card.product_id} card={card} index={i} delay={(i - MAX_TAGS) * LAND_APART_MS} revealed />)}
        </div>
      )}
      {more > 0 && (
        <button type="button" className="more-tags" aria-label={`Show ${more} more products`}
          style={{ "--land-delay": `${claim("more")}ms` } as CSSProperties} onClick={() => setEverything(true)}>
          <span className="more-plus">+</span>{more} more
        </button>
      )}
      {suggestion !== null && (
        <SuggestNote reason={suggestion} onSearchPartners={onSearchPartners} delay={claim("suggest")} onSettled={reveal} />
      )}
    </div>
  );
}

export function TurnView({ turn, index, latest, partnersOn, stepsOpen, onRetry, onEdit, onRestart, onSearchPartners, reveal }: TurnViewProps) {
  // The suggestion and the error note's action belong to the latest turn only (R2): an earlier one has been overtaken.
  const suggestion = latest && turn.status === "done" && !partnersOn ? turn.suggestPartners : null;
  return (
    <article className="turn" data-turn-id={turn.id} data-status={turn.status} data-index={index}>
      {turn.kind === "text"
        ? <ShopperSlip text={turn.text} photo={turn.photo} seed={slipSeed(index)} />
        : <PressedStamp kind={turn.kind} seed={index} />}
      {/* While NACK works, the working line; once it is done, the line folds into the steps (none, nothing). */}
      {turn.status === "working" && <WorkingLine turn={turn} />}
      {turn.status === "done" && turn.steps.length > 0 && <Steps steps={turn.steps} initiallyOpen={stepsOpen} />}
      {(turn.answer || turn.cards.length > 0 || suggestion !== null) && (
        <Reply turn={turn} suggestion={suggestion} onSearchPartners={onSearchPartners} reveal={latest ? reveal : undefined} />
      )}
      {turn.error && (
        <ErrorNote
          code={turn.error.code}
          message={turn.error.message}
          onRetry={latest ? () => onRetry(turn.id) : undefined}
          onEdit={latest ? () => onEdit(turn.id) : undefined}
          onRestart={latest ? onRestart : undefined}
        />
      )}
    </article>
  );
}
