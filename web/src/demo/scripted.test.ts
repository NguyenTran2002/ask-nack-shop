import { readFileSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, test } from "vitest";
import type { TimedEvent } from "../api/player";
import type { ApiEvent, Cart, ChatRequest, ProductCard } from "../api/types";
import { initialConversation, reduce } from "../state/conversation";
import {
  cartChangeTurn, checkoutTurn, errorTurn, extendedTurn, helmetTurn, makeScriptedTransport, manyCardsTurn,
  partnersTurn, photoTurn, pickScriptedStream, SCRIPTED_TOUR,
} from "./scripted";

const repo = resolve(dirname(fileURLToPath(import.meta.url)), "../../..");
const fixture = (path: string) => resolve(repo, "fixtures", path);
const jsonl = (path: string) => readFileSync(fixture(path), "utf8").split("\n").filter(Boolean).map((l) => JSON.parse(l));
const records = new Map<string, { title: string; catalog: string; main_image_url: string | null; price: { low: number; high: number; raw: string; listed_year: number } | null }>(
  [...jsonl("records/project-2020.jsonl"), ...jsonl("records/extended-2023.jsonl")].map((r) => [r.id, r]),
);
const colors = new Map<string, { color_primary: string | null; color_secondary: string | null }>(jsonl("colors.jsonl").map((c) => [c.product_id, c]));
const partnersPy = readFileSync(resolve(repo, "src/nackshop/testing/partners.py"), "utf8");

const STREAMS: [string, () => TimedEvent[], "text" | "partners" | "checkout", string][] = [
  ["helmetTurn", helmetTurn, "text", "A skateboard helmet under $40?"],
  ["photoTurn", photoTurn, "text", "Which is cheaper?"],
  ["extendedTurn", extendedTurn, "text", "mothman plush"],
  ["partnersTurn", partnersTurn, "partners", ""],
  ["checkoutTurn", checkoutTurn, "checkout", ""],
  ["cartChangeTurn", cartChangeTurn, "text", "Make it two"],
  ["manyCardsTurn", manyCardsTurn, "text", "everything"],
];

const playAll = (events: TimedEvent[], kind: "text" | "partners" | "checkout", text: string) =>
  events.reduce((c, { event }) => reduce(c, { type: "event", id: "t", event }), reduce(initialConversation, { type: "send", turn: { id: "t", kind, text } }));

const allCards = (events: TimedEvent[]): ProductCard[] =>
  events.flatMap(({ event }): ProductCard[] =>
    event.type === "citation" && event.card ? [event.card]
      : event.type === "cart" ? event.cart.lines.map((l) => l.card)
        : []);

