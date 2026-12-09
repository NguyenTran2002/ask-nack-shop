// The conversation: one TurnView per turn, in a column that scrolls between the header band and the composer. A
// turn the shopper adds scrolls its slip to the top, so NACK's answer arrives in view below it (thread.css); if NACK
// then suggests partners below the fold, the note is brought into view too, unless the shopper has scrolled since
// sending. One status region, there for as long as the thread is, says aloud what NACK is doing and when it has answered,
// and when NACK has opened or changed a sheet (`notice`), since that sheet does not take the shopper's focus.
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { isCalm, useCalm } from "../hooks/useCalm";
import type { Turn } from "../state/conversation";
import { TurnView } from "./TurnView";
import { workingText } from "./WorkingLine";
import "../styles/thread.css";

export interface ThreadProps {
  turns: Turn[]; partnersOn: boolean; stepsOpen?: boolean;
  onRetry: (id: string) => void; onEdit: (id: string) => void; onRestart: () => void; onSearchPartners: () => void;
  /** Added by Task 11: news of a sheet NACK opened or changed, said once each time `key` changes (not for news from
   *  before the thread appeared). */
  notice?: { key: number; text: string } | null;
}

const ANNOUNCE_AFTER_MS = 100;
/** Keys that scroll the conversation: pressing one is the shopper scrolling it themselves. */
const SCROLL_KEYS = new Set(["ArrowUp", "ArrowDown", "PageUp", "PageDown", "Home", "End"]);

/** What the status region says for the latest turn: its working label, "NACK answered" once it is done, else nothing. */
function announcement(turn: Turn | undefined): string {
  if (turn?.status === "working") return workingText(turn);
  return turn?.status === "done" ? "NACK answered" : "";
}

export function Thread({ turns, notice, ...rest }: ThreadProps) {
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

  // Sheet news takes the region after the same beat; whichever changed last is what the region says. Keyed on the count
  // alone, so the same news under another name (the shopper switched tabs) is not said again.
  const noticeKey = notice?.key ?? 0;
  const noticeText = notice?.text ?? "";
  const toldKey = useRef(noticeKey);
  useEffect(() => {
    if (noticeKey === toldKey.current) return;
    toldKey.current = noticeKey;
    const timer = window.setTimeout(() => setSpoken(noticeText), ANNOUNCE_AFTER_MS);
    return () => window.clearTimeout(timer);
  }, [noticeKey]); // not noticeText: the words as they were when the news came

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
