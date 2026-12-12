// What the page says aloud in its own polite live region (App), once for each thing that happens: NACK answered, a turn
// failed (the note's own words), NACK opened the partner offers or changed the cart, the order was placed, and a note
// of the page's own that appears (the film's failure note, App). The working line's labels are the thread's status
// region's (Thread.tsx), never said here, so nothing is said twice.
import { useEffect, useRef, useState } from "react";
import type { Conversation, Turn } from "./conversation";
import { errorWords } from "./errors";
import type { Order } from "./order";

export const ANSWERED = "NACK answered.";
export const PARTNERS_OPEN = "Partner offers are open.";
export const CART_UPDATED = "Cart updated.";
export const ORDER_PLACED = "Order placed.";

/** The beat between something happening and the region saying it: what happens within it is said together. */
export const BEAT_MS = 100;

/** What the page last knew: each turn's status, how often NACK had opened or changed the sheet, whether there was an
 *  order, and the page's own note (null for none). */
export interface Heard {
  turns: ReadonlyMap<string, Turn["status"]>;
  sheetNews: number;
  ordered: boolean;
  note: string | null;
}

export function hear(conv: Conversation, order: Order | null, note: string | null = null): Heard {
  return { turns: new Map(conv.turns.map((t) => [t.id, t.status])), sheetNews: conv.sheetNews, ordered: order !== null, note };
}

/** What happened since `before`, in the order a turn tells it: the sheet's news, how the turn ended, then the order; then
 *  the page's own note, when it is new. A fresh conversation (a reset) is not news, nor a note going away. */
export function news(before: Heard, conv: Conversation, order: Order | null, note: string | null = null): string[] {
  const said: string[] = [];
  if (conv.sheetNews > before.sheetNews) said.push(conv.sheet.tab === "partners" ? PARTNERS_OPEN : CART_UPDATED);
  for (const turn of conv.turns) {
    if (before.turns.get(turn.id) === turn.status) continue;
    if (turn.status === "done") said.push(turn.stopped ?? ANSWERED); // a stopped conversation says its notice instead
    else if (turn.status === "error" && turn.error) said.push(errorWords(turn.error.code, turn.error.message));
  }
  if (order !== null && !before.ordered) said.push(ORDER_PLACED);
  if (note !== null && note !== before.note) said.push(note);
  return said;
}

/**
 * The region's words. What was on the page when it appeared is not news. Each piece of news empties the region at once
 * and fills it a beat later with everything that happened in that beat (each piece once), so words said before (NACK
 * answered, again) are a change that readers announce again. `note`: a note of the page's own, said once when it
 * appears.
 */
export function useAnnouncements(conv: Conversation, order: Order | null, note: string | null = null): string {
  const heard = useRef<Heard | null>(null);
  heard.current ??= hear(conv, order, note);
  const queue = useRef<string[]>([]);
  const timer = useRef<number | undefined>(undefined);
  const [words, setWords] = useState("");

  useEffect(() => {
    const said = news(heard.current!, conv, order, note);
    heard.current = hear(conv, order, note);
    if (said.length === 0) return;
    for (const s of said) if (!queue.current.includes(s)) queue.current.push(s);
    setWords("");
    timer.current ??= window.setTimeout(() => {
      timer.current = undefined;
      setWords(queue.current.join(" "));
      queue.current = [];
    }, BEAT_MS);
  }, [conv, order, note]);

  useEffect(() => () => window.clearTimeout(timer.current), []);
  return words;
}
