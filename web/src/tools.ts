// What each tool call draws on the bench while NACK works (components/Bench.tsx), read only from what its events
// carried: the call's arguments, its result's summary and product IDs, a partner report, a cart. Nothing here makes a
// number up: every figure is the call's own or the summary's (Principle 3), and a count is one the summary states or the
// number of IDs a result named.
import type { PartnerReport } from "./api/types";
import { stepLabel } from "./format";
import type { Step } from "./state/conversation";

/** The Partners button's turn names its one step so (the agent's PARTNER_SEARCH_LABEL); it has no tool call. */
export const PARTNER_SEARCH = "Searching partner merchants";

export type ToolKind = "search" | "facets" | "read" | "prices" | "calculate" | "convert" | "partners" | "cart" | "other";

const KINDS: Record<string, ToolKind> = {
  search: "search", facets: "facets", get_products: "read", price_stats: "prices", calculate: "calculate",
  convert_units: "convert", ask_partners: "partners", cart_add: "cart", cart_remove: "cart", cart_view: "cart",
};

/** A step without a tool call that is the Partners button's partner search. */
export const isPartnerSearch = (step: Step): boolean => step.tool === undefined && stepLabel(step.label) === PARTNER_SEARCH;

/** The visual a step draws: its tool's (an unknown tool gets the generic one), the partner search's for the Partners
 *  button's step, or none for any other step without a tool call (a repair round, say). */
export function toolKind(step: Step): ToolKind | null {
  if (step.tool === undefined) return isPartnerSearch(step) ? "partners" : null;
  return Object.hasOwn(KINDS, step.tool) ? KINDS[step.tool] : "other";
}

/** Whether a step gets a row of pieces, on the bench and in the opened steps alike: one with a visual. */
export const drawn = (step: Step): boolean => toolKind(step) !== null;

/** The steps the bench draws, in order: each one's place here is its row's index (its tilt and torn edges). */
export const benchSteps = (steps: Step[]): Step[] => steps.filter(drawn);

/** Each step's place among the drawn ones (its index in `benchSteps`), or null for a step drawn with words alone: the
 *  opened steps give each row the index the bench gave it, so a step keeps its tilt and torn edges. */
export function drawnIndex(steps: Step[]): (number | null)[] {
  let next = 0;
  return steps.map((s) => (drawn(s) ? next++ : null));
}

/** The count a summary starts with ("6 products found" → 6, "No products found" → 0), or null when it starts with none
 *  (a result, a refusal written for the model). */
export function summaryCount(summary: string | undefined): number | null {
  const m = summary === undefined ? null : /^(\d+|No)\b/.exec(summary);
  return m ? (m[1] === "No" ? 0 : Number(m[1])) : null;
}

const text = (value: unknown): string | null => {
  const t = typeof value === "string" ? value.split(/\s+/).join(" ").trim() : "";
  return t === "" ? null : t;
};

/** A search's slip: its query (spaces tidied), whether it searched by the shopper's photo, and whether it searched the
 *  2023 range. */
export function searchSlip(args: Record<string, unknown>): { text: string | null; photo: boolean; range: boolean } {
  const filters = args.filters;
  const catalogs = filters !== null && typeof filters === "object" ? (filters as Record<string, unknown>).catalogs : undefined;
  return {
    text: text(args.text),
    photo: args.use_shopper_photo === true,
    range: Array.isArray(catalogs) && catalogs.includes("extended-2023"),
  };
}

const FIELD_WORDS: Record<string, string> = { category: "categories", color: "colors", brand: "brands", price_band: "price ranges" };

/** A count's slip: the text it counted within, else the field it counted, else nothing. */
export function facetSlip(args: Record<string, unknown>): string | null {
  const field = typeof args.field === "string" && Object.hasOwn(FIELD_WORDS, args.field) ? FIELD_WORDS[args.field] : null;
  return text(args.text) ?? field;
}

