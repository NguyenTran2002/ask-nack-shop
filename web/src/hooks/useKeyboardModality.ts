// Whether the shopper is moving around the page by keyboard. Tab, Shift+Tab or an arrow key that moves between controls
// turns it on (an arrow key in a text box only moves the caret, so it doesn't); any pointer press turns it off. It is
// kept on <html> as `data-modality="keyboard"`, so a stylesheet can ring the message box for keyboard users alone
// (composer.css): for someone who clicked into it or is typing, its caret says where focus is.
import { useEffect } from "react";

const MOVES = new Set(["Tab", "ArrowUp", "ArrowDown", "ArrowLeft", "ArrowRight"]);

/** A box whose arrow keys move a caret. */
const typedInto = (el: EventTarget | null) =>
  el instanceof HTMLTextAreaElement || (el instanceof HTMLInputElement && (el.type === "text" || el.type === "search")) ||
  (el instanceof HTMLElement && el.isContentEditable);

export function useKeyboardModality(): void {
  useEffect(() => {
    const root = document.documentElement;
    const onKey = (e: KeyboardEvent) => {
      if (!MOVES.has(e.key) || e.altKey || e.ctrlKey || e.metaKey) return;
      if (e.key !== "Tab" && typedInto(e.target)) return;
      if (root.dataset.modality !== "keyboard") root.dataset.modality = "keyboard";
    };
    const onPointer = () => {
      if (root.dataset.modality !== undefined) delete root.dataset.modality;
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onPointer, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onPointer, true);
      delete root.dataset.modality;
    };
  }, []);
}
