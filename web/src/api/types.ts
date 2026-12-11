// Mirrors src/nackshop/contracts/ (events.py, chat.py, partners.py, products.py, colors.py, detail.py, and
// cards.py and cart.py from the checkout backend plan's Task 1) plus design Section 7 (ProductCard,
// CitationEvent.card, CartLine, Cart, CartEvent, ChatMessage.kind).
export type Catalog = "project-2020" | "extended-2023";
export type CardSource = Catalog | "partner";
export type Color = "black" | "white" | "gray" | "silver" | "red" | "pink" | "orange" | "yellow"
  | "gold" | "green" | "blue" | "purple" | "brown" | "beige" | "clear" | "multicolor";
export type ErrorCode = "internal" | "bad_request" | "bad_state" | "bad_photo" | "too_long"
  | "photo_too_large" | "rate_limited" | "budget_exhausted" | "partner_limit" | "unavailable" | "not_found";
/** "network" is client-only: the fetch failed, or the response was not an SSE body. */
export type UiErrorCode = ErrorCode | "network";
export type MessageKind = "text" | "partners" | "checkout";
export type Condition = "new" | "used" | "refurbished" | "unknown";

/** `record` (an earlier answer): the signed turn record its `state` event brought, sent back as received, so the API
 *  re-feeds what that turn read (F77). `photo` (an earlier typed question): the shopper's photo sent with it, base64 JPEG
 *  (no prefix); this turn's photo stays in `ChatRequest.photo`. */
export interface ChatMessage { role: "user" | "assistant"; content: string; citations?: string[]; kind?: MessageKind; record?: string; photo?: string }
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

/** One line of a product's details (contracts/detail.py `SpecRow`). */
export interface SpecRow { label: string; value: string }
/** A store product for the product detail view, `GET /api/products/{catalog}/{product_id}` (contracts/detail.py). Its
 *  source is `catalog` and `listed_year`; the one URL it carries is its photo's. */
export interface ProductDetail {
  product_id: string; catalog: Catalog; listed_year: number; title: string;
  price_low: number | null; price_high: number | null; main_image_url: string | null;
  rating: number | null; rating_count: number | null; brand: string | null; category_path: string[]; age: string | null;
  about: string[]; description: string[]; specs: SpecRow[];
  color_primary: Color | null; color_secondary: Color | null;
}

export type ApiEvent =
  | { type: "step"; label: string }
  | { type: "tool_call"; call_id: string; name: string; arguments: Record<string, unknown> }
  // `cards`: one per store product the result returned with listing data, in `product_ids` order (an ID may have none;
  // partner products never do). Absent from recordings made before it existed: read as empty.
  | { type: "tool_result"; call_id: string; name: string; summary: string; product_ids: string[]; cards?: ProductCard[] }
  // Markdown; a figure the checks couldn't verify comes wrapped in <unverified> tags (F51, src/unverified.ts).
  | { type: "text"; delta: string }
  | { type: "citation"; product_id: string; catalog: CardSource; card?: ProductCard }
  | { type: "suggest_partners"; reason: string }
  | { type: "partner_report"; report: SignedPartnerReport }
  | { type: "cart"; cart: Cart }
  // `record`: the turn's signed record (F77), when it ran tools; the client stores it with the turn, as received.
  | { type: "state"; state: string; record?: string | null }
  | { type: "done"; cost_usd: number; trace_id?: string | null }
  // The server's security screen ended the conversation: `message` is the fixed notice, shown as the turn's note. A
  // `state` event (the locked token) and `done` follow; there is no `text`.
  | { type: "stopped"; message: string }
  | { type: "error"; message: string; code: UiErrorCode };
