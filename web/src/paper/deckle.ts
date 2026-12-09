// Torn (deckled) paper edges: a jittered clip-path polygon, the same for a seed on every render.
// Ported from the approved mockup (flow-look-a-v2.src.html, `rng` and `deckle`).

/** Jitter in px for slips, tags and the composer. */
export const DECKLE_SMALL = 1.7;
/** Jitter in px for the large sheets: the cart, partner offers and the confirmation. */
export const DECKLE_LARGE = 2.6;

/** A small seeded random generator (mulberry32): the same seed always gives the same edge. */
function rng(seed: number): () => number {
  let s = seed >>> 0;
  return () => {
    s |= 0;
    s = (s + 0x6d2b79f5) | 0;
    let t = Math.imul(s ^ (s >>> 15), 1 | s);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** The mockup's points per side, for every piece. */
const POINTS = 64;
/** The spacing of the large sheet's top edge in the mockup (440 px over 64 steps): no side of a large piece is torn coarser. */
const DECKLE_STEP = 440 / POINTS;

/** Points per side for a piece `width` × `height` px: the mockup's 64, or more on a side long enough to need them. */
export function decklePoints(width: number, height: number): { x: number; y: number } {
  const per = (length: number) => Math.max(POINTS, Math.round(length / DECKLE_STEP));
  return { x: per(width), y: per(height) };
}

/** `polygon(…)` with `nx + 1` points along the top and bottom and `ny + 1` down each side, each pulled in from the edge
 *  by up to `amp` px. With 64 a side it draws the mockup's edge for the seed. */
export function deckle(seed: number, amp = DECKLE_SMALL, nx = POINTS, ny = nx): string {
  const r = rng(seed);
  const pts: string[] = [];
  const j = () => (r() * amp).toFixed(2);
  const at = (i: number, n: number) => ((i / n) * 100).toFixed(2);
  for (let i = 0; i <= nx; i++) pts.push(`${at(i, nx)}% ${j()}px`);
  for (let i = 0; i <= ny; i++) pts.push(`calc(100% - ${j()}px) ${at(i, ny)}%`);
  for (let i = nx; i >= 0; i--) pts.push(`${at(i, nx)}% calc(100% - ${j()}px)`);
  for (let i = ny; i >= 0; i--) pts.push(`${j()}px ${at(i, ny)}%`);
  return `polygon(${pts.join(",")})`;
}
