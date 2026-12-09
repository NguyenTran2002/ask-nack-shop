# Flow Web UI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **Status:** plan, written 2026-12-08, not yet executed. Where the code, `ARCHITECTURE.md` or the specs later differ from it, they win.

**Goal:** Build Flow's web UI in `web/`: a one-page, paper-like chat with NACK that streams each turn's steps, answer and product tags, slides partner offers and a simulated cart in from the right, runs the Place order take-over, the sealed confirmation and the return, and plays recorded replays without the API.

**Architecture:** A pure event reducer (`state/conversation.ts`) turns the API's server-sent events into screen state; a session hook (`state/useSession.ts`) owns sending (history, signed state, photo), aborting, the Partners and Checkout presses and the stage machine (`start → chat → clearing → receipt → returning → start`). A `Transport` function hides where events come from: the live API (SSE over a `fetch` POST), scripted streams on fixture data (dev, until the backend lands), or a recorded replay. Components are thin views over that state, styled with hand-written CSS ported from the approved mockup; every motion is a CSS keyframe or transition keyed on `data-stage`, `data-sheet` and component classes.

**Tech Stack:** Vite 8, React 19.3, TypeScript 7, hand-written CSS, `react-markdown` 10 + `remark-gfm` 4, Fontsource (Shippori Mincho, Zen Kaku Gothic New; Noto Serif and Noto Sans for one glyph), Vitest 5 with jsdom and Testing Library (test-only). Python scripts (recorder, example photos) run through `uv run` with the repo's existing `openai` and `pillow`.

