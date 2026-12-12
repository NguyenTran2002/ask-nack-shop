import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import App from "../App";
import { makeScriptedTransport } from "../demo/scripted";
import { stopFilmAudio } from "../film/audio";
import type { Box } from "../film/film";
import { FRAME_FADE_MS, GROWN_MS, LANDED_MS, PREFIX, REDUCED_FADE_MS, TAIL, TRAVEL_MS } from "../film/handoff";
import { FakeAudioContext, lent, stubAudio } from "../test/audio";
import { rules } from "../test/cascade";
import { setReducedMotion } from "../test/setup";
import { FILM_DIM_MS, FILM_RISE_MS, FILM_UP_MS } from "./FilmLayer";
import { FILM_KEEP_MS, TAG_LINE, WORD_LINE } from "./Handoff";

// The film's end card at a 1440 x 900 window: "Flow." large in the middle, "Simply ask" under it.
const WORD: Box = { x: 545, y: 300, w: 350, h: 132, fontSize: 132, fontWeight: 600 };
const TAG: Box = { x: 600, y: 470, w: 240, h: 50, fontSize: 40, fontWeight: 500 };
const TOOK = { type: "flow-film", command: "took" };

const frame = () => document.querySelector<HTMLIFrameElement>("iframe.film-frame");
const layer = () => document.querySelector<HTMLElement>(".film-layer");
const stage = () => document.querySelector<HTMLElement>("main.stage")!;
const box = () => screen.getByRole("textbox", { name: "Message NACK" }) as HTMLInputElement;
const advance = (ms: number) => act(() => { vi.advanceTimersByTime(ms); });
/** What the hand-off draws over the page: its two movers and the tagline's copy. */
const overlay = () => document.querySelectorAll(".handoff-word, .handoff-say, .handoff-tag");

function fromFilm(data: unknown) {
  fireEvent(window, new MessageEvent("message", { data, origin: location.origin, source: frame()!.contentWindow }));
}
const handOff = () => fromFilm({ type: "flow-film", event: "handoff", word: WORD, tag: TAG });

/** What the film is told; `drawn` records whether Flow's wordmark was already on the page each time. */
function told() {
  const drawn: boolean[] = [];
  const spy = vi.spyOn(frame()!.contentWindow!, "postMessage").mockImplementation(() => {
    drawn.push(document.querySelector(".handoff-word") !== null);
  });
  return Object.assign(spy, { drawn });
}

/** The Web Animations API, which jsdom lacks: every call caught, each animation already finished. */
interface Played { el: Element; keyframes: Keyframe[]; options: KeyframeAnimationOptions; cancel: ReturnType<typeof vi.fn> }
let played: Played[] = [];
const animationsOf = (el: Element | null) => played.filter((p) => p.el === el);

function mountApp() {
  return render(<App transport={makeScriptedTransport({ speed: 1000 })} />);
}

/** The Start page, its film line clicked, the lights down, the film risen and playing. */
function openAndPlay() {
  const view = mountApp();
  fireEvent.click(screen.getByRole("button", { name: /A minute with Flow/ }));
  advance(FILM_DIM_MS);
  fromFilm({ type: "flow-film", event: "ready" });
  advance(FILM_RISE_MS);
  fromFilm({ type: "flow-film", event: "playing" });
  return view;
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubEnv("VITE_FILM", "1");
  vi.stubGlobal("screen", { width: 1440, height: 900 });
  played = [];
  Element.prototype.animate = function (this: Element, keyframes: Keyframe[] | PropertyIndexedKeyframes | null, options?: number | KeyframeAnimationOptions) {
    const cancel = vi.fn();
    played.push({ el: this, keyframes: keyframes as Keyframe[], options: options as KeyframeAnimationOptions, cancel });
    return { cancel, finish: vi.fn(), finished: Promise.resolve(), playState: "finished" } as unknown as Animation;
  } as typeof Element.prototype.animate;
});

afterEach(() => {
  cleanup();
  stopFilmAudio();
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  delete (Element.prototype as Partial<Element>).animate;
  window.history.replaceState(null, "", "/");
});