describe("scripted streams", () => {
  test.each(STREAMS)("%s plays through the reducer to a finished turn with a state token", (name, make, kind, text) => {
    const c = playAll(make(), kind, text);
    expect(c.turns[0].status).toBe("done");
    expect(c.turns[0].answer).not.toBe("");
    expect(c.state).toBe(`scripted-${{ helmetTurn: "helmet", photoTurn: "photo", extendedTurn: "extended", partnersTurn: "partners", checkoutTurn: "checkout", cartChangeTurn: "cartchange", manyCardsTurn: "manycards" }[name]}`);
    expect(c.turns[0].steps.every((s) => s.done)).toBe(true);
  });

  test.each(STREAMS)("%s spaces its events 200 to 1,500 ms apart and ends with state then done", (_n, make) => {
    const events = make();
    expect(events.at(-2)?.event).toMatchObject({ type: "state" });
    expect(events.at(-1)?.event).toEqual({ type: "done", cost_usd: 0.002 });
    expect(events[0].t).toBeGreaterThanOrEqual(200);
    events.slice(1).forEach((e, i) => {
      const gap = e.t - events[i].t;
      expect(gap).toBeGreaterThanOrEqual(0);
      if (gap > 0) {
        expect(gap).toBeGreaterThanOrEqual(200);
        expect(gap).toBeLessThanOrEqual(1500);
      } else {
        expect(["cart", "state", "done"]).toContain(e.event.type);
      }
    });
  });

  test("the helmet turn's steps and answers follow the spec", () => {
    const e = helmetTurn().map((x) => x.event);
    expect(e.filter((x) => x.type === "step").map((x) => (x as { label: string }).label)).toEqual(['Searching the store for "skateboard helmet"', "Comparing prices"]);
    expect(e.find((x) => x.type === "tool_result")).toMatchObject({ summary: "6 products found" });
  });

  test("the photo turn searches by the shopper's photo", () => {
    const calls = photoTurn().map((x) => x.event).filter((x): x is Extract<ApiEvent, { type: "tool_call" }> => x.type === "tool_call");
    expect(calls[0].arguments).toMatchObject({ use_shopper_photo: true });
    expect(calls.map((c) => c.name)).toEqual(["search", "price_stats", "calculate"]);
    expect(calls[2].arguments).toEqual({ op: "difference", values: [41.92, 33.81] });
  });

  test("the partner turn's step comes at 200 ms and its report at 500 ms", () => {
    const ev = partnersTurn();
    expect(ev[0]).toMatchObject({ t: 200, event: { type: "step", label: "Searching partner merchants" } });
    expect(ev[1]).toMatchObject({ t: 500, event: { type: "partner_report" } });
  });

  test("every catalog card copies its fixture record and colors", () => {
    const cards = STREAMS.flatMap(([, make]) => allCards(make())).concat(allCards(extendedTurn())).filter((c) => c.source !== "partner");
    expect(cards.length).toBeGreaterThan(10);
    for (const card of cards) {
      const rec = records.get(card.product_id)!;
      expect(rec, card.product_id).toBeDefined();
      expect(card.source).toBe(rec.catalog);
      expect(card.title).toBe(rec.title);
      expect(card.price_low ?? null).toBe(rec.price?.low ?? null);
      expect(card.price_high ?? null).toBe(rec.price?.high ?? null);
      expect(card.price_raw ?? null).toBe(rec.price?.raw ?? null);
      expect(card.image_url).toBe(rec.main_image_url);
      expect(card.listed_year).toBe(rec.catalog === "project-2020" ? 2020 : 2023);
      expect(card.color_primary ?? null).toBe(colors.get(card.product_id)?.color_primary ?? null);
      expect(card.color_secondary ?? null).toBe(colors.get(card.product_id)?.color_secondary ?? null);
      expect(card.inferred_fields).toEqual([]);
    }
  });

  test("the many-cards turn includes a price range and an unpriced listing", () => {
    const cards = allCards(manyCardsTurn());
    expect(cards).toHaveLength(8);
    expect(cards.find((c) => c.product_id === "B07944PNH6")).toMatchObject({ price_low: 29.44, price_high: 49.99 });
    expect(cards.find((c) => c.product_id === "B0164GYRBG")?.price_low ?? null).toBeNull();
  });

  test("every partner record copies the fixture partner products", () => {
    const report = partnersTurn().map((x) => x.event).find((x) => x.type === "partner_report");
    if (report?.type !== "partner_report") throw new Error("no report");
    expect(report.report.signature).toBe("scripted");
    expect(report.report.report.query_understood).toBe("Triple Eight Sweatsaver skateboard helmets in small, new, and similar kids' helmets");
    expect(report.report.report.records.map((r) => r.partner_id)).toEqual(["fx-p1", "fx-p2", "fx-p3"]);
    for (const r of report.report.report.records) {
      expect(partnersPy).toContain(`partner_id="${r.partner_id}"`);
      expect(partnersPy).toContain(`title="${r.title}"`);
      expect(partnersPy).toContain(`image_url="${r.image_url}"`);
      for (const o of r.offers) {
        expect(partnersPy).toContain(`merchant="${o.merchant}"`);
        expect(partnersPy).toContain(`url="${o.url}"`);
        expect(partnersPy).toContain(`price=${o.price.toFixed(2)}`);
        expect(partnersPy).toContain(`condition="${o.condition}"`);
      }
    }
  });

  test("every partner card is its record's lowest new USD offer", () => {
    const report = partnersTurn().map((x) => x.event).find((x) => x.type === "partner_report");
    if (report?.type !== "partner_report") throw new Error("no report");
    const records = new Map(report.report.report.records.map((r) => [r.partner_id, r]));
    const cards = [...allCards(partnersTurn()), ...allCards(checkoutTurn()), ...allCards(cartChangeTurn())].filter((c) => c.source === "partner");
    expect(cards.map((c) => c.product_id)).toContain("fx-p2");
    for (const card of cards) {
      const rec = records.get(card.product_id)!;
      const best = rec.offers.filter((o) => o.condition === "new" && o.currency === "USD").sort((a, b) => a.price - b.price)[0];
      expect(card).toMatchObject({ merchant: best.merchant, condition: "new", price_low: best.price, price_high: best.price, offer_count: rec.offers.length, image_url: rec.image_url, listed_year: null });
      expect(card.price_raw ?? null).toBeNull();
    }
    expect(allCards(partnersTurn()).find((c) => c.product_id === "fx-p2")).toMatchObject({ merchant: "Ramp Life", offer_count: 2, condition: "new" });
  });

  test("each cart subtotal equals the sum of its lines to the cent", () => {
    const carts: Cart[] = [...checkoutTurn(), ...cartChangeTurn()].flatMap(({ event }) => (event.type === "cart" ? [event.cart] : []));
    expect(carts.map((c) => c.subtotal)).toEqual([33.81, 73.76, 107.57]);
    for (const cart of carts) {
      const cents = cart.lines.reduce((n, l) => n + Math.round(l.unit_price * 100) * l.quantity, 0);
      expect(Math.round(cart.subtotal * 100)).toBe(cents);
      for (const l of cart.lines) expect(l.unit_price).toBe(l.card.price_low);
    }
    expect(carts[1].lines.map((l) => l.label)).toEqual(["2020 listing", "partner, today"]);
  });

  test("the cart tools' results and the event order follow the backend", () => {
    const types = checkoutTurn().map((x) => x.event.type);
    expect(types.slice(0, 8)).toEqual(["step", "tool_call", "step", "tool_call", "tool_result", "cart", "tool_result", "cart"]);
    expect(types.slice(8, -2).every((t) => t === "text")).toBe(true);
    expect(types.slice(-2)).toEqual(["state", "done"]);
    const results = checkoutTurn().flatMap((x) => (x.event.type === "tool_result" ? [x.event.summary] : []));
    expect(results).toEqual([
      'Added "Triple Eight Sweatsaver Liner Skateboarding Helmet, Zest Ru…"; cart total $33.81',
      'Added "Triple Eight Sweatsaver Helmet - Black Rubber (Small)"; cart total $73.76',
    ]);
  });

  test("an error stream is one step, then the coded error", () => {
    const e = errorTurn("budget_exhausted").map((x) => x.event);
    expect(e.map((x) => x.type)).toEqual(["step", "error"]);
    expect(e[1]).toEqual({ type: "error", code: "budget_exhausted", message: "Scripted budget_exhausted" });
    const c = playAll(errorTurn("rate_limited"), "text", "!rate_limited");
    expect(c.turns[0]).toMatchObject({ status: "error", error: { code: "rate_limited" } });
  });
});

