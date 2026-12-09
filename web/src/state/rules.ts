// When the composer's pills and the sheets act, decided from the conversation alone.
import type { Conversation, Turn, TurnPhoto } from "./conversation";

const doneTyped = (t: Turn) => t.status === "done" && t.kind === "text";
const typedAfter = (conv: Conversation, turnId: string | null) =>
  conv.turns.slice(conv.turns.findIndex((t) => t.id === turnId) + 1).some(doneTyped);

const lastWhere = (turns: Turn[], test: (t: Turn) => boolean) => [...turns].reverse().find(test);

export const isBusy = (conv: Conversation): boolean => conv.turns.at(-1)?.status === "working";

/** Checkout shows once a finished turn has cited a product (a failed turn's never joined the conversation), or a cart exists. */
export const canCheckout = (conv: Conversation): boolean =>
  conv.turns.some((t) => t.status === "done" && t.cards.length > 0) || conv.cart !== null;

/** A report that no new typed question has outdated is opened, not searched again. */
export const partnersAction = (conv: Conversation): "run" | "open" =>
  conv.report && !typedAfter(conv, conv.reportTurnId) ? "open" : "run";

export const checkoutAction = (conv: Conversation): "run" | "open" =>
  conv.cart && conv.cart.lines.length > 0 && !typedAfter(conv, conv.cartTurnId) ? "open" : "run";

export function nudgePartners(conv: Conversation): boolean {
  const latest = lastWhere(conv.turns, (t) => t.status === "done");
  return !conv.partnersOn && latest?.suggestPartners != null;
}

/** The photo of the latest typed question NACK answered, which a Partners press sends along. */
export const lastTypedPhoto = (conv: Conversation): TurnPhoto | undefined => lastWhere(conv.turns, doneTyped)?.photo;
