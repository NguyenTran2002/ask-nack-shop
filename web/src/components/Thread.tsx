// The conversation: one TurnView per turn, in a column that scrolls between the header band and the composer. A
// turn the shopper adds scrolls its slip to the top, so NACK's answer arrives in view below it (thread.css); if NACK
// then suggests partners below the fold, the note is brought into view too, unless the shopper has scrolled since
// sending. One status region, there for as long as the thread is, says aloud what NACK is doing (the working line's
// label); what then happens (NACK answered, a sheet NACK opened or changed, a failure, the order) is the page's own live
// region's to say (App, state/announce.ts), so the region falls silent once the turn has ended.
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { isCalm, useCalm } from "../hooks/useCalm";
import type { Turn } from "../state/conversation";
import { TurnView } from "./TurnView";
import { workingText } from "./WorkingLine";
import "../styles/thread.css";

export interface ThreadProps {
  turns: Turn[]; partnersOn: boolean; stepsOpen?: boolean;
  onRetry: (id: string) => void; onEdit: (id: string) => void; onRestart: () => void; onSearchPartners: () => void;
  /** Added by Task 15: NACK's partner suggestion may show (default). False in a replay that plays something other than
   *  Partners next, where "Search partners" could do nothing. */
  suggest?: boolean;
}

const ANNOUNCE_AFTER_MS = 100;
/** Keys that scroll the conversation: pressing one is the shopper scrolling it themselves. */
const SCROLL_KEYS = new Set(["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End"]);

/** What the status region says for the latest turn: its working label while NACK works, else nothing. */
function announcement(turn: Turn | undefined): string {
  return turn?.status === "working" ? workingText(turn) : "";
}

export function Thread({ turns, ...rest }: ThreadProps) {
  const calm = useCalm();
  const scroller = useRef<HTMLDivElement>(null);
  const last = turns.at(-1);

  // The turn the view follows: the one the shopper just sent (the first question mounts the thread while it works),
  // until they scroll the conversation themselves. Turns already answered when the thread appears are not followed.
  const following = useRef<string | null>(last?.status === "working" ? last.id : null);
  const stopFollowing = () => { following.current = null; };
  const revealFor = (id: string) => (el: HTMLElement) => {
    if (following.current === id) el.scrollIntoView({ block: "nearest", behavior: isCalm() ? "auto" : "smooth" });
  };

  // Only a turn added after the thread appears scrolls (a removed one, an edit, does not), and it scrolls to its own slip.
  const count = turns.length;
  const counted = useRef(count);
  useEffect(() => {
    const grew = count > counted.current;
    counted.current = count;
    if (!grew || !last) return;
    following.current = last.id;
    const article = [...(scroller.current?.querySelectorAll<HTMLElement>(".turn") ?? [])].find((el) => el.dataset.turnId === last.id);
    article?.querySelector(".q")?.scrollIntoView({ block: "start", behavior: calm ? "auto" : "smooth" });
  }, [count, last, calm]);

  // The region mounts empty and its words follow a beat later, so even the first turn's first words are a change in a
  // region already on the page (React may run this effect before the browser paints the new region). The beat also
  // lets a label that is gone within it go unsaid.
  const said = announcement(last);
  const [spoken, setSpoken] = useState("");
  useEffect(() => {
    const timer = window.setTimeout(() => setSpoken(said), ANNOUNCE_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [said]);

  return (
    <div
      className="scroller"
      ref={scroller}
      onWheel={stopFollowing}
      onTouchMove={stopFollowing}
      onKeyDown={(e: KeyboardEvent) => SCROLL_KEYS.has(e.key) && stopFollowing()}
    >
      <section className="thread" aria-label="Conversation">
        {turns.map((turn, index) => {
          const latest = index === turns.length - 1;
          return <TurnView key={turn.id} turn={turn} index={index} latest={latest} reveal={latest ? revealFor(turn.id) : undefined} {...rest} />;
        })}
      </section>
      <p className="visually-hidden" role="status" aria-live="polite">{spoken}</p>
    </div>
  );
}
