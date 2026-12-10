// Reading a partner product (a partner report's record) for the page: its offers cheapest first, how many merchants
// sell it, and the details Shopify inferred for an offer. Presentation only: the report itself is untouched (its prices
// are the merchants' own, never converted here). Shared by the partner sheet (PartnerOffers.tsx) and the product detail
// view (ProductDetail.tsx).
import type { PartnerOffer, PartnerProduct } from "./api/types";

/** The offers cheapest first within each currency, US dollars first (the store's currency, the one its tags show),
 *  then the others in the order they first appear, ties in the report's order; each with its place in the report
 *  (`index`), which the record's per-offer attributes are keyed by. */
export function byPrice(offers: PartnerOffer[]): { offer: PartnerOffer; index: number }[] {
  const currencies = [...new Set(["USD", ...offers.map((o) => o.currency)])];
  return offers
    .map((offer, index) => ({ offer, index }))
    .sort((a, b) => currencies.indexOf(a.offer.currency) - currencies.indexOf(b.offer.currency) || a.offer.price - b.offer.price || a.index - b.index);
}

/** "2 merchants" or "1 merchant", plus ", new" when every offer is new. */
export function offersSummary(offers: PartnerOffer[]): string {
  if (offers.length === 0) return "No offers";
  const merchants = new Set(offers.map((o) => o.merchant)).size;
  const count = merchants === 1 ? "1 merchant" : `${merchants} merchants`;
  return offers.every((o) => o.condition === "new") ? `${count}, new` : count;
}

/** The offer a partner product's tag shows: its cheapest new offer in US dollars (agent/cards.py's rule), or null. */
export function lowestNewUsd(offers: PartnerOffer[]): PartnerOffer | null {
  return byPrice(offers).find(({ offer }) => offer.condition === "new" && offer.currency === "USD")?.offer ?? null;
}

/** A field name as words ("product_type" is "product type"). */
export const fieldWords = (field: string): string => field.replace(/_/g, " ");

/** The options Shopify inferred for one offer (the record's `inferred:offer:<index>:<name>` attributes), as name and
 *  value: "Age range", "Level 2 (3m+, Medium Flow)". */
export function inferredOptions(record: PartnerProduct, index: number): { name: string; value: string }[] {
  const prefix = `inferred:offer:${index}:`;
  return Object.entries(record.attributes ?? {})
    .filter(([key, value]) => key.startsWith(prefix) && value.trim() !== "")
    .map(([key, value]) => ({ name: key.slice(prefix.length), value }));
}
