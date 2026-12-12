// A stand-in for the browser's AudioContext (jsdom has none), for the tests of the sound engine Flow lends the film
// (film/audio.ts). Every context made is kept in `made`, with what was asked of it.
import { vi } from "vitest";

export interface FakeSource { buffer: unknown; connect: ReturnType<typeof vi.fn>; start: ReturnType<typeof vi.fn> }

export class FakeAudioContext {
  static made: FakeAudioContext[] = [];
  /** Called as each context is made, before it is returned: a test can record the moment or change its behaviour. */
  static onMake: ((c: FakeAudioContext) => void) | null = null;
  state: "suspended" | "running" | "closed" = "suspended";
  sampleRate = 48_000;
  destination = { kind: "destination" };
  sources: FakeSource[] = [];
  /** The event being dispatched when it was made (jsdom keeps `window.event`), so a test can tell it was in a click. */
  madeDuring: string | undefined;
  resume = vi.fn(() => {
    if (this.state !== "closed") this.state = "running";
    return Promise.resolve();
  });
  close = vi.fn(() => {
    this.state = "closed";
    return Promise.resolve();
  });
  createBuffer = vi.fn((channels: number, length: number, rate: number) => ({ channels, length, rate }));
  createBufferSource = vi.fn(() => {
    const s: FakeSource = { buffer: null, connect: vi.fn(), start: vi.fn() };
    this.sources.push(s);
    return s;
  });
  constructor(public options?: unknown) {
    this.madeDuring = (window as Window & { event?: Event }).event?.type;
    FakeAudioContext.made.push(this);
    FakeAudioContext.onMake?.(this);
  }
}

/** Puts the fake in place of `AudioContext` (undo with `vi.unstubAllGlobals()`), with no contexts made yet. */
export function stubAudio(): void {
  FakeAudioContext.made = [];
  FakeAudioContext.onMake = null;
  vi.stubGlobal("AudioContext", FakeAudioContext);
}

/** What Flow lends the film right now. */
export function lent(): unknown {
  return (window as Window & { flowFilmAudio?: unknown }).flowFilmAudio;
}
