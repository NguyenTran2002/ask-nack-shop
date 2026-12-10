// Scripted streams on fixture data: the same ApiEvents the live API sends, so the UI can be
// built, tested and shown without a server. Catalog cards copy fixtures/records and
// fixtures/colors.jsonl; partner records copy fixture_partner_products() in
// src/nackshop/testing/partners.py. Step labels and summaries follow src/nackshop/agent/tools.py.
// A tool result carries the cards of the store products it returned with listing data (search hits, listings read,
// the listings a price comparison used), as the live API's do. The product detail view reads these products from
// SCRIPTED_DETAILS (details.json: the API's own detail builder run on the same fixture records, checked by
// tests/unit/api/test_detail.py), so the demo opens every product offline.
import type { Transport } from "../api/client";
import { playEvents, type TimedEvent } from "../api/player";
import type {
  ApiEvent, Cart, CartLabel, CartLine, CardSource, ChatRequest, Color, PartnerProduct, ProductCard, ProductDetail, SignedPartnerReport,
  UiErrorCode,
} from "../api/types";
import details from "./details.json";
import type { Recording } from "./types";

/** The scripted products' detail view data, by product ID. */
export const SCRIPTED_DETAILS = details as Record<string, ProductDetail>;

export const HELMET_Q = "A skateboard helmet under $40?";
export const HELMET_ANSWER =
  "Two Triple Eight Sweatsaver helmets fit under $40: the **Zest Rubber** one at $33.81 and the **All Black Rubber** one at $38.13. For a younger rider, the Mongoose Kids Mountain Bike Helmet is $22.99.";

// --- catalog cards (fixture records and colors) ------------------------------------------------

function catalogCard(
  product_id: string, source: CardSource, title: string, price_low: number | null, price_high: number | null,
  price_raw: string | null, image_url: string, color_primary: Color, color_secondary: Color | null,
): ProductCard {
  return {
    product_id, source, title, price_low, price_high, price_raw, listed_year: source === "project-2020" ? 2020 : 2023,
    image_url, color_primary, color_secondary, inferred_fields: [],
  };
}

const IMG = "https://images-na.ssl-images-amazon.com/images/I/";
const CARDS: Record<string, ProductCard> = {
  B01MYTOKV8: catalogCard("B01MYTOKV8", "project-2020", "Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Rubber, Small", 33.81, 33.81, "$33.81", `${IMG}41NMWCDiVtL.jpg`, "green", null),
  B00M553N6G: catalogCard("B00M553N6G", "project-2020", "Triple Eight Sweatsaver Liner Skateboarding Helmet, All Black Rubber, Small", 38.13, 38.13, "$38.13", `${IMG}41u7j8jF%2BgL.jpg`, "black", null),
  B0714JQV6D: catalogCard("B0714JQV6D", "project-2020", "Mongoose Kids Mountain Bike Helmet Zone Collection", 22.99, 22.99, "$22.99", `${IMG}51pcgpVEvpL.jpg`, "purple", "gray"),
  B0039TJYSS: catalogCard("B0039TJYSS", "project-2020", "Triple Eight Sweatsaver Liner Skateboarding Helmet, Royal Blue Rubber, Small", 41.92, 41.92, "$41.92", `${IMG}41iqf2gExqL.jpg`, "blue", null),
  B07944PNH6: catalogCard("B07944PNH6", "project-2020", "Hornit Mini Lids Multi-Sport Helmet with Rear Light | CPSC Certified for Biking, Skateboarding, and Skating | Fully Adjustable for Comfort and Safety", 29.44, 49.99, "$29.44 - $49.99", `${IMG}41mpPkxAjzL.jpg`, "pink", null),
  B01N3AYU5J: catalogCard("B01N3AYU5J", "project-2020", "Star Wars: The Last Jedi First Order Stormtrooper Electronic Mask", 34.93, 34.93, "$34.93", `${IMG}41wWQSWix4L.jpg`, "blue", null),
  B0164GYRBG: catalogCard("B0164GYRBG", "project-2020", "Bell Star Wars 3D R2 D2 Multisport Helmet", null, null, null, `${IMG}41qF603ht0L.jpg`, "silver", null),
  B00HA4X7EU: catalogCard("B00HA4X7EU", "project-2020", "Rubie's Costume Co - Thor Helmet", 31.25, 31.25, "$31.25", `${IMG}31oSHoKMl3L.jpg`, "multicolor", null),
  B09X9XW42H: catalogCard("B09X9XW42H", "extended-2023", "Gothic Mothman Plushie Doll with Bright Red Eyes, Medieval Style Attractive Evil Moth Stuffed Plush Doll Toy, Magical Home Decor for Bedroom, for Kids Boyfriend Classmate (A)", 18.99, 18.99, "18.99", "https://m.media-amazon.com/images/I/51TgjhgWjCS._AC_.jpg", "brown", "silver"),
};