describe("pickScriptedStream", () => {
  const body = (text: string, kind: "text" | "partners" | "checkout" = "text", photo?: string): ChatRequest => ({
    messages: [{ role: "user", content: text, ...(kind === "text" ? {} : { kind }) }],
    ...(photo ? { photo } : {}),
  });
  const same = (a: TimedEvent[], b: TimedEvent[]) => expect(a).toEqual(b);
  test("pickScriptedStream routes by kind, error marker, photo and text", () => {
    same(pickScriptedStream(body("", "partners")), partnersTurn());
    same(pickScriptedStream(body("", "checkout")), checkoutTurn());
    same(pickScriptedStream(body("!too_long")), errorTurn("too_long"));
    same(pickScriptedStream(body("which?", "text", "AAAA")), photoTurn());
    same(pickScriptedStream(body("A mothman toy")), extendedTurn());
    same(pickScriptedStream(body("any plush?")), extendedTurn());
    same(pickScriptedStream(body("make it two")), cartChangeTurn());
    same(pickScriptedStream(body("please drop that")), cartChangeTurn());
    same(pickScriptedStream(body("remove it")), cartChangeTurn());
    same(pickScriptedStream(body("show me everything")), manyCardsTurn());
    same(pickScriptedStream(body("A skateboard helmet under $40?")), helmetTurn());
  });
  test("the kind of the last message decides, not an earlier one", () => {
    const b: ChatRequest = { messages: [{ role: "user", content: "", kind: "partners" }, { role: "assistant", content: "a" }, { role: "user", content: "hi" }] };
    same(pickScriptedStream(b), helmetTurn());
  });
  test("a word inside another word does not trigger the cart change", () => {
    same(pickScriptedStream(body("a helmet for twofold use")), helmetTurn());
  });
});

describe("makeScriptedTransport", () => {
  test("makeScriptedTransport plays the picked stream and resolves 'ended'", async () => {
    const got: ApiEvent[] = [];
    const out = await makeScriptedTransport({ speed: 10_000 })(
      { endpoint: "chat", body: { messages: [{ role: "user", content: "A skateboard helmet under $40?" }] } },
      (e) => got.push(e),
      new AbortController().signal,
    );
    expect(out).toBe("ended");
    expect(got).toEqual(helmetTurn().map((e) => e.event));
  });
  test("an aborted signal resolves 'aborted' without events", async () => {
    const ac = new AbortController();
    ac.abort();
    const got: ApiEvent[] = [];
    const out = await makeScriptedTransport()({ endpoint: "chat", body: { messages: [{ role: "user", content: "x" }] } }, (e) => got.push(e), ac.signal);
    expect(out).toBe("aborted");
    expect(got).toEqual([]);
  });
});

describe("SCRIPTED_TOUR", () => {
  test("is the helmet, partners, checkout and a change, each with its stream", () => {
    expect(SCRIPTED_TOUR).toMatchObject({ id: "scripted-tour", title: "Scripted: a helmet, partners and checkout" });
    expect(SCRIPTED_TOUR.requests.map((r) => [r.kind, r.text])).toEqual([
      ["text", "A skateboard helmet under $40?"], ["partners", ""], ["checkout", ""], ["text", "Make it two of the Zest one"],
    ]);
    expect(SCRIPTED_TOUR.requests[0].events).toEqual(helmetTurn());
    expect(SCRIPTED_TOUR.requests[3].events).toEqual(cartChangeTurn());
  });
});
