import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { playEvents, type TimedEvent } from "./player";
import type { ApiEvent } from "./types";

const events: TimedEvent[] = [
  { t: 0, event: { type: "step", label: "a" } },
  { t: 500, event: { type: "text", delta: "b" } },
  { t: 1200, event: { type: "done", cost_usd: 0 } },
];

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "performance"] });
});
afterEach(() => {
  vi.useRealTimers();
});

test("playEvents delivers events at their recorded times", async () => {
  const got: ApiEvent[] = [];
  const p = playEvents(events, (e) => got.push(e), new AbortController().signal);
  expect(got).toHaveLength(1);
  await vi.advanceTimersByTimeAsync(499);
  expect(got).toHaveLength(1);
  await vi.advanceTimersByTimeAsync(1);
  expect(got).toHaveLength(2);
  await vi.advanceTimersByTimeAsync(700);
  expect(got).toHaveLength(3);
  expect(await p).toBe("ended");
});

test("playEvents with speed 2 halves the waits", async () => {
  const got: ApiEvent[] = [];
  const p = playEvents(events, (e) => got.push(e), new AbortController().signal, { speed: 2 });
  await vi.advanceTimersByTimeAsync(250);
  expect(got).toHaveLength(2);
  await vi.advanceTimersByTimeAsync(349);
  expect(got).toHaveLength(2);
  await vi.advanceTimersByTimeAsync(1);
  expect(got).toHaveLength(3);
  expect(await p).toBe("ended");
});

test("playEvents with an already-aborted signal delivers nothing and resolves 'aborted'", async () => {
  const got: ApiEvent[] = [];
  const ac = new AbortController();
  ac.abort();
  expect(await playEvents(events, (e) => got.push(e), ac.signal)).toBe("aborted");
  await vi.advanceTimersByTimeAsync(2000);
  expect(got).toHaveLength(0);
});

test("playEvents stops delivering due events when the signal aborts inside a callback", async () => {
  const due: TimedEvent[] = [
    { t: 0, event: { type: "step", label: "a" } },
    { t: 0, event: { type: "text", delta: "b" } },
    { t: 0, event: { type: "text", delta: "c" } },
  ];
  const got: ApiEvent[] = [];
  const ac = new AbortController();
  const p = playEvents(due, (e) => {
    got.push(e);
    ac.abort();
  }, ac.signal);
  expect(await p).toBe("aborted");
  await vi.advanceTimersByTimeAsync(2000);
  expect(got).toHaveLength(1);
});

test("playEvents stops early when aborted and resolves 'aborted'", async () => {
  const got: ApiEvent[] = [];
  const ac = new AbortController();
  const p = playEvents(events, (e) => got.push(e), ac.signal);
  await vi.advanceTimersByTimeAsync(600);
  ac.abort();
  expect(await p).toBe("aborted");
  await vi.advanceTimersByTimeAsync(2000);
  expect(got).toHaveLength(2);
});
