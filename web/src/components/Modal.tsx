// The modal shell: a large deckled washi sheet laid over the page on a veil of paper, for the product detail view and
// the shopper's photo at full size (styles/detail.css). A dialog with a label: focus moves into it (its heading, or the
// element `initialFocus` names) and stays in it (Tab wraps), and goes back to where it was when the sheet leaves.
// Escape, the Close button and a click on the veil close it. The page behind it is App's to make inert and still (the
// thread stops scrolling); Escape is this sheet's alone while it is open, so it never also closes the side sheet.
// It drifts in and settles; leaving (`leaving`), it lifts away while the veil clears, and focus is already back.
import { useEffect, useLayoutEffect, useRef, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { Paper } from "../paper/Paper";
import { CloseIcon } from "./Icons";
import "../styles/detail.css";

export interface ModalProps {
  /** The id of the element that names the dialog (its heading). */
  labelledBy: string;
  onClose: () => void;
  /** It is leaving: it lifts away and takes no input; focus has gone back. */
  leaving?: boolean;
  /** Where focus goes when it opens; by default the element with `data-autofocus`, else the sheet. */
  initialFocus?: RefObject<HTMLElement | null>;
  /** Where focus goes back to when the element focused before it is gone (the message box). */
  fallbackFocus?: RefObject<HTMLElement | null>;
  className?: string;
  seed?: number;
  closeLabel?: string;
  children: ReactNode;
}

const FOCUSABLE = "a[href], button:not([disabled]), input:not([disabled]), [tabindex]:not([tabindex='-1'])";

export function Modal({
  labelledBy, onClose, leaving = false, initialFocus, fallbackFocus, className, seed = 523, closeLabel = "Close", children,
}: ModalProps) {
  const sheet = useRef<HTMLElement>(null);
  const before = useRef<Element | null>(null);
  const restored = useRef(false);

  // In on open: the heading (a place to start reading) unless told otherwise. Idempotent, as StrictMode and Fast
  // Refresh run it twice (setup, cleanup, setup): each setup arms the way back again, and keeps the element focus came
  // from unless focus is already inside the sheet (a second setup after the first moved it there).
  useLayoutEffect(() => {
    restored.current = false;
    const active = document.activeElement;
    if (!sheet.current?.contains(active)) before.current = active;
    const target = initialFocus?.current ?? sheet.current?.querySelector<HTMLElement>("[data-autofocus]") ?? sheet.current;
    target?.focus({ preventScroll: true });
    return () => restore();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Back out as soon as it starts to leave (the page behind is no longer inert by then).
  useLayoutEffect(() => {
    if (leaving) restore();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [leaving]);

  function restore() {
    if (restored.current) return;
    restored.current = true;
    // Only somewhere focus can go: connected, outside the sheet, not inside an inert page (StrictMode's simulated
    // unmount runs while the page behind is still inert, and must leave focus where it is).
    const usable = (el: Element | null | undefined): el is HTMLElement =>
      el instanceof HTMLElement && el !== document.body && el.isConnected && !sheet.current?.contains(el) && !el.closest("[inert]");
    const back = before.current;
    const fallback = fallbackFocus?.current;
    (usable(back) ? back : usable(fallback) ? fallback : null)?.focus({ preventScroll: true });
  }

  // Escape closes this sheet only: caught on the way down, before the page's own Escape (the side sheet's) hears it.
  useEffect(() => {
    if (leaving) return;
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape" || e.isComposing) return;
      e.stopPropagation();
      e.preventDefault();
      onClose();
    };
    document.addEventListener("keydown", onKey, true);
    return () => document.removeEventListener("keydown", onKey, true);
  }, [leaving, onClose]);

  // Tab and Shift+Tab wrap inside the sheet.
  const onKeyDown = (e: KeyboardEvent<HTMLElement>) => {
    if (e.key !== "Tab" || !sheet.current) return;
    const items = [...sheet.current.querySelectorAll<HTMLElement>(FOCUSABLE)].filter((el) => !el.closest("[hidden], [inert]"));
    if (items.length === 0) {
      e.preventDefault();
      return;
    }
    const first = items[0];
    const last = items[items.length - 1];
    const at = document.activeElement;
    if (e.shiftKey && (at === first || at === sheet.current)) {
      e.preventDefault();
      last.focus();
    } else if (!e.shiftKey && at === last) {
      e.preventDefault();
      first.focus();
    }
  };

  return (
    <div className="detail-layer" data-leaving={leaving || undefined} inert={leaving || undefined}>
      <div className="detail-veil" aria-hidden="true" onClick={onClose} />
      <Paper
        as="section"
        seed={seed}
        large
        ref={sheet}
        className={className ? `detail ${className}` : "detail"}
        role="dialog"
        aria-modal="true"
        aria-labelledby={labelledBy}
        tabIndex={-1}
        onKeyDown={onKeyDown}
      >
        <button type="button" className="detail-close" aria-label={closeLabel} onClick={onClose}>
          <CloseIcon />
        </button>
        {children}
      </Paper>
    </div>
  );
}
