// A minute with Flow: the film's contract with Flow and the screen rule. Pure functions, no DOM work. The film (a
// separate build served under /film/) and Flow talk by postMessage on the same origin; these shapes are the contract.

declare global {
  interface ImportMetaEnv {
    /** "1" when the image was built with the film included. */
    readonly VITE_FILM?: string;
  }
}

/** The film's address, relative to Flow's base. */
export const FILM_URL = `${import.meta.env.BASE_URL}film/`;

/** True when this build includes the film. */
export function filmBuilt(env: string | undefined = import.meta.env.VITE_FILM): boolean {
  return env === "1";
}

/** The film plays on laptops, desktops and iPads: the screen's short side is at least 700 CSS px. Never by user agent. */
export function screenFits(scr: { width: number; height: number } = window.screen): boolean {
  return Math.min(scr.width, scr.height) >= 700;
}

/** The direct link: `?film`. */
export function filmRequested(search: string): boolean {
  return new URLSearchParams(search).has("film");
}

/** The search string without `film`: "" when nothing is left, else with its leading "?". */
export function withoutFilm(search: string): string {
  const params = new URLSearchParams(search);
  params.delete("film");
  const rest = params.toString();
  return rest ? `?${rest}` : "";
}

/** A text box in the window, in CSS px. */
export interface Box { x: number; y: number; w: number; h: number; fontSize: number; fontWeight: number }

/** Film to Flow. */
export type FilmEvent =
  | { event: "ready" }
  | { event: "playing" }
  | { event: "handoff"; word: Box; tag: Box }
  | { event: "done" }
  | { event: "close" }
  | { event: "error"; reason: string };

const BOX_KEYS = ["x", "y", "w", "h", "fontSize", "fontWeight"] as const;

function asBox(v: unknown): Box | null {
  if (typeof v !== "object" || v === null) return null;
  const r = v as Record<string, unknown>;
  for (const k of BOX_KEYS) {
    if (typeof r[k] !== "number" || !Number.isFinite(r[k])) return null;
  }
  return { x: r.x, y: r.y, w: r.w, h: r.h, fontSize: r.fontSize, fontWeight: r.fontWeight } as Box;
}

/** A message from the film, or null when it is anything else (another frame, an extension, a malformed object). */
export function parseFilmEvent(data: unknown): FilmEvent | null {
  if (typeof data !== "object" || data === null) return null;
  const m = data as Record<string, unknown>;
  if (m.type !== "flow-film") return null;
  switch (m.event) {
    case "ready":
    case "playing":
    case "done":
    case "close":
      return { event: m.event };
    case "handoff": {
      const word = asBox(m.word);
      const tag = asBox(m.tag);
      return word && tag ? { event: "handoff", word, tag } : null;
    }
    case "error":
      return typeof m.reason === "string" ? { event: "error", reason: m.reason } : null;
    default:
      return null;
  }
}

/** Flow to film: `play`, the lights are down, start from the beginning; `took`, Flow has drawn the end card's two texts
 *  over the film's own; `close`. */
export type FilmCommand = "play" | "took" | "close";

/** Flow to film. */
export function filmCommand(command: FilmCommand): { type: "flow-film"; command: FilmCommand } {
  return { type: "flow-film", command };
}