// --- partner records (fixture_partner_products) and their cards --------------------------------

const SHARED = "fixture-up-triple-eight-sweatsaver";
const offer = (merchant: string, price: number, condition: "new" | "used", url: string) =>
  ({ merchant, price, currency: "USD", condition, url, inferred_fields: [] as string[] });
const PARTNER_RECORDS: PartnerProduct[] = [
  {
    partner_id: "fx-p1", title: "Triple Eight Sweatsaver Liner Skateboarding Helmet, All Black, Small",
    image_url: "https://cdn.partner.example/fx-p1.jpg",
    offers: [
      offer("Skate Supply Co", 42.0, "new", "https://skate-supply.example/products/triple-eight-sweatsaver-black-s"),
      offer("Second Lap Sports", 24.5, "used", "https://second-lap.example/listing/8841"),
    ],
    attributes: { universal_product_id: SHARED, color: "Black", size: "Small" }, source: "shopify",
  },
  {
    partner_id: "fx-p2", title: "Triple Eight Sweatsaver Helmet - Black Rubber (Small)",
    image_url: "https://cdn.partner.example/fx-p2.jpg",
    offers: [
      offer("Ramp Life", 39.95, "new", "https://ramp-life.example/products/sweatsaver-helmet-black"),
      offer("Board Swap", 21.0, "used", "https://board-swap.example/items/sweatsaver-small"),
    ],
    attributes: { universal_product_id: SHARED, color: "Black", size: "Small" }, source: "shopify",
  },
  {
    partner_id: "fx-p3", title: "Kids Multi-Sport Helmet with Rear Light, Blue",
    image_url: "https://cdn.partner.example/fx-p3.jpg",
    offers: [offer("Little Riders", 44.99, "new", "https://little-riders.example/products/multi-sport-helmet-blue")],
    attributes: { color: "Blue" }, source: "shopify",
  },
];

/** A partner product's card: its lowest new USD offer (no such offer, no price). */
function partnerCard(p: PartnerProduct): ProductCard {
  const best = p.offers.filter((o) => o.condition === "new" && o.currency === "USD").sort((a, b) => a.price - b.price)[0];
  return {
    product_id: p.partner_id, source: "partner", title: p.title, listed_year: null, image_url: p.image_url,
    price_low: best?.price ?? null, price_high: best?.price ?? null, price_raw: null,
    merchant: best?.merchant ?? null, offer_count: p.offers.length, condition: best?.condition ?? null,
    inferred_fields: best?.inferred_fields ?? [],
  };
}
const PARTNER_CARDS = Object.fromEntries(PARTNER_RECORDS.map((p) => [p.partner_id, partnerCard(p)]));

const REPORT: SignedPartnerReport = {
  report: {
    query_understood: "Triple Eight Sweatsaver skateboard helmets in small, new, and similar kids' helmets",
    records: PARTNER_RECORDS,
    text: "Three partner products match: two listings of the Triple Eight Sweatsaver and a kids' multi-sport helmet.",
    created_at: "2026-12-08T12:00:00Z",
    catalog_calls: 2,
  },
  signature: "scripted",
};

// --- carts -------------------------------------------------------------------------------------

const catalogLine = (id: string, quantity: number): CartLine =>
  ({ card: CARDS[id], quantity, unit_price: CARDS[id].price_low!, label: (CARDS[id].listed_year === 2020 ? "2020 listing" : "2023 listing") as CartLabel });
const partnerLine = (id: string, quantity: number): CartLine =>
  ({ card: PARTNER_CARDS[id], quantity, unit_price: PARTNER_CARDS[id].price_low!, label: "partner, today" });
