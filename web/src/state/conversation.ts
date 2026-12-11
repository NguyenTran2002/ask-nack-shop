// The conversation as a pure reducer: the transport's events go in, what the thread, the sheets and
// the next request need comes out. Nothing here knows about React, fetch or timers.
import type { ApiEvent, Cart, CartLine, ChatMessage, MessageKind, ProductCard, SignedPartnerReport, UiErrorCode } from "../api/types";
import { isPartnerSearch, merchantsOf } from "../tools";

export type SheetTab = "partners" | "cart";
/** Who opened the sheet last: NACK (a report or cart arriving in a turn) or the shopper (a pill or a tab). */
export type SheetOpener = "nack" | "shopper";
export interface TurnPhoto { preview: string; data: string } // object URL for the slip; base64 JPEG (no prefix) for the request
export interface Step {
  label: string; callId?: string; tool?: string; args?: Record<string, unknown>; summary?: string; done: boolean;
  /** What the working visuals draw from (Task 17), only ever what an event carried: the IDs a result named (set only
   *  when it named some), */
  productIds?: string[];
  /** the cards of the store products it returned with listing data, in `productIds` order (set only when it brought
   *  some: a recording made before results carried cards brings none), */
  cards?: ProductCard[];
  /** the merchants of the partner report this partner search brought, once each, */
  merchants?: string[];
  /** and for a cart call, its product's line in the cart it changed (null: no line for it), the line as it was before
   *  the change when the change took it out (`lineGone`). */
  line?: CartLine | null; lineGone?: boolean;
  /** A call made together with its neighbour: the step started while the call before it was still running (the live API
   *  sends all of a model step's calls at once, then their results). Every step of such a batch is marked. */
  together?: boolean;
}
/** The conversation as it was when a turn was sent: what a failed turn puts back. The token and the partners flag go back
 *  with the report and cart, since the API may send `state` before failing, and the next request's token must be the one
 *  signed with the cart the sheet shows (the API's cart_add adds to an existing line, so a stale token doubles it). */
