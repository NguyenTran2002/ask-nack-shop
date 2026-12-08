// "Calm" is reduced motion: the system setting, or the page's own `rm` or `still` class on <html>.
import { useSyncExternalStore } from "react";

const QUERY = "(prefers-reduced-motion: reduce)";
const CLASSES = ["rm", "still"];

export function isCalm(): boolean {
  const system = typeof window.matchMedia === "function" && window.matchMedia(QUERY).matches;
  const classes = document.documentElement.classList;
  return system || CLASSES.some((c) => classes.contains(c));
}

function subscribe(notify: () => void): () => void {
  const media = typeof window.matchMedia === "function" ? window.matchMedia(QUERY) : null;
  media?.addEventListener("change", notify);
  const observer = new MutationObserver(notify);
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
  return () => {
    media?.removeEventListener("change", notify);
    observer.disconnect();
  };
}

/** `isCalm`, kept live: the component re-renders when the setting or the class changes. */
export function useCalm(): boolean {
  return useSyncExternalStore(subscribe, isCalm, () => false);
}
