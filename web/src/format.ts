// Display helpers. Nothing here adds numbers up (Principle 3). A store price is simply the store's: tags, cart lines
// and the order confirmation name no listing year or catalog. Where a product comes from (the 2020 catalog, the 2023
// range, Shopify's catalog) and the colors a model judged are the product detail view's to say (F54).
import type { CardSource, CartLine, Color, Condition, ProductCard } from "./api/types";

export const COLOR_PROVENANCE = "judged by a model from the photo";

export const COLOR_SWATCH: Record<Color, string> = {
  black: "#222222", white: "#F7F7F5", gray: "#9A9A9A", silver: "#C8CBCF", red: "#B23A3A", pink: "#E3A1B5",
  orange: "#D98A3D", yellow: "#E5C547", gold: "#C9A43B", green: "#5E8B4A", blue: "#3F68A8", purple: "#7A5A9E",
  brown: "#7A5638", beige: "#D7C29E", clear: "linear-gradient(135deg, #fff 45%, #cfd8dc 55%)",
  multicolor: "conic-gradient(#B23A3A, #E5C547, #5E8B4A, #3F68A8, #7A5A9E, #B23A3A)",
};

export function formatMoney(amount: number, currency = "USD"): string {
  return new Intl.NumberFormat("en-US", {
    style: "currency", currency, minimumFractionDigits: 2, maximumFractionDigits: 2,
  }).format(amount);
}

/** One price, a range with an en dash, or null when the record has no price. */
export function priceText(card: ProductCard): string | null {
  const low = card.price_low ?? null;
  const high = card.price_high ?? null;
  if (low === null && high === null) return null;
  if (low === null || high === null || low === high) return formatMoney((low ?? high) as number);
  return `${formatMoney(low)}–${formatMoney(high)}`;
}

/** Where a product comes from, as the detail view names it: the catalog, and the year its price was listed in (a
 *  partner's offers are its merchants', linked to their own stores). */
export function sourceText(source: CardSource): { name: string; note: string } {
  switch (source) {
    case "project-2020": return { name: "2020 catalog", note: "Listed in 2020" };
    case "extended-2023": return { name: "2023 range", note: "Listed in 2023" };
    case "partner": return { name: "Shopify catalog", note: "Offers from partner merchants" };
  }
}

const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

/** One or two judged colors in words ("Green", "Purple and gray"); null for none. Shown with COLOR_PROVENANCE. */
export function colorNames(primary: Color | null | undefined, secondary: Color | null | undefined): string | null {
  if (!primary) return null;
  return secondary && secondary !== primary ? `${capitalize(primary)} and ${secondary}` : capitalize(primary);
}

/** A rating out of 5 and its count, as the listing calls it: ratings, never reviews (F56). */
export function ratingText(rating: number, count: number | null): { score: string; count: string | null } {
  const score = `${rating.toLocaleString("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 })} out of 5`;
  if (count === null) return { score, count: null };
  return { score, count: count === 1 ? "1 rating" : `${count.toLocaleString("en-US")} ratings` };
}

/** A price as the detail view writes it from low and high (one price, a range, or null). */
export function priceOf(low: number | null | undefined, high: number | null | undefined): string | null {
  return priceText({ price_low: low ?? null, price_high: high ?? null } as ProductCard);
}

export function workingLabel(label: string): string {
  return label.endsWith("…") ? label : `${label}…`;
}

export function stepLabel(label: string): string {
  return label.endsWith("…") ? label.slice(0, -1) : label;
}

export function stepsCount(n: number): string {
  return n === 1 ? "1 step" : `${n} steps`;
}

export function visibleCards<T>(cards: T[], max = 6): { shown: T[]; more: number } {
  return { shown: cards.slice(0, max), more: Math.max(0, cards.length - max) };
}

export function linePrice(line: CartLine): string {
  const unit = formatMoney(line.unit_price);
  return line.quantity === 1 ? unit : `${line.quantity} × ${unit}`;
}

/** Who sells a partner product's line ("Sold by Ramp Life"); null for a store product, whose price is simply the
 *  store's. */
export function lineSource(line: CartLine): string | null {
  const merchant = line.card.merchant;
  return line.label === "partner, today" && merchant ? `Sold by ${merchant}` : null;
}

export function conditionLabel(c: Condition): string | null {
  switch (c) {
    case "new": return "New";
    case "used": return "Used";
    case "refurbished": return "Refurbished";
    default: return null;
  }
}

/** The normalized URL when it parses as an absolute http(s) URL, else null: merchant text never becomes a script link. */
export function safeHref(url: string): string | null {
  try {
    const parsed = new URL(url);
    return parsed.protocol === "http:" || parsed.protocol === "https:" ? parsed.href : null;
  } catch {
    return null;
  }
}