describe("the hand-off", () => {
  test("on handoff Flow replies took, and lands on the Start page with focus in the ask box", () => {
    openAndPlay();
    const film = told();
    handOff();

    // Flow draws its own wordmark and "Simply ask" where the film's are, then has the film drop its own.
    expect(film).toHaveBeenCalledTimes(1);
    expect(film).toHaveBeenCalledWith(TOOK, location.origin);
    expect(film.drawn).toEqual([true]);
    const word = document.querySelector<HTMLElement>(".handoff-word")!;
    expect(word.textContent).toBe("Flow");
    expect(word.querySelector(".brand-dot")).toBeTruthy();
    expect([word.style.left, word.style.top, word.style.fontSize, word.style.fontWeight]).toEqual(["545px", "300px", "132px", "600"]);
    const say = document.querySelector<HTMLElement>(".handoff-say")!;
    expect(say.textContent).toBe("Simply ask");
    expect([say.style.left, say.style.fontSize, say.style.fontWeight]).toEqual(["600px", "40px", "500"]);
    // The tagline's copy over Flow's own: every letter of the prefix its own span, then the tail.
    const tag = document.querySelector<HTMLElement>(".handoff-tag")!;
    expect(tag.textContent).toBe(PREFIX + TAIL);
    expect(tag.querySelectorAll(".handoff-letter")).toHaveLength(PREFIX.length);
    expect(tag.querySelector(".handoff-tail")!.textContent).toBe(TAIL);
    // Drawn only: the page's own wordmark and tagline are what is read.
    for (const el of [word, say, tag]) expect(el.getAttribute("aria-hidden")).toBe("true");

    // The film's last shot fades into the page while the two travel.
    const [fade] = animationsOf(frame());
    expect(fade.options).toMatchObject({ duration: FRAME_FADE_MS, easing: "ease-in-out" });
    expect(animationsOf(word)[0].options).toMatchObject({ duration: TRAVEL_MS, easing: "cubic-bezier(.5, 0, .2, 1)" });
    // The letters grow right to left: the space before "simply" first, the T last.
    const letters = [...tag.querySelectorAll(".handoff-letter")];
    const startOf = (el: Element) => animationsOf(el)[0].options.delay as number;
    expect(startOf(letters[PREFIX.length - 1])).toBeLessThan(startOf(letters[0]));

    // Covered and still until it lands.
    expect(screen.getByRole("dialog", { name: "A minute with Flow" })).toBeTruthy();
    expect(stage().getAttribute("data-film")).toBe("open");
    advance(LANDED_MS - 1);
    expect(stage().getAttribute("data-film")).toBe("open");
    advance(1);

    // Landed: the Start page is the visitor's, the cursor waits in the ask box, the wordmark is the page's own.
    expect(stage().getAttribute("data-film")).toBe("landed");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.querySelector(".stage-page")!.hasAttribute("inert")).toBe(false);
    expect(document.activeElement).toBe(box());
    expect(document.querySelector(".handoff-word, .handoff-say")).toBeNull();
    // The tagline's first letters are still soaking in, in the copy; then it gives way to the page's own.
    expect(document.querySelector(".handoff-tag")).toBeTruthy();
    advance(GROWN_MS - LANDED_MS);
    expect(overlay()).toHaveLength(0);
    expect(layer()!.textContent).toBe("");
    // The film's last chord rings on.
    expect(frame()).toBeTruthy();
    expect(film).toHaveBeenCalledTimes(1);
  });

  test("at rest, the travelling wordmark is laid out as the page's own: its size and place, no transform", () => {
    // The page's wordmark at 78 px, and the mover laid out at the film's 132 px.
    vi.spyOn(HTMLElement.prototype, "getBoundingClientRect").mockImplementation(function (this: HTMLElement) {
      if (this.matches(".start .start-word")) return new DOMRect(616.453125, 286.796875, 207.078125, 78);
      if (this.matches(".handoff-word")) return new DOMRect(545, 300, 350, 132);
      return new DOMRect();
    });
    openAndPlay();
    handOff();
    const word = document.querySelector<HTMLElement>(".handoff-word")!;
    const [travel] = animationsOf(word);
    expect(travel.keyframes[1].transform).toBe(`translate(${616.453125 - 545}px, ${286.796875 - 300}px) scale(${78 / 132})`);
    advance(TRAVEL_MS - 1);
    expect(word.style.left).toBe("545px");
    advance(1);
    expect([word.style.left, word.style.top, word.style.fontSize, word.style.lineHeight]).toEqual(["616.453px", "286.797px", "78px", "78px"]);
    expect(travel.cancel).toHaveBeenCalled();
    expect(word.style.letterSpacing).toBe("");
  });

  test("reduced motion: no movers, the frame cross-fades and the page lands at once", () => {
    setReducedMotion(true);
    openAndPlay();
    const film = told();
    handOff();
    expect(overlay()).toHaveLength(0);
    expect(stage().getAttribute("data-film")).toBe("landed");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.activeElement).toBe(box());
    const [fade] = animationsOf(frame());
    expect(fade.keyframes).toEqual([{ opacity: 1 }, { opacity: 0 }]);
    expect(fade.options.duration).toBe(REDUCED_FADE_MS);
    // The film keeps its own words through the cross-fade, so they fade with its picture; then it is told.
    expect(film).not.toHaveBeenCalled();
    advance(REDUCED_FADE_MS);
    expect(film).toHaveBeenCalledWith(TOOK, location.origin);
  });

  test("Escape during the hand-off lands at once with no overlay left", () => {
    const paths: Record<string, () => void> = {
      Escape: () => fireEvent.keyDown(document.activeElement!, { key: "Escape" }),
      "the close button": () => fireEvent.click(screen.getByRole("button", { name: "Close the film" })),
      "the film's close event": () => fromFilm({ type: "flow-film", event: "close" }),
    };
    for (const [path, close] of Object.entries(paths)) {
      const view = openAndPlay();
      handOff();
      advance(500);
      const fade = animationsOf(frame())[0];
      close();
      expect(stage().getAttribute("data-film"), path).toBe("landed");
      expect(screen.queryByRole("dialog"), path).toBeNull();
      expect(overlay(), path).toHaveLength(0);
      expect(layer()!.textContent, path).toBe("");
      expect(layer()!.getAttribute("data-phase"), path).toBe("landed"); // the frame is out of sight (film.css)
      expect(fade.cancel, path).toHaveBeenCalled();
      expect(document.activeElement, path).toBe(box());
      // Nothing is left to land later, and nothing comes back over the page.
      for (let t = 500; t <= GROWN_MS + 500; t += 100) {
        advance(100);
        expect(overlay(), `${path} at ${t} ms`).toHaveLength(0);
      }
      expect(stage().getAttribute("data-film"), path).toBe("landed");
      expect(document.activeElement, path).toBe(box());
      view.unmount();
      played = [];
    }
  });

  test("a resize during the hand-off lands at once", () => {
    openAndPlay();
    handOff();
    advance(1000);
    fireEvent(window, new Event("resize"));
    expect(stage().getAttribute("data-film")).toBe("landed");
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(overlay()).toHaveLength(0);
    expect(document.activeElement).toBe(box());
    expect(animationsOf(frame())[0].cancel).toHaveBeenCalled();
    // The hand-off's own clock is stopped too: nothing comes back over the page when it would have landed or grown.
    for (let t = 1000; t <= GROWN_MS + 500; t += 100) {
      advance(100);
      expect(overlay(), `at ${t} ms`).toHaveLength(0);
    }
    expect(stage().getAttribute("data-film")).toBe("landed");
    expect(document.activeElement).toBe(box());
  });

  test("a resize while the tagline's last letters soak in gives the page its own tagline at once", () => {
    openAndPlay();
    handOff();
    advance(LANDED_MS);
    expect(document.querySelector(".handoff-tag")).toBeTruthy();
    fireEvent(window, new Event("resize"));
    expect(overlay()).toHaveLength(0);
    expect(stage().getAttribute("data-film")).toBe("landed");
    advance(GROWN_MS);
    expect(overlay()).toHaveLength(0);
  });

  test("done unmounts the iframe; without done it goes 10 s after landing", () => {
    // Before landing, done is not the film's end yet: ignored.
    let view = openAndPlay();
    handOff();
    fromFilm({ type: "flow-film", event: "done" });
    expect(frame()).toBeTruthy();
    expect(screen.getByRole("dialog", { name: "A minute with Flow" })).toBeTruthy();
    advance(LANDED_MS);
    expect(frame()).toBeTruthy();
    fromFilm({ type: "flow-film", event: "done" });
    expect(frame()).toBeNull();
    expect(layer()).toBeNull();
    expect(stage().getAttribute("data-film")).toBe("landed");
    view.unmount();

    // No done: the frame goes 10 s after landing anyway, so the GPU and the audio are freed.
    view = openAndPlay();
    handOff();
    advance(LANDED_MS);
    advance(FILM_KEEP_MS - 1);
    expect(frame()).toBeTruthy();
    advance(1);
    expect(frame()).toBeNull();
    expect(layer()).toBeNull();
    expect(document.activeElement).toBe(box());
    view.unmount();
  });

  test("the film's sound engine is closed when its frame goes after landing: on done, or 10 s after landing", () => {
    stubAudio();
    let view = openAndPlay();
    let engine = FakeAudioContext.made.at(-1)!;
    handOff();
    advance(LANDED_MS);
    expect(engine.close).not.toHaveBeenCalled(); // the last chord is still ringing on it
    expect(lent()).toBe(engine);
    fromFilm({ type: "flow-film", event: "done" });
    expect(frame()).toBeNull();
    expect(engine.close).toHaveBeenCalledTimes(1);
    expect(lent()).toBeUndefined();
    view.unmount();

    view = openAndPlay();
    engine = FakeAudioContext.made.at(-1)!;
    handOff();
    advance(LANDED_MS);
    advance(FILM_KEEP_MS - 1);
    expect(engine.close).not.toHaveBeenCalled();
    advance(1);
    expect(frame()).toBeNull();
    expect(engine.close).toHaveBeenCalledTimes(1);
    expect(lent()).toBeUndefined();
    view.unmount();
  });

  test("the last chord outlives the Start page: a question asked at once keeps the frame, unseen, until done", () => {
    openAndPlay();
    handOff();
    advance(LANDED_MS);
    fireEvent.change(box(), { target: { value: "a helmet for a five-year-old" } });
    fireEvent.submit(box().closest("form")!);
    expect(document.querySelector("main.stage")!.getAttribute("data-stage")).not.toBe("start");
    expect(stage().hasAttribute("data-film")).toBe(false);
    // The frame is still there, out of the way: no dialog, inert, nothing drawn over the conversation.
    expect(frame()).toBeTruthy();
    expect(layer()!.hasAttribute("inert")).toBe(true);
    expect(layer()!.getAttribute("data-phase")).toBe("landed");
    expect(overlay()).toHaveLength(0);
    expect(screen.queryByRole("dialog")).toBeNull();
    fromFilm({ type: "flow-film", event: "done" });
    expect(frame()).toBeNull();
  });

  test("the film can be opened again from the page it landed on: a fresh layer, one frame", () => {
    openAndPlay();
    handOff();
    advance(GROWN_MS);
    fireEvent.click(screen.getByRole("button", { name: /A minute with Flow/ }));
    expect(screen.getByRole("dialog", { name: "A minute with Flow" })).toBeTruthy();
    expect(document.querySelectorAll("iframe")).toHaveLength(1);
    expect(layer()!.getAttribute("data-phase")).toBe("dim");
    expect(document.activeElement).toBe(frame());
    expect(overlay()).toHaveLength(0);
  });

  test("a page without the film's frame animates nothing but still lands", () => {
    delete (Element.prototype as Partial<Element>).animate;
    openAndPlay();
    handOff();
    advance(LANDED_MS);
    expect(stage().getAttribute("data-film")).toBe("landed");
    expect(document.activeElement).toBe(box());
  });
});

