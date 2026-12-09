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
  // Markdown; a figure the checks couldn't verify comes wrapped in <unverified> tags (F51, src/unverified.ts).
  | { type: "text"; delta: string }
  | { type: "citation"; product_id: string; catalog: CardSource; card?: ProductCard }
  | { type: "suggest_partners"; reason: string }
  | { type: "partner_report"; report: SignedPartnerReport }
  | { type: "cart"; cart: Cart }
  | { type: "state"; state: string }
  | { type: "done"; cost_usd: number; trace_id?: string | null }
  | { type: "error"; message: string; code: UiErrorCode };
