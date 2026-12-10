import { describe, expect, test } from "vitest";
import type { ChatMessage } from "../api/types";
import { initialConversation, reduce, type Conversation } from "./conversation";
import { buildRequest, MAX_CITATIONS, toMessages, trimHistory } from "./history";

function finished(conv: Conversation, id: string, kind: "text" | "partners" | "checkout", text: string, answer: string, citations: string[] = [], photo?: { preview: string; data: string }, state?: string): Conversation {
  let c = reduce(conv, { type: "send", turn: { id, kind, text, photo } });
  c = reduce(c, { type: "event", id, event: { type: "text", delta: answer } });
  for (const p of citations) c = reduce(c, { type: "event", id, event: { type: "citation", product_id: p, catalog: "project-2020" } });
  if (state) c = reduce(c, { type: "event", id, event: { type: "state", state } });
  return reduce(c, { type: "event", id, event: { type: "done", cost_usd: 0 } });
}

describe("toMessages", () => {
  test("toMessages pairs each finished turn with its answer and citations", () => {
    const c = finished(initialConversation, "t1", "text", "Q", "A", ["B1"]);
    expect(toMessages(c.turns)).toEqual([
      { role: "user", content: "Q" },
      { role: "assistant", content: "A", citations: ["B1"] },
    ]);
  });

  test("toMessages skips failed and unfinished turns", () => {
    let c = finished(initialConversation, "t1", "text", "Q", "A");
    c = reduce(c, { type: "send", turn: { id: "t2", kind: "text", text: "bad" } });
    c = reduce(c, { type: "event", id: "t2", event: { type: "error", code: "internal", message: "x" } });
    c = reduce(c, { type: "send", turn: { id: "t3", kind: "text", text: "pending" } });
    expect(toMessages(c.turns).map((m) => m.content)).toEqual(["Q", "A"]);
  });

  test("pressed turns carry their kind and empty content; typed turns and answers carry no kind", () => {
    let c = finished(initialConversation, "t1", "text", "Q", "A");
    c = finished(c, "t2", "partners", "", "P");
    const m = toMessages(c.turns);
    expect(m[0]).not.toHaveProperty("kind");
    expect(m[1]).not.toHaveProperty("kind");
    expect(m[2]).toEqual({ role: "user", content: "", kind: "partners" });
    expect(m[3]).not.toHaveProperty("kind");
  });

  test("an answer takes its turn's record along, as received, and a typed question its photo", () => {
    const photo = { preview: "blob:q", data: "PHOTO" };
    let c = finished(initialConversation, "t1", "text", "Q", "A", ["B1"], photo);
    c = reduce(c, { type: "send", turn: { id: "t2", kind: "partners", text: "", photo } });
    c = reduce(c, { type: "event", id: "t2", event: { type: "text", delta: "P" } });
    c = reduce(c, { type: "event", id: "t2", event: { type: "state", state: "S2", record: "REC2" } });
    c = reduce(c, { type: "event", id: "t2", event: { type: "done", cost_usd: 0 } });
    expect(toMessages(c.turns)).toEqual([
      { role: "user", content: "Q", photo: "PHOTO" },
      { role: "assistant", content: "A", citations: ["B1"] },
      { role: "user", content: "", kind: "partners" }, // a press never carries a photo
      { role: "assistant", content: "P", record: "REC2" },
    ]);
  });

  test("a turn without a record, or after an order, sends none", () => {
    let c = finished(initialConversation, "t1", "text", "Q", "A", [], undefined, "S1");
    expect(toMessages(c.turns)[1]).not.toHaveProperty("record");
    c = reduce(c, { type: "send", turn: { id: "t2", kind: "text", text: "Q2" } });
    c = reduce(c, { type: "event", id: "t2", event: { type: "state", state: "S2", record: "REC" } });
    c = reduce(c, { type: "event", id: "t2", event: { type: "done", cost_usd: 0 } });
    expect(toMessages(c.turns)[3]).toEqual({ role: "assistant", content: "", record: "REC" });
    c = reduce(c, { type: "forgetRecords" });
    expect(toMessages(c.turns).some((m) => "record" in m)).toBe(false);
  });

  test("citations are capped at 20 and omitted when empty", () => {
    const ids = Array.from({ length: 25 }, (_, i) => `B${i}`);
    const c = finished(initialConversation, "t1", "text", "Q", "A", ids);
    const m = toMessages(c.turns);
    expect(m[1].citations).toEqual(ids.slice(0, MAX_CITATIONS));
    const none = toMessages(finished(initialConversation, "t1", "text", "Q", "A").turns);
    expect(none[1]).not.toHaveProperty("citations");
  });
});

