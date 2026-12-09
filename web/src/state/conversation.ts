// The conversation as a pure reducer: the transport's events go in, what the thread, the sheets and
// the next request need comes out. Nothing here knows about React, fetch or timers.
import type { ApiEvent, Cart, ChatMessage, MessageKind, ProductCard, SignedPartnerReport, UiErrorCode } from "../api/types";

export type SheetTab = "partners" | "cart";
/** Who opened the sheet last: NACK (a report or cart arriving in a turn) or the shopper (a pill or a tab). */
export type SheetOpener = "nack" | "shopper";
export interface TurnPhoto { preview: string; data: string } // object URL for the slip; base64 JPEG (no prefix) for the request
export interface Step { label: string; callId?: string; tool?: string; args?: Record<string, unknown>; summary?: string; done: boolean }
/** The sheets' content as it was when a turn was sent: what a failed turn puts back (its state token never arrived). */
export interface SheetContent { report: SignedPartnerReport | null; reportTurnId: string | null; cart: Cart | null; cartTurnId: string | null }
export interface Turn {
  id: string; kind: MessageKind; text: string; photo?: TurnPhoto;
  steps: Step[]; answer: string; citations: string[]; cards: ProductCard[];
  suggestPartners: string | null; status: "working" | "done" | "error";
  error: { code: UiErrorCode; message: string } | null;
  /** Internal: the report and cart as they were when this turn was sent (or retried). */
  before: SheetContent;
}
export interface Conversation {
  turns: Turn[]; state: string | null; partnersOn: boolean;
  report: SignedPartnerReport | null; reportTurnId: string | null;
  cart: Cart | null; cartTurnId: string | null;
  sheet: { open: boolean; tab: SheetTab };
  /** Who last opened or changed the sheet; NACK's changes never take the shopper's focus. */
  sheetBy: SheetOpener;
  /** How many times NACK has opened or changed the sheet in this conversation: each one is said aloud once. */
  sheetNews: number;
}
export type Action =
  | { type: "send"; turn: { id: string; kind: MessageKind; text: string; photo?: TurnPhoto } }
  | { type: "event"; id: string; event: ApiEvent }
  | { type: "end"; id: string }       // the stream closed (any reason but abort)
  | { type: "retry"; id: string }
  | { type: "remove"; id: string }
  | { type: "sheet"; open: boolean; tab?: SheetTab }
  | { type: "reset" };

export const initialConversation: Conversation = {
  turns: [], state: null, partnersOn: false,
  report: null, reportTurnId: null, cart: null, cartTurnId: null,
  sheet: { open: false, tab: "partners" }, sheetBy: "shopper", sheetNews: 0,
};

const snapshot = (c: Conversation): SheetContent => ({
  report: c.report, reportTurnId: c.reportTurnId, cart: c.cart, cartTurnId: c.cartTurnId,
});

const blank = (): Pick<Turn, "steps" | "answer" | "citations" | "cards" | "suggestPartners" | "status" | "error"> =>
  ({ steps: [], answer: "", citations: [], cards: [], suggestPartners: null, status: "working", error: null });

function change(conv: Conversation, id: string, fn: (turn: Turn) => Turn): Conversation {
  return { ...conv, turns: conv.turns.map((t) => (t.id === id ? fn(t) : t)) };
}

/** End a turn in error; if it changed the report or cart, put them back and close a sheet tab that is now empty. */
function fail(conv: Conversation, turn: Turn, error: { code: UiErrorCode; message: string }): Conversation {
  let next = change(conv, turn.id, (t) => ({ ...t, status: "error", error }));
  const b = turn.before;
  if (next.reportTurnId === turn.id) next = { ...next, report: b.report, reportTurnId: b.reportTurnId };
  if (next.cartTurnId === turn.id) next = { ...next, cart: b.cart, cartTurnId: b.cartTurnId };
  const empty = next.sheet.tab === "partners" ? next.report === null : next.cart === null;
  return empty && next.sheet.open ? { ...next, sheet: { ...next.sheet, open: false } } : next;
}

/** NACK opens the sheet on `tab`: a change the shopper hears about, not one that moves their focus. */
const byNack = (tab: SheetTab, conv: Conversation): Pick<Conversation, "sheet" | "sheetBy" | "sheetNews"> =>
  ({ sheet: { open: true, tab }, sheetBy: "nack", sheetNews: conv.sheetNews + 1 });

function applyEvent(conv: Conversation, turn: Turn, event: ApiEvent): Conversation {
  switch (event.type) {
    case "step":
      return change(conv, turn.id, (t) => ({ ...t, steps: [...t.steps, { label: event.label, done: false }] }));
    case "tool_call":
      return change(conv, turn.id, (t) => {
        const last = t.steps.at(-1);
        const call = { callId: event.call_id, tool: event.name, args: event.arguments };
        return last && last.callId === undefined
          ? { ...t, steps: [...t.steps.slice(0, -1), { ...last, ...call }] }
          : { ...t, steps: [...t.steps, { label: event.name, ...call, done: false }] };
      });
    case "tool_result":
      return change(conv, turn.id, (t) => ({
        ...t,
        steps: t.steps.map((s) => (s.callId === event.call_id ? { ...s, summary: event.summary, done: true } : s)),
      }));
    case "text":
      return change(conv, turn.id, (t) => ({ ...t, answer: t.answer + event.delta }));
    case "citation":
      return change(conv, turn.id, (t) => ({
        ...t,
        citations: t.citations.includes(event.product_id) ? t.citations : [...t.citations, event.product_id],
        cards: event.card && !t.cards.some((k) => k.product_id === event.card!.product_id) ? [...t.cards, event.card] : t.cards,
      }));
    case "suggest_partners":
      return change(conv, turn.id, (t) => ({ ...t, suggestPartners: event.reason }));
    case "partner_report":
      return { ...conv, report: event.report, reportTurnId: turn.id, ...byNack("partners", conv) };
    case "cart":
      return { ...conv, cart: event.cart, cartTurnId: turn.id, ...byNack("cart", conv) };
    case "state":
      return { ...conv, state: event.state, partnersOn: conv.partnersOn || turn.kind === "partners" };
    case "done":
      return change(conv, turn.id, (t) => ({ ...t, status: "done", steps: t.steps.map((s) => ({ ...s, done: true })) }));
    case "error":
      return fail(conv, turn, { code: event.code, message: event.message });
    default:
      return conv; // an event type this client does not know
  }
}

export function reduce(conv: Conversation, action: Action): Conversation {
  switch (action.type) {
    case "send":
      return { ...conv, turns: [...conv.turns, { ...action.turn, ...blank(), before: snapshot(conv) }] };
    case "event":
    case "end": {
      const turn = conv.turns.find((t) => t.id === action.id);
      if (!turn || turn.status !== "working") return conv;
      return action.type === "event"
        ? applyEvent(conv, turn, action.event)
        : fail(conv, turn, { code: "internal", message: "The answer was cut off." });
    }
    case "retry":
      return change(conv, action.id, (t) => ({ ...t, ...blank(), before: snapshot(conv) }));
    case "remove":
      return { ...conv, turns: conv.turns.filter((t) => t.id !== action.id) };
    case "sheet":
      return { ...conv, sheet: { open: action.open, tab: action.tab ?? conv.sheet.tab }, sheetBy: "shopper" };
    case "reset":
      return initialConversation;
  }
}