/** A number (`n`), an operator or word (`o`), or a separator that hugs the number before it (`s`, the comma). */
export interface Figure { kind: "n" | "o" | "s"; text: string }

const SIGNS: Record<string, string> = { sum: "+", difference: "−", product: "×", ratio: "÷" };
const OP_WORDS: Record<string, string> = {
  percent_of: "percent of", percent_change: "percent change", discount: "discount", min: "lowest of", max: "highest of",
  mean: "mean of", median: "median of",
};
const MAX_VALUES = 5;

/** A calculation as the call wrote it: its values with the op's sign between them ("41.92 − 33.81"), or the op named before
 *  them ("mean of 12, 15, 18"), at most five values; null when the call isn't a known op on numbers. Each value is the
 *  shortest text that is exactly that number (`String`), so the page never rounds a value into another one. */
export function calcFigures(args: Record<string, unknown>): Figure[] | null {
  const { op, values } = args;
  if (typeof op !== "string" || !Array.isArray(values) || values.length === 0) return null;
  if (!values.every((v) => typeof v === "number" && Number.isFinite(v))) return null;
  const sign = Object.hasOwn(SIGNS, op) ? SIGNS[op] : null;
  const word = Object.hasOwn(OP_WORDS, op) ? OP_WORDS[op] : null;
  if (sign === null && word === null) return null;
  const shown = (values as number[]).slice(0, MAX_VALUES).map((v): Figure => ({ kind: "n", text: String(v) }));
  const out: Figure[] = word ? [{ kind: "o", text: word }] : [];
  const between: Figure = sign ? { kind: "o", text: sign } : { kind: "s", text: "," };
  shown.forEach((f, i) => {
    if (i > 0) out.push(between);
    out.push(f);
  });
  if (values.length > MAX_VALUES) out.push(between, { kind: "o", text: "…" });
  return out;
}

/** A calculation's result, as its summary states it ("Result: 8.11" → "8.11"); null for a refusal. */
export function calcResult(summary: string | undefined): string | null {
  const m = summary === undefined ? null : /^Result: (\S+)$/.exec(summary);
  return m ? m[1] : null;
}

/** A conversion as the call wrote it: "22 in" and the unit it converts to; null when the call is not a number and units. */
export function convertFigures(args: Record<string, unknown>): { from: string; to: string } | null {
  const { value, from_unit, to_unit } = args;
  if (typeof value !== "number" || !Number.isFinite(value)) return null;
  const from = text(from_unit);
  const to = text(to_unit);
  return from && to ? { from: `${value} ${from}`, to } : null;
}

/** A conversion's result, as its summary states it ("22 in = 55.88 cm" → "55.88 cm"); null for a refusal. */
export function convertResult(summary: string | undefined): string | null {
  const m = summary === undefined ? null : /^\S+ .+? = (\S+ .+)$/.exec(summary);
  return m ? m[1] : null;
}

/** The merchants a partner report found, once each, in the report's order. */
export function merchantsOf(report: PartnerReport): string[] {
  return [...new Set(report.records.flatMap((r) => r.offers.map((o) => o.merchant)))];
}

/** A calculation's figures as one line of text: "41.92 − 33.81", "mean of 12, 15, 18" (a comma hugs the number before). */
const figuresText = (figures: Figure[]): string => figures.map((f, i) => (i === 0 || f.kind === "s" ? f.text : ` ${f.text}`)).join("");

/** A step's result in words for readers, where the page draws it for the eye (the opened steps): a calculation as its
 *  figures and result ("41.92 − 33.81 = 8.11"), as drawn, rather than its bare summary ("Result: 8.11"); anything else
 *  (a refused calculation included) as its summary. */
export function resultWords(step: Step): string | undefined {
  if (step.tool === "calculate") {
    const figures = calcFigures(step.args ?? {});
    const result = calcResult(step.summary);
    if (figures && result !== null) return `${figuresText(figures)} = ${result}`;
  }
  return step.summary;
}
