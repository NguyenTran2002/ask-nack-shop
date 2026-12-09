// Display helpers. Nothing here adds numbers up (Principle 3). A store price is simply the store's: cart lines and the
// order confirmation name no listing year or catalog (only a product tag still shows one, until the product detail view
// takes the source).
import type { CartLine, Color, Condition, ProductCard } from "./api/types";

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

export function priceYear(card: ProductCard): string {
  if (card.source === "partner") return "today";
  // A card with no listing year still belongs to one catalog: name that catalog's year.
  const year = card.listed_year ?? (card.source === "extended-2023" ? 2023 : 2020);
  return `${year} listing`;
}

export function rangeLabel(card: ProductCard): string | null {
  return card.source === "extended-2023" ? "2023 range" : null;
}

const capitalize = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

export function colorNote(card: ProductCard): string | null {
  const first = card.color_primary;
  if (!first) return null;
  const names = card.color_secondary ? `${capitalize(first)} and ${card.color_secondary}` : capitalize(first);
  return `${names}, ${COLOR_PROVENANCE}`;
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
