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

/** `polygon(…)` with `n + 1` points per side, each pulled in from the edge by up to `amp` px. */
export function deckle(seed: number, amp = DECKLE_SMALL, n = 64): string {
  const r = rng(seed);
  const pts: string[] = [];
  const j = () => (r() * amp).toFixed(2);
  const at = (i: number) => ((i / n) * 100).toFixed(2);
  for (let i = 0; i <= n; i++) pts.push(`${at(i)}% ${j()}px`);
  for (let i = 0; i <= n; i++) pts.push(`calc(100% - ${j()}px) ${at(i)}%`);
  for (let i = n; i >= 0; i--) pts.push(`${at(i)}% calc(100% - ${j()}px)`);
  for (let i = n; i >= 0; i--) pts.push(`${j()}px ${at(i)}%`);
  return `polygon(${pts.join(",")})`;
}