const pairs = (n: number, size = 1): ChatMessage[] =>
  Array.from({ length: n }, (_, i) => [
    { role: "user", content: `q${i}`.padEnd(size, "x") } as ChatMessage,
    { role: "assistant", content: `a${i}`.padEnd(size, "x") } as ChatMessage,
  ]).flat();

describe("trimHistory", () => {
  test("trimHistory keeps ten earlier turns and the last message (21), starting with a user message", () => {
    const all = [...pairs(25), { role: "user", content: "last" } as ChatMessage];
    const out = trimHistory(all);
    expect(out).toHaveLength(21);
    expect(out[0].role).toBe("user");
    expect(out.at(-1)).toEqual({ role: "user", content: "last" });
  });

  test("trimHistory drops the oldest pairs until under 60,000 characters", () => {
    const all = [...pairs(6, 15_000), { role: "user", content: "last" } as ChatMessage];
    const out = trimHistory(all);
    expect(out.reduce((n, m) => n + m.content.length, 0)).toBeLessThanOrEqual(60_000);
    expect(out[0].role).toBe("user");
    expect(out.at(-1)?.content).toBe("last");
    expect(out[0].content.startsWith("q")).toBe(true);
    expect(out.length).toBe(3); // the last pair (30,000) plus the new message; two pairs would be 60,004
  });

  test("trimHistory never drops the last message, even when it alone is over the limit", () => {
    const out = trimHistory([{ role: "user", content: "x".repeat(50_000) }]);
    expect(out).toHaveLength(1);
  });

  test("trimHistory counts citation strings like the API does (_history_chars), at the boundary", () => {
    const cited = (ids: string[]): ChatMessage[] => [
      { role: "user", content: "x".repeat(10) },
      { role: "assistant", content: "y".repeat(10), citations: ids },
      { role: "user", content: "last" },
    ];
    // total = 10 + 10 + 4 + citation characters
    const ids = ["B000000001", "B000000002"]; // 20 characters
    expect(trimHistory(cited(ids), 20, 44)).toHaveLength(3); // exactly at the limit: kept
    expect(trimHistory(cited(ids), 20, 43)).toEqual([{ role: "user", content: "last" }]); // one over: the oldest pair goes
    expect(trimHistory(cited([]), 20, 43)).toHaveLength(3); // without citations the same limit holds
  });

  test("trimHistory with a long conversation of cited answers stays under the API's limit", () => {
    const all: ChatMessage[] = [];
    for (let i = 0; i < 12; i++) {
      all.push({ role: "user", content: "q".repeat(1_000) });
      all.push({ role: "assistant", content: "a".repeat(1_000), citations: Array.from({ length: 20 }, () => "B".repeat(200)) });
    }
    all.push({ role: "user", content: "last" });
    const out = trimHistory(all);
    const apiChars = out.reduce((n, m) => n + m.content.length + (m.citations ?? []).reduce((k, c) => k + c.length, 0), 0);
    expect(apiChars).toBeLessThanOrEqual(60_000);
    expect(out.at(-1)?.content).toBe("last");
  });

  test("trimHistory counts neither a record nor a photo toward the characters", () => {
    const all: ChatMessage[] = [
      { role: "user", content: "q", photo: "P".repeat(100_000) },
      { role: "assistant", content: "a", record: "R".repeat(100_000) },
      { role: "user", content: "last" },
    ];
    expect(trimHistory(all)).toEqual(all);
  });

  test("trimHistory leaves a short history alone", () => {
    const all = pairs(3);
    expect(trimHistory(all)).toEqual(all);
  });
});

