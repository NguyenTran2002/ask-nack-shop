import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import * as audio from "./audio";
import { FakeAudioContext, lent, stubAudio } from "../test/audio";

// The engine as the fake made it, so a test can look at what was asked of it.
const fake = (c: AudioContext | null) => c as unknown as FakeAudioContext;
const startFilmAudio = () => fake(audio.startFilmAudio());
const lendFilmAudio = () => fake(audio.lendFilmAudio());
const wakeFilmAudio = () => fake(audio.wakeFilmAudio());
const { stopFilmAudio } = audio;

/** A fresh copy of the module, as a page that has made no context yet. */
async function freshPage() {
  vi.resetModules();
  return import("./audio");
}

beforeEach(() => {
  stubAudio();
});

afterEach(() => {
  stopFilmAudio();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  delete (navigator as { audioSession?: unknown }).audioSession;
});

describe("the sound engine Flow lends the film", () => {
  test("startFilmAudio makes a context, wakes it with one silent sample, and lends it", () => {
    const ctx = startFilmAudio();
    expect(FakeAudioContext.made).toHaveLength(1);
    const made = FakeAudioContext.made[0];
    expect(ctx).toBe(made);
    expect(made.options).toEqual({ latencyHint: "playback" });
    expect(made.resume).toHaveBeenCalledTimes(1);
    // One sample of silence, played now: what unlocks the output on iOS. Nothing audible.
    expect(made.createBuffer).toHaveBeenCalledWith(1, 1, made.sampleRate);
    expect(made.sources).toHaveLength(1);
    expect(made.sources[0].buffer).toBe(made.createBuffer.mock.results[0].value);
    expect(made.sources[0].connect).toHaveBeenCalledWith(made.destination);
    expect(made.sources[0].start).toHaveBeenCalledWith(0);
    expect(lent()).toBe(made);
  });

  test("where the browser has an audio session, it is set to playback before the context is made", () => {
    const order: string[] = [];
    const session = { set type(v: string) { order.push(`type=${v}`); } };
    Object.defineProperty(navigator, "audioSession", { configurable: true, value: session });
    FakeAudioContext.onMake = () => order.push("context");
    startFilmAudio();
    expect(order).toEqual(["type=playback", "context"]);
  });

  test("each start is a fresh engine: the one lent before is closed", () => {
    const first = startFilmAudio()!;
    const second = startFilmAudio()!;
    expect(second).not.toBe(first);
    expect(first.close).toHaveBeenCalledTimes(1);
    expect(lent()).toBe(second);
  });

  test("lendFilmAudio lends one asleep, once; wakeFilmAudio wakes that one", () => {
    const ctx = lendFilmAudio()!;
    expect(lendFilmAudio()).toBe(ctx);
    expect(FakeAudioContext.made).toHaveLength(1);
    expect(ctx.resume).not.toHaveBeenCalled();
    expect(lent()).toBe(ctx);

    expect(wakeFilmAudio()).toBe(ctx);
    expect(FakeAudioContext.made).toHaveLength(1);
    expect(ctx.resume).toHaveBeenCalledTimes(1);
    expect(ctx.sources).toHaveLength(1);
  });

  test("wakeFilmAudio with nothing lent makes one and wakes it", () => {
    const ctx = wakeFilmAudio()!;
    expect(FakeAudioContext.made).toHaveLength(1);
    expect(ctx.resume).toHaveBeenCalledTimes(1);
    expect(lent()).toBe(ctx);
  });

  test("warmFilmAudio wakes the browser's audio ahead of the click: one context, closed at once, lending nothing", async () => {
    const page = await freshPage();
    page.warmFilmAudio();
    expect(FakeAudioContext.made).toHaveLength(1);
    const warm = FakeAudioContext.made[0];
    expect(warm.close).toHaveBeenCalledTimes(1);
    expect(warm.resume).not.toHaveBeenCalled();
    expect(warm.sources).toHaveLength(0);
    expect("flowFilmAudio" in window).toBe(false);
    // Once per page.
    page.warmFilmAudio();
    expect(FakeAudioContext.made).toHaveLength(1);
    // The click still makes a fresh engine of its own.
    const ctx = page.startFilmAudio();
    expect(FakeAudioContext.made).toHaveLength(2);
    expect(ctx).toBe(FakeAudioContext.made[1]);
    expect(FakeAudioContext.made[1].close).not.toHaveBeenCalled();
    page.stopFilmAudio();
  });

  test("warmFilmAudio does nothing once the page has made an engine, or without Web Audio", async () => {
    let page = await freshPage();
    page.startFilmAudio();
    page.stopFilmAudio();
    page.warmFilmAudio();
    expect(FakeAudioContext.made).toHaveLength(1);

    page = await freshPage();
    vi.stubGlobal("AudioContext", undefined);
    expect(() => page.warmFilmAudio()).not.toThrow();
    page = await freshPage();
    vi.stubGlobal("AudioContext", class { constructor() { throw new Error("no"); } });
    expect(() => page.warmFilmAudio()).not.toThrow();
  });

  test("stopFilmAudio closes the engine and takes it back; again, it does nothing", () => {
    const ctx = startFilmAudio()!;
    stopFilmAudio();
    expect(ctx.close).toHaveBeenCalledTimes(1);
    expect("flowFilmAudio" in window).toBe(false);
    stopFilmAudio();
    expect(ctx.close).toHaveBeenCalledTimes(1);
  });

  test("a browser without Web Audio, or one that refuses a context, lends nothing", () => {
    vi.stubGlobal("AudioContext", undefined);
    expect(startFilmAudio()).toBeNull();
    expect("flowFilmAudio" in window).toBe(false);

    vi.stubGlobal("AudioContext", class { constructor() { throw new Error("no"); } });
    expect(startFilmAudio()).toBeNull();
    expect(lendFilmAudio()).toBeNull();
    expect("flowFilmAudio" in window).toBe(false);
  });

  test("an older Safari's prefixed context is used when the plain one is missing", () => {
    vi.stubGlobal("AudioContext", undefined);
    vi.stubGlobal("webkitAudioContext", FakeAudioContext);
    expect(startFilmAudio()).toBe(FakeAudioContext.made[0]);
  });

  test("a resume or a silent sample that throws is not the visitor's problem", () => {
    FakeAudioContext.onMake = (c) => {
      c.resume.mockImplementation(() => Promise.reject(new Error("not allowed")));
      c.createBufferSource.mockImplementation(() => { throw new Error("no"); });
    };
    expect(() => startFilmAudio()).not.toThrow();
    expect(lent()).toBe(FakeAudioContext.made[0]);
  });
});