function cartOf(lines: CartLine[]): Cart {
  const cents = lines.reduce((n, l) => n + Math.round(l.unit_price * 100) * l.quantity, 0);
  return { lines, subtotal: cents / 100 };
}
const clip = (text: string, limit: number) => (text.length <= limit ? text : `${text.slice(0, limit - 1)}…`);
const added = (card: ProductCard, cart: Cart) => `Added "${clip(card.title, 60)}"; cart total $${cart.subtotal.toFixed(2)}`;

// --- building blocks ---------------------------------------------------------------------------

type Row = [t: number, event: ApiEvent];
const rows = (items: Row[]): TimedEvent[] => items.map(([t, event]) => ({ t, event }));

/** The answer as `pieces` text events 250 ms apart, from `t`; returns the rows and the time of the last one. */
function answer(t: number, text: string, pieces = 3): { rows: Row[]; end: number } {
  const words = text.match(/\S+\s*/g) ?? [];
  const size = Math.ceil(words.length / pieces);
  const out: Row[] = [];
  for (let i = 0; i < words.length; i += size) out.push([t + out.length * 250, { type: "text", delta: words.slice(i, i + size).join("") }]);
  return { rows: out, end: t + (out.length - 1) * 250 };
}
const cite = (t: number, id: string): Row => {
  const card = CARDS[id] ?? PARTNER_CARDS[id];
  return [t, { type: "citation", product_id: id, catalog: card.source, card }];
};
const call = (t: number, call_id: string, name: string, args: Record<string, unknown>): Row =>
  [t, { type: "tool_call", call_id, name, arguments: args }];
/** The tools whose results carry their store products' cards (a cart tool's line carries its own; a partner product
 *  never has one). */
const LISTING_TOOLS = new Set(["search", "get_products", "price_stats"]);
const result = (t: number, call_id: string, name: string, summary: string, product_ids: string[] = []): Row => {
  const cards = LISTING_TOOLS.has(name) ? product_ids.flatMap((id) => (id in CARDS ? [CARDS[id]] : [])) : [];
  return [t, { type: "tool_result", call_id, name, summary, product_ids, cards }];
};
const step = (t: number, label: string): Row => [t, { type: "step", label }];
const finish = (t: number, name: string): Row[] => [[t, { type: "state", state: `scripted-${name}` }], [t, { type: "done", cost_usd: 0.002 }]];
/** Citations 200 ms apart from `t`, then the rest of the rows' tail. */
const cites = (t: number, ids: string[]): Row[] => ids.map((id, i) => cite(t + i * 200, id));

const HELMET_IDS = ["B01MYTOKV8", "B00M553N6G", "B0714JQV6D", "B0039TJYSS", "B07944PNH6", "B0164GYRBG"];

// --- the streams -------------------------------------------------------------------------------

export function helmetTurn(): TimedEvent[] {
  const a = answer(3100, HELMET_ANSWER);
  const c = cites(a.end + 300, ["B01MYTOKV8", "B00M553N6G", "B0714JQV6D"]);
  const end = a.end + 300 + 2 * 200;
  return rows([
    step(300, 'Searching the store for "skateboard helmet"'),
    call(600, "c1", "search", { text: "skateboard helmet" }),
    step(1100, "Comparing prices"),
    call(1400, "c2", "price_stats", { product_id: "B01MYTOKV8", context: "a skateboard helmet under $40" }),
    result(1900, "c1", "search", "6 products found", HELMET_IDS),
    result(2500, "c2", "price_stats", "3 comparable listings", ["B01MYTOKV8", "B00M553N6G", "B0039TJYSS"]),
    ...a.rows,
    ...c,
    [end + 300, { type: "suggest_partners", reason: "Partners may have these helmets new." }],
    ...finish(end + 600, "helmet"),
  ]);
}

export function photoTurn(): TimedEvent[] {
  const a = answer(3300, "Your photo looks closest to the Royal Blue Rubber Sweatsaver at $41.92 and the Zest Rubber one at $33.81, which sit $8.11 apart.");
  const end = a.end + 300 + 200;
  return rows([
    step(300, "Searching by your photo"),
    call(600, "c1", "search", { use_shopper_photo: true }),
    step(1100, "Comparing prices"),
    call(1400, "c2", "price_stats", { product_id: "B0039TJYSS", context: "Royal Blue Rubber Sweatsaver" }),
    step(1800, "Calculating"),
    call(2100, "c3", "calculate", { op: "difference", values: [41.92, 33.81] }),
    result(2500, "c1", "search", "4 products found", ["B0039TJYSS", "B01MYTOKV8", "B00M553N6G", "B07944PNH6"]),
    result(2900, "c2", "price_stats", "3 comparable listings", ["B01MYTOKV8", "B00M553N6G", "B0039TJYSS"]),
    result(3100, "c3", "calculate", "Result: 8.11"),
    ...a.rows.map(([t, e]): Row => [t + 200, e]),
    ...cites(a.end + 500, ["B0039TJYSS", "B01MYTOKV8"]),
    ...finish(end + 800, "photo"),
  ]);
}

