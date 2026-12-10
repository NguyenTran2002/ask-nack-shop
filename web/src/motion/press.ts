// The tap (motion.css, `tap-pulse`): a ring of ink opens where a pressable piece is pressed. CSS draws it from the
// class `.is-tapped` and the point `--tap-x` / `--tap-y`; this sets both, at the pointer on pointerdown and at the
// centre for Enter or Space (the keyboard's press), and takes the class off once the ring has faded. The piece itself
// is never animated, so a tap can't disturb its own animations. One listener set for the whole page (App installs it).

/** Every piece a tap rings: the same list as motion.css's tap rules (a test keeps them equal). A press on something
 *  inside one (a tag's title button) rings the piece. */
export const PRESSABLE = [
  ".pill", ".place", ".continue", ".note-action", ".dv-retry", ".more-tags", ".more-offers", ".tag", "button.mini",
  "button.line-slip", ".q-print", "button.c-chip-mount", "li.line", ".og-head", "li.offer",
].join(", ");

/** How long `.is-tapped` stays: the ring (500 ms) and a little room. */
export const TAP_MS = 600;

const WAITING = ":disabled, [aria-disabled='true']";

function pieceOf(target: EventTarget | null): HTMLElement | null {
  const piece = target instanceof Element ? target.closest<HTMLElement>(PRESSABLE) : null;
  if (!piece || piece.matches(WAITING)) return null;
  // An offer's row opens the product, but its merchant link goes to the merchant: that press is not the row's.
  if (piece.matches("li.offer") && (target as Element).closest("a")) return null;
  return piece;
}

/** Ring `piece` at (x, y) px from its top left, or at its centre; a second tap restarts the ring. */
export function tap(piece: HTMLElement, at?: { x: number; y: number }, timers?: Map<HTMLElement, number>): void {
  if (at) {
    piece.style.setProperty("--tap-x", `${Math.round(at.x)}px`);
    piece.style.setProperty("--tap-y", `${Math.round(at.y)}px`);
  } else {
    piece.style.removeProperty("--tap-x");
    piece.style.removeProperty("--tap-y");
  }
  piece.classList.remove("is-tapped");
  void piece.offsetWidth; // restart the ring
  piece.classList.add("is-tapped");
  if (!timers) return;
  window.clearTimeout(timers.get(piece));
  timers.set(piece, window.setTimeout(() => {
    piece.classList.remove("is-tapped");
    timers.delete(piece);
  }, TAP_MS));
}

/** Listen on `doc` for presses; returns the way to stop. */
export function installPress(doc: Document = document): () => void {
  const timers = new Map<HTMLElement, number>();
  const down = (e: PointerEvent) => {
    if (e.button !== 0) return;
    const piece = pieceOf(e.target);
    if (!piece) return;
    const box = piece.getBoundingClientRect();
    tap(piece, { x: e.clientX - box.left, y: e.clientY - box.top }, timers);
  };
  const key = (e: KeyboardEvent) => {
    if ((e.key !== "Enter" && e.key !== " ") || e.repeat) return;
    const piece = pieceOf(doc.activeElement);
    if (piece) tap(piece, undefined, timers);
  };
  doc.addEventListener("pointerdown", down, true);
  doc.addEventListener("keydown", key, true);
  return () => {
    doc.removeEventListener("pointerdown", down, true);
    doc.removeEventListener("keydown", key, true);
    for (const timer of timers.values()) window.clearTimeout(timer);
  };
}
