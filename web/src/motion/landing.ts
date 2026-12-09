// When the pieces under an answer land: the tags, "+N more" and the partner suggestion, one after another, once the
// answer has begun to soak in (the look spec: 350 ms after the answer, 80 ms apart).

/** Pieces land this long after the answer appears, */
export const LAND_AFTER_MS = 350;
/** and this long after one another. */
export const LAND_APART_MS = 80;
/** How long a piece takes to settle once it lands (`settle-rest`, 0.9 s soak). */
export const SETTLE_MS = 900;

/**
 * Each piece's delay, in ms from the moment it first renders: `LAND_AFTER_MS` after the answer appeared (`since`),
 * `LAND_APART_MS` after the piece before it, and never in the past. Pieces that arrive with the answer (the live API
 * sends them together) land 350 ms after it, 80 ms apart; one that arrives later lands at once. A key keeps its first
 * answer, so a re-render never moves a landing that has begun.
 */
export function landingClock(since: number, now: () => number = () => performance.now()): (key: string) => number {
  const delays = new Map<string, number>();
  let last = -Infinity;
  return (key) => {
    const known = delays.get(key);
    if (known !== undefined) return known;
    const t = now();
    const land = Math.max(t, since + LAND_AFTER_MS, last + LAND_APART_MS);
    last = land;
    const delay = Math.round(land - t);
    delays.set(key, delay);
    return delay;
  };
}
