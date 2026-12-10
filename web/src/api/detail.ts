// The product detail view's data: `GET /api/products/{catalog}/{product_id}` (src/nackshop/api/app.py). A detail that
// arrived is kept for the page's life, so a product opened again shows at once and costs no request. A refusal comes as
// the API's one `error` event (an SSE body); its plain words are what the view says. The scripted demo answers from its
// own details instead (demo/scripted.ts), offline, with the live API behind it for anything it lacks.
import { API_URL, parseSse } from "./client";
import type { Catalog, ProductDetail } from "./types";

export type DetailOutcome =
  | { ok: true; detail: ProductDetail }
  /** `missing`: the store doesn't have it (404); `limited`: too many in a short time (429); `failed`: anything else. */
  | { ok: false; reason: "missing" | "limited" | "failed"; message: string };

/** Where the view reads a product's detail: the live API, or the scripted demo's. */
export type DetailSource = (catalog: Catalog, productId: string, signal?: AbortSignal) => Promise<DetailOutcome>;

const FAILED = "The full listing couldn't be loaded.";
const LIMITED = "Too many products opened in a short time. Please wait a minute.";

const kept = new Map<string, ProductDetail>();
const keyOf = (catalog: Catalog, productId: string) => `${catalog}/${productId}`;

/** Forget every kept detail (tests). */
export function forgetDetails(): void {
  kept.clear();
}

async function refusal(r: Response): Promise<DetailOutcome> {
  const reason = r.status === 404 ? "missing" : r.status === 429 ? "limited" : "failed";
  let message = reason === "limited" ? LIMITED : FAILED;
  if (reason === "missing" && (r.headers.get("content-type") ?? "").startsWith("text/event-stream")) {
    const event = parseSse(`${await r.text()}\n\n`).events.find((e) => e.type === "error");
    if (event?.type === "error" && event.message) message = event.message;
  } else if (reason === "missing") {
    message = "That product isn't in the store.";
  }
  return { ok: false, reason, message };
}

/** The live API's detail for a product: from what this page already read, or one GET. Never throws (an abort is a
 *  failure the caller has stopped listening to). */
export async function fetchDetail(
  catalog: Catalog, productId: string, signal?: AbortSignal, opts: { fetch?: typeof fetch; apiUrl?: string } = {},
): Promise<DetailOutcome> {
  const key = keyOf(catalog, productId);
  const known = kept.get(key);
  if (known) return { ok: true, detail: known };
  const doFetch = opts.fetch ?? fetch;
  const apiUrl = opts.apiUrl ?? API_URL;
  try {
    const r = await doFetch(`${apiUrl}/api/products/${encodeURIComponent(catalog)}/${encodeURIComponent(productId)}`, {
      headers: { accept: "application/json" }, signal,
    });
    if (!r.ok) return await refusal(r);
    const detail = (await r.json()) as ProductDetail;
    if (detail?.product_id !== productId || detail.catalog !== catalog) return { ok: false, reason: "failed", message: FAILED };
    kept.set(key, detail);
    return { ok: true, detail };
  } catch {
    return { ok: false, reason: "failed", message: FAILED };
  }
}

export const liveDetails: DetailSource = (catalog, productId, signal) => fetchDetail(catalog, productId, signal);

/** A source that answers from `details` first (the scripted demo's products) and asks `fallback` for the rest. */
export function withDetails(details: Record<string, ProductDetail>, fallback: DetailSource = liveDetails): DetailSource {
  return async (catalog, productId, signal) => {
    const own = details[productId];
    return own && own.catalog === catalog ? { ok: true, detail: own } : fallback(catalog, productId, signal);
  };
}