export function extendedTurn(): TimedEvent[] {
  const a = answer(2700, "We have the Gothic Mothman plush at $18.99: a stuffed moth doll with bright red eyes.", 2);
  return rows([
    step(300, 'Searching the store for "mothman plush"'),
    call(600, "c1", "search", { text: "mothman plush" }),
    result(1100, "c1", "search", "No products found"),
    step(1500, 'Searching further for "mothman plush"'),
    call(1800, "c2", "search", { text: "mothman plush", filters: { catalogs: ["extended-2023"] } }),
    result(2300, "c2", "search", "1 product found", ["B09X9XW42H"]),
    ...a.rows,
    cite(a.end + 300, "B09X9XW42H"),
    ...finish(a.end + 600, "extended"),
  ]);
}

export function partnersTurn(): TimedEvent[] {
  const a = answer(1100, "Partners have the All Black Sweatsaver new: $39.95 at Ramp Life and $42.00 at Skate Supply Co. Ours is $38.13.");
  return rows([
    step(200, "Searching partner merchants"),
    // A fresh copy per stream, as the live API's parsed JSON is: a second search brings a new report, not the same object.
    [500, { type: "partner_report", report: structuredClone(REPORT) }],
    ...a.rows,
    cite(a.end + 300, "fx-p2"),
    cite(a.end + 500, "B00M553N6G"),
    ...finish(a.end + 800, "partners"),
  ]);
}

export function checkoutTurn(): TimedEvent[] {
  const first = cartOf([catalogLine("B01MYTOKV8", 1)]);
  const second = cartOf([catalogLine("B01MYTOKV8", 1), partnerLine("fx-p2", 1)]);
  const a = answer(2900, "I added the Zest Rubber Sweatsaver ($33.81) and the All Black one from Ramp Life ($39.95). Want to change anything?");
  return rows([
    step(300, "Adding to your cart"),
    call(600, "c1", "cart_add", { product_id: "B01MYTOKV8", quantity: 1 }),
    step(1000, "Adding to your cart"),
    call(1300, "c2", "cart_add", { product_id: "fx-p2", quantity: 1 }),
    result(1800, "c1", "cart_add", added(CARDS.B01MYTOKV8, first), ["B01MYTOKV8"]),
    [1800, { type: "cart", cart: first }],
    result(2300, "c2", "cart_add", added(PARTNER_CARDS["fx-p2"], second), ["B01MYTOKV8", "fx-p2"]),
    [2300, { type: "cart", cart: second }],
    ...a.rows,
    ...finish(a.end + 400, "checkout"),
  ]);
}

export function cartChangeTurn(): TimedEvent[] {
  const cart = cartOf([catalogLine("B01MYTOKV8", 2), partnerLine("fx-p2", 1)]);
  const a = answer(1700, "Done: two Zest Rubber Sweatsavers now.", 1);
  return rows([
    step(300, "Adding to your cart"),
    call(600, "c1", "cart_add", { product_id: "B01MYTOKV8", quantity: 1 }),
    result(1100, "c1", "cart_add", added(CARDS.B01MYTOKV8, cart), ["B01MYTOKV8", "fx-p2"]),
    [1100, { type: "cart", cart }],
    ...a.rows,
    ...finish(a.end + 400, "cartchange"),
  ]);
}

export function manyCardsTurn(): TimedEvent[] {
  const ids = ["B01MYTOKV8", "B00M553N6G", "B0714JQV6D", "B0039TJYSS", "B07944PNH6", "B01N3AYU5J", "B0164GYRBG", "B00HA4X7EU"];
  const a = answer(1600, "Here are eight listings: the Zest Rubber, All Black Rubber and Royal Blue Rubber Sweatsavers, the Mongoose Kids Mountain Bike Helmet, the Hornit Mini Lids, the Stormtrooper mask, the Bell R2 D2 helmet and the Rubie's Thor helmet.");
  return rows([
    step(300, 'Searching the store for "helmets"'),
    call(600, "c1", "search", { text: "helmets" }),
    result(1100, "c1", "search", "8 products found", ids),
    ...a.rows,
    ...cites(a.end + 300, ids),
    ...finish(a.end + 300 + 7 * 200 + 300, "manycards"),
  ]);
}

