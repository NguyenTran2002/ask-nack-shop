# Flow UI and checkout: design

December 8, 2026. Owner: Nguyen (lead; the UI is his alone, F17). Status: for approval (builder check done; its six questions are answered in Sections 5.1, 5.3, 5.9, 5.10 and 7).
Builds on ARCHITECTURE.md Sections 1, 7 and 8 and decisions F1, F12, F22, F29 and F30. Adds F31
(simulated cart and checkout) when approved.

## 1. Intent

Flow is the fictional store whose assistant is NACK (F30), with the tagline "A store where you
don't lift a finger". The UI is what the class sees in the live demo and the presentation, so it
has to sell that line: the shopper only talks to NACK, clicks **Partners** once if they want other
merchants, clicks **Checkout**, and everything else is done for them.

Two audiences at once: the **shopper** (the brief's point of view) and the **class** watching a
demo. The second is why the UI stays transparent about the tech in Ask NACK's spirit: each step
the model takes is visible, but quietly, and the final answer stays the focal point.

## 2. Goals, non-goals, anti-goals

**Goals**
- "Dead minimalism": one unified page, the conversation is the whole interface; no sidebars,
  navigation, filters or search box (NACK does the filtering).
- A physical, paper-like, tactile feel throughout, with micro-animations at the moments that
  matter (steps ticking, cards landing, the sheet sliding over, the receipt printing).
- Every step the model takes is visible on demand; cost is never shown.
- Partner offers and the cart slide over from the right ("dashboardy"), while the conversation
  continues in the main thread.
- A simulated checkout that ends in a printed receipt, then a clean reset.
- A bright paper palette (dark mode optional, last). Desktop-first.
- A demo that runs without the API or spend, from recorded replays.

**Non-goals**
- Real checkout, payment, accounts, addresses, order history or shipping.
- A product browsing grid, category pages or search results pages.
- UI sound (the ad has sound; the product does not).
- Full mobile polish (it must work on a phone, but the demo is on a laptop).

**Anti-goals** (failures even if everything technically works)
- Anything that reads as Amazon or a marketplace clone (F1): no orange and navy, no smile arrow,
  no product grids with star bars, no outbound links to Amazon product pages.
- A dashboard of tool calls competing with the answer.
- Numbers on screen that no record or tool produced (Principle 3), including cart totals.
- Taking anything that looks like personal or payment data in the "order".

## 3. Constraints

- Stack as Ask NACK (its D71): Vite, React 19, TypeScript, hand-written CSS, `react-markdown` +
  `remark-gfm`, React `<ViewTransition>` and CSS for motion (no animation library), Vitest. Folder
  `web/` (ARCHITECTURE 12.1). Fonts self-hosted through Fontsource (free licences only).
- The API is stateless (ARCHITECTURE 8): the client sends the history and the signed conversation
  state each turn. The UI keeps the conversation in memory only; a reload starts fresh.
- Product photos load on demand from each record's `main_image_url` (F29; Amazon's photo CDN
  served 74,991 of 75,000 in our download). A photo that fails to load shows a paper placeholder.
- Labels the data requires: colors labelled as judged by a model from the photo (F6); partner
  fields Shopify marks "Inferred" labelled (7.4). Since December 9 (Nguyen): the store reads as
  real. Answers, cart lines, the order confirmation and the steps name no listing year or range,
  and every store price reads as the store's own; nothing calls the cart or the order simulated,
  and nothing claims a payment, charge, shipping or delivery either. Where a product comes from
  (2020 data, 2023 data, Shopify) is the product detail view's to show; the product tags keep
  their listing year and "2023 range" note until that view lands.
- Image assets, if any, may use OpenAI's image model within the $50 cap shared with the ad;
  default to CSS and SVG.

## 4. Approaches considered

**How the cards get their data** (today `CitationEvent` has only `product_id` and `catalog`):

1. **The citation carries the card** (chosen). When the checks pass a citation, the server already
   holds that product's record from this turn's tool results, so the `citation` event gains a
   `card` with everything a card shows. One event, no extra request, no database read, and only
   cited products ever reach the screen.
2. A separate `products` event after each tool result. Cards could appear before the answer, but
   the UI would hold data for many products it never shows, and two events must stay in step.
