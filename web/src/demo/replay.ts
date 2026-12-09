// Replays: a recorded conversation played through the real UI. The presenter sends each recorded request with the
// control it was made with (Enter, Partners or Checkout); the replay transport then plays that request's recorded events
// at their recorded times, through the same reducer and components as a live turn, and moves the cursor on. Nothing
// reaches the API, and a recording's state tokens are placeholders ("replay"), so a replayed conversation never goes on
// live: after the last request nothing sends, and Place order (client-side) ends it.
import type { Transport } from "../api/client";
import { playEvents } from "../api/player";
import type { MessageKind } from "../api/types";
import type { ComposerProps } from "../components/Composer";
import type { Conversation } from "../state/conversation";
import { checkoutAction, isBusy, partnersAction } from "../state/rules";
import type { RecordedRequest, Recording } from "./types";

export interface ReplayCursor { recording: Recording; next: number }

export const END_HINT = "End of the replay. Place order, or open Demo for another.";
/** A recording that ends without a cart (one question) has no order to place. */
export const END_HINT_NO_CART = "End of the replay. Open Demo for another.";

export function nextRequest(c: ReplayCursor): RecordedRequest | null {
  return c.recording.requests[c.next] ?? null;
}

/** Plays the next request's events, then advances the cursor, once its `done` has been delivered (with it, in the same
 *  tick, so the composer never shows the request that just played). An aborted or unfinished play does not advance, so
 *  Retry would play the same request again. */
export function makeReplayTransport(get: () => ReplayCursor | null, advance: () => void, opts: { speed?: number } = {}): Transport {
  return (_req, onEvent, signal) => {
    const cursor = get();
    const request = cursor && nextRequest(cursor);
    if (!request) return Promise.resolve("ended");
    return playEvents(request.events, (event) => {
      onEvent(event);
      if (event.type === "done" && !signal.aborted) advance();
    }, signal, opts);
  };
}

const PRESS: Record<Exclude<MessageKind, "text">, string> = { partners: "Next: press Partners", checkout: "Next: press Checkout" };

/**
 * What the composer shows in a replay: the next request's text (read-only), or which pill to press, or the end. While a
 * request plays, nothing (the box is empty, as in a live turn). `reopens`: the pills that would only open their sheet
 * again (no request), which work whatever comes next, so the presenter can always bring the cart back for Place order.
 */
export function replayPrompt(cursor: ReplayCursor, conv: Conversation): NonNullable<ComposerProps["replay"]> {
  if (isBusy(conv)) return { hint: "", next: null, reopens: [] };
  const reopens: MessageKind[] = [];
  if (partnersAction(conv) === "open") reopens.push("partners");
  if (checkoutAction(conv) === "open") reopens.push("checkout");
  const request = nextRequest(cursor);
  if (!request) return { hint: conv.cart?.lines.length ? END_HINT : END_HINT_NO_CART, next: null, reopens };
  return { hint: request.kind === "text" ? request.text : PRESS[request.kind], next: request.kind, reopens };
}
