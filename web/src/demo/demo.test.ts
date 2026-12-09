import { describe, expect, test } from "vitest";
import file from "./recordings.json";
import { initialConversation, reduce } from "../state/conversation";
import { canCheckout } from "../state/rules";
import { duration, formatDuration, isScripted, PHOTOS_TO_TRY, RECORDED_ON, RECORDINGS } from "./index";
import { SCRIPTED_TOUR } from "./scripted";
import type { TimedEvent } from "../api/player";
import type { Recording, RecordingsFile } from "./types";

// The real recordings (recordings.json, made by web/scripts/record_demos.py) and the scripted tour, which comes in through
// the scripted chunk (demo/load.ts), never the main bundle. Every one of them must play as a live turn would.
const ALL: Recording[] = [...RECORDINGS, SCRIPTED_TOUR];

/**
 * What would stall or leak in a replay, in words (an empty list: a good recording). Played through the reducer as the UI
 * would: a Checkout request needs a card or a cart (else the pill never shows and the replay cannot go on), and a Partners
 * request needs a finished typed turn. State tokens are exactly "replay" and partner signatures "replay" (the scripted
 * tour: a "scripted-" token and the signature "scripted").
 */
export function problems(rec: Recording): string[] {
  const found: string[] = [];
  const scripted = isScripted(rec);
  let conv = initialConversation;
  rec.requests.forEach((req, i) => {
    const id = `r${i}`;
    if (req.kind === "checkout" && !canCheckout(conv)) found.push(`request ${i + 1}: Checkout comes before any card or cart`);
    if (req.kind === "partners" && !conv.turns.some((t) => t.kind === "text" && t.status === "done")) {
      found.push(`request ${i + 1}: Partners comes before a finished typed turn`);
    }
    conv = reduce(conv, { type: "send", turn: { id, kind: req.kind, text: req.text } });
    for (const { event } of req.events) {
      conv = reduce(conv, { type: "event", id, event });
      if (event.type === "state" && !(scripted ? event.state.startsWith("scripted-") : event.state === "replay")) {
        found.push(`request ${i + 1}: state token ${JSON.stringify(event.state)}`);
      }
      if (event.type === "partner_report" && event.report.signature !== (scripted ? "scripted" : "replay")) {
        found.push(`request ${i + 1}: partner signature ${JSON.stringify(event.report.signature)}`);
      }
    }
  });
  return found;
}

describe.each(ALL.map((r) => [r.id, r] as const))("recording %s", (_, rec) => {
  test("every request plays through the reducer to a finished turn", () => {
    let conv = initialConversation;
    rec.requests.forEach((req, i) => {
      const id = `r${i}`;
      conv = reduce(conv, { type: "send", turn: { id, kind: req.kind, text: req.text } });
      for (const { event } of req.events) conv = reduce(conv, { type: "event", id, event });
      expect(conv.turns[i].status).toBe("done");
      expect(conv.turns[i].answer).not.toBe("");
    });
  });

  test("the first request is typed", () => {
    expect(rec.requests[0].kind).toBe("text");
  });

  test("no event carries a real state token or signature, and no request is one the UI could not send", () => {
    const tokens = rec.requests.flatMap((r) => r.events.flatMap(({ event }) => (event.type === "state" ? [event.state] : [])));
    expect(tokens.length).toBeGreaterThan(0);
    expect(problems(rec)).toEqual([]);
  });

  test("events keep their order in time", () => {
    for (const r of rec.requests) {
      const times = r.events.map((e) => e.t);
      expect(times).toEqual([...times].sort((a, b) => a - b));
    }
  });
});