describe("buildRequest", () => {
  test("buildRequest routes partners to /api/partners and the rest to /api/chat, with the state and the turn's photo", () => {
    let c = finished(initialConversation, "t1", "text", "Q", "A", ["B1"], undefined, "S1");
    c = reduce(c, { type: "send", turn: { id: "t2", kind: "partners", text: "", photo: { preview: "blob:x", data: "AAAA" } } });
    const p = buildRequest(c, "t2");
    expect(p.endpoint).toBe("partners");
    expect(p.body).toEqual({
      messages: [
        { role: "user", content: "Q" },
        { role: "assistant", content: "A", citations: ["B1"] },
        { role: "user", content: "", kind: "partners" },
      ],
      state: "S1",
      photo: "AAAA",
    });
    c = reduce(c, { type: "send", turn: { id: "t3", kind: "text", text: "next" } });
    const chat = buildRequest(c, "t3");
    expect(chat.endpoint).toBe("chat");
    expect(chat.body.photo).toBeUndefined();
    expect("photo" in chat.body).toBe(false);
    expect(chat.body.messages.at(-1)).toEqual({ role: "user", content: "next" });
  });

  test("buildRequest sends this turn's photo at the top only, and earlier turns' photos and records on their messages", () => {
    const first = { preview: "blob:1", data: "ONE" };
    let c = finished(initialConversation, "t1", "text", "Q", "A", [], first, "S1");
    c = reduce(c, { type: "send", turn: { id: "t2", kind: "text", text: "Q2", photo: { preview: "blob:2", data: "TWO" } } });
    c = reduce(c, { type: "event", id: "t2", event: { type: "state", state: "S2", record: "R2" } });
    c = reduce(c, { type: "event", id: "t2", event: { type: "done", cost_usd: 0 } });
    c = reduce(c, { type: "send", turn: { id: "t3", kind: "text", text: "Q3", photo: { preview: "blob:3", data: "THREE" } } });
    expect(buildRequest(c, "t3").body).toEqual({
      messages: [
        { role: "user", content: "Q", photo: "ONE" },
        { role: "assistant", content: "A" },
        { role: "user", content: "Q2", photo: "TWO" },
        { role: "assistant", content: "", record: "R2" },
        { role: "user", content: "Q3" },
      ],
      state: "S2",
      photo: "THREE",
    });
  });

  test("a Partners press sends the typed question's photo once: on the question, or on top when it was trimmed away", () => {
    const photo = { preview: "blob:q", data: "QPHOTO" };
    let c = finished(initialConversation, "t1", "text", "Q", "A", [], photo, "S1");
    c = reduce(c, { type: "send", turn: { id: "t2", kind: "partners", text: "", photo } });
    const once = buildRequest(c, "t2").body;
    expect(once.messages[0]).toEqual({ role: "user", content: "Q", photo: "QPHOTO" });
    expect("photo" in once).toBe(false);
    expect(JSON.stringify(once).split("QPHOTO")).toHaveLength(2);
    // Ten later turns push the question out of the history: the photo goes on top again.
    let long = finished(initialConversation, "t1", "text", "Q", "A", [], photo, "S1");
    for (let i = 0; i < 10; i++) long = finished(long, `p${i}`, "partners", "", `P${i}`);
    long = reduce(long, { type: "send", turn: { id: "last", kind: "partners", text: "", photo } });
    const top = buildRequest(long, "last").body;
    expect(top.messages.some((m) => m.photo)).toBe(false);
    expect(top.photo).toBe("QPHOTO");
  });

  test("buildRequest leaves the state out until there is one, and excludes the turn's later siblings", () => {
    const c = reduce(initialConversation, { type: "send", turn: { id: "t1", kind: "text", text: "Q" } });
    const r = buildRequest(c, "t1");
    expect("state" in r.body).toBe(false);
    expect(r.body.messages).toEqual([{ role: "user", content: "Q" }]);
  });

  test("buildRequest for a retried older turn sees only the history before it", () => {
    let c = finished(initialConversation, "t1", "text", "Q1", "A1");
    c = finished(c, "t2", "text", "Q2", "A2");
    expect(buildRequest(c, "t1").body.messages).toEqual([{ role: "user", content: "Q1" }]);
  });

  test("buildRequest trims a long history", () => {
    let c = initialConversation;
    for (let i = 0; i < 25; i++) c = finished(c, `t${i}`, "text", `q${i}`, `a${i}`);
    c = reduce(c, { type: "send", turn: { id: "last", kind: "text", text: "now" } });
    const m = buildRequest(c, "last").body.messages;
    expect(m.length).toBe(21); // ten earlier turns and this one
    expect(m[0].role).toBe("user");
    expect(m.at(-1)?.content).toBe("now");
  });
});
