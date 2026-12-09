// Fixed screens for development and screenshots (`?scene=<name>`), built from the scripted streams
// through the same reducer the page uses. Nothing here ships to shoppers: App reads it in dev only.
import type { MessageKind } from "../api/types";
import type { TimedEvent } from "../api/player";
import {
  checkoutTurn, colorsTurn, compareTurn, errorTurn, extendedTurn, figuresTurn, HELMET_Q, helmetTurn, manyCardsTurn, partnersTurn,
  UNVERIFIED_Q, unverifiedTurn,
} from "../demo/scripted";
import { initialConversation, reduce, type Conversation } from "../state/conversation";
import { makeOrder } from "../state/order";
import type { Scene } from "../state/useSession";

export type SceneName = "start" | "working" | "answer" | "partners" | "cart" | "receipt" | "error" | "many" | "extended"
  | "unverified" | "tools" | "tools-figures" | "tools-colors" | "tools-cart" | "tools-partners";
const NAMES: readonly SceneName[] = [
  "start", "working", "answer", "partners", "cart", "receipt", "error", "many", "extended", "unverified",
  "tools", "tools-figures", "tools-colors", "tools-cart", "tools-partners",
];

let turnNo = 0;

/** Send one turn and feed it `events` (all of them, or up to and including the `stopAfter`th step). */
function playTurn(conv: Conversation, kind: MessageKind, text: string, events: TimedEvent[], stopAfterStep?: number): Conversation {
  const id = `scene-${++turnNo}`;
  let next = reduce(conv, { type: "send", turn: { id, kind, text } });
  let steps = 0;
  for (const { event } of events) {
    next = reduce(next, { type: "event", id, event });
    if (event.type === "step" && ++steps === stopAfterStep) break;
  }
  return next;
}

const helmet = (conv: Conversation) => playTurn(conv, "text", HELMET_Q, helmetTurn());

/** A stream's events up to and including its `n`th event of `type`: a turn caught mid-work. */
function upTo(events: TimedEvent[], type: string, n = 1): TimedEvent[] {
  let seen = 0;
  return events.slice(0, events.findIndex(({ event }) => event.type === type && ++seen === n) + 1);
}

function chat(conv: Conversation, stepsOpen: boolean): Scene {
  return { conv, stage: "chat", order: null, stepsOpen };
}

export function buildScene(name: SceneName, opts: { stepsOpen?: boolean } = {}): Scene {
  turnNo = 0; // the same ids every time: a scene is a fixed screen
  const stepsOpen = opts.stepsOpen ?? false;
  const initial = initialConversation;
  switch (name) {
    case "start":
      return { conv: initial, stage: "start", order: null, stepsOpen };
    case "working":
      return chat(playTurn(initial, "text", HELMET_Q, helmetTurn(), 2), stepsOpen);
    case "answer":
      return chat(helmet(initial), stepsOpen);
    case "partners":
      return chat(playTurn(helmet(initial), "partners", "", partnersTurn()), stepsOpen);
    case "cart":
    case "receipt": {
      const conv = playTurn(playTurn(helmet(initial), "partners", "", partnersTurn()), "checkout", "", checkoutTurn());
      if (name === "cart") return chat(conv, stepsOpen);
      const order = makeOrder(conv.cart!, new Date(2026, 11, 8, 14, 16), () => 0.37);
      return { conv: reduce(conv, { type: "sheet", open: false }), stage: "receipt", order, stepsOpen };
    }
    case "error":
      return chat(playTurn(helmet(initial), "text", "Do you have it in a smaller size?", errorTurn("rate_limited")), stepsOpen);
    case "many":
      return chat(playTurn(initial, "text", "Show me everything you have in helmets", manyCardsTurn()), stepsOpen);
    case "extended":
      return chat(playTurn(initial, "text", "Do you have a mothman plush?", extendedTurn()), stepsOpen);
    // An answer with one figure the checks couldn't verify, shown flagged (F51): hover, focus or tap it for its slip.
    case "unverified":
      return chat(playTurn(initial, "text", UNVERIFIED_Q, unverifiedTurn()), stepsOpen);
    // Turns caught mid-work, for the bench of tool visuals (Task 17): some calls done, the last still running.
    case "tools":
      return chat(playTurn(initial, "text", "Compare kids helmets for a young rider", upTo(compareTurn(), "tool_call", 3)), stepsOpen);
    case "tools-figures":
      return chat(playTurn(initial, "text", "Will the Zest one fit a 22 inch head?", upTo(figuresTurn(), "tool_result", 1)), stepsOpen);
    case "tools-colors":
      return chat(playTurn(initial, "text", "What colors do helmets come in?", upTo(colorsTurn(), "tool_call", 2)), stepsOpen);
    case "tools-cart": {
      const before = playTurn(helmet(initial), "partners", "", partnersTurn());
      return chat(playTurn(reduce(before, { type: "sheet", open: false }), "checkout", "", upTo(checkoutTurn(), "cart", 1)), stepsOpen);
    }
    case "tools-partners":
      return chat(playTurn(helmet(initial), "partners", "", partnersTurn().slice(0, 1)), stepsOpen);
  }
}

/** `?scene=<name>` (and `&steps=open`); null when there is no scene or the name is unknown. */
export function sceneFromSearch(search: string): Scene | null {
  const params = new URLSearchParams(search);
  const name = params.get("scene");
  if (!name || !(NAMES as readonly string[]).includes(name)) return null;
  return buildScene(name as SceneName, { stepsOpen: params.get("steps") === "open" });
}
