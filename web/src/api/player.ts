// Plays recorded events on the same callback as a live stream, keeping their original timing.
import type { StreamOutcome } from "./client";
import type { ApiEvent } from "./types";

/** `t`: milliseconds after the request started. */
export interface TimedEvent { t: number; event: ApiEvent }

/** Play `events` in order; resolves "ended" after the last one, or "aborted" when `signal` fires. `speed` divides every `t`. */
export function playEvents(
  events: TimedEvent[],
  onEvent: (e: ApiEvent) => void,
  signal: AbortSignal,
  opts: { speed?: number } = {},
): Promise<StreamOutcome> {
  const speed = opts.speed ?? 1;
  return new Promise((resolve) => {
    if (signal.aborted) return resolve("aborted");
    const start = performance.now();
    let i = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const stop = () => {
      clearTimeout(timer);
      resolve("aborted");
    };
    signal.addEventListener("abort", stop, { once: true });
    const tick = () => {
      const elapsed = performance.now() - start;
      while (i < events.length && !signal.aborted && events[i].t / speed <= elapsed) onEvent(events[i++].event);
      if (signal.aborted) return; // the abort listener has resolved "aborted" and cleared the timer
      if (i >= events.length) {
        signal.removeEventListener("abort", stop);
        resolve("ended");
        return;
      }
      timer = setTimeout(tick, Math.max(0, events[i].t / speed - elapsed));
    };
    tick();
  });
}
