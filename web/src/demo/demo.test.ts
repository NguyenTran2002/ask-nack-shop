import { describe, expect, test } from "vitest";
import file from "./recordings.json";
import { initialConversation, reduce } from "../state/conversation";
import { duration, formatDuration, isScripted, PHOTOS_TO_TRY, RECORDED_ON, RECORDINGS } from "./index";
import { SCRIPTED_TOUR } from "./scripted";
import type { Recording, RecordingsFile } from "./types";

// The real recordings (recordings.json, made by web/scripts/record_demos.py) and the scripted tour, which comes in through
// the scripted chunk (demo/load.ts), never the main bundle. Every one of them must play as a live turn would.
const ALL: Recording[] = [...RECORDINGS, SCRIPTED_TOUR];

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

  test("no event carries a real state token", () => {
    const tokens = rec.requests.flatMap((r) => r.events.flatMap(({ event }) => (event.type === "state" ? [event.state] : [])));
    expect(tokens.length).toBeGreaterThan(0);
    for (const token of tokens) expect(token === "replay" || token.startsWith("scripted-")).toBe(true);
  });

  test("events keep their order in time", () => {
    for (const r of rec.requests) {
      const times = r.events.map((e) => e.t);
      expect(times).toEqual([...times].sort((a, b) => a - b));
    }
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