export interface TurnBefore {
  state: string | null; partnersOn: boolean; locked: boolean;
  report: SignedPartnerReport | null; reportTurnId: string | null; cart: Cart | null; cartTurnId: string | null;
}
export interface Turn {
  id: string; kind: MessageKind; text: string; photo?: TurnPhoto;
  steps: Step[]; answer: string; citations: string[]; cards: ProductCard[];
  suggestPartners: string | null; status: "working" | "done" | "error";
  error: { code: UiErrorCode; message: string } | null;
  /** The server stopped the conversation at this turn: the fixed notice it sent, shown in place of an answer. */
  stopped: string | null;
  /** The turn's signed record from its `state` event (F77), kept as received and sent back with its answer; cleared once
   *  an order is placed. */
  record?: string;
  /** Internal: the token, partners flag, report and cart as they were when this turn was sent (or retried). */
  before: TurnBefore;
}
export interface Conversation {
  turns: Turn[]; state: string | null; partnersOn: boolean;
  /** The server stopped this conversation (a `stopped` event): the composer and the examples are off, and the only way
   *  on is a new chat (`reset`). Set with the turn's `stopped` notice; put back with the token if the turn then fails. */
  locked: boolean;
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
  | { type: "forgetRecords" } // an order was placed: no turn's record goes to the API again
  | { type: "reset" };

export const initialConversation: Conversation = {
  turns: [], state: null, partnersOn: false, locked: false,
  report: null, reportTurnId: null, cart: null, cartTurnId: null,
  sheet: { open: false, tab: "partners" }, sheetBy: "shopper", sheetNews: 0,
};

const snapshot = (c: Conversation): TurnBefore => ({
  state: c.state, partnersOn: c.partnersOn, locked: c.locked, report: c.report, reportTurnId: c.reportTurnId, cart: c.cart, cartTurnId: c.cartTurnId,
});

const blank = (): Pick<Turn, "steps" | "answer" | "citations" | "cards" | "suggestPartners" | "status" | "error" | "stopped" | "record"> =>
  ({ steps: [], answer: "", citations: [], cards: [], suggestPartners: null, status: "working", error: null, stopped: null, record: undefined });

function change(conv: Conversation, id: string, fn: (turn: Turn) => Turn): Conversation {
  return { ...conv, turns: conv.turns.map((t) => (t.id === id ? fn(t) : t)) };
}

/** End a turn in error: put back the token, partners flag and lock it may have set (it is the latest turn: one works at a
 *  time), and the report or cart if it changed them, and close a sheet tab that is now empty. */
function fail(conv: Conversation, turn: Turn, error: { code: UiErrorCode; message: string }): Conversation {
  let next = change(conv, turn.id, (t) => ({ ...t, status: "error", error, stopped: null }));
  const b = turn.before;
  if (conv.turns.at(-1)?.id === turn.id) next = { ...next, state: b.state, partnersOn: b.partnersOn, locked: b.locked };
  if (next.reportTurnId === turn.id) next = { ...next, report: b.report, reportTurnId: b.reportTurnId };
  if (next.cartTurnId === turn.id) next = { ...next, cart: b.cart, cartTurnId: b.cartTurnId };
  const empty = next.sheet.tab === "partners" ? next.report === null : next.cart === null;
  return empty && next.sheet.open ? { ...next, sheet: { ...next.sheet, open: false } } : next;
}

/** Add a step: one that starts while the call before it is still running is a call made together with it, so both are
 *  marked `together` (the bench words every row of a batch, Bench.tsx). */
function addStep(steps: Step[], next: Step): Step[] {
  const last = steps.at(-1);
  if (!last || last.callId === undefined || last.done) return [...steps, next];
  return [...steps.slice(0, -1), { ...last, together: true }, { ...next, together: true }];
}

/** Change the last step `pick` chooses, if there is one. */
function changeLast(steps: Step[], pick: (s: Step) => boolean, fn: (s: Step) => Step): Step[] {
  let at = -1;
  steps.forEach((s, i) => { if (pick(s)) at = i; });
  return at < 0 ? steps : steps.map((s, i) => (i === at ? fn(s) : s));
}

const CART_CHANGES = new Set(["cart_add", "cart_remove"]);

/** A cart event follows the result of the cart call that changed the cart (results come in call order), so it belongs to
 *  the last answered cart call that has no line yet. Its line is the product's line in the new cart, or, when the change
 *  took it out, its line in the cart before. */
function withCartLine(steps: Step[], before: Cart | null, after: Cart): Step[] {
  return changeLast(steps, (s) => CART_CHANGES.has(s.tool ?? "") && s.summary !== undefined && s.line === undefined, (s) => {
    const id = s.args?.product_id;
    const find = (cart: Cart | null) => cart?.lines.find((l) => l.card.product_id === id);
    const now = find(after);
    const was = now ? undefined : find(before);
    return now ? { ...s, line: now } : was ? { ...s, line: was, lineGone: true } : { ...s, line: null };
  });
}

/** NACK opens the sheet on `tab`: a change the shopper hears about, not one that moves their focus. */
const byNack = (tab: SheetTab, conv: Conversation): Pick<Conversation, "sheet" | "sheetBy" | "sheetNews"> =>
  ({ sheet: { open: true, tab }, sheetBy: "nack", sheetNews: conv.sheetNews + 1 });

function applyEvent(conv: Conversation, turn: Turn, event: ApiEvent): Conversation {
  switch (event.type) {
    case "step":
      return change(conv, turn.id, (t) => ({ ...t, steps: addStep(t.steps, { label: event.label, done: false }) }));
    case "tool_call":
      return change(conv, turn.id, (t) => {
        const last = t.steps.at(-1);
        const call = { callId: event.call_id, tool: event.name, args: event.arguments };
        return last && last.callId === undefined
          ? { ...t, steps: [...t.steps.slice(0, -1), { ...last, ...call }] }
          : { ...t, steps: addStep(t.steps, { label: event.name, ...call, done: false }) };
      });
    case "tool_result": {
      const cards = event.cards ?? [];
      return change(conv, turn.id, (t) => ({
        ...t,
        steps: t.steps.map((s) => (s.callId === event.call_id
          ? {
            ...s, summary: event.summary, done: true,
            ...(event.product_ids.length > 0 ? { productIds: event.product_ids } : {}),
            ...(cards.length > 0 ? { cards } : {}),
          }
          : s)),
      }));
    }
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
    case "partner_report": {
      // The report answers the Partners button's step, or the ask_partners call whose result came just before it.
      const merchants = merchantsOf(event.report.report);
      const reported = change(conv, turn.id, (t) => ({
        ...t,
        steps: changeLast(t.steps, (s) => s.merchants === undefined && (s.tool === "ask_partners" ? s.summary !== undefined : isPartnerSearch(s)),
          (s) => ({ ...s, merchants })),
      }));
      return { ...reported, report: event.report, reportTurnId: turn.id, ...byNack("partners", conv) };
    }
    case "cart": {
      const lined = change(conv, turn.id, (t) => ({ ...t, steps: withCartLine(t.steps, conv.cart, event.cart) }));
      return { ...lined, cart: event.cart, cartTurnId: turn.id, ...byNack("cart", conv) };
    }
    case "state": {
      const next = { ...conv, state: event.state, partnersOn: conv.partnersOn || turn.kind === "partners" };
      return event.record ? change(next, turn.id, (t) => ({ ...t, record: event.record! })) : next;
    }
    case "done":
      return change(conv, turn.id, (t) => ({ ...t, status: "done", steps: t.steps.map((s) => ({ ...s, done: true })) }));
    case "stopped":
      return { ...change(conv, turn.id, (t) => ({ ...t, stopped: event.message })), locked: true };
    case "error":
      return fail(conv, turn, { code: event.code, message: event.message });
    default:
      return conv; // an event type this client does not know
  }
}

/** Every store product card a turn has seen so far, by product ID: its steps' results in order, then its citations (a
 *  product's card is the same wherever it came from). What the bench and the opened steps draw a product from: a step
 *  may name a product an earlier step found (the listings read, the product a price comparison is about). */
export function turnCards(turn: Pick<Turn, "steps" | "cards">): ReadonlyMap<string, ProductCard> {
  const known = new Map<string, ProductCard>();
  for (const step of turn.steps) for (const card of step.cards ?? []) if (!known.has(card.product_id)) known.set(card.product_id, card);
  for (const card of turn.cards) if (card.source !== "partner" && !known.has(card.product_id)) known.set(card.product_id, card);
  return known;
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
    case "forgetRecords":
      return conv.turns.some((t) => t.record !== undefined)
        ? { ...conv, turns: conv.turns.map(({ record: _record, ...t }) => t) }
        : conv;
    case "reset":
      return initialConversation;
  }
}