// --- turns that exercise every tool's working visual (Task 17) -----------------------------------

/** Search, read three listings, compare prices, then answer: one tool step after another. */
export function compareTurn(): TimedEvent[] {
  const found = ["B0714JQV6D", "B07944PNH6", "B01MYTOKV8", "B00M553N6G", "B0039TJYSS"];
  const read = found.slice(0, 3);
  const a = answer(5600, "For a young rider, the Mongoose Kids Mountain Bike Helmet is $22.99, the lowest of the three I compared. The Hornit Mini Lids runs from $29.44 to $49.99, and the Zest Rubber Sweatsaver is $33.81.");
  return rows([
    step(300, 'Searching the store for "kids helmet"'),
    call(600, "c1", "search", { text: "kids helmet", filters: {} }),
    result(1600, "c1", "search", "5 products found", found),
    step(2000, "Reading 3 product listings"),
    call(2300, "c2", "get_products", { ids: read }),
    result(3300, "c2", "get_products", "3 listings read", read),
    step(3700, "Comparing prices"),
    call(4000, "c3", "price_stats", { product_id: "B0714JQV6D", context: "a helmet for a young rider" }),
    result(5200, "c3", "price_stats", "3 comparable listings", read),
    ...a.rows,
    ...cites(a.end + 300, read),
    ...finish(a.end + 300 + 2 * 200 + 300, "compare"),
  ]);
}

/** A unit conversion and a calculation called together, as one tool step. */
export function figuresTurn(): TimedEvent[] {
  const a = answer(2900, "22 inches is 55.88 cm. The Royal Blue Rubber Sweatsaver costs $8.11 more than the Zest Rubber one: $41.92 against $33.81.");
  return rows([
    step(300, "Converting units"),
    call(600, "c1", "convert_units", { value: 22, from_unit: "in", to_unit: "cm" }),
    step(900, "Calculating"),
    call(1200, "c2", "calculate", { op: "difference", values: [41.92, 33.81] }),
    result(1900, "c1", "convert_units", "22 in = 55.88 cm"),
    result(2400, "c2", "calculate", "Result: 8.11"),
    ...a.rows,
    ...cites(a.end + 300, ["B0039TJYSS", "B01MYTOKV8"]),
    ...finish(a.end + 300 + 200 + 300, "figures"),
  ]);
}

/** Count the helmets' colors, then search them. */
export function colorsTurn(): TimedEvent[] {
  const a = answer(3400, "Helmets here come in six colors, each judged by a model from the photo: green, black, purple, blue, pink and silver. Three of them:");
  return rows([
    step(300, "Looking through colors"),
    call(600, "c1", "facets", { field: "color", filters: {}, text: "helmet" }),
    result(1400, "c1", "facets", "6 values found"),
    step(1800, 'Searching the store for "helmet"'),
    call(2100, "c2", "search", { text: "helmet", filters: {} }),
    result(3000, "c2", "search", "6 products found", HELMET_IDS),
    ...a.rows,
    ...cites(a.end + 300, HELMET_IDS.slice(0, 3)),
    ...finish(a.end + 300 + 2 * 200 + 300, "colors"),
  ]);
}

/** After checkout: look at the cart, then take the partner line out. */
export function cartCheckTurn(): TimedEvent[] {
  const before = cartOf([catalogLine("B01MYTOKV8", 1), partnerLine("fx-p2", 1)]);
  const after = cartOf([catalogLine("B01MYTOKV8", 1)]);
  const a = answer(2900, "Done: the Ramp Life helmet is out. Your cart has the Zest Rubber Sweatsaver at $33.81.", 2);
  return rows([
    step(300, "Checking your cart"),
    call(600, "c1", "cart_view", {}),
    result(1100, "c1", "cart_view", `2 products in the cart; cart total $${before.subtotal.toFixed(2)}`, ["B01MYTOKV8", "fx-p2"]),
    step(1500, "Removing from your cart"),
    call(1800, "c2", "cart_remove", { product_id: "fx-p2" }),
    result(2400, "c2", "cart_remove", `Removed "${clip(PARTNER_CARDS["fx-p2"].title, 60)}"; cart total $${after.subtotal.toFixed(2)}`, ["B01MYTOKV8"]),
    [2400, { type: "cart", cart: after }],
    ...a.rows,
    ...finish(a.end + 400, "cartcheck"),
  ]);
}

