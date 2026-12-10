// Reading a partner product (a partner report's record) for the page: its offers cheapest first, how many merchants
// sell it, the details Shopify inferred for an offer, and which facts every offer shares (said once in the detail view). Presentation only: the report itself is untouched (its prices
// are the merchants' own, never converted here). Shared by the partner sheet (PartnerOffers.tsx) and the product detail
// view (ProductDetail.tsx).
import type { PartnerOffer, PartnerProduct } from "./api/types";
import { conditionLabel } from "./format";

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

/** One thing known about an offer, as the detail view says it: "Condition", "New", and whether Shopify inferred it. */
export interface OfferFact { name: string; value: string; inferred: boolean }

const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** An offer's facts: its condition (when known) and the options Shopify inferred for it. */
export function offerFacts(record: PartnerProduct, index: number): OfferFact[] {
  const offer = record.offers[index];
  const facts: OfferFact[] = [];
  const condition = conditionLabel(offer.condition);
  if (condition) facts.push({ name: "Condition", value: condition, inferred: offer.inferred_fields.includes("condition") });
  for (const option of inferredOptions(record, index)) facts.push({ name: capital(fieldWords(option.name)), value: option.value, inferred: true });
  return facts;
}

/** The facts every offer shares, said once for the product, and each offer's own (keyed by its place in the report):
 *  seven offers all "new (inferred by Shopify)" say it once, and an offer that differs says only how. */
export function sharedFacts(record: PartnerProduct): { shared: OfferFact[]; own: Map<number, OfferFact[]> } {
  const all = record.offers.map((_, index) => offerFacts(record, index));
  const same = (a: OfferFact, b: OfferFact) => a.name === b.name && a.value === b.value && a.inferred === b.inferred;
  const shared = all.length === 0 ? [] : all[0].filter((fact) => all.every((facts) => facts.some((f) => same(f, fact))));
  const own = new Map(all.map((facts, index) => [index, facts.filter((f) => !shared.some((s) => same(s, f)))]));
  return { shared, own };
}
