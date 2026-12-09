// The Demo menu (Task 14): a quiet "Demo" in the page's bottom-left corner that opens a small washi popover with the
// recorded replays (each title, then how long it plays), the photos to try (spare example photos for a live question)
// and New conversation (the page's Start over). Alt+Shift+D opens and closes it from anywhere; the arrow keys move
// through it; Escape closes it before anything else hears the key (an open sheet stays open) and gives focus back to
// the button. It hides itself when it has nothing to list but New conversation (styles/demo.css). While the page clears
// for the confirmation (`active` false) it stays for its fade but is inert, closed and deaf to its shortcut, so nothing
// can start over under the order being placed.
import { useCallback, useEffect, useId, useRef, useState, type KeyboardEvent as ReactKeyboardEvent } from "react";
import { duration, formatDuration, type PhotoToTry } from "../demo";
import type { Recording } from "../demo/types";
import { Paper } from "../paper/Paper";
import "../styles/demo.css";

export interface DemoMenuProps {
  recordings: Recording[]; onPick: (r: Recording) => void; onNew: () => void;
  /** The photos to try (demo/index.ts), and what picking one does. */
  photos?: PhotoToTry[]; onPhoto?: (p: PhotoToTry) => void;
  /** False while the stage takes the conversation away (Place order's take-over): inert, closed, no shortcut. */
  active?: boolean;
}

/** A deckle of its own (the mockup's sequence, `17 + i * 37`, past the pieces it uses). */
const MENU_SEED = 17 + 14 * 37;
const ITEM = '[role="menuitem"]';

export function DemoMenu({ recordings, onPick, onNew, photos = [], onPhoto, active = true }: DemoMenuProps) {
  const [open, setOpen] = useState(false);
  if (open && !active) setOpen(false); // the take-over closes it
  const openRef = useRef(open);
  openRef.current = open;
  const button = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const menuId = useId();
  const hidden = recordings.length === 0 && photos.length === 0;

  const items = () => [...(menu.current?.querySelectorAll<HTMLElement>(ITEM) ?? [])];
  const close = useCallback((refocus: boolean) => {
    setOpen(false);
    if (refocus) button.current?.focus({ preventScroll: true });
  }, []);

  // Alt+Shift+D, from anywhere. The code, not the key: with Option held, macOS types another character.
  useEffect(() => {
    if (hidden || !active) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.code !== "KeyD" || !e.altKey || !e.shiftKey || e.ctrlKey || e.metaKey || e.repeat) return;
      e.preventDefault();
      if (openRef.current) close(true);
      else setOpen(true);
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [hidden, active, close]);

  // Open: the first item takes focus. Escape is caught on the way down (capture), so the page's own Escape (closing the
  // sheet) never hears it; a press anywhere else closes the menu and leaves focus where the press put it.
  useEffect(() => {
    if (!open) return;
    items()[0]?.focus({ preventScroll: true });
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.isComposing) return;
      e.stopPropagation();
      e.preventDefault();
      close(true);
    };
    const onDown = (e: PointerEvent) => {
      const target = e.target as Node;
      if (!menu.current?.contains(target) && !button.current?.contains(target)) close(false);
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onDown, true);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onDown, true);
    };
  }, [open, close]);

  if (hidden) return null;

  const onMenuKey = (e: ReactKeyboardEvent<HTMLDivElement>) => {
    const list = items();
    const at = list.indexOf(document.activeElement as HTMLElement);
    const moves: Record<string, number> = { ArrowDown: at + 1, ArrowUp: at - 1, Home: 0, End: list.length - 1 };
    if (e.key === "Tab") return close(false); // focus moves on, out of the menu
    const to = moves[e.key];
    if (to === undefined) return;
    e.preventDefault();
    list[(to + list.length) % list.length]?.focus();
  };
  /** An item closes the menu, then acts (the page puts focus where the action leaves the shopper). */
  const act = (fn: () => void) => () => {
    close(false);
    fn();
  };

  return (
    <div className="demo" inert={!active}>
      {open && (
        <Paper as="div" seed={MENU_SEED} ref={menu} id={menuId} className="demo-menu" role="menu" aria-label="Demo" onKeyDown={onMenuKey}>
          {recordings.length > 0 && (
            <div role="group" aria-label="Replays">
              {photos.length > 0 && <p className="demo-label" aria-hidden="true">Replays</p>}
              {recordings.map((r) => {
                const time = formatDuration(duration(r));
                return (
                  <button key={r.id} type="button" role="menuitem" tabIndex={-1} className="demo-item" aria-label={`${r.title}, ${time}`}
                    onClick={act(() => onPick(r))}>
                    <span className="demo-title">{r.title}</span>
                    <span className="demo-time">{time}</span>
                  </button>
                );
              })}
            </div>
          )}
          {photos.length > 0 && (
            <div role="group" aria-label="Photos to try">
              <p className="demo-label" aria-hidden="true">Photos to try</p>
              {photos.map((p) => (
                <button key={p.photo} type="button" role="menuitem" tabIndex={-1} className="demo-item" onClick={act(() => onPhoto?.(p))}>
                  <img className="demo-thumb" src={`${import.meta.env.BASE_URL}${p.photo}`} alt="" decoding="async" />
                  <span className="demo-title">{p.label}</span>
                </button>
              ))}
            </div>
          )}
          <div role="separator" className="demo-rule" />
          <button type="button" role="menuitem" tabIndex={-1} className="demo-item demo-new" onClick={act(onNew)}>New conversation</button>
        </Paper>
      )}
      <button
        ref={button}
        type="button"
        className="demo-entry"
        aria-haspopup="menu"
        aria-expanded={open}
        aria-controls={open ? menuId : undefined}
        onClick={() => (open ? close(true) : setOpen(true))}
      >
        Demo
      </button>
    </div>
  );
}
