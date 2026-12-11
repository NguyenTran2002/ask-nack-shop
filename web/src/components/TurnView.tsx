// One question and NACK's reply to it: the shopper's slip (or the stamp of a pressed button), the working line and the
// bench of tool visuals while NACK works, then the folded steps, the answer, its products as paper tags, NACK's partner
// suggestion, the note of a turn that failed, or of a conversation the server stopped.
import { useEffect, useMemo, useRef, useState, type CSSProperties } from "react";
import { visibleCards } from "../format";
import { isCalm, useCalm } from "../hooks/useCalm";
import { landingClock, LAND_APART_MS } from "../motion/landing";
import { turnCards, type Turn } from "../state/conversation";
import { benchSteps } from "../tools";
import { Answer } from "./Answer";
import { Bench } from "./Bench";
import { ErrorNote } from "./ErrorNote";
import { PressedStamp } from "./PressedStamp";
import { ProductTag } from "./ProductTag";
import { ShopperSlip } from "./ShopperSlip";
import { StoppedNote } from "./StoppedNote";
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

/** When the answer lands, the bench's rows lift away (tools.css: .32 s, 40 ms apart); then it goes. */
export const FOLD_MS = 600;
/** The answer waits this long after a fold before it soaks in where the bench was (thread.css, `--fold-delay`), and its
 *  tags, "+N more" and suggestion land as much later. */
export const FOLD_ANSWER_MS = 300;

/**
 * The bench folds away when it stops being shown: the answer has landed, or the turn failed, so its rows lift off in
 * place for `FOLD_MS` (`leaving`) while the answer or the failure's note takes their place. `folded` stays on for what
 * follows (until the turn works again: a retry), since it sets that answer's or note's late start. Calm motion drops the
 * bench at once. Derived while rendering, so the frame the answer appears in already has the bench out of the flow.
 */
function useFold(shown: boolean, hasRows: boolean): { leaving: boolean; folded: boolean } {
  const calm = useCalm();
  const [fold, setFold] = useState({ shown, leaving: false, folded: false });
  let current = fold;
  if (fold.shown !== shown) {
    const leaving = !shown && hasRows && !calm;
    current = { shown, leaving, folded: shown ? false : fold.folded || leaving };
    setFold(current);
  }
  useEffect(() => {
    if (!fold.leaving) return;
    const timer = window.setTimeout(() => setFold((f) => ({ ...f, leaving: false })), FOLD_MS);
    return () => window.clearTimeout(timer);
  }, [fold.leaving]);
  return current;
}

interface ReplyProps {
  turn: Turn; suggestion: string | null; onSearchPartners: () => void; reveal?: (el: HTMLElement) => void;
  /** ms the answer waits before it soaks in (a fold's beat): everything under it lands as much later. */
  delay: number;
}

/**
 * Everything NACK lays under the question once it starts answering: the answer, at most six tags (then "+N more"),
 * and the partner suggestion. It mounts with the answer's first words, which start the landing clock: the tags, the
 * "+N more" and the suggestion land after the answer, one after another (motion/landing.ts). Words that arrived before
 * the stream failed stay, dimmed (`stale`): they never joined the conversation.
 */
function Reply({ turn, suggestion, onSearchPartners, reveal, delay }: ReplyProps) {
  const [claim] = useState(() => landingClock(performance.now() + delay));
  const [everything, setEverything] = useState(false);
  const { shown, more } = visibleCards(turn.cards, everything ? Infinity : MAX_TAGS);
  const grid = useRef<HTMLDivElement>(null);
  // "+N more" sits at the foot of the answer: focus moves to the first tag it revealed (its button: the "+N more" one is
  // gone), and the revealed row, which may land below the fold, is brought into view.
  useEffect(() => {
    if (!everything) return;
    grid.current?.children[MAX_TAGS]?.querySelector<HTMLElement>(".tag-open")?.focus({ preventScroll: true });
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
        <button type="button" className="more-tags" aria-label={`+${more} more: show ${more} more products`}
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

export function TurnView({
  turn, index, latest, partnersOn, stepsOpen, onRetry, onEdit, onRestart, onSearchPartners, reveal, suggest = true,
}: TurnViewProps) {
  // The suggestion and the error note's action belong to the latest turn only (R2): an earlier one has been overtaken.
  const suggestion = latest && suggest && turn.status === "done" && !partnersOn ? turn.suggestPartners : null;
  const working = turn.status === "working";
  const folding = turn.status === "done" && turn.steps.length > 0;
  // The bench shows while NACK works, until the answer's first words land.
  const benchShown = working && !turn.answer && turn.cards.length === 0;
  const fold = useFold(benchShown, benchSteps(turn.steps).length > 0);
  const bench = benchShown || fold.leaving;
  // A turn that failed after its answer had started keeps the working line's room, so its dimmed answer stays put.
  const held = turn.status === "error" && (turn.answer !== "" || turn.cards.length > 0);
  // Every product the turn has a card for: the bench and the opened steps draw them as themselves.
  const { steps, cards: cited } = turn;
  const cards = useMemo(() => turnCards({ steps, cards: cited }), [steps, cited]);
  return (
    <article className="turn" data-turn-id={turn.id} data-status={turn.status} data-index={index} data-folded={fold.folded || undefined}>
      {turn.kind === "text"
        ? <ShopperSlip text={turn.text} photo={turn.photo} seed={slipSeed(index)} />
        : <PressedStamp kind={turn.kind} seed={index} />}
      {/* While NACK works, the working line and the bench under it; once it is done, the line folds into the steps (none,
          nothing). One block, so a bench leaving the flow stays exactly where it lay. */}
      {(working || folding || bench || held) && (
        <div className="work" data-held={held || undefined}>
          {working && <WorkingLine turn={turn} />}
          {folding && <Steps steps={turn.steps} initiallyOpen={stepsOpen} photo={turn.photo?.preview} cards={cards} />}
          {bench && <Bench steps={turn.steps} photo={turn.photo?.preview} leaving={!benchShown} cards={cards} />}
        </div>
      )}
      {(turn.answer || turn.cards.length > 0 || suggestion !== null) && (
        <Reply turn={turn} suggestion={suggestion} onSearchPartners={onSearchPartners} reveal={latest ? reveal : undefined}
          delay={fold.folded ? FOLD_ANSWER_MS : 0} />
      )}
      {turn.stopped !== null && <StoppedNote message={turn.stopped} onStartNew={onRestart} />}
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