describe("the layer's styles", () => {
  test("a close during the dim brings the lights back up from wherever they had got to, not from full dark", () => {
    mountApp();
    fireEvent.click(screen.getByRole("button", { name: /A minute with Flow/ }));
    advance(1000);
    // The browser's opacity of each of the dusk's sheets at the close (jsdom runs no animation).
    const real = window.getComputedStyle.bind(window);
    const at: Record<string, string> = { "dusk-edge": "0.8", "dusk-cool": "0.5", "dusk-night": "0.1", "dusk-black": "0" };
    vi.spyOn(window, "getComputedStyle").mockImplementation((el: Element, pseudo?: string | null) => {
      const cs = real(el, pseudo);
      return el.className in at ? ({ ...cs, opacity: at[el.className] } as CSSStyleDeclaration) : cs;
    });
    fireEvent.click(screen.getByRole("button", { name: "Close the film" }));
    const dusk = document.querySelector(".film-dusk")!;
    expect(layer()!.getAttribute("data-phase")).toBe("up");
    expect(dusk.getAttribute("data-phase")).toBe("up");
    expect(dusk.getAttribute("data-up")).toBe("lift");
    // Each sheet lifts from where it is. The black, not yet fallen (still in its delay), is pinned where it is, so its
    // own animation can't carry on falling while the lights come up and then vanish with the dusk.
    const lifted = played.filter((p) => dusk.contains(p.el)).map((p) => [p.el.className, p.keyframes]);
    expect(lifted).toEqual([
      ["dusk-black", [{ opacity: 0 }, { opacity: 0 }]],
      ["dusk-night", [{ opacity: 0.1 }, { opacity: 0 }]],
      ["dusk-cool", [{ opacity: 0.5 }, { opacity: 0 }]],
      ["dusk-edge", [{ opacity: 0.8 }, { opacity: 0 }]],
    ]);
    // The layer, clear all along, fades its close mark with it; a close mid-film fades the layer out as before; where the
    // sheets can't be lifted from script, each stops where it is and the dusk clears as one.
    const css = rules("film.css");
    const decl = (selector: string) => css.filter((r) => r.selector === selector).flatMap((r) => r.declarations);
    expect(decl('.film-layer[data-phase="up"]')).toEqual(["animation: clear .6s ease-in-out forwards"]);
    expect(decl('.film-layer[data-phase="out"]')).toEqual(["animation: clear .4s ease-in-out forwards"]);
    expect(decl('.film-dusk[data-phase="up"][data-up="fade"]')).toEqual(["animation: clear .6s ease-in-out forwards"]);
    expect(decl('.film-dusk[data-phase="up"][data-up="fade"] > *')).toEqual(["animation-play-state: paused"]);
    advance(FILM_UP_MS);
    expect(layer()).toBeNull();
    expect(document.querySelector(".film-dusk")).toBeNull();
  });

  test("the movers' line boxes are in the Start page's own proportions", () => {
    const font = (selector: string) =>
      rules("start.css").find((r) => r.selector === selector)!.declarations.find((d) => d.startsWith("font:"))!;
    expect(font(".start-word")).toContain(`/${WORD_LINE} `);
    expect(font(".start-tag")).toContain(`/${TAG_LINE} `);
  });

  test("the scripted demo's stamp rests unseen under the film, never through the hand-off's fade, and inks in on landing", () => {
    render(<App transport={makeScriptedTransport({ speed: 1000 })} scripted />);
    const stamp = document.querySelector(".demo-stamp")!;
    const film = rules("film.css");
    const fromFilmCss = () => film.filter((r) => stamp.matches(r.selector)).flatMap((r) => r.declarations);
    expect(fromFilmCss()).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: /A minute with Flow/ }));
    advance(FILM_DIM_MS);
    fromFilm({ type: "flow-film", event: "ready" });
    advance(FILM_RISE_MS);
    fromFilm({ type: "flow-film", event: "playing" });
    handOff();
    // While the film's last shot fades into the page, the stamp is out of sight with the rest of the page's pieces.
    expect(stage().getAttribute("data-film")).toBe("open");
    expect(fromFilmCss()).toEqual(["opacity: 0", "animation: none"]);
    advance(LANDED_MS);
    // Landed: nothing holds it back, so its own ink-in (demo.css) plays again, as the Demo word's does.
    expect(stage().getAttribute("data-film")).toBe("landed");
    expect(fromFilmCss()).toEqual([]);
  });

  test("landed, the frame is unseen; while the tagline's copy is up, the page's own waits under it", () => {
    const css = rules("film.css");
    const decl = (selector: string) => css.filter((r) => r.selector === selector).flatMap((r) => r.declarations);
    expect(decl('.film-layer[data-phase="landed"] .film-frame')).toContain("opacity: 0");
    expect(decl('main.stage[data-film="landed"]:has(.handoff-tag) .start .start-tag')).toContain("opacity: 0");
  });
});