**Spec:** `docs/superpowers/specs/2026-12-08-flow-ui-design.md` (the experience; Section 7 is the contract; 5.10 the milestones and cuts) and `docs/superpowers/specs/2026-12-08-flow-look-washi.md` (palette, fonts, paper technique, every animation's timing and easing, layout, font traps). The approved mockup is the visual reference, local only and never committed (it embeds catalog photos, F20): its readable source is `../.superpowers/mockup-drafts/flow-look-a-v2.src.html` (paths in this plan are relative to the repo root, `ask-nack-shop/`), with reference frames in `../.superpowers/mockup-drafts/shots/v2/` (stills) and `shots/v2/rec/` (motion). **Visual implementers open the mockup source and port its CSS, SVG textures and animation code faithfully**; this plan cites its line numbers instead of repeating its values. The API this UI consumes: `docs/superpowers/plans/2026-12-08-agent-api-core.md` (Tasks 1, 8, 10, 11: `ChatRequest`, the SSE format, event types, `state`, `ErrorEvent.code`, admission errors) plus design Section 7's additions, which the checkout backend plan (`docs/superpowers/plans/2026-12-08-checkout-backend.md`: `ProductCard`, `Cart`, `CartLine`, `CartEvent`, `ChatMessage.kind`, pressed turns, the partner follow-up) builds in parallel.

## Global Constraints

- Stack as Ask NACK (its D71): Vite, React 19, TypeScript, hand-written CSS, `react-markdown` + `remark-gfm`, CSS for motion (no animation library; React's `<ViewTransition>` is allowed but nothing in the look spec needs it), Vitest. Everything lives in `web/`.
- Fonts self-hosted through Fontsource, `latin` subset files only: Shippori Mincho 400, 500, 600, 700; Zen Kaku Gothic New 400, 500, 700. Font trap 1: a face covering only U+2026 comes first in both stacks and maps to a self-hosted Latin file (Noto Serif / Noto Sans latin 400), never `local()`. Font trap 2: never use Doto.
- The TypeScript types mirror `src/nackshop/contracts/` plus design Section 7, with Section 7's names exactly (`ProductCard`, `CitationEvent.card`, `CartLine`, `Cart`, `CartEvent`, `ChatMessage.kind`).
- The API is stateless: each request carries the history and the last signed `state` token. The conversation lives in memory only; a reload starts fresh.
- Nothing on screen shows cost, tokens or Amazon; no orange and navy, no star bars, no product grids or browsing; catalog products never link out (F1); partner offers link to their merchant in a new tab.
- Every price carries its listing year: "2020 listing", "2023 listing", partner prices "today". The extended range is labelled "2023 range". Colors read "…, judged by a model from the photo". Partner fields Shopify marks inferred are labelled "Inferred".
- No number on screen that no record or tool produced (Principle 3): prices come from cards, cart lines and partner offers; the cart total is the server's `cart.subtotal`. The UI adds nothing up.
- Photos: one per message, on the latest message only; JPEG, PNG or WebP; downsized in the browser to a 1,024 px long edge (JPEG, quality 0.9, transparency on white) before sending; never stored.
- Place order asks for nothing and sends nothing; the order number is random and client-side: `FLOW-` plus 6 characters (design Section 7; the mockup's `FL-1208-4817` is a placeholder).
- Light theme (the look spec's "Light (v2)" column) is the default and the only one the demo needs. Dark mode is Task 16, optional and dropped first.
- Motion vocabulary and easings exactly as the look spec: soak `cubic-bezier(.16,1,.3,1)`, lift `cubic-bezier(.4,0,.7,.45)`, press `cubic-bezier(.3,1.5,.5,1)`; durations and delays from its tables. Reduced motion (system setting, or `rm` class): every animation and transition runs in 1 ms with no delay and one iteration, the stage skips `clearing` and `returning`, and the working line swaps text without effects (the look spec's verified rule; it supersedes design 5.8's "fades").
- Layout: one 680 px column, 440 px sheets. From 1,180 px the open sheet pushes the thread left by half its width plus 10 px; below 1,180 px it overlays; below 760 px (design 5.8) it is full-screen and the composer pills become icons.
- Keep the mockup's class names (`.papered`, `.q`, `.ticker`, `.steps`, `.answer`, `.tag`, `.composer`, `.pill-partners`, `.pill-checkout`, `.sheet`, `.place`, `.rc`, `.seal`, `.continue`, …): the motion recorder clicks `.place` and `.continue`.
- Copy: sentence case, no all-caps labels; the store is Flow, the assistant NACK, the tagline "A store where you don’t lift a finger" (curly apostrophe, as the mockup). Every apostrophe in UI copy is the curly ’, tests included (server and model text arrive as sent).
- Stylesheets: `main.tsx` imports only Task 6's base sheets (before `App`); every later sheet is imported by the component that owns it (`import "../styles/start.css"` in `Start.tsx`; `narrow.css` and `dark.css` in `App.tsx`), so no other task edits `main.tsx`'s CSS imports.
- **Implementers never commit or push.** Each task ends with "stop and report to the orchestrator". Write only in `web/`, plus the Makefile lines and the CI step Task 1 names and the spend file Task 10 names. Never read any `*.env` file (Task 10's one generation command sources `../media.env` into its own environment, and nothing else touches it); never print, log or commit a key. Never copy the mockup's built HTML or any catalog photo into the repo.
- Run npm inside `web/`; run Python through `uv run`. `ruff` excludes `web/` in `pyproject.toml`, so check scripts explicitly: `uv run ruff check web/scripts && uv run ruff format --check web/scripts`.
- Tests never touch the network: stub `fetch`, use scripted streams (`web/src/demo/scripted.ts`) or recordings. Test what the change can affect: `cd web && npx vitest run <file>` during a task, `npm test` and `npm run build` at its end.
- **Visual tasks verify twice:** their Vitest files, then a screenshot check in headless Chrome (`web/scripts/shoot.sh`, Task 5) of the app's dev scene beside the matching mockup frame, opened with the Read tool and compared by eye; differences other than content (different products) and the mockup's 44 px control bar are fixed or listed in the report. Motion is checked with real-time frames (`web/scripts/record_motion.py`), because headless Chrome's virtual time does not advance animations started by JS.

## Review Focus

1. **Merchant and model text reaching the DOM.** A partner offer URL of `javascript:…`, `data:…` or `//host` must never become a link; an answer containing a Markdown link to an Amazon page, an image or raw HTML must render as plain text with no `<a>`, `<img>` or element from the HTML. Tests: Task 3 `safeHref accepts only http and https`, Task 9 `the answer renders Markdown but never a link, an image or raw HTML`, Task 11 `an unsafe offer URL is never a link`.
2. **The connection dies mid-turn, or a proxy returns an HTML error page.** Expected: a paper note with Retry; the failed turn stays out of the history; the last good state token is kept. Tests: Task 1 `a non-SSE error body becomes an error event from the status`, `a failed fetch becomes a network error event`; Task 2 `a stream that ends without done or error becomes an internal error`, `an error event ends the turn with its code and leaves the state token unchanged`, `toMessages skips failed and unfinished turns`.
3. **A long conversation.** More than 20 messages or 40,000 characters of history must be trimmed by the client (oldest pairs first, always starting with a user message), never answered with `too_long`. Tests: Task 2 `trimHistory keeps the last 20 messages and starts with a user message`, `trimHistory drops the oldest pairs until under 40,000 characters`.
4. **Clicks while a turn runs, and late events after a reset.** A second Enter, Partners pressed twice, Place order while NACK works, a restart mid-stream (Start over, Demo's New conversation): the extra send is ignored, Place order is disabled, the stream is aborted and its late events dropped. Tests: Task 2 `events for a turn that no longer exists are ignored`; Task 4 `a send while a turn is working is ignored`, `restart aborts a running stream`, `late events from an aborted stream are ignored`; Task 12 `Place order is disabled while NACK is working`.
5. **Odd shopper photos.** HEIC, GIF, a 30 MB original, a transparent PNG, a file that isn't an image: a plain message in the composer before anything is sent, transparency flattened on white, nothing over 1,024 px ever sent. Tests: Task 4 `checkPhotoFile refuses other types and huge files`, `fitWithin keeps the aspect ratio inside 1,024 px`; Task 7's browser check attaches a transparent PNG.

---

## Task order, milestones and models

Milestones follow design 5.10; each ends demoable. **M1, a typed turn end to end:** Tasks 1–10. **M2, Partners:** Task 11. **M3, Checkout:** Tasks 12–13. **M4, replays:** Task 14. **M5, polish:** Tasks 15–16. Cuts, in order, if time runs short: Task 16 (dark mode); then Task 11's marked extras (range bar, condition, Inferred chips); then the marked secondary animations (cart line linger, tag landing stagger, Partners nudge). Checkout, the take-over and the confirmation are never cut.

**plumbing** tasks (types, reducer, client, hooks, scripts) go to a cheaper model; **visual** tasks (look, CSS, motion, components' appearance) go to Opus at xhigh effort. Tasks 1–5 run in order. Task 10 can run any time after Task 1. Task 14 can run beside Tasks 7–10 and 12 once Task 6 is done (it styles one small menu with Task 6's paper), but not beside Task 11 or 13: all three edit `App.tsx`, and there is one checkout. Visual Tasks 6–9 and 11–13 run in order: each builds on the last one's styles.

**Dev affordances (Task 5):** `make web-dev`, then `http://localhost:5173/?api=scripted` plays scripted turns instead of calling the API; `?scene=<name>` jumps to a fixed screen; `&still=1` stops all motion (screenshots); `&rm=1` forces reduced motion; `&steps=open` opens the latest steps. All are dev-only (`import.meta.env.DEV`). Against the real API: `make api` (core plan Task 11) and `make web-dev` (Vite proxies `/api` to `:8000`).

---

## M1: a typed turn end to end

### Task 1: Scaffold, contract types, the SSE client and the event player (plumbing)

**Files:**
- Create: `web/package.json`, `web/package-lock.json`, `web/tsconfig.json`, `web/vite.config.ts`, `web/index.html`, `web/.gitignore` (`.shots/`), `web/src/main.tsx`, `web/src/App.tsx` (placeholder: `<main className="stage light">Flow</main>`; Task 5 replaces it), `web/src/test/setup.ts`, `web/src/api/types.ts`, `web/src/api/client.ts`, `web/src/api/player.ts`
- Modify: `Makefile` (three targets and their `.PHONY` names), `.github/workflows/ci.yml` (Node and `make web-test web-build`; orchestrator ruling)
- Test: `web/src/api/client.test.ts`, `web/src/api/player.test.ts`

**Interfaces (Produces):**
- `web/src/api/types.ts`, exactly:

```ts
// Mirrors src/nackshop/contracts/ (events.py, chat.py, partners.py, products.py, colors.py, and
// cards.py and cart.py from the checkout backend plan's Task 1) plus design Section 7 (ProductCard,
// CitationEvent.card, CartLine, Cart, CartEvent, ChatMessage.kind).
export type Catalog = "project-2020" | "extended-2023";
export type CardSource = Catalog | "partner";
export type Color = "black" | "white" | "gray" | "silver" | "red" | "pink" | "orange" | "yellow"
  | "gold" | "green" | "blue" | "purple" | "brown" | "beige" | "clear" | "multicolor";
export type ErrorCode = "internal" | "bad_request" | "bad_state" | "bad_photo" | "too_long"
  | "photo_too_large" | "rate_limited" | "budget_exhausted" | "partner_limit" | "unavailable";
/** "network" is client-only: the fetch failed, or the response was not an SSE body. */
export type UiErrorCode = ErrorCode | "network";
export type MessageKind = "text" | "partners" | "checkout";
export type Condition = "new" | "used" | "refurbished" | "unknown";

export interface ChatMessage { role: "user" | "assistant"; content: string; citations?: string[]; kind?: MessageKind }
export interface ChatRequest { messages: ChatMessage[]; state?: string; photo?: string }

export interface ProductCard {
  product_id: string; source: CardSource; title: string;
  price_low?: number | null; price_high?: number | null; price_raw?: string | null;
  listed_year: number | null; image_url?: string | null;
  color_primary?: Color | null; color_secondary?: Color | null;
  merchant?: string | null; offer_count?: number | null; condition?: Condition | null;
  inferred_fields?: string[]; // a list, never null (`[]` on catalog cards)
}
export interface PartnerOffer { merchant: string; price: number; currency: string; condition: Condition; url: string; inferred_fields: string[] }
export interface PartnerProduct { partner_id: string; title: string; image_url: string | null; offers: PartnerOffer[]; attributes: Record<string, string>; source: "shopify" | "external" }
export interface PartnerReport { query_understood: string; records: PartnerProduct[]; text: string; created_at: string; catalog_calls: number }
export interface SignedPartnerReport { report: PartnerReport; signature: string }
export type CartLabel = "2020 listing" | "2023 listing" | "partner, today";
export interface CartLine { card: ProductCard; quantity: number; unit_price: number; label: CartLabel }
export interface Cart { lines: CartLine[]; subtotal: number }

export type ApiEvent =
  | { type: "step"; label: string }
  | { type: "tool_call"; call_id: string; name: string; arguments: Record<string, unknown> }
  | { type: "tool_result"; call_id: string; name: string; summary: string; product_ids: string[] }
  | { type: "text"; delta: string }
  | { type: "citation"; product_id: string; catalog: CardSource; card?: ProductCard }
  | { type: "suggest_partners"; reason: string }
  | { type: "partner_report"; report: SignedPartnerReport }
  | { type: "cart"; cart: Cart }
  | { type: "state"; state: string }
  | { type: "done"; cost_usd: number; trace_id?: string | null }
  | { type: "error"; message: string; code: UiErrorCode };
```

  (`card` is optional in the mirror only so a backend without Section 7 still renders; Section 7 makes it required, and the rulings say every citation carries one. Code that reads it checks for it.)
- `web/src/api/client.ts`: `API_URL = import.meta.env.VITE_API_URL ?? ""`; `type Endpoint = "chat" | "partners"`; `interface TurnRequest { endpoint: Endpoint; body: ChatRequest }`; `type StreamOutcome = "ended" | "aborted"`; `type Transport = (req: TurnRequest, onEvent: (e: ApiEvent) => void, signal: AbortSignal) => Promise<StreamOutcome>`; `parseSse(buffer: string): { events: ApiEvent[]; rest: string }`; `errorFromStatus(status: number): ApiEvent` (413 `too_long`, 429 `rate_limited`, 400 `bad_request`, anything else, a 200 included, `network`; message `HTTP <status>`); `streamTurn(req: TurnRequest, onEvent, signal, opts?: { fetch?: typeof fetch; apiUrl?: string }): Promise<StreamOutcome>`; `liveTransport: Transport`.
- `web/src/api/player.ts`: `interface TimedEvent { t: number; event: ApiEvent }` (`t`: ms after the request started); `playEvents(events: TimedEvent[], onEvent, signal, opts?: { speed?: number }): Promise<StreamOutcome>`, a port of Ask NACK's `web/src/replay.ts` (`speed` divides every `t`; default 1).
- `web/src/test/setup.ts`: a `window.matchMedia` stub plus exported `setReducedMotion(on: boolean)`; stubs for `Element.prototype.scrollIntoView`, `URL.createObjectURL`/`revokeObjectURL` and `ResizeObserver`.
- Makefile targets (Ask NACK's pattern):

```make
web-dev:  ## Web UI dev server on :5173, /api proxied to :8000 (?api=scripted plays scripted turns)
	cd web && npm install && npm run dev

web-test:  ## Web unit tests (Vitest)
	cd web && npm ci && npm test

web-build:  ## Type-check and build the web UI into web/dist
	cd web && npm ci && npm run build
```

- [ ] **Step 1: Scaffold.** `package.json` (`"name": "flow-web"`, `"type": "module"`, scripts `dev: vite`, `build: tsc --noEmit && vite build`, `preview: vite preview`, `test: vitest run`) with Ask NACK's versions of `react`, `react-dom`, `react-markdown`, `remark-gfm`, `@types/react`, `@types/react-dom`, `@vitejs/plugin-react`, `typescript`, `vite`, `vitest` (see `../Midterm Project/ask-nack/web/package.json`), plus dev-only `jsdom`, `@testing-library/react`, `@testing-library/dom` (its peer, listed explicitly), `@testing-library/user-event` and `@types/node` (current versions via `npm install -D`). `tsconfig.json` as Ask NACK's, with `"types": ["vite/client", "node"]`: `tsc` checks `src/**/*.test.ts` too, and Task 2's `scripted.test.ts` imports `node:fs`. `vite.config.ts`: `defineConfig` from `vitest/config`; `base: "./"`; React plugin; `server: { port: 5173, proxy: { "/api": "http://localhost:8000" } }`; `test: { environment: "jsdom", setupFiles: ["src/test/setup.ts"], include: ["src/**/*.test.{ts,tsx}"] }`. `index.html` mounts `#root` and loads `/src/main.tsx` (Task 6 sets its title and meta).
- [ ] **Step 2: Write the failing tests**

```ts
// client.test.ts. sse(...frames) builds "data: <json>\n\n" text; respond(body, status, type) builds
// a Response whose ReadableStream yields the body cut at odd byte offsets.
test("parseSse reads frames split across chunks", () => {
  const a = parseSse('event: step\ndata: {"type":"step","label":"Sear');
  expect(a.events).toEqual([]);
  const b = parseSse(a.rest + 'ching"}\n\n');
  expect(b.events).toEqual([{ type: "step", label: "Searching" }]);
  expect(b.rest).toBe("");
});
test("parseSse joins multi-line data, accepts CRLF and skips comments and bad JSON"); // ": ping" and
  // "data: {nope" frames yield nothing; "data: {\"type\":\r\ndata: \"text\",\"delta\":\"a\"}\r\n\r\n" -> one text event
test("streamTurn posts the body as JSON to /api/chat and delivers every event in order");
  // fetch called once with `${apiUrl}/api/chat`, method POST, content-type application/json,
  // JSON.parse(body) equals the request body; types ["step","text","state","done"]; outcome "ended"
test("a partners request goes to /api/partners");
test("an admission refusal is read from its SSE body whatever the status");
  // 429 text/event-stream body with one error event -> exactly that event (code "rate_limited")
test("a non-SSE error body becomes an error event from the status");
  // 502 text/html -> code "network"; 429 text/plain -> "rate_limited"; 413 -> "too_long";
  // 200 text/html (a proxy or SPA fallback) -> "network"
test("a failed fetch becomes a network error event");   // fetch rejects TypeError -> one error, code "network"
test("aborting ends quietly with no event");            // outcome "aborted", onEvent never called

// player.test.ts (vi.useFakeTimers, faking `performance` too: the port reads performance.now())
test("playEvents delivers events at their recorded times"); // t 0, 500, 1200: 1 event at 0, 2 by 500, 3 by 1200
test("playEvents with speed 2 halves the waits");
test("playEvents stops early when aborted and resolves 'aborted'");
```

- [ ] **Step 3: Run them to verify they fail.** `cd web && npx vitest run src/api`. Expected: FAIL (modules missing).
- [ ] **Step 4: Implement** `types.ts`, `client.ts`, `player.ts` and `setup.ts`. `streamTurn` reads the body with `TextDecoderStream`, normalizes CRLF, and parses frames whatever the status when `content-type` starts with `text/event-stream`; otherwise it emits `errorFromStatus(status)` (whatever the status: a 200 HTML page is `network` too, as the `UiErrorCode` comment says) and ends. An `AbortError` resolves `"aborted"` silently; any other rejection, before or during reading, emits one `network` error. `parseSse` reads only `data:` lines (it ignores `event:`, `id:` and `retry:`; the JSON carries `type`) and skips a frame whose JSON fails to parse.
- [ ] **Step 5: Add the Makefile targets** above and their names to the `.PHONY` line (keep whatever else is on it). Then the CI step (orchestrator ruling): in `.github/workflows/ci.yml`'s `test` job, after `make lint test`, add `actions/setup-node` (its current major, checked in its README; `node-version: 22`, `cache: npm`, `cache-dependency-path: web/package-lock.json`) and `run: make web-test web-build`.
- [ ] **Step 6: Verify.** `cd web && npm test && npm run build`; `make help` lists `web-dev`, `web-test`, `web-build`. Expected: all green.
- [ ] **Step 7: Stop and report to the orchestrator** (files, test output, versions installed).

---

### Task 2: Conversation reducer, history, pill rules, error copy and scripted streams (plumbing)

**Files:**
- Create: `web/src/state/conversation.ts`, `web/src/state/history.ts`, `web/src/state/rules.ts`, `web/src/state/errors.ts`, `web/src/demo/types.ts`, `web/src/demo/scripted.ts`
- Test: `web/src/state/conversation.test.ts`, `web/src/state/history.test.ts`, `web/src/state/rules.test.ts`, `web/src/state/errors.test.ts`, `web/src/demo/scripted.test.ts`

**Interfaces:**
- Consumes: Task 1's types, `TurnRequest`, `Transport`, `TimedEvent`, `playEvents`.
- Produces, `conversation.ts`:

```ts
export type SheetTab = "partners" | "cart";
export interface TurnPhoto { preview: string; data: string } // object URL for the slip; base64 JPEG (no prefix) for the request
export interface Step { label: string; callId?: string; tool?: string; args?: Record<string, unknown>; summary?: string; done: boolean }
export interface Turn {
  id: string; kind: MessageKind; text: string; photo?: TurnPhoto;
  steps: Step[]; answer: string; citations: string[]; cards: ProductCard[];
  suggestPartners: string | null; status: "working" | "done" | "error";
  error: { code: UiErrorCode; message: string } | null;
}
export interface Conversation {
  turns: Turn[]; state: string | null; partnersOn: boolean;
  report: SignedPartnerReport | null; reportTurnId: string | null;
  cart: Cart | null; cartTurnId: string | null;
  sheet: { open: boolean; tab: SheetTab };
}
export type Action =
  | { type: "send"; turn: { id: string; kind: MessageKind; text: string; photo?: TurnPhoto } }
  | { type: "event"; id: string; event: ApiEvent }
  | { type: "end"; id: string }       // the stream closed (any reason but abort)
  | { type: "retry"; id: string }
  | { type: "remove"; id: string }
  | { type: "sheet"; open: boolean; tab?: SheetTab }
  | { type: "reset" };
export const initialConversation: Conversation; // no turns, state null, partners off, sheet closed on "partners"
export function reduce(conv: Conversation, action: Action): Conversation;
```

  Event rules (an event or `end` for an id not in `turns` is ignored; unknown event types are ignored):
  `step` pushes `{ label, done: false }`. `tool_call` fills the last step when it has no `callId`, else pushes a step labelled with the tool name. `tool_result` fills the step with that `callId` (`summary`, `done: true`). `text` appends to `answer`. `citation` appends `product_id` to `citations` and its `card` (when present) to `cards`, once per product. `suggest_partners` sets `suggestPartners`. `partner_report` sets `report`, `reportTurnId` and opens the sheet on `"partners"`. `cart` sets `cart`, `cartTurnId` and opens the sheet on `"cart"`. `state` sets `conv.state`, and `partnersOn = true` when the turn is a `partners` turn. `done` sets `status: "done"` and every step done. `error` sets `status: "error"` and `error`. `end` on a still-working turn sets `status: "error"` and `error: { code: "internal", message: "The answer was cut off." }`. A turn that fails (`error`, or `end` while working) after a `partner_report` or `cart` event puts `report`/`reportTurnId` and `cart`/`cartTurnId` back as they were when it was sent, since its state token never arrived (Section 7: the order comes from the last signed cart); if that empties the open tab, the sheet closes. `retry` empties the turn's steps, answer, citations, cards, suggestion and error and sets it working; `remove` drops it. `done.cost_usd` is never stored.
- `history.ts`: `MAX_HISTORY = 20`, `MAX_HISTORY_CHARS = 40_000`, `MAX_CITATIONS = 20`; `toMessages(turns: Turn[]): ChatMessage[]` (each `done` turn gives its user message, then `{ role: "assistant", content: turn.answer, citations }` with the first 20 citations and `citations` omitted when empty; a pressed turn's user message is `{ role: "user", content: "", kind }`; `kind` is omitted for typed turns and never set on assistant messages); `trimHistory(messages: ChatMessage[], maxMessages = MAX_HISTORY, maxChars = MAX_HISTORY_CHARS): ChatMessage[]` (drops the oldest user/assistant pairs until both limits hold, never the last message, result starts with a user message; characters are the sum of `content` lengths); `buildRequest(conv: Conversation, turnId: string): TurnRequest` (history of the done turns before it, plus its own user message, trimmed; `state` only when `conv.state` is set; `photo` only when the turn has one; endpoint `"partners"` for a partners turn, else `"chat"`).
- `rules.ts`: `isBusy(conv): boolean` (the last turn is working); `canCheckout(conv): boolean` (some turn has a card, or a cart exists); `partnersAction(conv): "run" | "open"` (`"open"` when a report exists and no done typed turn comes after `reportTurnId`); `checkoutAction(conv): "run" | "open"` (`"open"` when the cart has lines and no done typed turn comes after `cartTurnId`); `nudgePartners(conv): boolean` (the latest done turn suggested partners and partners are off); `lastTypedPhoto(conv): TurnPhoto | undefined` (the photo of the latest typed turn, if it had one).
- `errors.ts`: `type ErrorAction = "retry" | "edit" | "restart" | null`; `errorCopy(code: UiErrorCode, serverMessage: string): { text: string; action: ErrorAction }`, exactly:

| code | text | action |
|---|---|---|
| `rate_limited` | Flow is resting for a bit; try again in a minute. | retry |
| `budget_exhausted` | the server's message (it names the day, week or month cap) | null |
| `partner_limit` | the server's message | restart |
| `too_long` | That message is too long for NACK. Try a shorter one. | edit |
| `bad_photo` | NACK couldn’t read that photo. Try a JPEG, PNG or WebP. | edit |
| `photo_too_large` | That photo is too large. Try a smaller one. | edit |
| `bad_state` | This conversation got out of step. Start a new one to keep going. | restart |
| `unavailable` | Partner search isn’t available right now. NACK can still help with what Flow carries. | retry |
| `bad_request` | NACK couldn’t read that request. Try sending it again. | retry |
| `internal` (and any unknown code) | Something went wrong while answering. Try again. | retry |
| `network` | Flow can’t reach NACK right now. Try again in a moment. | retry |

- `demo/types.ts`: `interface RecordedRequest { kind: MessageKind; text: string; photo?: string /* public path, e.g. "examples/cubby.jpg" */; events: TimedEvent[] }`; `interface Recording { id: string; title: string; requests: RecordedRequest[] }`; `interface RecordingsFile { recorded_on: string | null; recordings: Recording[] }`.
- `demo/scripted.ts`: the scripted streams below as functions returning `TimedEvent[]` (`helmetTurn`, `photoTurn`, `extendedTurn`, `partnersTurn`, `checkoutTurn`, `cartChangeTurn`, `manyCardsTurn`, `errorTurn(code: UiErrorCode)`), the constants `HELMET_Q` and `HELMET_ANSWER`, `pickScriptedStream(body: ChatRequest): TimedEvent[]`, `makeScriptedTransport(opts?: { speed?: number }): Transport` (plays the picked stream with `playEvents`) and `SCRIPTED_TOUR: Recording` (id `scripted-tour`, title "Scripted: a helmet, partners and checkout"; requests: `HELMET_Q`, a partners press, a checkout press, "Make it two of the Zest one", with their streams).

**Scripted streams** (fixture data only: every catalog card copies `title`, `price.low/high/raw`, `main_image_url` → `image_url` and `listed_year` from `fixtures/records/*.jsonl`, colors from `fixtures/colors.jsonl`; partner cards and records copy `fixture_partner_products()` in `src/nackshop/testing/partners.py`; a partner card is its lowest new USD offer). Space events 200–1,500 ms apart so the working line visibly ticks; each successful stream ends `state` (`"scripted-<name>"`) then `done` (`cost_usd: 0.002`). Step labels and summaries follow `src/nackshop/agent/tools.py` (`step_label`, `_counted`: zero is "No products found"); the cart tools' follow the checkout backend plan's Task 3 (summary `Added "<title, clipped to 60 characters>"; cart total $<subtotal>`). Event order follows the backend: every call's `step` and `tool_call` first, then in call order each `tool_result`, followed at once by its `cart` event when the call changed the cart.

| Stream | Request it answers | Events |
|---|---|---|
| `helmetTurn` | typed `HELMET_Q` = "A skateboard helmet under $40?" | step `Searching the store for "skateboard helmet"` + `search` call/result "6 products found"; step "Comparing prices" + `price_stats` call/result; text `HELMET_ANSWER` = "Two Triple Eight Sweatsaver helmets fit under $40: the **Zest Rubber** one at $33.81 and the **All Black Rubber** one at $38.13, both 2020 listings. For a younger rider, the Mongoose Kids Mountain Bike Helmet is $22.99 (2020 listing)."; citations B01MYTOKV8, B00M553N6G, B0714JQV6D; suggest_partners "Partners may have these helmets new today." |
| `photoTurn` | typed, with a photo | steps "Searching by your photo" (`search`, `use_shopper_photo: true`), "Comparing prices", "Calculating" (`calculate` difference [41.92, 33.81] → 8.11); text: the Royal Blue Rubber one at $41.92 and the Zest Rubber at $33.81, $8.11 apart, both 2020 listings; citations B0039TJYSS, B01MYTOKV8 |
| `extendedTurn` | text mentioning "mothman" or "plush" | step `Searching the store for "mothman plush"` (result "No products found"), step "Searching our extended range…" (result "1 product found"); text: the Gothic Mothman plush is $18.99 in the 2023 range; citation B09X9XW42H (`extended-2023`) |
| `partnersTurn` | a partners press | step "Searching partner merchants" at 200 ms; partner_report at 500 ms (Task 11's motion check relies on both times) (records fx-p1, fx-p2, fx-p3; `query_understood` "Triple Eight Sweatsaver skateboard helmets in small, new, and similar kids' helmets"; `signature` "scripted"); then text "Partners have the All Black Sweatsaver new today: $39.95 at Ramp Life and $42.00 at Skate Supply Co. Flow's 2020 listing for it was $38.13."; citations fx-p2 (partner card, merchant "Ramp Life", `offer_count` 2, condition "new"), B00M553N6G |
| `checkoutTurn` | a checkout press | step "Adding to your cart" + `cart_add` {product_id B01MYTOKV8, quantity 1}; step "Adding to your cart" + `cart_add` {product_id fx-p2, quantity 1}; the first result, then cart {lines: B01MYTOKV8 ×1 at 33.81 "2020 listing"; subtotal 33.81}; the second result, then cart {lines: B01MYTOKV8 ×1 at 33.81 "2020 listing", fx-p2 ×1 at 39.95 "partner, today"; subtotal 73.76}; text "I added the Zest Rubber Sweatsaver (2020 listing, $33.81) and the All Black one from Ramp Life (partner, today, $39.95). Want to change anything?" |
| `cartChangeTurn` | text with "two", "drop" or "remove" | step "Adding to your cart" + `cart_add` {B01MYTOKV8, 1}; its result; cart {B01MYTOKV8 ×2 at 33.81, fx-p2 ×1 at 39.95; subtotal 107.57}; text "Done: two Zest Rubber Sweatsavers now." |
| `manyCardsTurn` | text containing "everything" | one search step; text naming the eight; citations B01MYTOKV8, B00M553N6G, B0714JQV6D, B0039TJYSS, B07944PNH6 (a price range), B01N3AYU5J, B0164GYRBG (no price), B00HA4X7EU |
| `errorTurn(code)` | text "!<code>" | one step, then error {code, message: "Scripted <code>"} |

`pickScriptedStream` checks in this order: last message kind `partners` → `partnersTurn`; `checkout` → `checkoutTurn`; text "!<code>" → `errorTurn`; `body.photo` set → `photoTurn`; /mothman|plush/i → `extendedTurn`; /\b(two|drop|remove)\b/i → `cartChangeTurn`; /everything/i → `manyCardsTurn`; else `helmetTurn`. (Scripted answers do not have to match the typed text; they exercise the UI.)

- [ ] **Step 1: Write the failing tests**

```ts
// conversation.test.ts. play(conv, id, events) applies each as {type:"event", id, event}.
const sent = reduce(initialConversation, { type: "send", turn: { id: "t1", kind: "text", text: HELMET_Q } });
test("the scripted helmet turn ends done with its answer, cards in citation order and folded steps", () => {
  const c = play(sent, "t1", helmetTurn().map((e) => e.event));
  const t = c.turns[0];
  expect(t.status).toBe("done");
  expect(t.steps.map((s) => [s.label, s.tool, s.summary, s.done])[0])
    .toEqual(['Searching the store for "skateboard helmet"', "search", "6 products found", true]);
  expect(t.answer).toBe(HELMET_ANSWER);
  expect(t.cards.map((k) => k.product_id)).toEqual(["B01MYTOKV8", "B00M553N6G", "B0714JQV6D"]);
  expect(t.suggestPartners).toBe("Partners may have these helmets new today.");
  expect(c.state).toBe("scripted-helmet");
  expect(JSON.stringify(c)).not.toContain("cost");
});
test("a repeated citation adds its card once");
test("a step without a tool call stays a label-only step");   // step "Double-checking the numbers and sources" then text
test("each tool call attaches to the step announced just before it"); // step A, call a, step B, call b, result b, result a
test("a partners turn opens the partner sheet, turns partners on at its state event and keeps the follow-up as its answer");
test("a report from ask_partners inside a typed turn also opens the partner sheet");
test("a cart event replaces the cart and opens the sheet on the cart tab");
test("with a report and a cart, the sheet opens on whichever changed last");
test("an error event ends the turn with its code and leaves the state token unchanged");
test("a turn that fails after a cart event puts the cart back as it was"); // checkoutTurn's events up to its first cart, then error -> cart null, sheet closed
test("a stream that ends without done or error becomes an internal error");
test("events for a turn that no longer exists are ignored");  // reset, then an event for "t1" -> conv unchanged
test("retry clears the failed turn and sets it working again");

// history.test.ts
test("toMessages pairs each finished turn with its answer and citations");
test("toMessages skips failed and unfinished turns");
test("pressed turns carry their kind and empty content; typed turns and answers carry no kind");
test("citations are capped at 20 and omitted when empty");
test("trimHistory keeps the last 20 messages and starts with a user message"); // 25 pairs + 1 -> length 19, [0].role "user", last kept
test("trimHistory drops the oldest pairs until under 40,000 characters");
test("buildRequest routes partners to /api/partners and the rest to /api/chat, with the state and the turn's photo");

// rules.test.ts
test("canCheckout is false until a product has been cited");
test("partnersAction runs the first time, opens while the report is current, and runs again after a new typed question");
test("checkoutAction opens the cart while it is current, else runs a checkout turn");
test("nudgePartners follows the latest finished turn and stops once partners are on");
test("lastTypedPhoto finds the latest typed turn's photo");

// errors.test.ts
test.each(TABLE)("errorCopy(%s)", (code, text, action) =>  // the table above, verbatim; the two
  expect(errorCopy(code, "Server text")).toEqual({ text, action }));  // server-message rows hold "Server text"
test("an unknown code reads as internal");  // errorCopy("nope" as UiErrorCode, "x") -> the internal row (the table covers the server-message rows)

// scripted.test.ts (reads ../fixtures with node:fs; the jsdom environment still has fs)
test.each(STREAMS)("%s plays through the reducer to a finished turn with a state token");
test("every catalog card copies its fixture record and colors"); // title, price_low/high, image_url, listed_year
test("every partner card is its record's lowest new USD offer");
test("each cart subtotal equals the sum of its lines to the cent");
test("pickScriptedStream routes by kind, error marker, photo and text");
test("makeScriptedTransport plays the picked stream and resolves 'ended'");
```

- [ ] **Step 2: Run them to verify they fail.** `cd web && npx vitest run src/state src/demo`. Expected: FAIL (modules missing).
- [ ] **Step 3: Implement** the six modules to the interfaces above. `reduce` is pure and returns new objects (no mutation).
- [ ] **Step 4: Verify.** The same command, then `npm test`. Expected: PASS.
- [ ] **Step 5: Stop and report to the orchestrator.**

---

### Task 3: Display helpers, the simulated order and the stage machine (plumbing)

**Files:**
- Create: `web/src/format.ts`, `web/src/state/order.ts`, `web/src/state/stage.ts`
- Test: `web/src/format.test.ts`, `web/src/state/order.test.ts`, `web/src/state/stage.test.ts`

**Interfaces (Produces):**
- `format.ts`: `COLOR_PROVENANCE = "judged by a model from the photo"`; `COLOR_SWATCH: Record<Color, string>` = black `#222222`, white `#F7F7F5`, gray `#9A9A9A`, silver `#C8CBCF`, red `#B23A3A`, pink `#E3A1B5`, orange `#D98A3D`, yellow `#E5C547`, gold `#C9A43B`, green `#5E8B4A`, blue `#3F68A8`, purple `#7A5A9E`, brown `#7A5638`, beige `#D7C29E`, clear `linear-gradient(135deg, #fff 45%, #cfd8dc 55%)`, multicolor `conic-gradient(#B23A3A, #E5C547, #5E8B4A, #3F68A8, #7A5A9E, #B23A3A)`; `formatMoney(amount: number, currency = "USD"): string` (en-US, two decimals); `priceText(card): string | null`; `priceYear(card): string`; `rangeLabel(card): string | null`; `colorNote(card): string | null`; `workingLabel(label: string): string` (adds "…" unless it ends with one); `stepLabel(label: string): string` (strips a trailing "…"); `stepsCount(n: number): string`; `formatArgs(name: string, args: Record<string, unknown>): string` (`name(key: <JSON>, …)`, at most 160 characters, cut with "…"); `visibleCards<T>(cards: T[], max = 6): { shown: T[]; more: number }`; `linePrice(line: CartLine): string`; `lineSource(line: CartLine): string`; `totalNote(cart: Cart): string`; `conditionLabel(c: Condition): string | null`; `safeHref(url: string): string | null`.
- `order.ts`: `interface Order { number: string; placedAt: Date; lines: CartLine[]; subtotal: number }`; `ORDER_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"`; `orderNumber(rand?: () => number): string` (default randomness from `crypto.getRandomValues`); `formatOrderDate(d: Date): string`; `makeOrder(cart: Cart, now = new Date(), rand?: () => number): Order` (a deep copy of the lines; `subtotal` is `cart.subtotal`).
- `stage.ts`: `type Stage = "start" | "chat" | "clearing" | "receipt" | "returning"`; `type StageEvent = "turnSent" | "placeOrder" | "takeoverDone" | "continue" | "returnDone" | "reset"`; `TAKEOVER_MS = 680`; `RETURN_MS = 700`; `nextStage(stage: Stage, ev: StageEvent, calm: boolean): Stage`.

- [ ] **Step 1: Write the failing tests**

```ts
// format.test.ts. card(p) builds a ProductCard with overrides; line(card, quantity, label) builds a
// CartLine at the card's price_low. ZEST = line(card({ price_low: 33.81, price_high: 33.81 }), 1,
// "2020 listing"); RAMP = line(card({ source: "partner", listed_year: null, merchant: "Ramp Life",
// price_low: 39.95, price_high: 39.95 }), 1, "partner, today"); MOTH = a 2023 line.
test("formatMoney writes US dollars to the cent", () => {
  expect(formatMoney(33.81)).toBe("$33.81");
  expect(formatMoney(1299.9)).toBe("$1,299.90");
  expect(formatMoney(33.81 + 39.95)).toBe("$73.76");
  expect(formatMoney(12, "CAD")).toBe("CA$12.00");
});
test("priceText shows one price, a range with an en dash, or nothing", () => {
  expect(priceText(card({ price_low: 33.81, price_high: 33.81 }))).toBe("$33.81");
  expect(priceText(card({ price_low: 29.44, price_high: 49.99 }))).toBe("$29.44–$49.99");
  expect(priceText(card({ price_low: null, price_high: null }))).toBeNull();
});
test("priceYear and rangeLabel follow the source", () => {
  expect(priceYear(card({ listed_year: 2020 }))).toBe("2020 listing");
  expect(priceYear(card({ source: "partner", listed_year: null }))).toBe("today");
  expect(rangeLabel(card({ source: "extended-2023" }))).toBe("2023 range");
  expect(rangeLabel(card({ source: "project-2020" }))).toBeNull();
});
test("colorNote names one or two colors with their provenance", () => {
  expect(colorNote(card({ color_primary: "green" }))).toBe("Green, judged by a model from the photo");
  expect(colorNote(card({ color_primary: "purple", color_secondary: "gray" })))
    .toBe("Purple and gray, judged by a model from the photo");
  expect(colorNote(card({}))).toBeNull();
});
test("COLOR_SWATCH covers every color");
test("workingLabel and stepLabel add or strip one ellipsis"); // "Comparing prices" -> "Comparing prices…"; "Searching our extended range…" unchanged / stripped
test("stepsCount", () => { expect(stepsCount(1)).toBe("1 step"); expect(stepsCount(4)).toBe("4 steps"); });
test("formatArgs writes a compact call and cuts long ones", () => {
  expect(formatArgs("search", { text: "skateboard helmet", filters: { price_max: 40 } }))
    .toBe('search(text: "skateboard helmet", filters: {"price_max":40})');
  // a 500-char text -> length <= 160, ends with "…"
});
test("visibleCards shows six and counts the rest"); // 8 -> 6 shown, more 2; 3 -> 3, 0
test("linePrice and lineSource", () => {
  expect(linePrice(ZEST)).toBe("$33.81");
  expect(linePrice({ ...ZEST, quantity: 2 })).toBe("2 × $33.81");
  expect(lineSource(ZEST)).toBe("2020 listing");
  expect(lineSource(RAMP)).toBe("partner, today, from Ramp Life");
});
test("totalNote names the kinds of price the cart mixes", () => {
  const tail = "so it isn’t a quote. Nothing is charged or sent to a merchant.";
  expect(totalNote({ lines: [ZEST, RAMP], subtotal: 73.76 }))
    .toBe(`Simulated. It mixes 2020 listing and today’s partner prices, ${tail}`);
  expect(totalNote({ lines: [ZEST, MOTH, RAMP], subtotal: 92.75 }))
    .toBe(`Simulated. It mixes 2020 listing, 2023 listing and today’s partner prices, ${tail}`);
  expect(totalNote({ lines: [ZEST], subtotal: 33.81 })).toBe(`Simulated, from 2020 listing prices, ${tail}`);
  expect(totalNote({ lines: [], subtotal: 0 })).toBe("");
});
test("conditionLabel", () => {
  expect([conditionLabel("new"), conditionLabel("used"), conditionLabel("refurbished"), conditionLabel("unknown")])
    .toEqual(["New", "Used", "Refurbished", null]);
});
test("safeHref accepts only http and https"); // https/http kept; "javascript:alert(1)", "data:text/html,x", "//evil.example", "not a url" -> null

// order.test.ts
test("orderNumber is FLOW- and six unambiguous characters", () => {
  expect(orderNumber()).toMatch(/^FLOW-[23456789ABCDEFGHJKMNPQRSTUVWXYZ]{6}$/);
  expect(orderNumber(() => 0)).toBe("FLOW-222222");
});
test("formatOrderDate writes the date and time as the mockup", () => {
  expect(formatOrderDate(new Date(2026, 11, 8, 14, 16))).toBe("December 8, 2026, 2:16 PM");
  expect(formatOrderDate(new Date(2026, 11, 9, 0, 5))).toBe("December 9, 2026, 12:05 AM");
});
test("makeOrder copies the cart's lines and its subtotal as given"); // mutate cart after -> order unchanged

// stage.test.ts
test.each([
  ["start", "turnSent", false, "chat"], ["chat", "placeOrder", false, "clearing"],
  ["chat", "placeOrder", true, "receipt"], ["clearing", "takeoverDone", false, "receipt"],
  ["receipt", "continue", false, "returning"], ["receipt", "continue", true, "start"],
  ["returning", "returnDone", false, "start"], ["chat", "reset", false, "start"],
  ["receipt", "turnSent", false, "receipt"], ["start", "placeOrder", false, "start"],
])("nextStage(%s, %s, calm=%s) = %s", (s, e, calm, want) => expect(nextStage(s, e, calm)).toBe(want));
```

- [ ] **Step 2: Run to verify they fail.** `cd web && npx vitest run src/format.test.ts src/state/order.test.ts src/state/stage.test.ts`.
- [ ] **Step 3: Implement** the three modules. `formatOrderDate` builds its string from `Intl.DateTimeFormat("en-US", …).formatToParts` (month long, day, year, hour numeric, minute 2-digit, 12-hour), in local time, so the output does not depend on the ICU "at" wording.
- [ ] **Step 4: Verify.** The same command. Expected: PASS.
- [ ] **Step 5: Stop and report to the orchestrator.**

---

### Task 4: The session hook and photo preparation (plumbing)

**Files:**
- Create: `web/src/state/useSession.ts`, `web/src/state/examples.ts`, `web/src/photo.ts`, `web/src/hooks/useCalm.ts`
- Test: `web/src/state/useSession.test.tsx`, `web/src/photo.test.ts`

**Interfaces:**
- Consumes: Tasks 1–3.
- Produces:
  - `photo.ts`: `PHOTO_TYPES = ["image/jpeg", "image/png", "image/webp"]`; `PHOTO_MAX_SIDE = 1024`; `PHOTO_MAX_FILE_BYTES = 25 * 1024 * 1024`; `interface PreparedPhoto extends TurnPhoto { width: number; height: number }`; `checkPhotoFile(file: { type: string; size: number }): string | null` ("Use a JPEG, PNG or WebP photo." / "That photo is too large. Try one under 25 MB."); `fitWithin(width, height, max = PHOTO_MAX_SIDE): { width: number; height: number }` (rounded; never upscales); `preparePhoto(file: Blob): Promise<PreparedPhoto>` (throws `PhotoError` with "That file couldn’t be read as a photo."); `class PhotoError extends Error`.
  - `examples.ts`: `interface Example { text: string; photo?: string }`; `EXAMPLES: Example[]` = "Is this cubby a good price?" (photo `examples/cubby.jpg`), "A wooden train set under $40", "Which kids’ table wipes clean?" (the mockup's slips).
  - `useCalm.ts`: `isCalm(): boolean` (system reduced motion, or `<html>` has class `rm` or `still`) and `useCalm(): boolean` (the same, live).
  - `useSession.ts`:

```ts
export interface Scene { conv: Conversation; stage: Stage; order: Order | null; stepsOpen: boolean } // Task 5 builds them
export interface SessionOptions {
  transport?: Transport;                              // default: liveTransport (Task 5 passes the scripted one in dev)
  prepare?: (file: Blob) => Promise<PreparedPhoto>;   // default: preparePhoto
  calm?: () => boolean;                               // default: isCalm
  initial?: Scene;
}
export interface Session {
  conv: Conversation; stage: Stage; order: Order | null; busy: boolean;
  draft: string; setDraft(text: string): void;
  photo: PreparedPhoto | null; photoError: string | null;
  attachPhoto(file: Blob): Promise<void>; removePhoto(): void;
  send(): void;                                       // the draft and attached photo as a typed turn
  sendExample(ex: Example): Promise<void>;            // fetches ex.photo (BASE_URL-relative) when set, then sends
  pressPartners(): void; pressCheckout(): void;
  retry(turnId: string): void; edit(turnId: string): void; restart(): void;
  openSheet(tab: SheetTab): void; closeSheet(): void;
  placeOrder(): void; continueChatting(): void;
}
export function useSession(opts?: SessionOptions): Session;
```

  Behaviour: a send while `busy` (or outside `start`/`chat`) does nothing; a blank draft with no photo does nothing. Turn ids are unique for the page's life (a counter that never resets, or `crypto.randomUUID()`), so a late event from before a reset can never match a new turn. Each send dispatches `send`, builds its request with `buildRequest(reduce(convRef.current, sendAction), id)` (never from stale state), runs the transport with a fresh `AbortController` and dispatches `end` when it resolves `"ended"`. The first send moves `start → chat`. `pressPartners`: `partnersAction` `"open"` opens the sheet on partners; `"run"` sends a `partners` turn carrying `lastTypedPhoto(conv)`. `pressCheckout`: likewise with `checkoutAction` and a `checkout` turn (no photo). `retry` dispatches `retry` and re-sends that turn's request. `edit` removes the failed turn and puts its text back in the draft (its photo back too, unless the code was `bad_photo` or `photo_too_large`). `placeOrder` (only with cart lines and not busy) snapshots `makeOrder(conv.cart)`, closes the sheet and moves to `nextStage(…, "placeOrder", calm())`, then `receipt` after `TAKEOVER_MS`. `continueChatting` aborts any stream, revokes every photo preview, resets the conversation, clears the draft and photo, and moves to `returning`, then `start` after `RETURN_MS` (straight to `start` when calm), clearing the order there. `restart` does the same reset but goes straight to `start`. Timers are cleared on unmount.

- [ ] **Step 1: Write the failing tests**

```ts
// photo.test.ts
test("checkPhotoFile accepts JPEG, PNG and WebP", () => {
  expect(checkPhotoFile({ type: "image/png", size: 2e6 })).toBeNull();
});
test("checkPhotoFile refuses other types and huge files", () => {
  expect(checkPhotoFile({ type: "image/heic", size: 1e6 })).toBe("Use a JPEG, PNG or WebP photo.");
  expect(checkPhotoFile({ type: "image/gif", size: 1e6 })).toBe("Use a JPEG, PNG or WebP photo.");
  expect(checkPhotoFile({ type: "image/jpeg", size: 30 * 1024 * 1024 })).toBe("That photo is too large. Try one under 25 MB.");
});
test("fitWithin keeps the aspect ratio inside 1,024 px", () => {
  expect(fitWithin(3000, 2000)).toEqual({ width: 1024, height: 683 });
  expect(fitWithin(1000, 4000)).toEqual({ width: 256, height: 1024 });
  expect(fitWithin(800, 600)).toEqual({ width: 800, height: 600 });
});

// useSession.test.tsx: renderHook(() => useSession({ transport: fake.transport, prepare: fakePrepare, calm }));
// fake = fakeTransport((req) => pickScriptedStream(req.body)) records requests and replays events synchronously;
// a "held" variant resolves only when released.
test("the first send posts one user message and no state, then moves start to chat");
  // requests[0] = { endpoint: "chat", body: { messages: [{ role: "user", content: HELMET_Q }] } }
test("the next send carries the answer, its citations and the signed state");
  // messages[1] = { role: "assistant", content: HELMET_ANSWER, citations: [3 ids] }; body.state === "scripted-helmet"
test("a photo travels with its own turn only");
test("a send while a turn is working is ignored");
test("Partners posts a pressed turn to /api/partners with the latest typed photo");
  // body.messages.at(-1) = { role: "user", content: "", kind: "partners" }; body.photo === the earlier photo's data
test("Partners opens the sheet when the latest report is still current"); // no new request; conv.sheet = { open: true, tab: "partners" }
test("Checkout posts a pressed checkout turn to /api/chat");
test("retry re-sends the failed turn's request unchanged");
test("edit removes the failed turn and puts its text back in the draft");
test("Place order snapshots the cart: clearing, then the receipt after 680 ms"); // fake timers
test("Continue chatting starts a brand-new conversation");
  // helmet, checkout, placeOrder, advance 680 ms; continueChatting -> conv equals initialConversation;
  // draft "" and photo null; stage "returning", then "start" after 700 ms with order null; the next
  // send has no state (Place order is disabled while busy, so no stream can be running here)
test("restart aborts a running stream");  // held request; restart -> its signal.aborted, conv equals initialConversation, stage "start"
test("reduced motion skips clearing and returning");
test("late events from an aborted stream are ignored");  // release the held stream after restart -> conv unchanged
```

- [ ] **Step 2: Run to verify they fail.** `cd web && npx vitest run src/photo.test.ts src/state/useSession.test.tsx`.
- [ ] **Step 3: Implement.** `preparePhoto`: `createImageBitmap(file, { imageOrientation: "from-image" })`, draw onto a canvas of `fitWithin` size over a `#FFFFFF` fill, `toBlob("image/jpeg", 0.9)`, base64 without the `data:` prefix, `preview = URL.createObjectURL(jpeg)`. `attachPhoto` runs `checkPhotoFile` first and sets `photoError` instead of throwing (a `PhotoError` from `prepare` lands in `photoError` the same way); it revokes the preview of a photo it replaces.
- [ ] **Step 4: Verify.** The same command, then `npm test`. Expected: PASS.
- [ ] **Step 5: Stop and report to the orchestrator.**

---

### Task 5: App shell, component props, dev scenes and screenshot tools (plumbing)

**Files:**
- Create: `web/src/components/Header.tsx`, `Start.tsx`, `Composer.tsx`, `Thread.tsx`, `TurnView.tsx`, `Sheet.tsx`, `Confirmation.tsx` (minimal, unstyled, accessible bodies; the visual tasks replace them), `web/src/dev/scenes.ts`, `web/scripts/shoot.sh`, `web/scripts/record_motion.py`
- Modify: `web/src/App.tsx`, `web/src/main.tsx`
- Test: `web/src/App.test.tsx`, `web/src/dev/scenes.test.ts`

**Interfaces:**
- Consumes: Tasks 1–4.
- Produces, the props every visual task keeps:

```ts
export interface StartProps { examples: Example[]; onExample: (ex: Example) => void }
export interface ComposerProps {
  draft: string; onDraft: (text: string) => void; onSend: () => void;
  photo: PreparedPhoto | null; photoError: string | null; onPhoto: (file: File) => void; onRemovePhoto: () => void;
  partnersOn: boolean; nudgePartners: boolean; showCheckout: boolean; sheetTab: SheetTab | null; // the open tab, or null
  busy: boolean; onPartners: () => void; onCheckout: () => void;
  replay: { hint: string; next: MessageKind | null } | null;  // Task 14; null until then
  inputRef: React.Ref<HTMLInputElement>;
}
export interface ThreadProps {
  turns: Turn[]; partnersOn: boolean; stepsOpen?: boolean;
  onRetry: (id: string) => void; onEdit: (id: string) => void; onRestart: () => void; onSearchPartners: () => void;
}
export interface TurnViewProps extends Omit<ThreadProps, "turns"> { turn: Turn; index: number }
export interface SheetProps {
  open: boolean; tab: SheetTab; report: SignedPartnerReport | null; cart: Cart | null; busy: boolean;
  onTab: (tab: SheetTab) => void; onClose: () => void; onPlaceOrder: () => void;
}
export interface ConfirmationProps { order: Order; leaving: boolean; onContinue: () => void }
```

- `App.tsx`: `export default function App({ transport }: { transport?: Transport })` (tests inject one); otherwise `useSession` gets the scripted transport when `import.meta.env.DEV` and `?api=scripted`, and `initial = sceneFromSearch(location.search)` in dev. It renders `<main className="stage light" data-stage={stage} data-sheet={sheet open ? tab : undefined}>`: the desk (`<div className="desk" aria-hidden="true">`), `Header`, `Start` (stage `start`), `Thread` (`chat`, `clearing`), `Composer` (`start`, `chat`, `clearing`), `Sheet` (always mounted), `Confirmation` (`receipt`, `returning`), and one visually hidden `aria-live="polite"` region (Task 15 fills it). Escape closes the sheet. After the stage returns to `start`, focus goes to the composer input.
- `dev/scenes.ts`: `type SceneName = "start" | "working" | "answer" | "partners" | "cart" | "receipt" | "error" | "many" | "extended"`; `buildScene(name: SceneName, opts?: { stepsOpen?: boolean }): Scene` (from the scripted streams through `reduce`; `working` stops after `helmetTurn`'s second `step`; `partners` = helmet then partners, sheet open; `cart` = helmet, partners, checkout, sheet on cart; `receipt` = the cart scene's order via `makeOrder(cart, new Date(2026, 11, 8, 14, 16), () => 0.37)`; `error` = helmet then `errorTurn("rate_limited")`); `sceneFromSearch(search: string): Scene | null` (`?scene=` and `&steps=open`). `main.tsx`, in dev only, adds the class `still` or `rm` to `<html>` for `?still=1` or `?rm=1`.
- `web/scripts/shoot.sh` (zsh): `shoot.sh app <scene> [extra-query]` captures `http://localhost:5173/?scene=<scene>&still=1<extra>` at `${SIZE:-1440,856}`; `MOCKUP=<path to flow-look-a-v2.html> shoot.sh mockup <state> [extra-query]` captures `file://$MOCKUP?theme=light&state=<state>&still=1<extra>` at 1440,900 (the mockup's 44 px bar included). Both use `${CHROME:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome} --headless=new --hide-scrollbars --disable-gpu --virtual-time-budget=4000` and write `web/.shots/<app|mockup>-<scene>.png`. No default `MOCKUP` path is committed.
- `web/scripts/record_motion.py`: the mockup's `../.superpowers/mockup-drafts/record.py`, same CLI plus `--size WxH` (default `1440x856`), reformatted to pass `uv run ruff check web/scripts`. Run with `uv run --with websockets python web/scripts/record_motion.py URL PREFIX t1,t2,… [--reduce] [--click SELECTOR@ms …]`.

- [ ] **Step 1: Write the failing tests** (role and text queries only, so the visual rewrites keep them green)

```ts
// App.test.tsx: render(<App transport={makeScriptedTransport({ speed: 1000 })} />).
test("a typed question shows the slip, then NACK's answer and its products");
  // type HELMET_Q in the textbox "Message NACK", press Enter -> HELMET_Q visible;
  // findByText(/Zest Rubber/) in the answer; three product titles from the fixtures visible
test("the Checkout pill appears only after a product is cited");
test("Partners opens the partner offers sheet and Escape closes it");
  // after the helmet turn: click "Partners" -> complementary "Partner offers" without aria-hidden; Escape -> aria-hidden "true" and inert
test("Checkout fills the cart; Place order shows the confirmation; Continue chatting starts fresh");
  // setReducedMotion(true); Checkout -> "Simulated total" and "$73.76"; "Place order" -> heading "Order placed",
  // text /^FLOW-/; "Continue chatting" -> heading "Flow", empty textbox, no "Checkout" button
test("an error shows a plain note with Retry");
  // "!rate_limited" -> "Flow is resting for a bit; try again in a minute." and button "Retry"

// scenes.test.ts
test("each scene builds its screen"); // answer: 1 done turn, 3 cards; working: status working, 2 steps;
  // cart: sheet { open: true, tab: "cart" }, cart.subtotal 73.76; receipt: stage "receipt", order.number /^FLOW-/
test("sceneFromSearch reads scene and steps=open, and ignores unknown names");
```

- [ ] **Step 2: Run to verify they fail.** `cd web && npx vitest run src/App.test.tsx src/dev`.
- [ ] **Step 3: Implement** `App.tsx`, the seven components with the props above and minimal semantic bodies (the closed sheet carries `inert` and `aria-hidden="true"`; the composer input has `aria-label="Message NACK"`, placeholder "Ask about any product…" and `maxLength={2000}`), `scenes.ts`, `main.tsx`'s dev classes, `shoot.sh` (executable) and `record_motion.py`.
- [ ] **Step 4: Verify.** `npm test && npm run build`; `uv run ruff check web/scripts && uv run ruff format --check web/scripts`; start `npm run dev` in the background and run `web/scripts/shoot.sh app answer`: expected, `web/.shots/app-answer.png` exists (unstyled is fine here). Stop the dev server.
- [ ] **Step 5: Stop and report to the orchestrator.**

---

### Task 6: Paper foundation: tokens, fonts, textures, deckle, desk and header (visual)

**Files:**
- Create: `web/scripts/make-textures.mjs`; generated `web/src/styles/paper/fibers-page.svg`, `fibers-sheet.svg`, `grain.svg`, `mottle.svg`, `ink-mask.svg`; `web/src/styles/base.css`, `tokens.css`, `fonts.css`, `paper.css`, `motion.css`; `web/src/paper/deckle.ts`, `web/src/paper/Paper.tsx`
- Modify: `web/package.json` (`@fontsource/shippori-mincho`, `@fontsource/zen-kaku-gothic-new`, `@fontsource/noto-serif`, `@fontsource/noto-sans`), `web/src/main.tsx` (CSS imports), `web/index.html`, `web/src/components/Header.tsx`, `web/src/App.tsx` (classes only)
- Test: `web/src/paper/deckle.test.ts`, `web/src/components/Header.test.tsx`

**Interfaces (Produces):** `deckle(seed: number, amp = DECKLE_SMALL, n = 64): string` with `DECKLE_SMALL = 1.7`, `DECKLE_LARGE = 2.6`; `Paper` (`{ as?: "div" | "form" | "aside" | "article" | "section" | "button"; seed: number; large?: boolean } & HTML attributes`) renders the element with class `papered` and a memoized `--deckle` style; CSS custom properties on `.stage` (`--paper`, `--sheet`, `--ink`, `--ink2`, `--ink3`, `--line`, `--accent`, `--accent-2`, `--mount`, `--sh`, `--sh-1`, `--sh-2`, `--btn`, `--btn-ink`, `--serif`, `--sans`, `--mono`, `--soak`, `--lift`, `--press`, `--col`, `--sheet-w`, `--shift`, `--fib`, `--fib-s`, `--grain`, `--mottle`, `--ink-mask`); every keyframe of the look spec, defined once in `motion.css`: `soak`, `ink-in`, `bleed`, `leave`, `fade-ink`, `sink`, `land`, `seal-press`, `seal-bloom`, `dip`, `lift-away`, `settle`, `rise`.

- [ ] **Step 1: Write the failing tests**

```ts
test("deckle has 65 points per side and is stable for a seed", () => {
  const d = deckle(17);
  expect(d.startsWith("polygon(")).toBe(true);
  expect(d.slice(8, -1).split(",").length).toBe(4 * 65);
  expect(deckle(17)).toBe(d);
  expect(deckle(54)).not.toBe(d);
});
test("jitter never exceeds the amplitude"); // every px value in deckle(9, 2.6) is <= 2.6
test("the header shows the wordmark and tagline, and the wordmark is not a link");
```

- [ ] **Step 2: Run to verify they fail.** `cd web && npx vitest run src/paper src/components/Header.test.tsx`.
- [ ] **Step 3: Textures.** `make-textures.mjs` ports `rng`, `tile`, `fibers`, `noise`, the mottle SVG and the ink mask from the mockup source (lines 508–533) verbatim, with the light parameters of lines 535–539 (page: 620 px, 320 strokes, seed 5, `op .42`, colors `#d8d2c3 #cfc8b6 #e3ded2 #b8af9a #9b927c`; sheet: 520 px, 150 strokes, seed 9, `op .45`, `maxLen 100`, `sw .5`, colors `#ffffff #ffffff #d3ccba #b3aa94`; grain `noise(.8, 3, .55)`), and writes raw SVG files (not data URLs). `node web/scripts/make-textures.mjs --check` exits 1 if any committed file differs.
- [ ] **Step 4: Fonts.** `fonts.css` imports `@fontsource/shippori-mincho/latin-{400,500,600,700}.css` and `@fontsource/zen-kaku-gothic-new/latin-{400,500,700}.css`, plus two `@font-face` rules, "Latin Ellipsis Serif" and "Latin Ellipsis Sans", `unicode-range: U+2026`, whose `src` is the Noto Serif and Noto Sans `latin-400-normal.woff2` from their packages. If Vite does not resolve the bare package path inside `url()`, register both faces instead with `new FontFace(name, \`url(${file})\`, { unicodeRange: "U+2026" })` from `?url` imports in `main.tsx` before the first render. `--serif: "Latin Ellipsis Serif", "Shippori Mincho", "Hiragino Mincho ProN", "Yu Mincho", serif`; `--sans: "Latin Ellipsis Sans", "Zen Kaku Gothic New", "Hiragino Sans", sans-serif`; `--mono: ui-monospace, "SF Mono", Menlo, Consolas, monospace`.
- [ ] **Step 5: Tokens, paper, motion, base.** Port from the mockup source: the `#stage` and `#stage.light` variables (lines 47–57; `--sh-1` and `--sh-2` are on 57) onto `.stage` / `.stage.light`, with the textures as `url("./paper/….svg")`; the media rule at 1,180 px (`--shift: 0px`, line 298); `.desk` and its two layers (62–67, light only); `.papered` and its `::before` (69–72); the reset (15–22, without `#bar`; never lines 12–13's `local()` faces); every keyframe listed above (lines 94–115 and 245–295); the reduced-motion, `.rm` and `.still` rules (307–312), scoped to `.stage`. `Paper` sets `--deckle` from `deckle(seed, large ? DECKLE_LARGE : DECKLE_SMALL)`. Header: `<header className="top">` with `<p className="wordmark">Flow</p>` and the tagline (mockup CSS 74–77, markup 343–346), at opacity 0 while `data-stage` is `start` or `clearing`, hidden on `receipt`/`returning`. `index.html`: `<title>Flow</title>`, description "Flow, a store where you don’t lift a finger. Ask NACK, its assistant, about anything it sells.", `theme-color` `#FCFBF8`, and a favicon: an inline SVG of a verdigris (`#2F6A5B`) rounded square with a serif "F" in `#F4F2EB`.
- [ ] **Step 6: Verify.** Tests pass; `npm run build`, then `grep -il "U+2026" dist/assets/*.css` finds the faces (`dist/assets/*.js` instead if Step 4 fell back to `FontFace` in `main.tsx`) and `ls dist/assets/*.woff2` includes the two Noto files; `node web/scripts/make-textures.mjs --check` exits 0. Screenshot: `web/scripts/shoot.sh app answer` and `MOCKUP=../.superpowers/mockup-drafts/flow-look-a-v2.html web/scripts/shoot.sh mockup answer`; compare the desk's tone, fibers, mottle and grain and the header type (the thread is still unstyled). Zoom on a text with "…" (the working scene's line) to confirm the dots sit on the baseline.
- [ ] **Step 7: Stop and report to the orchestrator** (with both screenshot paths and the differences seen).

---

### Task 7: Start page and composer (visual)

**Files:**
- Modify: `web/src/components/Start.tsx`, `web/src/components/Composer.tsx`
- Create: `web/src/components/Icons.tsx`, `web/src/styles/start.css`, `web/src/styles/composer.css`
- Test: `web/src/components/Start.test.tsx`, `web/src/components/Composer.test.tsx`

**Interfaces:** Consumes `StartProps`, `ComposerProps` (Task 5), `Paper` (Task 6). Produces `Icons.tsx`: `CameraIcon`, `CloseIcon`, `PartnersIcon`, `CheckoutIcon` (the first two from the mockup's inline SVGs, lines 416 and 428; the last two are Task 15's narrow-layout pill icons: a small storefront awning and a paper bag, 1.6 px strokes in the same style).

- [ ] **Step 1: Write the failing tests**

```ts
test("the start page shows the wordmark, tagline, hint and three example slips");
  // heading "Flow"; "A store where you don’t lift a finger"; "Ask NACK about anything we sell. A photo works too."
test("clicking an example slip calls onExample with it");
test("the photo example shows its thumbnail");      // img inside the first slip, src ends "examples/cubby.jpg"
test("Enter submits the draft");                     // onSend called once
test("busy blocks sending and marks the pills aria-disabled");
test("Partners shows its on state");                 // partnersOn -> data-on, accessible description "Partners are on"
test("Checkout is absent until showCheckout");
test("the photo chip shows the preview and a Remove photo button");
test("a counter appears from 1,800 characters");     // draft of 1,950 chars -> "1,950 / 2,000"
test("a photo error shows in plain words");
```

- [ ] **Step 2: Run to verify they fail.** `cd web && npx vitest run src/components/Start.test.tsx src/components/Composer.test.tsx`.
- [ ] **Step 3: Start page.** Port markup and CSS from the mockup (markup 348–357; CSS 195–203) with the start ink-in (CSS 288–295: wordmark soak 1 s at 50 ms, tagline soak 1 s at 180 ms, hint soak 0.8 s at 320 ms, slips `settle` 0.9 s at 420/500/580 ms, composer `rise` 0.8 s at 300 ms), playing whenever `Start` mounts (first load included). Slips are `Paper as="button"` with the mockup's rotations. The photo slip shows a 30 px thumbnail in a 3 px `--mount` frame rotated -2.5° before its text; until Task 10's photo exists, an image that fails to load is hidden.
- [ ] **Step 4: Composer.** Port markup and CSS (markup 414–424; CSS 139–154) as a `Paper as="form"` (Enter submits). The camera button opens a hidden `<input type="file" accept="image/jpeg,image/png,image/webp">`. With a photo: a chip between the camera and the input, a 40 px thumbnail in a 3 px mount with a small round Remove photo button, entering with `settle`. `photoError`: one line in `--ink2`, 12.5 px sans, just above the composer's left edge, entering with `soak`. Counter: from 1,800 characters, "n / 2,000" in `--ink3` 12 px at the input's right. Partners: the mockup's outline pill; on: accent outline, accent text and a 6 px accent dot before the label (CSS 153–154) plus `aria-describedby` pointing at a visually hidden "Partners are on" outside the button (a description, so the accessible name stays "Partners"); title "Search partner merchants live. Your photo, if any, goes to Shopify’s catalog search."; nudge (cuttable secondary animation): an accent ring that swells to `0 0 0 6px var(--accent-2)` and back, 1.2 s soak, twice, when `nudgePartners` turns true. Checkout: the dark pill, entering with `soak` 0.6 s; when `sheetTab === "cart"`, the ring of CSS 152. Busy: pills `aria-disabled="true"` at opacity .5 and Enter does nothing. `replay` set: the input is read-only and shows `replay.hint`; the pill matching `replay.next` gets the Checkout ring style, the other pill and typed sending are disabled unless `next` matches.
- [ ] **Step 5: Verify.** Tests pass. Screenshot `app start` vs `mockup start`. In the browser (`?api=scripted`), attach a transparent PNG and a 4,000 px JPEG: the chip shows the photo on white, and the request's photo (DevTools network) is a JPEG at most 1,024 px.
- [ ] **Step 6: Stop and report to the orchestrator.**

---

### Task 8: The turn while NACK works: slip, stamp, working line and steps (visual)

**Files:**
- Modify: `web/src/components/Thread.tsx`, `web/src/components/TurnView.tsx`
- Create: `web/src/components/ShopperSlip.tsx`, `PressedStamp.tsx`, `WorkingLine.tsx`, `Steps.tsx`, `web/src/styles/thread.css`
- Test: `web/src/components/TurnView.test.tsx`, `web/src/components/Steps.test.tsx`

**Interfaces:** Consumes `ThreadProps`, `TurnViewProps`, `Turn`, `useCalm`, `workingLabel`, `stepLabel`, `stepsCount`, `formatArgs`. Produces `WorkingLine({ turn }: { turn: Turn })` and `Steps({ steps, initiallyOpen }: { steps: Step[]; initiallyOpen?: boolean })`.

- [ ] **Step 1: Write the failing tests**

```ts
test("a working turn shows the latest step label with an ellipsis in a status region");
  // role "status" has text 'Searching the store for "skateboard helmet"…'
test("before any step, the working line says what NACK is doing for the turn's kind");
  // text: "Reading your question…"; text + photo: "Looking at your photo…";
  // partners: "Searching partner merchants…"; checkout: "Looking over your conversation…"
test("with reduced motion the working line swaps text without the swap class");
test("a finished turn folds its steps into 'N steps' and opens them on click");
  // button "2 steps" aria-expanded false -> true; items show the label, 'search(text: "skateboard helmet", …)' and "→ 6 products found"
test("a step without a tool shows its label only");
test("pressed turns show a stamp named for the button"); // accessible name "You pressed Partners"
test("the slip shows the shopper's text and photo");
```

- [ ] **Step 2: Run to verify they fail.** `cd web && npx vitest run src/components/TurnView.test.tsx src/components/Steps.test.tsx`.
- [ ] **Step 3: Implement**, porting from the mockup:
  - Thread: `.scroller` and `.thread` (CSS 79–82); turns 56 px apart. When a turn is added, scroll its slip to the top of the scroller (`scrollIntoView({ block: "start", behavior: calm ? "auto" : "smooth" })`).
  - ShopperSlip: "You" label and the papered `.q-body` with photo and text (CSS 83–87; markup 362–368), entering with `settle` 0.9 s soak.
  - PressedStamp: right-aligned under a "You" label: the button's name in 12.5 px sans 500, accent ink, a 1.5 px accent border with 6 px radius, padding 6 px 12px, rotated -2°, masked with `var(--ink-mask)` like the seal, pressed in with `seal-press` (0.5 s press). Accessible name "You pressed Partners" / "You pressed Checkout".
  - WorkingLine: the `.ticker` with its three-ring ink drop (`bleed` 2.6 s soak, infinite, rings 1.3 s apart) and `ink-in` on each label change (1.1 s soak; remount the text element keyed by label; no `swap` class when calm), CSS 89–97, markup 370–373. Label: `workingLabel` of the last step's label, or the kind's opening line from the test above. `role="status"`, `aria-live="polite"`.
  - Steps: `.steps` (CSS 99–115; markup 375–383): the toggle "N steps" with the accent chevron (rotates 90°, 0.45 s soak); the body's grid rows go 0fr → 1fr (0.6 s soak); each item's label (`stepLabel`), then, when it had a tool, two lines in `--mono` 11.5 px/1.5 `--ink3`: `formatArgs(tool, args)` and `→ summary`. Items soak in (0.9 s soak) staggered 80 ms by `--i` (`animation-delay: calc(var(--i) * 80ms)`), not `nth-child`. While a turn works, the working line shows and the steps don't; once done, the steps replace it (nothing when there are none).
- [ ] **Step 4: Verify.** Tests pass. Screenshots: `app working` vs `mockup working`; `app answer "&steps=open"` vs `mockup answer "&steps=open"`.
- [ ] **Step 5: Stop and report to the orchestrator.**

---

### Task 9: The answer: Markdown, paper tags, the partner suggestion and error notes (visual)

**Files:**
- Create: `web/src/components/Answer.tsx`, `ProductTag.tsx`, `ProductPhoto.tsx`, `SuggestNote.tsx`, `ErrorNote.tsx`, `web/src/styles/answer.css`
- Modify: `web/src/components/TurnView.tsx`
- Test: `web/src/components/Answer.test.tsx`, `ProductTag.test.tsx`, `TurnNotes.test.tsx`

**Interfaces:** Consumes `Turn`, `ProductCard`, `errorCopy`, the `format.ts` helpers. Produces `ProductPhoto({ url, alt, className }: { url?: string | null; alt: string; className?: string })` (reused by both sheets; the confirmation has no photos) and `ProductTag({ card, index }: { card: ProductCard; index: number })`.

- [ ] **Step 1: Write the failing tests**

```ts
test("the answer renders Markdown but never a link, an image or raw HTML", () => {
  render(<Answer text={'**$33.81** see [here](https://www.amazon.com/dp/B01MYTOKV8) <img src=x onerror=alert(1)>'} />);
  expect(screen.getByText("$33.81").tagName).toBe("STRONG");
  expect(document.querySelector("a")).toBeNull();
  expect(document.querySelector("img")).toBeNull();
  expect(screen.getByText(/here/)).toBeTruthy();
});
test("a tag shows the price with its listing year and the model-judged color"); // "$33.81", "2020 listing", "Green, judged by a model from the photo"
test("an extended-range tag says 2023 range");
test("a partner tag shows 'today' and its merchant");          // "today", "from Ramp Life"
test("a tag with no price says so");                           // "No listed price"
test("a price range shows both ends");                         // "$29.44–$49.99"
test("a photo that fails to load becomes the paper placeholder"); // fireEvent.error(img) -> role img "Photo unavailable"
test("at most six tags show, with a '+N more' button that reveals the rest"); // manyCardsTurn: 6 tags, "+2 more" -> 8
test("the suggestion note offers Search partners and calls back, and is gone once partners are on");
test("an error note shows the copy and its action");           // rate_limited -> Retry; bad_state -> Start over; too_long -> Edit message
```

- [ ] **Step 2: Run to verify they fail.** `cd web && npx vitest run src/components/Answer.test.tsx src/components/ProductTag.test.tsx src/components/TurnNotes.test.tsx`.
- [ ] **Step 3: Implement**, porting from the mockup:
  - Answer: the "NACK" label and the prose (CSS 117–121; markup 385–388): `react-markdown` with `remark-gfm`, `skipHtml`, and components `a` → `<span className="md-link">{children}</span>`, `img` → nothing. Paragraphs 21 px/1.75 serif, max 650 px; lists at the same size, 1.2 em indent, bullets as the steps' 7 px verdigris drops; tables in 14 px sans with `--line` rules. The answer soaks in once (1.2 s soak) when it mounts.
  - ProductTag: `.tag` (CSS 123–137; markup 390–410) as `Paper as="article"` (not focusable): the 128 px photo box (photo `mix-blend-mode: multiply`), the title clamped to two lines, the price row (`priceText` + `priceYear`, or "No listed price" in the `.year` style), then up to two note lines: `rangeLabel` in the accent; swatch(es) from `COLOR_SWATCH` with `colorNote`; for a partner, "from {merchant}" plus ", {n} offers" when `offer_count > 1`, and an "Inferred" chip (the mockup's `.inferred`) when `inferred_fields` is non-empty. Resting transforms cycle by `index % 3`: `rotate(-.6deg)`, `rotate(.4deg) translateY(3px)`, `rotate(-.2deg)`, set as `--rest`; hover lifts as CSS 126 (0.7 s soak). Landing (cuttable secondary animation): each tag animates from `translateY(16px) rotate(2.2deg)`, opacity 0, to `var(--rest)`, 0.9 s soak, starting 350 ms after the answer, 80 ms apart. `visibleCards` limits the grid to six; the "+N more" text button under it reveals the rest, which soak in.
  - ProductPhoto: `<img loading="lazy" decoding="async" referrerPolicy="no-referrer">`; a missing URL or an `error` event shows `<div className="photo-missing" role="img" aria-label="Photo unavailable">`: a washi block (`--sheet` with the sheet fibers) holding a small line-drawn frame icon in `--ink3`.
  - SuggestNote: a small `Paper` note under the tags, rotated .3°: the reason (or "Partner merchants may carry this today." when empty), then an inline text button "Search partners" calling `onSearchPartners`. Not shown when partners are on.
  - ErrorNote: a `Paper` note with `role="alert"`: `errorCopy(...).text`, and a button styled as the mockup's `.continue` (CSS 230–232) labelled "Retry", "Edit message" or "Start over" (`onRetry`, `onEdit`, `onRestart`), none for a null action.
- [ ] **Step 4: Verify.** Tests pass. Screenshots: `app answer` vs `mockup answer` (tags, prose, rhythm); `app error` and `app many` reviewed on their own. **M1 demo:** `make web-dev`, open `http://localhost:5173/?api=scripted`, click the first example, then type a question: steps tick, fold, the answer and tags land. If the backend's Section 7 additions are running (`make api`), repeat without `?api=scripted`.
- [ ] **Step 5: Stop and report to the orchestrator.**

---

### Task 10: The example photos (plumbing; the prompts are written by an Opus subagent)

**Files:**
- Create: `web/scripts/example_photos.json`, `web/scripts/example_photos.py`, `web/public/examples/cubby.jpg`, `helmet.jpg`, `dinosaurs.jpg`
- Append to: `../notes/media-spend.jsonl` (outside the repo, private; created if missing; shared with the ad's spending)

**Interfaces:** Produces the three photos at `web/public/examples/` (Task 4's `EXAMPLES` and Task 14's recorder read `examples/cubby.jpg`). `example_photos.json`: a list of `{ "id", "file", "use", "prompt" }`.

- [ ] **Step 1: Check OpenAI's current documentation before any call.** Read the pricing page (`https://platform.openai.com/docs/pricing`) and the image generation guide: the current image model ID (the ad notes name `gpt-image-2.5-sunburst` as of 2026-12-08), `images.generate`'s parameters (size, quality, output format, the base64 field) and the price per image at landscape size and the chosen quality. Note the URLs, the date and the price for the report.
- [ ] **Step 2: Prompts (orchestrator dispatches an Opus subagent at xhigh effort).** It writes `example_photos.json` with three entries: `cubby` (the start page's photo slip, "Is this cubby a good price?": a birch-wood toy storage cabinet with colored scoop-front plastic bins against a playroom wall, a few toys in the bins); `helmet` (a matte green kids' skateboard helmet with a few scuffs on a wooden hallway bench by the door, straps hanging); `dinosaurs` (four plastic toy dinosaurs on a living-room rug, from above at a slight angle). Every prompt asks for a shopper's own phone photo: natural window light, slightly off-center framing, an everyday background with mild clutter, not studio, no dramatic depth of field, photoreal, 3:2 landscape; no text, logos, brand marks or packaging; no people, faces or hands; nothing orange-and-navy, no boxes or smile arrows.
- [ ] **Step 3: Write `example_photos.py`.** CLI: `--price-per-image USD` (required), `--spend-file PATH` (required), `--cap 50`, `--budget 3` (this task's share of the cap), `--model` (Step 1's ID), `--size 1536x1024`, `--quality medium`, `--only ID`, `--dry-run`. It reads the key from `OPENAI_API_KEY` in the environment only (exits with a message when absent; never prints it). Before each call it sums `usd` over every line of the spend file and over this script's own lines (`"who": "web/example-photos"`), and refuses when the next call would pass `--cap` or `--budget`. It calls `OpenAI().images.generate(model, prompt, size, quality, n=1)`, decodes the base64 image, and with Pillow applies `ImageOps.exif_transpose`, converts to RGB, downsizes to a 1,024 px long edge (LANCZOS) and saves `web/public/examples/<file>` as JPEG quality 85 without metadata. It then appends one JSON line: `time` (UTC ISO), `who`, `model`, `size`, `quality`, `id`, `usd` (the price per image), `usage` (the response's usage when present) and `output`. `--dry-run` prints the plan and the estimated total and makes no call. Check with `uv run ruff check web/scripts && uv run ruff format --check web/scripts`.
- [ ] **Step 4: Dry run.** `uv run python web/scripts/example_photos.py --dry-run --price-per-image <P> --spend-file ../notes/media-spend.jsonl`. Expected: three planned calls and their estimated total, well under $3.
- [ ] **Step 5: Generate.** From `ask-nack-shop/`, in one command so the key stays in that command's environment: `set -a; . ../media.env; set +a; uv run python web/scripts/example_photos.py --price-per-image <P> --spend-file ../notes/media-spend.jsonl`. Never echo, print or copy the key or the file.
- [ ] **Step 6: Review.** Open each photo with the Read tool. Regenerate a photo at most once (`--only <id>`, logged like any call) if it reads as a stock or studio shot, shows text or a logo, or doesn't match its slip.
- [ ] **Step 7: Stop and report to the orchestrator:** the three photos, the price source (URL and date), every call's cost, this task's total and the spend file's total.

---

## M2: Partners

### Task 11: The sheet slot and Partner offers (visual)

**Files:**
- Modify: `web/src/components/Sheet.tsx`, `web/src/App.tsx` (the thread and composer shift)
- Create: `web/src/components/PartnerOffers.tsx`, `web/src/styles/sheet.css`
- Test: `web/src/components/Sheet.test.tsx`, `web/src/components/PartnerOffers.test.tsx`

**Interfaces:** Consumes `SheetProps`, `SignedPartnerReport`, `ProductPhoto`, `CloseIcon` (Task 7), `formatMoney`, `conditionLabel`, `safeHref`. Produces `PartnerOffers({ report }: { report: SignedPartnerReport })` and the slot's tab and focus behaviour Task 12 reuses.

- [ ] **Step 1: Write the failing tests**

```ts
test("the sheet is inert and hidden while closed, and open with focus on its heading when opened");
test("focus stays in the composer when the shopper is typing as the sheet opens");
test("closing returns focus to where it was before the sheet opened");
test("with both a report and a cart, tabs switch panels and arrow keys move between tabs");
  // tablist with tabs "Partner offers" and "Cart"; aria-selected follows; ArrowRight moves focus and selection
test("partner offers show what NACK searched for, each product with its offers, prices 'today' and Inferred labels");
  // lede = query_understood; group "Triple Eight Sweatsaver …, All Black, Small": "2 merchants";
  // offer "Skate Supply Co" "$42.00" "today" "New"; "Second Lap Sports" "$24.50" "Used"
test("an offer links to its merchant in a new tab");  // href, target _blank, rel "noopener noreferrer", name "Skate Supply Co, opens in a new tab"
test("an unsafe offer URL is never a link");          // url "javascript:alert(1)" -> merchant as plain text, no <a>
```

- [ ] **Step 2: Run to verify they fail.** `cd web && npx vitest run src/components/Sheet.test.tsx src/components/PartnerOffers.test.tsx`.
- [ ] **Step 3: The slot.** One `Paper as="aside" large` with class `sheet`, always mounted; open → `data-open`, closed → `inert` and `aria-hidden="true"`. Drift as the mockup (CSS 156–159): from `translateX(calc(100% + 60px)) rotate(5deg)`, pivoting at its top right, 1.05 s soak, `visibility` switched after the exit. While open, `.stage[data-sheet] .thread` and `.composer` translate by `var(--shift)` (0.8 s soak; the shift rule in CSS 266–268); below 1,180 px `--shift` is 0 and the sheet overlays. Inner layout, head, lede and close button as CSS 160–166 (close: `CloseIcon`, label "Close partner offers" or "Close the cart"). With both a report and a cart: a `tablist` above the panels, two `tab`s "Partner offers" and "Cart" (ARIA tabs: arrow keys, Home/End), and the incoming panel soaks in (0.5 s soak). Focus: when `open` becomes true, focus the visible panel's `h2` (`tabIndex={-1}`) unless the active element is a text input holding a draft; remember the element focused before; on close, return focus there if it is still in the document, else to the composer input.
- [ ] **Step 4: Partner offers.** Port markup 441–465 and CSS 179–193: head "Partner offers" with the chip "Live today"; the lede is `report.query_understood`; one `.offer-group` per record: the 56 px photo (`ProductPhoto`), the title, a summary ("2 merchants" / "1 merchant", plus ", new" when every offer is new); a range bar when a group has two or more offers in one currency (dots at `(price − min) / (max − min)`, ends `formatMoney(min)` and `formatMoney(max)`); the offers: merchant (a link per `safeHref`, new tab, `rel="noopener noreferrer"`, a small external-link glyph, accessible name "{merchant}, opens in a new tab"; plain text when unsafe), price `formatMoney(price, currency)` with "today" in the `.year` style, and a meta line with `conditionLabel` and an "Inferred: {fields}" chip. Foot: "Found through Shopify’s catalog. Prices are today’s; nothing is bought here." **Cuttable extras** (design 5.10, second cut): the range bar, condition labels and Inferred chips; cut, each offer is merchant link, price and "today".
- [ ] **Step 5: Verify.** Tests pass. Screenshot `app partners` vs `mockup partners`. Motion: `uv run --with websockets python web/scripts/record_motion.py "http://localhost:5173/?scene=answer&api=scripted" web/.shots/rec/partners 0,500,700,900,1200,1700 --click ".pill-partners@100"`: the scripted report lands at about 600 ms (Task 2 pins `partnersTurn`'s times), then the sheet drifts in and settles by about 1,700 ms while the thread slides left. **M2 demo:** helmet question, then Partners: stamp, one step, the sheet, then the follow-up and its partner tags.
- [ ] **Step 6: Stop and report to the orchestrator.**

---

## M3: Checkout

### Task 12: The cart sheet and Checkout (visual)

**Files:**
- Create: `web/src/components/CartView.tsx`, `web/src/styles/cart.css`
- Modify: `web/src/components/Sheet.tsx` (the cart panel)
- Test: `web/src/components/CartView.test.tsx`

**Interfaces:** Consumes `Cart`, `CartLine`, `ProductPhoto`, `formatMoney`, `linePrice`, `lineSource`, `totalNote`. Produces `CartView({ cart, busy, onPlaceOrder }: { cart: Cart; busy: boolean; onPlaceOrder: () => void })`.

- [ ] **Step 1: Write the failing tests**

```ts
test("the cart lists each line with its label, quantity and unit price, and the simulated total");
  // checkoutTurn's last cart: "$33.81", "2020 listing", "$39.95", "partner, today, from Ramp Life",
  // "Simulated total", "$73.76", and totalNote's mixed-prices sentence
test("a quantity change shows '2 × $33.81' and the new total");   // cartChangeTurn: "$107.57"
test("the total is the cart's subtotal as given, never a sum the UI makes"); // subtotal 1 with other lines -> "$1.00"
test("an empty cart says so and Place order is disabled");        // "Your cart is empty. Ask NACK to add something."
test("Place order is disabled while NACK is working");
test("Place order calls back");
```

- [ ] **Step 2: Run to verify they fail.** `cd web && npx vitest run src/components/CartView.test.tsx`.
- [ ] **Step 3: Implement.** Port markup 425–440 and CSS 166–178: head "Your cart" with the close button; the lede "NACK filled this from your conversation. Ask NACK to add or remove anything."; one `.line` per cart line (56 px photo on its mount, the title clamped to two lines, `lineSource` in `.line-src`, with the `partner` class for partner lines, `linePrice` in `.line-price`); the total row "Simulated total" with `formatMoney(cart.subtotal)` in `.total-num`; `totalNote(cart)` in `.total-note`; the `.place` button "Place order", disabled (with `aria-disabled` and title "NACK is still working") while busy or empty. Changes animate: lines keyed by `product_id`; a new line soaks in (0.7 s soak); a line whose quantity or price changed replays `ink-in` on its price (1.1 s soak); the total replays `ink-in` when the subtotal changes; a removed line stays 400 ms playing `fade-ink` (0.4 s lift) before it leaves (cuttable secondary animation). Track the previous cart in a ref.
- [ ] **Step 4: Verify.** Tests pass. Screenshot `app cart` vs `mockup cart`. In the browser (`?api=scripted`): helmet, Partners, Checkout (the sheet switches to the Cart tab, tabs appear), then "Make it two of the Zest one" (the quantity and the total ink in).
- [ ] **Step 5: Stop and report to the orchestrator.**

---

### Task 13: The take-over, the confirmation and its seal, and the return (visual)

**Files:**
- Modify: `web/src/components/Confirmation.tsx`, `web/src/App.tsx` (only if a stage hook is missing)
- Create: `web/src/styles/takeover.css`, `web/src/styles/confirmation.css`
- Test: `web/src/components/Confirmation.test.tsx`

**Interfaces:** Consumes `ConfirmationProps`, `Order`, `formatOrderDate`, `formatMoney`, `linePrice`, `lineSource`, the stage values (`clearing`, `receipt`, `returning`) on `data-stage`.

- [ ] **Step 1: Write the failing tests**

```ts
test("the confirmation shows the order number, date, every line with its label, the simulated total and the no-payment note");
  // makeOrder(checkout cart, new Date(2026, 11, 8, 14, 16), () => 0) -> "FLOW-222222", "December 8, 2026, 2:16 PM",
  // both titles, "partner, today, from Ramp Life", "Simulated total", "$73.76",
  // "No payment taken. Nothing was sent to any merchant."
test("its heading takes focus when it appears");
test("the seal is labelled for screen readers");     // role img "Flow seal, simulated"
test("Continue chatting calls back, and is disabled while the sheet leaves");
```

- [ ] **Step 2: Run to verify they fail.** `cd web && npx vitest run src/components/Confirmation.test.tsx`.
- [ ] **Step 3: The take-over.** Port CSS 271–281 onto `.stage[data-stage="clearing"]`, exactly as the look spec's take-over table: tags `leave` 0.42 s lift at 0, 50 and 100 ms (`nth-child` 1–3 within each turn's grid; later tags at 100 ms); the answer `fade-ink` 0.45 s lift at 100 ms; the steps line `fade-ink` 0.4 s lift at 160 ms; slips and stamps `leave` 0.45 s lift at 200 ms; the composer `sink` 0.5 s lift at 50 ms; the header to opacity 0 over 0.4 s; the thread keeps its shift while the sheet drifts out (1.05 s soak): `placeOrder` closes the sheet, so `data-sheet` is gone, but Place order lives only in the open sheet, so key the shift on `.stage[data-stage="clearing"]` too (the mockup's `data-shifted`, line 268); nothing under the stage takes pointer events (line 269).
- [ ] **Step 4: The confirmation.** Port markup 467–488 and CSS 205–255: `.receipt` centering `.rc-wrap` › `Paper large` `.rc` (440 px, rotated -0.3°) › `.rc-in` with the seven blocks: "Flow"; `h2` "Order placed" (`tabIndex={-1}`, focused on mount); "A simulated order"; a `dl` with Order (`order.number`) and Date (`formatOrderDate(order.placedAt)`); a `ul` of lines (title clamped to two lines, `linePrice`, a `small` with `lineSource`, accent for partner lines); "Simulated total" with `formatMoney(order.subtotal)`; "No payment taken. Nothing was sent to any merchant." The seal: a 76 px verdigris square at the top right, "Flow" / "simulated" knocked out in `--sheet`, masked with `var(--ink-mask)`, multiply-blended, `role="img"` labelled "Flow seal, simulated"; its bloom ring beside it. **Continue chatting** (`.continue`) below the sheet. The landing, as the look spec's confirmation table: `land` 1.15 s soak at 50 ms; each block `soak` 0.7 s from 400 ms, 60 ms apart; `seal-press` 0.5 s press at 1.15 s; `dip` on `.rc-wrap` 0.45 s soak at 1.28 s; `seal-bloom` 0.9 s soak at 1.3 s, `forwards` only; Continue `soak` 0.6 s at 1.6 s.
- [ ] **Step 5: The return.** `leaving` sets `data-leaving` on `.receipt`: `.rc-wrap` plays `lift-away` (0.7 s lift) and Continue `fade-ink` (0.3 s lift), disabled. Phase 2 is Task 7's start ink-in, which plays when `Start` mounts; the App focuses the composer input on reaching `start`.
- [ ] **Step 6: Verify.** Tests pass. Screenshot `app receipt` vs `mockup receipt`. Motion, compared frame by frame with `../.superpowers/mockup-drafts/shots/v2/rec/`: `record_motion.py "http://localhost:5173/?scene=cart&api=scripted" web/.shots/rec/order 60,180,300,420,560,720,860,1000,1250,1550,1900,2600 --click ".place@0"` against `order-*.png`; for the return, click `.continue` at 3000 ms and capture 3100–4750 ms against `return-*.png`; with `--reduce`, the confirmation and then the start screen are complete at 150 ms after each click (`rm-order-00150.png`, `rm-return-00150.png`). **M3 demo:** helmet, Partners, Checkout, "Make it two", Place order, Continue chatting: a fresh start page, partners off, an empty cart.
- [ ] **Step 7: Stop and report to the orchestrator.**

---

## M4: Replays

### Task 14: Replays: the replay mode, the Demo menu and the recorder (plumbing)

**Files:**
- Create: `web/src/demo/index.ts`, `web/src/demo/recordings.json` (`{ "recorded_on": null, "recordings": [] }`), `web/src/demo/replay.ts`, `web/src/components/DemoMenu.tsx`, `web/src/styles/demo.css`, `web/scripts/record_demos.py`
- Modify: `web/src/state/useSession.ts`, `web/src/App.tsx`
- Test: `web/src/demo/demo.test.ts`, `web/src/demo/replay.test.tsx`, `web/src/components/DemoMenu.test.tsx`

**Interfaces:**
- Consumes: `Recording`, `RecordedRequest`, `RecordingsFile`, `SCRIPTED_TOUR` (Task 2), `playEvents` (Task 1), `useSession` (Task 4), `ComposerProps.replay` (Task 5), `Paper` (Task 6).
- Produces:
  - `demo/index.ts`: `RECORDED_ON: string | null`; `RECORDINGS: Recording[]` (the file's recordings, plus `SCRIPTED_TOUR` when `import.meta.env.DEV`, so production lists real recordings only); `duration(rec: Recording): number` (seconds: the sum of each request's last `t`, over 1,000); `formatDuration(seconds: number): string` (`m:ss`, e.g. 72 → "1:12").
  - `demo/replay.ts`: `interface ReplayCursor { recording: Recording; next: number }`; `nextRequest(c: ReplayCursor): RecordedRequest | null`; `makeReplayTransport(get: () => ReplayCursor, advance: () => void): Transport` (plays `requests[next].events` with `playEvents`, then advances).
  - `Session` gains `replay: ReplayCursor | null`, `startReplay(rec: Recording): void` and `exitReplay(): void`. `startReplay` resets as `restart` does, switches to the replay transport and pre-fills the composer from the next request (text as the read-only hint, its photo fetched into the chip; a pressed request's hint reads "Next: press Partners" or "Next: press Checkout"). In replay mode `send`, `pressPartners` and `pressCheckout` send the next recorded request, and only when its kind matches the control used; after the last request the hint reads "End of the replay. Place order, or open Demo for another." and nothing sends. `continueChatting` and `restart` leave replay mode.
  - `DemoMenu({ recordings, onPick, onNew }: { recordings: Recording[]; onPick: (r: Recording) => void; onNew: () => void })`.

- [ ] **Step 1: Write the failing tests**

```ts
// demo.test.ts
describe.each(RECORDINGS.map((r) => [r.id, r] as const))("recording %s", (_, rec) => {
  test("every request plays through the reducer to a finished turn");
  test("the first request is typed");
  test("no event carries a real state token"); // every state event's token is "replay" or starts with "scripted-"
});
test("duration sums each request's last event time, and formatDuration writes m:ss");

// replay.test.tsx: renderHook(useSession) with startReplay(SCRIPTED_TOUR)
test("a replay pre-fills each recorded request and plays its events in order");
test("only the next request's kind can be sent");   // pressCheckout while next is partners -> nothing
test("after the last request, nothing sends");
test("Continue chatting leaves replay mode");

// DemoMenu.test.tsx
test("the menu lists recordings with their durations and starts one");  // SCRIPTED_TOUR's title and formatDuration(duration(SCRIPTED_TOUR))
test("Alt+Shift+D opens the menu and Escape closes it");
test("the Demo entry is hidden when there are no recordings");
```

- [ ] **Step 2: Run to verify they fail.** `cd web && npx vitest run src/demo src/components/DemoMenu.test.tsx`.
- [ ] **Step 3: Replay mode and the menu.** Implement `index.ts`, `replay.ts` and the session additions. DemoMenu: a quiet text button "Demo" fixed 22 px from the bottom-left corner (12 px sans, `--ink3`; hidden on `receipt` and `returning` and when there are no recordings), `aria-haspopup="menu"` and `aria-expanded`; it opens a small `Paper` popover (`soak` 0.4 s) with one `menuitem` per recording (title, then `m:ss` in `--ink3`) and a last item "New conversation"; arrow keys move, Escape closes and returns focus to the button. Alt+Shift+D toggles it from anywhere (match `e.code === "KeyD" && e.altKey && e.shiftKey`, so macOS's Option characters don't matter). In `App`, Escape closes the menu before the sheet.
- [ ] **Step 4: The recorder.** `web/scripts/record_demos.py` (standard library plus Pillow), modelled on Ask NACK's `web/scripts/record_demos.py`: `uv run python web/scripts/record_demos.py [--api http://localhost:8000] [--only ID] [--dry-run]`. `DEMOS = [("cubby", "A photo, a price check, partners and checkout", [{"kind": "text", "text": "Is this cubby a good price?", "photo": "examples/cubby.jpg"}, {"kind": "partners"}, {"kind": "checkout"}]), ("train", "A train set, a follow-up and a cart change", [{"kind": "text", "text": "A wooden train set under $40"}, {"kind": "text", "text": "Which of those suits a three-year-old best?"}, {"kind": "checkout"}, {"kind": "text", "text": "Make it two of those"}]), ("table", "Which kids’ table wipes clean?", [{"kind": "text", "text": "Which kids’ table wipes clean?"}])]`. For each request it builds the body exactly as the UI does (Task 2's `toMessages` rules: the answer is the concatenated `text` deltas, citations the first 20 cited IDs, pressed user messages `{"role": "user", "content": "", "kind": k}`, the last `state` token, a partners request re-sending the latest typed request's photo (Task 4's `lastTypedPhoto`), the photo read from `web/public/`, downsized with Pillow to a 1,024 px JPEG at quality 90, base64), posts it to `/api/chat` or `/api/partners` with a 300 s timeout, and records every event with `t` in ms from the request. Saved `state` events carry `"replay"` instead of the token; the real token goes into the next request. A request ending in `error` or without `done` stops that demo and exits 1 without touching the file. `--only` replaces one recording and keeps the others; `recorded_on` is today. `--dry-run` prints the requests it would send. Paid: every request is a real agent run.
- [ ] **Step 5: Verify.** Tests pass; `uv run ruff check web/scripts && uv run ruff format --check web/scripts`; `uv run python web/scripts/record_demos.py --dry-run` prints the three demos' requests. If the backend with the Section 7 additions runs locally (`make api`), record `--only table` against it, run `npm test` (the new recording is covered by `demo.test.ts`), then restore `recordings.json` to its empty form: the demo recordings are made by the orchestrator from the live retriever and partner subagent. In the browser: Demo → the scripted tour; each request is pre-filled; Enter, Partners and Checkout play it; Place order works at the end.
- [ ] **Step 6: Stop and report to the orchestrator.**

---

## M5: Polish

### Task 15: Narrow screens, keyboard and focus, live announcements, reduced motion (visual)

**Files:**
- Create: `web/src/styles/narrow.css`, `web/src/a11y.test.tsx`
- Modify: the components and styles the checks below touch; `web/src/App.tsx` (the live region)

**Interfaces:** Consumes everything above. Produces the announcement strings: "NACK answered.", "Partner offers are open.", "Cart updated.", "Order placed.", and each error's `errorCopy` text.

- [ ] **Step 1: Write the failing tests** (App-level, scripted transport)

```ts
test("Escape closes the Demo menu first, then the sheet");
test("every composer control has an accessible name, also in the narrow layout"); // "Add a photo", "Message NACK", "Partners", "Checkout"
test("the live region announces the answer, the sheet, the cart and the order");
test("with reduced motion, Place order and Continue chatting skip the take-over and the return");
test("the tab order runs photo, message, Partners, Checkout, then the sheet's controls");
```

- [ ] **Step 2: Run to verify they fail.** `cd web && npx vitest run src/a11y.test.tsx`.
- [ ] **Step 3: Narrow screens.** Below 760 px: `--col: calc(100vw - 40px)`; the sheet full-screen (`inset: 0`, width auto, the large deckle kept); the composer `calc(100vw - 24px)` wide and 12 px from the bottom; the pills icon-only (`PartnersIcon`, `CheckoutIcon`; the label visually hidden, so the accessible name stays); tags in two columns; the answer 19 px/1.7; the start wordmark 56 px; the confirmation `min(440px, calc(100vw - 32px))`; the header 60 px. Between 760 and 1,180 px the sheet overlays (Task 6's `--shift: 0`).
- [ ] **Step 4: Keyboard, focus and announcements.** Every control shows `:focus-visible` (2 px `currentColor` outline, 3 px offset; on the dark pills and Place order the outline is `var(--accent)`); tags are not focusable; Enter sends; Escape closes the menu, then the sheet. Fill the polite live region with the announcement strings above, once per event, never repeating the working line's own status.
- [ ] **Step 5: Reduced-motion and contrast pass.** With `prefers-reduced-motion: reduce` and with `?rm=1`: the working line has no `swap`, scrolling is instant, the ink-drop rings don't loop, and the stage skips `clearing` and `returning`. Check every text and background pair the components use against WCAG AA (4.5:1, or 3:1 for text from 24 px, or 18.7 px bold); the look spec gives `--ink3` on `--sheet` 4.6:1 and the accent 5.6:1. List the pairs checked in the report.
- [ ] **Step 6: Verify.** Tests pass. Screenshots at `SIZE=390,844` of `start`, `answer`, `cart` and `receipt`, and at `SIZE=1024,768` of `cart` (overlay). `record_motion.py --reduce --size 1440x856` on Place order and Continue chatting: complete at 150 ms.
- [ ] **Step 7: Stop and report to the orchestrator.**

---

### Task 16: Dark mode (visual; optional, the first cut)

**Files:**
- Modify: `web/scripts/make-textures.mjs` (dark textures), `web/src/main.tsx`, `web/src/App.tsx`
- Create: generated `web/src/styles/paper/fibers-page-dark.svg`, `fibers-sheet-dark.svg`; `web/src/styles/dark.css`; `web/src/hooks/useTheme.ts`
- Test: `web/src/hooks/useTheme.test.ts`

**Interfaces:** Produces `useTheme(): "light" | "dark"` (follows `prefers-color-scheme` live; `?theme=light|dark` overrides in dev); `App` sets the class on `.stage`.

- [ ] **Step 1: Write the failing test.** `test("useTheme follows the system setting and the dev override")`.
- [ ] **Step 2: Run to verify it fails.** `cd web && npx vitest run src/hooks/useTheme.test.ts`.
- [ ] **Step 3: Implement.** Dark textures from the mockup's parameters (lines 540–544: page fibers `#8d9cc4 #a9b6da #6f7fa8 #c9c3b0`, `op .17`, 11 gold-leaf flecks; sheet fibers `#9eabd2 #bcc6e2`, `op .18`, 6 flecks), added to `make-textures.mjs` and its `--check`. `dark.css` ports `#stage.dark` (line 58), the dark desk layers (65, 67: mottle soft-light .35, grain screen .12), the dark tag hover shadow (127), the photo mount (`.tag-photo` on a pale deckled mount, line 130) and the seal without multiply.
- [ ] **Step 4: Verify.** Test passes. Screenshots `app answer "&theme=dark"`, `cart`, `receipt` vs the mockup's dark frames (`shots/v2/dark-*.png`: answer, receipt and start only, and `shoot.sh mockup` forces the light theme, so review the dark cart on its own); check the dark pairs against WCAG AA as in Task 15.
- [ ] **Step 5: Stop and report to the orchestrator.**

---

## Notes for the orchestrator

- **Decisions this plan makes where the specs leave a choice** (log the ones Nguyen keeps):
  - The order number is `FLOW-` plus 6 characters from an alphabet without 0, 1, I, L or O (design Section 7); the mockup's `FL-1208-4817` was a placeholder.
  - Answer Markdown renders links as plain text and drops images and raw HTML (F1: no outbound links; model text is untrusted).
  - Second presses: Partners and Checkout reopen their sheet while its report or cart is current (no new typed question since), and otherwise run a new turn (5.3's rule, extended to Checkout).
  - The client trims history to the last 20 messages and 40,000 characters, oldest pairs first; the signed state keeps the cart and the partner flag either way.
  - A Partners press re-sends the latest typed turn's photo (the pill's title already says photos go to Shopify).
  - Error copy and actions as Task 2's table; budget and partner-limit errors show the server's own wording.
  - Replays pre-fill the composer and the presenter sends each request (Enter, Partners, Checkout), so a demo looks driven live; the Demo shortcut is Alt+Shift+D.
  - Reduced motion follows the look spec (1 ms everything, the take-over and return skipped) rather than design 5.8's "fades".
  - The narrow breakpoint is design 5.8's 760 px, not the mockup's 820 px.
  - Test-only dependencies: jsdom and Testing Library.
  - The header wordmark is not a link (a click would silently end the conversation); product tags are not focusable (they are not controls).
  - The UI's share of the $50 media cap is $3; the spend file is `../notes/media-spend.jsonl`, one JSON line per call, shared with the ad.
  - Dev-only `?api=scripted`, `?scene=`, `still`, `rm`, `steps=open` and `theme`.
- **Contract questions for the backend plan:**
  1. Step labels for the cart tools: the scripted streams assume "Adding to your cart", "Removing from your cart" and "Checking your cart". Adopt them, or tell the UI the real ones (only the scripted data changes).
  2. Pressed turns: the UI omits `kind` for typed messages and never puts `kind` or citations on assistant or pressed messages. An assistant reply can have empty `content` (a partners turn whose follow-up came back empty): is that accepted?
  3. History trimming: `partners_on_at` counts user messages; confirm nothing breaks when the client sends fewer messages than the conversation had.
  4. `/api/partners` with a photo whose last message is a pressed turn: confirm the subagent receives the photo.
  5. `ProductCard` optional fields: the UI treats `null` and absent alike; is a partner card's `price_low == price_high` its lowest new USD offer, and does the follow-up's `citation` carry a partner `card`?
- **CI for `web/`:** per the rulings, Task 1 adds Node and `make web-test web-build` to `.github/workflows/ci.yml`.
- **Deploying** (a web Dockerfile and nginx as Ask NACK's, and the API's CORS origin) is out of scope: Nguyen's trigger, a later plan.
- **The demo recordings** are made with Task 14's recorder once the real retriever and partner subagent have landed (tonight), and re-made if they change. Paid: one agent run per request.

---

## Orchestrator rulings (2026-12-08)

- The plan's own choices are accepted as written (order number `FLOW-` + 6 characters; answers render links, images and raw HTML as plain text; a second pill click reopens its sheet unless a new question was typed; history trimmed to 20 messages and 40,000 characters; a Partners click re-sends the latest typed photo; replays pre-fill the composer and the presenter sends each step, Demo on Alt+Shift+D; reduced motion is instant per the look spec; narrow layout from 760 px; the UI's share of the media cap is $3, logged to `../notes/media-spend.jsonl`; jsdom and Testing Library as test-only dependencies).
- Answers to the questions for the backend (the checkout backend plan carries the same notes): cart tool step labels are "Adding to your cart", "Removing from your cart" and "Checking your cart"; an assistant message is never empty (a failed follow-up sends a fixed sentence), so the UI may rely on non-empty assistant content; trimming history is safe (the server treats `partners_on_at` beyond the messages present as "earlier in this conversation"); `/api/partners` accepts a photo with a Partners press and passes it to the partner search; every citation, follow-up ones included, carries its `card` (partner cards for partner products).
- Task 1 also adds `make web-test web-build` to the CI workflow (`.github/workflows/`), so web tests run on every push.
- Pre-flight rulings (R1–R4): the Partners pill is always visible but disabled, with the title "Ask NACK something first", until the conversation has a typed question NACK answered; Retry shows only on the latest failed turn; `helmet.jpg` and `dinosaurs.jpg` stay as spare live-demo photos (listed in the Demo menu as "Photos to try"); narrow screens use icon-only pills whose accessible names stay "Partners" and "Checkout".

- Nguyen (8:30 PM): Tasks 15 (narrow/keyboard/reduced-motion polish) and 16 (dark mode) are cut entirely, to save usage. Task 14 (replays) waits until the team's code lands tonight, so it's built once and records real demos.

---

### Task 17: The working state's tool visuals (visual; added by Nguyen, 8:45 PM)

**Why (Nguyen):** "when the user waits for Flow to answer, if they see cool visuals for the tools instead of just one line, it will keep them engaged, similar to Ask NACK. Keep it in line with our UX/UI." Runs after Task 13, before the final pass. Opus at xhigh implements and reviews.

**What:** while a turn works, each tool call gets its own small visual in the Washi vocabulary instead of only the one ticking line: for example a search shows its query as a slip and the products it found landing as tiny deckled thumbnails or tags; reading listings shows the cards being turned; a price comparison shows the prices gathering along a quiet scale; `calculate`/`convert_units` ink in their figures; a partner search shows merchants being visited; cart tools show the line sliding into a small cart slip. Built from the events the UI already receives (`step`, `tool_call` arguments, `tool_result` summaries and `product_ids`, `citation` cards, `cart`), so no backend change; product photos only from cards the turn has already received (never invent data).

**Rules:** calm, paper and ink, one accent; the answer stays the focal point: when the answer lands the visuals fold away into "N steps" without moving the answer (keep Task 8's no-jump guarantee); never cost or tokens; reduced motion shows a still, readable version; works with scripted streams and replays; reference Ask NACK's working timeline for the engagement idea only (`../Midterm Project/ask-nack/web/src/components/Timeline.tsx`, read only), not its look.

**Done when:** each tool type has its visual, tested with scripted streams; screenshots and a motion recording of a full scripted turn (search → read → compare → answer) and a checkout turn; the Opus xhigh review passes.