3. A product lookup endpoint. An extra round trip and a database read per card, for data the
   server had a moment earlier.

**How checkout works:**

1. **The agent fills a server-signed cart through tools** (chosen). The Checkout pill sends a
   turn marked as checkout; the main agent decides the lines from the conversation with cart
   tools; prices come from records or signed partner reports, never from the model; the cart rides
   in the signed state like partner reports do; the order itself is simulated in the browser.
2. The UI builds the cart from cited products. No agent judgement ("the one I liked, not the
   other two"), so it fails Nguyen's "our main agent will decide what to add".
3. A server order endpoint. Nothing to send anywhere, so it adds a failure point without a
   purpose; the receipt is built from the last signed cart.

**The UI stack:** Ask NACK's stack (chosen) over a component library (generic look, fights the
paper design) or plain HTML (streaming, sheets and replays need real state management).

## 5. The experience

### 5.1 Start
The Flow wordmark and tagline, the composer centered, and three example prompts as paper slips
(one with a photo). The example photos are shopper-style photos made with OpenAI's image model
(within the $50 cap, every call's cost logged) and committed under `web/public/`; no catalog
photo is ever committed (F20). Clicking a slip sends it. A quiet **Demo** entry (bottom corner, also a
keyboard shortcut) lists the recorded replays.

### 5.2 A turn
- The shopper's message appears as a paper slip, with the photo thumbnail if one was attached.
- While NACK works, **one quiet line** under the message ticks through the steps ("Searching the
  store for wooden cubbies…", "Comparing 6 prices…") with a small animation. Step labels come from
  `step` events, written by code per tool call.
- When the answer lands, the line folds into "N steps", which opens on click into the step list:
  each step's label, and under it the very piece the bench drew for that step while NACK worked
  (the update below), at rest: the query slip and found tags, the hand of cards, the ruler, the
  figures, the merchants, the cart line, with the result's words beside or under them. A step the
  bench draws nothing for (a repair round) is its label alone. The tech stays visible through
  those labels and pieces rather than as tool names and arguments in monospace (Nguyen, December
  9, F52); the result's words stay text for screen readers. Never cost or tokens.
- The **answer** is the focal point: Markdown prose, then the cited products as **paper tags**
  (photo, title, price, quiet labels), in citation order, at most six with "+N more". A product
  the answer mentions only to rule it out gets no tag (December 9).
- If the agent emits `suggest_partners`, a one-line paper note under the answer offers the
  Partners pill (pointing at it); the pill itself gets a gentle nudge.

- **Update (Nguyen, December 8, 8:45 PM):** while NACK works, each tool call also gets its own small
  visual in the paper vocabulary (the query as a slip, found products landing as tiny tags, prices
  gathering on a quiet scale, figures inking in, merchants visited, a line sliding into the cart),
  to keep the shopper engaged while waiting, as Ask NACK's timeline did. It folds into "N steps"
  when the answer lands, without moving the answer. Web plan Task 17.

### 5.3 Partners
- The **Partners** pill is always present (7.4). The first click turns partners on for the
  conversation (consent is structural) and runs the partner subagent on the conversation; the
  pill then shows it is on.
- The click appears in the thread as a small "Partners" stamp (a pressed turn, Section 7). The
  working line shows "Searching partner merchants" (the subagent returns a finished report, so
  this is one step; its own searches stay inside the Prices & Partners seat's entry point), then
  the `partner_report` slides the **sheet** over from the right: what the subagent understood it
  searched for (its opening line), offers grouped by product (photo, title, merchant, price,
  condition, "Inferred" labels), each offer linking out to the merchant in a new tab. No source
  line or "live today" label: where the offers came from is the product detail view's to say.
- Then the conversation continues in the main thread: in the same `/api/partners` request, the
  main agent writes a short follow-up (one to three sentences) comparing the partner offers with
  what the store carries, under the same checks as any answer (my call: one more model call, but
  the conversation stays in one voice and every number is checked).
- Later clicks open the sheet with the latest report, or run a new partner search when the
  conversation has moved to a new question since the last report.

### 5.4 Checkout and the cart
- The **Checkout** pill appears once the conversation has cited a product. Clicking it sends a
  checkout turn (shown in the thread as a small "Checkout" stamp, not a typed message).
- NACK decides what goes in the cart from the conversation: what the shopper chose or clearly
  favoured, partner items included; never what they rejected; if nothing is clear, it asks. It
  adds the lines with cart tools, says what it added in one or two lines, and invites changes.
- The **sheet** shows the cart: each line's photo, title, quantity and unit price (a partner line
  also names the merchant that sells it, "Sold by Ramp Life"), and the **Total**, computed in
  code. No listing year, source label or note on the total (December 9).
- The shopper keeps chatting to change it ("drop the blue one", "two of those"); each change
  updates the sheet with a small animation.
- One slide-over slot: when both a partner report and a cart exist, the sheet has two tabs
  (Partner offers · Cart), and opens on the one that just changed.

### 5.5 Place order and the receipt
- **Place order** (in the cart sheet) asks for no name, address or payment and sends nothing to
  any merchant (ARCHITECTURE 7.4's "no checkout" holds; the order is simulated in the browser).
- Micro-animations take over the screen: the conversation's sheets gather and lift away, and a
  receipt prints out on a cleared page, read like a store's: "Order placed", "Thank you for
  shopping with Flow.", the order number and date, the lines (a partner line with its merchant)
  and the Total. It claims no payment, charge, shipping or delivery, and doesn't say the order is
  simulated (December 9).
- **Continue chatting** clears the receipt and starts a brand-new conversation: empty cart,
  partners off again (new conversations start off, 7.4).

### 5.6 Photos
One photo per message, on the latest message only: JPEG, PNG or WebP. The browser downsizes it
to a 1,024 px long edge (the size the API normalizes to) before sending; the API still refuses anything over 5 MiB, 16 million
pixels or 4,096 px a side. A preview chip in the composer has a remove button. Never stored
(ARCHITECTURE 8).

### 5.7 Errors and limits
An error appears in the thread as a paper note in plain words with a retry button. Rate limits
and the spend cap get their own friendly wording ("Flow is resting for a bit; try again in a
minute"). A broken photo shows a paper placeholder; an empty search is NACK's to explain.

### 5.8 Responsiveness and accessibility
Desktop-first; below about 760 px the sheet becomes full-screen and the composer pills shrink to
icons with labels. `prefers-reduced-motion` turns movement into fades. Keyboard: Enter sends,
Escape closes the sheet, focus moves into the sheet when it opens. Colors meet WCAG AA contrast
(in the dark palette too, if built).

### 5.9 Replays
Recorded replays sit next to the live API, as in Ask NACK (`web/src/demo/`), so a demo plays
without the API or spend, through the same components as live turns. A recording is a list of
requests (typed, photo, Partners or Checkout) each with its event stream and timings; Place
order and the confirmation are client-side, so a replay ends with the cart open and the presenter
clicks Place order live. The player and a recording script are built now; tests use recordings
made against the fixtures; the demo recordings are made from the live API once the real
retriever and partner subagent have landed (tonight), and re-made if they change.

## 5.10 Milestones and cuts

Everything is due by noon on December 9 (Nguyen). Build order, each milestone demoable: (1) a
typed turn end to end: steps, answer, cards, photo; (2) Partners: the sheet and the follow-up;
(3) Checkout: cart tools, the cart sheet, Place order, the confirmation and the return; (4)
replays; (5) polish. If time runs short, cut in this order: dark mode (Nguyen: optional), then the
partner sheet's extras (grouping, condition, "Inferred" labels beyond a plain list), then
secondary animations. Checkout and the confirmation are never cut: they are Nguyen's vision.

## 6. The look

**Look A · Washi**, picked by Nguyen on December 8 with three changes (a white or brighter page; a
confirmation that isn't a roll; micro-animations on the return to chatting), then revised and
shown again as v2. The full visual spec is `2026-12-08-flow-look-washi.md` (next to this file): palette,
fonts and licences, paper technique, every animation with its timing and easing, the take-over,
the confirmation and the return, layout, and two font traps. The clickable mockup is local only
(`Final Project/.superpowers/brainstorm/33143-1796760800/content/flow-look-a-v2.html`; not
committed, because it embeds catalog photos, F20).

In short: bright kozo paper (near white, faint fibres); every piece the shopper touches is a
slip of toned washi with a torn edge and a soft shadow (the question, the product tags, the
composer, the sheet, the confirmation); NACK's answer is set straight onto the page in a calm
Mincho serif, so it stays the focal point; ink plus one verdigris accent. One motion vocabulary:
ink soaks in, paper drifts and settles, paper lifts away, the seal is pressed. The confirmation
is one sheet that lands, inks in line by line and takes a pressed "Flow · received" seal; the
return lifts it away and the start page inks in.

**Dark mode is optional (Nguyen): built last, only if time allows.** If built, it is the
mockup's indigo konshi paper with silver ink, following the system setting; the light theme is
the default and the only one the demo needs.

## 7. Contract and API additions (F31)

All in the lead's contracts (`src/nackshop/contracts/`); the agent and API core plan
(`docs/superpowers/plans/2026-12-08-agent-api-core.md`) leaves room for them.

- **`ProductCard`**: `product_id`, `source` (`project-2020`, `extended-2023` or `partner`),
  `title`, `price_low`, `price_high`, `price_raw` (absent when the record has no price),
  `listed_year` (2020, 2023 or None for a partner's price today), `image_url`, `color_primary`,
  `color_secondary` (shown as judged by a model from the photo), and for partners `merchant`,
  `offer_count`, `condition` and `inferred_fields`. Built by code from a `Hit`, a `ProductRecord`
  plus its `ColorRecord`, or a `PartnerProduct` (its lowest new USD offer).
- **`CitationEvent.card: ProductCard`** (required): set by the citation check from this turn's
  tool results.
- **Cart**: `CartLine` (`card: ProductCard`, `quantity` 1 to 10, `unit_price`, `label`: one of
  `"2020 listing"`, `"2023 listing"`, `"partner, today"`, kept as data: since December 9 neither
  the shopper nor the model reads it; a partner line's merchant is on its card), `Cart` (`lines`, at most 20; `subtotal` computed in code), carried in the signed
  conversation state next to the partner flag and reports.
- **Cart tools** (main agent, both prompts): `cart_add(product_id, quantity=1)`,
  `cart_remove(product_id, quantity=None)` (None removes the line), `cart_view()`. A catalog
  product's price comes from its record (`get_products` underneath, so a product from an earlier
  turn works too); a partner product's from a signed partner report in the state (its lowest new
  USD offer). The model never states a price for the cart. A line needs one price: a listing
  with a price range (variants the shopper would have to choose), no price, or a partner product
  with no new USD offer is refused with a reason NACK passes on (my call: no invented or averaged
  number ever reaches the total).
- **`CartEvent`** (`type: "cart"`, `cart: Cart`): the cart after any change, for display; the
  signed copy travels in the turn's `state` token. The UI opens or updates the cart sheet.
- **Pressed turns**: `ChatMessage` gains `kind`: `"text"` (default), `"partners"` or
  `"checkout"`. A click adds a user message of that kind (empty text) to the history; the UI shows
  it as a small stamp; the model sees it as "(The shopper pressed Partners.)" or "(The shopper
  pressed Checkout.)". Admission accepts a pressed message as the last message. So every turn is
  one user message (typed or pressed) and one assistant reply, in the history like any other.
- **Requests**: the Partners pill calls `POST /api/partners` (the core plan's endpoint, the only
  route that can turn partners on, F12); its last message is a `partners` pressed turn. The
  Checkout pill calls `POST /api/chat` with a `checkout` pressed turn last, which adds a short
  instruction to that turn: fill the cart from the conversation as Section 5.4 says. Both endpoints return the new signed state in a `state`
  event before `done`; a cart change is a state change.
- **Order**: simulated in the browser from the last signed cart (order number like `FLOW-7K2Q9M`,
  random, client-side). No endpoint.

## 8. Testing

- Vitest for the event reducer (a stream of events in, the screen state out), the cart sheet, the
  replay player and the reset after Continue chatting, driven by recorded and scripted streams.
- Python tests for the card builder, the cart tools (prices from records and signed reports only;
  rejects unknown IDs, tampered state and quantities out of range), the checkout turn and
  `CartEvent`, on the existing fakes.
- A manual pass in the browser, with and without reduced motion (and in dark mode if built),
  before handing over.

## 9. Left to the builder

Component structure, the event reducer's shape, the exact animation timings and easing within
the chosen motion vocabulary, how replays are recorded, and copy beyond what this document fixes.