describe("problems() catches a bad recording", () => {
  const done: TimedEvent = { t: 1, event: { type: "done", cost_usd: 0 } };
  const text = (delta: string): TimedEvent => ({ t: 0, event: { type: "text", delta } });
  const state = (token: string): TimedEvent => ({ t: 0, event: { type: "state", state: token } });
  const card: TimedEvent = {
    t: 0,
    event: {
      type: "citation", product_id: "P1", catalog: "project-2020",
      card: {
        product_id: "P1", source: "project-2020", title: "A helmet", price_low: 1, price_high: 1, price_raw: "$1", listed_year: 2020,
        image_url: "", color_primary: "green", color_secondary: null, inferred_fields: [],
      },
    },
  };
  const report = (signature: string): TimedEvent => ({
    t: 0,
    event: { type: "partner_report", report: { report: { records: [] }, signature } } as unknown as TimedEvent["event"],
  });
  const rec = (id: string, requests: Recording["requests"]): Recording => ({ id, title: id, requests });

  test("a good recording has none", () => {
    expect(problems(rec("good", [
      { kind: "text", text: "q", events: [text("a"), card, state("replay"), done] },
      { kind: "partners", text: "", events: [text("b"), report("replay"), state("replay"), done] },
      { kind: "checkout", text: "", events: [text("c"), state("replay"), done] },
    ]))).toEqual([]);
  });

  test("Checkout before any card or cart, and Partners before a typed turn, are caught", () => {
    expect(problems(rec("a", [
      { kind: "text", text: "q", events: [text("a"), state("replay"), done] },
      { kind: "checkout", text: "", events: [text("c"), state("replay"), done] },
    ]))).toEqual(["request 2: Checkout comes before any card or cart"]);
    expect(problems(rec("b", [
      { kind: "partners", text: "", events: [text("a"), state("replay"), done] },
    ]))).toEqual(["request 1: Partners comes before a finished typed turn"]);
  });

  test("a token other than replay, a scripted token in a real recording, and a real signature are caught", () => {
    expect(problems(rec("c", [{ kind: "text", text: "q", events: [text("a"), state("REAL"), done] }])).length).toBe(1);
    expect(problems(rec("d", [{ kind: "text", text: "q", events: [text("a"), state("scripted-1"), done] }])).length).toBe(1);
    expect(problems(rec("e", [
      { kind: "text", text: "q", events: [text("a"), report("REAL"), state("replay"), done] },
    ])).length).toBe(1);
    // the tour (a "scripted-" id) is held to its own tokens
    expect(problems(rec("scripted-x", [{ kind: "text", text: "q", events: [text("a"), state("replay"), done] }])).length).toBe(1);
  });
});

describe("the recordings file", () => {
  test("production lists the file's recordings only: the scripted tour is not among them", () => {
    const data = file as RecordingsFile;
    expect(RECORDINGS).toEqual(data.recordings);
    expect(RECORDED_ON).toBe(data.recorded_on);
    expect(RECORDINGS.some(isScripted)).toBe(false);
    expect(isScripted(SCRIPTED_TOUR)).toBe(true);
  });
});

test("duration sums each request's last event time, and formatDuration writes m:ss", () => {
  const rec: Recording = {
    id: "x", title: "x",
    requests: [
      { kind: "text", text: "a", events: [{ t: 0, event: { type: "step", label: "s" } }, { t: 41_500, event: { type: "done", cost_usd: 0 } }] },
      { kind: "checkout", text: "", events: [{ t: 30_500, event: { type: "done", cost_usd: 0 } }] },
    ],
  };
  expect(duration(rec)).toBe(72);
  expect(duration({ id: "e", title: "e", requests: [{ kind: "text", text: "", events: [] }] })).toBe(0);
  expect(formatDuration(72)).toBe("1:12");
  expect(formatDuration(5)).toBe("0:05");
  expect(formatDuration(59.6)).toBe("1:00");
  expect(formatDuration(0)).toBe("0:00");
  expect(formatDuration(600)).toBe("10:00");
  const last = SCRIPTED_TOUR.requests.reduce((n, r) => n + (r.events.at(-1)?.t ?? 0), 0);
  expect(duration(SCRIPTED_TOUR)).toBe(last / 1000);
});

test("the photos to try are the two spare example photos", () => {
  expect(PHOTOS_TO_TRY.map((p) => p.photo)).toEqual(["examples/helmet.jpg", "examples/dinosaurs.jpg"]);
  for (const p of PHOTOS_TO_TRY) expect(p.label).not.toMatch(/'/); // copy uses the curly apostrophe
});
