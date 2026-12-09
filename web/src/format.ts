// Display helpers. Every price carries its listing year; nothing here adds numbers up (Principle 3).
import type { Cart, CartLine, Color, Condition, ProductCard } from "./api/types";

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

const ARGS_MAX = 160;

/** `name(key: <JSON>, …)`, at most 160 characters, cut with an ellipsis. */
export function formatArgs(name: string, args: Record<string, unknown>): string {
  const body = Object.entries(args).map(([key, value]) => `${key}: ${JSON.stringify(value)}`).join(", ");
  const text = `${name}(${body})`;
  if (text.length <= ARGS_MAX) return text;
  let cut = ARGS_MAX - 1;
  // Never cut between the halves of a surrogate pair (an emoji): drop the lone high half.
  if (/[\uD800-\uDBFF]/.test(text[cut - 1]) && /[\uDC00-\uDFFF]/.test(text[cut])) cut -= 1;
  return `${text.slice(0, cut)}…`;
}

export function visibleCards<T>(cards: T[], max = 6): { shown: T[]; more: number } {
  return { shown: cards.slice(0, max), more: Math.max(0, cards.length - max) };
}

export function linePrice(line: CartLine): string {
  const unit = formatMoney(line.unit_price);
  return line.quantity === 1 ? unit : `${line.quantity} × ${unit}`;
}

export function lineSource(line: CartLine): string {
  const merchant = line.card.merchant;
  return line.label === "partner, today" && merchant ? `${line.label}, from ${merchant}` : line.label;
}

const KIND_ORDER: CartLine["label"][] = ["2020 listing", "2023 listing", "partner, today"];
const KIND_PHRASE: Record<CartLine["label"], string> = {
  "2020 listing": "2020 listing", "2023 listing": "2023 listing", "partner, today": "today’s partner",
};

function joinList(items: string[]): string {
  return items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}

export function totalNote(cart: Cart): string {
  const kinds = KIND_ORDER.filter((k) => cart.lines.some((l) => l.label === k)).map((k) => KIND_PHRASE[k]);
  if (kinds.length === 0) return "";
  const tail = "so it isn’t a quote. Nothing is charged or sent to a merchant.";
  const head = kinds.length === 1 ? `Simulated, from ${kinds[0]} prices` : `Simulated. It mixes ${joinList(kinds)} prices`;
  return `${head}, ${tail}`;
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