/** With partners on, a typed turn that asks partners itself (ask_partners), its report after the result. */
export function askPartnersTurn(): TimedEvent[] {
  const a = answer(2600, "Little Riders has a blue kids' multi-sport helmet, new, for $44.99.", 2);
  return rows([
    step(300, "Searching partner merchants"),
    call(600, "c1", "ask_partners", { request: "a blue kids helmet" }),
    result(1900, "c1", "ask_partners", "3 partner products found", ["fx-p1", "fx-p2", "fx-p3"]),
    [2100, { type: "partner_report", report: structuredClone(REPORT) }],
    ...a.rows,
    cite(a.end + 300, "fx-p3"),
    ...finish(a.end + 600, "askpartners"),
  ]);
}

export const UNVERIFIED_Q = "How much is the Zest one in a medium?";

/** An answer with one figure the store's checks couldn't verify, even after the repair round: the server keeps it,
 *  flagged in <unverified> tags (F51), and the UI shows it with its warning (the `unverified` scene). */
export function unverifiedTurn(): TimedEvent[] {
  const a = answer(2600, "The **Zest Rubber** Sweatsaver is $33.81 in small. The medium is <unverified>$35.99</unverified>.", 2);
  return rows([
    step(300, 'Searching the store for "Triple Eight Sweatsaver Zest"'),
    call(600, "c1", "search", { text: "Triple Eight Sweatsaver Zest" }),
    result(1300, "c1", "search", "3 products found", ["B01MYTOKV8", "B00M553N6G", "B0039TJYSS"]),
    step(1700, "Double-checking the numbers and sources"),
    ...a.rows,
    cite(a.end + 300, "B01MYTOKV8"),
    ...finish(a.end + 600, "unverified"),
  ]);
}

export function errorTurn(code: UiErrorCode): TimedEvent[] {
  return rows([step(300, "Searching the store"), [900, { type: "error", code, message: `Scripted ${code}` }]]);
}

// --- routing and transport ---------------------------------------------------------------------

/** The scripted stream for a request. (Scripted answers need not match the typed text; they exercise the UI.) */
export function pickScriptedStream(body: ChatRequest): TimedEvent[] {
  const last = body.messages.at(-1);
  const text = last?.content ?? "";
  if (last?.kind === "partners") return partnersTurn();
  if (last?.kind === "checkout") return checkoutTurn();
  const marker = /^!(\w+)$/.exec(text.trim());
  if (marker) return errorTurn(marker[1] as UiErrorCode);
  if (body.photo) return photoTurn();
  if (/mothman|plush/i.test(text)) return extendedTurn();
  if (/\b(two|drop|remove)\b/i.test(text)) return cartChangeTurn();
  if (/everything/i.test(text)) return manyCardsTurn();
  if (/\bask partners\b/i.test(text)) return askPartnersTurn();
  if (/\bcart\b/i.test(text)) return cartCheckTurn();
  if (/\b(colou?rs?|brands?)\b/i.test(text)) return colorsTurn();
  if (/\b(inch(es)?|cm|convert|fit)\b/i.test(text)) return figuresTurn();
  if (/\b(compare|kids?|young)\b/i.test(text)) return compareTurn();
  if (/\bmedium\b/i.test(text)) return unverifiedTurn();
  return helmetTurn();
}

export function makeScriptedTransport(opts: { speed?: number } = {}): Transport {
  return (req, onEvent, signal) => playEvents(pickScriptedStream(req.body), onEvent, signal, opts);
}

export const SCRIPTED_TOUR: Recording = {
  id: "scripted-tour",
  title: "Scripted: a helmet, partners and checkout",
  requests: [
    { kind: "text", text: HELMET_Q, events: helmetTurn() },
    { kind: "partners", text: "", events: partnersTurn() },
    { kind: "checkout", text: "", events: checkoutTurn() },
    { kind: "text", text: "Make it two of the Zest one", events: cartChangeTurn() },
  ],
};
