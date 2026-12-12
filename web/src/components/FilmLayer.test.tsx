import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import App from "../App";
import { makeScriptedTransport } from "../demo/scripted";
import { stopFilmAudio } from "../film/audio";
import { FILM_URL, type Box } from "../film/film";
import { BEAT_MS } from "../state/announce";
import { FakeAudioContext, lent, stubAudio } from "../test/audio";
import { animationsOn, rules } from "../test/cascade";
import { setReducedMotion } from "../test/setup";
import {
  FILM_BACKSTOP_MS, FILM_DIM_CALM_MS, FILM_DIM_MS, FILM_DOT_MS, FILM_LINE_MS, FILM_OUT_MS, FILM_READY_MS, FILM_RISE_MS,
  FILM_UP_MS, FilmLayer, type FilmLayerProps,
} from "./FilmLayer";

const LINE = /A minute with Flow/;
/** The direct link's one line on the dark. */
const START = "A minute with Flow · click to start · sound on";
const PLAY = { type: "flow-film", command: "play" };
const PHONE_NOTE = "A minute with Flow plays on a laptop, desktop or iPad.";
const FAILED = "The film couldn’t load just now.";
const WORD: Box = { x: 412, y: 300, w: 616, h: 240, fontSize: 200, fontWeight: 600 };
const TAG: Box = { x: 760, y: 610, w: 300, h: 60, fontSize: 48, fontWeight: 500 };

/** The screen the page reports (the screen rule reads `window.screen`). */
function screenOf(width: number, height: number) {
  vi.stubGlobal("screen", { width, height });
}

const frame = () => document.querySelector<HTMLIFrameElement>("iframe.film-frame");
const stage = () => document.querySelector<HTMLElement>("main.stage")!;
const line = () => screen.getByRole("button", { name: LINE });
const advance = (ms: number) => act(() => { vi.advanceTimersByTime(ms); });

/** A message as the film sends it: from its own frame, on this origin. `init` overrides either. */
function fromFilm(data: unknown, init: Partial<MessageEventInit> = {}) {
  fireEvent(window, new MessageEvent("message", { data, origin: location.origin, source: frame()!.contentWindow, ...init }));
}

/** The page hidden (another tab in front) or shown again, as the browser tells it. */
let pageHidden = false;
function showPage(visible: boolean) {
  pageHidden = !visible;
  act(() => { document.dispatchEvent(new Event("visibilitychange")); });
}

/** The page's polite live region (App). */
const announcer = () => document.querySelector(".announcer")!;

/** What the film is told: its frame's postMessage, caught. */
function told() {
  return vi.spyOn(frame()!.contentWindow!, "postMessage").mockImplementation(() => {});
}

function mountApp() {
  return render(<App transport={makeScriptedTransport({ speed: 1000 })} />);
}

/** The layer's phase. */
const phase = () => document.querySelector(".film-layer")?.getAttribute("data-phase");
const dot = () => document.querySelector(".film-dot");
const ready = () => fromFilm({ type: "flow-film", event: "ready" });
/** The play commands among what the film was told. */
const plays = (film: ReturnType<typeof told>) => film.mock.calls.filter(([m]) => (m as { command?: string }).command === "play");

/** The Start page with the film line clicked, the lights down, the film ready and risen: playing. */
function openFromLine() {
  const view = mountApp();
  fireEvent.click(line());
  advance(FILM_DIM_MS);
  ready();
  advance(FILM_RISE_MS);
  return view;
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubEnv("VITE_FILM", "1");
  screenOf(1440, 900);
  stubAudio();
  pageHidden = false;
  Object.defineProperty(document, "hidden", { configurable: true, get: () => pageHidden });
});

afterEach(() => {
  cleanup();
  stopFilmAudio();
  delete (document as { hidden?: boolean }).hidden;
  vi.useRealTimers();
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "/");
});

describe("the film's layer in the page", () => {
  test("the layer and its iframe exist only after the line is clicked", () => {
    mountApp();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.querySelector("iframe")).toBeNull();

    fireEvent.click(line());
    const dialog = screen.getByRole("dialog", { name: "A minute with Flow" });
    expect(dialog.getAttribute("aria-modal")).toBe("true");
    const frames = document.querySelectorAll("iframe");
    expect(frames).toHaveLength(1);
    const f = frames[0];
    expect(dialog.contains(f)).toBe(true);
    expect(f.classList.contains("film-frame")).toBe(true);
    expect(f.getAttribute("src")).toBe(FILM_URL);
    expect(f.getAttribute("title")).toBe("A minute with Flow");
    expect(f.getAttribute("allow")).toBe("autoplay; fullscreen");
    expect(within(dialog).getByRole("button", { name: "Close the film" })).toBeTruthy();
    // Focus is in the film (its Escape reaches Flow), though it shows nothing until it rises.
    expect(document.activeElement).toBe(f);
  });

  test("the page lifts off at once and rests under the dark once the lights are down (2.5 s)", () => {
    mountApp();
    fireEvent.click(line());
    expect(stage().getAttribute("data-film")).toBe("dim");
    advance(FILM_DIM_MS - 1);
    expect(stage().getAttribute("data-film")).toBe("dim");
    advance(1);
    expect(stage().getAttribute("data-film")).toBe("open");
  });

  test("Escape, the close button and the film's close event all close it, focus back on the line", () => {
    const paths: Record<string, () => void> = {
      Escape: () => fireEvent.keyDown(document.activeElement!, { key: "Escape" }),
      "the close button": () => fireEvent.click(screen.getByRole("button", { name: "Close the film" })),
      "the film's close event": () => fromFilm({ type: "flow-film", event: "close" }),
    };
    for (const [path, close] of Object.entries(paths)) {
      const view = openFromLine();
      const film = told();
      close();
      expect(film, path).toHaveBeenCalledWith({ type: "flow-film", command: "close" }, location.origin);
      // It fades out over 400 ms while the film fades its sound, then it is gone.
      expect(screen.getByRole("dialog", { name: "A minute with Flow" }), path).toBeTruthy();
      advance(399);
      expect(screen.getByRole("dialog", { name: "A minute with Flow" }), path).toBeTruthy();
      advance(1);
      expect(screen.queryByRole("dialog"), path).toBeNull();
      expect(document.querySelector("iframe"), path).toBeNull();
      expect(document.activeElement, path).toBe(line());
      // The page is back as on any visit: its entrance replays.
      expect(stage().hasAttribute("data-film"), path).toBe(false);
      view.unmount();
    }
  });

  test("messages from another source, origin or shape are ignored", () => {
    const props = layerProps();
    render(<FilmLayer {...props} />);
    const film = told();
    const other = document.body.appendChild(document.createElement("iframe"));
    const close = { type: "flow-film", event: "close" };
    const error = { type: "flow-film", event: "error", reason: "webgl" };
    const handoff = { type: "flow-film", event: "handoff", word: WORD, tag: TAG };
    for (const data of [close, error, handoff]) {
      fromFilm(data, { source: other.contentWindow }); // another frame
      fromFilm(data, { origin: "https://evil.example" }); // another origin
    }
    fromFilm({ type: "x", event: "close" });
    fromFilm({ type: "flow-film", event: "error" }); // no reason
    fromFilm({ type: "flow-film", event: "handoff", word: WORD }); // no tag
    fromFilm({ type: "flow-film", event: "handoff", word: { ...WORD, x: "412" }, tag: TAG });
    fromFilm("close");
    fromFilm(null);
    advance(1000);
    expect(screen.getByRole("dialog", { name: "A minute with Flow" })).toBeTruthy();
    expect(props.onClosed).not.toHaveBeenCalled();
    expect(props.onFailed).not.toHaveBeenCalled();
    expect(props.onHandoff).not.toHaveBeenCalled();
    expect(film).not.toHaveBeenCalled();
    other.remove();
  });

  test("no ready within 30 s, or an error event, closes it and shows the failure note", () => {
    // Silence: 30 s without a word from the film. It never rose, so the lights come back up as it goes.
    let view = mountApp();
    fireEvent.click(line());
    advance(FILM_READY_MS - 1);
    expect(screen.getByRole("dialog", { name: "A minute with Flow" })).toBeTruthy();
    advance(1);
    advance(FILM_UP_MS);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText(FAILED)).toBeTruthy();
    expect(screen.queryByRole("button", { name: LINE })).toBeNull();
    // The line is gone, so focus goes to the message box.
    expect(document.activeElement).toBe(screen.getByRole("textbox", { name: "Message NACK" }));
    // The page's live region says the note, once the layer has gone.
    expect(announcer().textContent).toBe("");
    advance(BEAT_MS);
    expect(announcer().textContent).toBe(FAILED);
    view.unmount();

    // An error from the film, here after it said it was ready and rose.
    view = openFromLine();
    const film = told();
    fromFilm({ type: "flow-film", event: "error", reason: "WebGL is not available" });
    expect(film).toHaveBeenCalledWith({ type: "flow-film", command: "close" }, location.origin);
    advance(400);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText(FAILED)).toBeTruthy();
    expect(screen.queryByRole("button", { name: LINE })).toBeNull();
    view.unmount();
  });

  test("an error after the film has played closes it quietly: no failure note, the line still offered, nothing announced", () => {
    for (const reason of ["handoff-box", "handoff-missing"]) {
      const view = openFromLine();
      fromFilm({ type: "flow-film", event: "playing" });
      advance(53_000); // the visitor has watched the film to its end card
      const film = told();
      fromFilm({ type: "flow-film", event: "error", reason });
      expect(film, reason).toHaveBeenCalledWith({ type: "flow-film", command: "close" }, location.origin);
      advance(FILM_OUT_MS - 1);
      expect(screen.getByRole("dialog", { name: "A minute with Flow" }), reason).toBeTruthy();
      advance(1);
      expect(screen.queryByRole("dialog"), reason).toBeNull();
      expect(screen.queryByText(FAILED), reason).toBeNull();
      expect(screen.getByRole("button", { name: LINE }), reason).toBeTruthy();
      expect(document.activeElement, reason).toBe(line());
      expect(stage().hasAttribute("data-film"), reason).toBe(false);
      advance(BEAT_MS * 2);
      expect(announcer().textContent, reason).toBe("");
      view.unmount();
    }
  });

  test("an error before the film has played still shows the failure note", () => {
    const view = mountApp();
    fireEvent.click(line());
    advance(FILM_DIM_MS);
    fromFilm({ type: "flow-film", event: "error", reason: "WebGL is not available" });
    advance(FILM_UP_MS);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByText(FAILED)).toBeTruthy();
    expect(screen.queryByRole("button", { name: LINE })).toBeNull();
    view.unmount();
  });

  test("the failure note is said once by the page's live region, after the layer has gone", () => {
    openFromLine();
    fromFilm({ type: "flow-film", event: "error", reason: "WebGL is not available" });
    // Not while the dialog is still fading out over the page: a region outside it may go unheard.
    advance(BEAT_MS);
    expect(screen.getByRole("dialog", { name: "A minute with Flow" })).toBeTruthy();
    expect(announcer().textContent).toBe("");
    advance(400 - BEAT_MS);
    expect(screen.queryByRole("dialog")).toBeNull();
    advance(BEAT_MS);
    expect(announcer().textContent).toBe(FAILED);
    // Once: the page going on (a draft typed, time passing) never says it again.
    const empties = vi.fn();
    new MutationObserver(empties).observe(announcer(), { childList: true, characterData: true, subtree: true });
    fireEvent.change(screen.getByRole("textbox", { name: "Message NACK" }), { target: { value: "a helmet" } });
    advance(5_000);
    expect(announcer().textContent).toBe(FAILED);
    expect(empties).not.toHaveBeenCalled();
  });

  test("a film that plays but never hands off closes as Escape does, with no failure note", () => {
    openFromLine();
    fromFilm({ type: "flow-film", event: "ready" });
    advance(5_000);
    fromFilm({ type: "flow-film", event: "playing" });
    const film = told();
    advance(FILM_BACKSTOP_MS - 1);
    expect(screen.getByRole("dialog", { name: "A minute with Flow" })).toBeTruthy();
    expect(film).not.toHaveBeenCalled();
    advance(1);
    expect(film).toHaveBeenCalledWith({ type: "flow-film", command: "close" }, location.origin);
    advance(400);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByText(FAILED)).toBeNull();
    expect(document.activeElement).toBe(line());
    expect(stage().hasAttribute("data-film")).toBe(false);
  });

  test("a film that says it is ready is given all the time it needs", () => {
    openFromLine();
    fromFilm({ type: "flow-film", event: "ready" });
    advance(60_000);
    expect(screen.getByRole("dialog", { name: "A minute with Flow" })).toBeTruthy();
    expect(screen.queryByText(FAILED)).toBeNull();
  });

  test("?film on a fitting screen opens the layer and cleans the address", () => {
    window.history.replaceState(null, "", "/?api=scripted&film");
    const replace = vi.spyOn(window.history, "replaceState");
    mountApp();
    expect(screen.getByRole("dialog", { name: "A minute with Flow" })).toBeTruthy();
    expect(frame()).toBeTruthy();
    // No page to dim: the page is under the dark from the first frame, and focus is on its one line.
    expect(stage().getAttribute("data-film")).toBe("open");
    expect(document.activeElement).toBe(screen.getByRole("button", { name: START }));
    expect(replace).toHaveBeenCalledWith(null, "", "/?api=scripted");
    expect(location.search).toBe("?api=scripted");
  });

  test("?film on a phone-sized screen shows the note on the Start page", () => {
    screenOf(430, 932);
    window.history.replaceState(null, "", "/?film");
    mountApp();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(document.querySelector("iframe")).toBeNull();
    expect(screen.getByText(PHONE_NOTE)).toBeTruthy();
    expect(screen.queryByRole("button", { name: LINE })).toBeNull();
  });

  test("the line shows only in a build with the film, on a screen that can play it", () => {
    let view = mountApp();
    expect(line()).toBeTruthy();
    view.unmount();

    screenOf(430, 932); // a phone, not sent by the link: nothing about the film
    view = mountApp();
    expect(screen.queryByRole("button", { name: LINE })).toBeNull();
    expect(screen.queryByText(PHONE_NOTE)).toBeNull();
    view.unmount();

    screenOf(1440, 900);
    vi.stubEnv("VITE_FILM", "");
    window.history.replaceState(null, "", "/?film"); // a build without the film: the link opens nothing
    mountApp();
    expect(screen.queryByRole("button", { name: LINE })).toBeNull();
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByText(PHONE_NOTE)).toBeNull();
  });

  test("a draft typed before opening the film is still there after closing it", () => {
    mountApp();
    const box = () => screen.getByRole("textbox", { name: "Message NACK" }) as HTMLInputElement;
    fireEvent.change(box(), { target: { value: "a helmet for a five-year-old" } });
    fireEvent.click(line());
    advance(600);
    // The page's own shortcut for a new conversation is deaf under the film.
    fireEvent.keyDown(document.activeElement!, { code: "KeyN", key: "N", altKey: true, shiftKey: true });
    fireEvent.click(screen.getByRole("button", { name: "Close the film" }));
    advance(FILM_UP_MS);
    expect(box().value).toBe("a helmet for a five-year-old");
  });

  test("the page behind is inert while the layer is open", () => {
    mountApp();
    const page = document.querySelector(".stage-page")!;
    expect(page.hasAttribute("inert")).toBe(false);
    fireEvent.click(line());
    expect(page.hasAttribute("inert")).toBe(true);
    expect(page.contains(screen.getByRole("dialog", { name: "A minute with Flow" }))).toBe(false);
    advance(600);
    fireEvent.click(screen.getByRole("button", { name: "Close the film" }));
    expect(page.hasAttribute("inert")).toBe(true); // while the lights come back up
    advance(FILM_UP_MS);
    expect(page.hasAttribute("inert")).toBe(false);
  });

  test("the film's hand-off keeps the page covered and still", () => {
    openFromLine();
    fromFilm({ type: "flow-film", event: "handoff", word: WORD, tag: TAG });
    expect(screen.getByRole("dialog", { name: "A minute with Flow" })).toBeTruthy();
    expect(stage().getAttribute("data-film")).toBe("open");
    expect(document.querySelector(".stage-page")!.hasAttribute("inert")).toBe(true);
  });
});

/** The layer alone, its three required callbacks caught. */
function layerProps(extra: Partial<Omit<FilmLayerProps, "onClosed" | "onFailed" | "onHandoff">> = {}) {
  return {
    onClosed: vi.fn<FilmLayerProps["onClosed"]>(),
    onFailed: vi.fn<FilmLayerProps["onFailed"]>(),
    onHandoff: vi.fn<FilmLayerProps["onHandoff"]>(),
    done: false,
    ...extra,
  };
}

describe("FilmLayer", () => {
  test("focus starts in the film; Tab and Shift+Tab stay between the film and the close button", () => {
    render(<FilmLayer {...layerProps()} />);
    const dialog = screen.getByRole("dialog", { name: "A minute with Flow" });
    const close = within(dialog).getByRole("button", { name: "Close the film" });
    expect(document.activeElement).toBe(frame());
    // Tab from the close button wraps to the film.
    close.focus();
    fireEvent.keyDown(close, { key: "Tab" });
    expect(document.activeElement).toBe(frame());
    // Shift+Tab out of the film's own page lands on the guard before it, which passes focus to the close button.
    const guard = dialog.querySelector<HTMLElement>(".film-guard")!;
    expect(guard.compareDocumentPosition(frame()!) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
    act(() => guard.focus());
    expect(document.activeElement).toBe(close);
  });

  test("the film's hand-off reaches onHandoff with a way to answer the film, and the hand-off draws above it", () => {
    const handoff = vi.fn((f: HTMLIFrameElement | null) => <p className="mover">{f ? "with the frame" : "no frame"}</p>);
    const props = layerProps({ handoff });
    render(<FilmLayer {...props} />);
    expect(screen.getByText("with the frame")).toBeTruthy();
    expect(handoff).toHaveBeenLastCalledWith(frame());
    // Drawn after the film in the layer, so it lies above it.
    expect(frame()!.compareDocumentPosition(screen.getByText("with the frame")) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();

    const film = told();
    fromFilm({ type: "flow-film", event: "handoff", word: WORD, tag: TAG });
    fromFilm({ type: "flow-film", event: "handoff", word: WORD, tag: TAG }); // once only
    expect(props.onHandoff).toHaveBeenCalledTimes(1);
    const [boxes, post] = props.onHandoff.mock.calls[0];
    expect(boxes).toEqual({ word: WORD, tag: TAG });
    expect(film).not.toHaveBeenCalled();
    post("took");
    expect(film).toHaveBeenCalledWith({ type: "flow-film", command: "took" }, location.origin);
    expect(screen.getByRole("dialog").getAttribute("data-phase")).toBe("handoff");
  });

  test("closing during the hand-off goes at once, with no fade", () => {
    const props = layerProps();
    render(<FilmLayer {...props} />);
    advance(600);
    fromFilm({ type: "flow-film", event: "handoff", word: WORD, tag: TAG });
    const film = told();
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(film).toHaveBeenCalledWith({ type: "flow-film", command: "close" }, location.origin);
    expect(props.onClosed).toHaveBeenCalledTimes(1);
    expect(props.onFailed).not.toHaveBeenCalled();
  });

  test("the 30 s wait for ready counts only while the page is visible", () => {
    // Opened, then the tab hidden after 10 s: a hidden page stops the film's frames, so no wait runs out there.
    let props = layerProps();
    let view = render(<FilmLayer {...props} />);
    advance(10_000);
    showPage(false);
    advance(60_000);
    expect(props.onFailed).not.toHaveBeenCalled();
    expect(props.onClosed).not.toHaveBeenCalled();
    // Shown again: a full 30 s afresh (not the 20 s that were left).
    showPage(true);
    advance(FILM_READY_MS - 1);
    expect(props.onFailed).not.toHaveBeenCalled();
    advance(1);
    expect(props.onFailed).toHaveBeenCalledTimes(1);
    advance(FILM_UP_MS); // it never rose: the lights come back up as it goes
    expect(props.onClosed).toHaveBeenCalledTimes(1);
    view.unmount();

    // Opened in a hidden tab (the direct link in the background): no wait until the page shows; a ready ends it.
    props = layerProps();
    showPage(false);
    view = render(<FilmLayer {...props} direct />);
    advance(120_000);
    showPage(true);
    advance(FILM_READY_MS - 1);
    fromFilm({ type: "flow-film", event: "ready" });
    showPage(false);
    showPage(true); // shown again after ready: nothing to wait for
    advance(FILM_READY_MS * 3);
    expect(props.onFailed).not.toHaveBeenCalled();
    expect(props.onClosed).not.toHaveBeenCalled();
    view.unmount();
  });

  test("the wait for the hand-off starts at playing and ends with the hand-off or a close", () => {
    // A hand-off in time: no close later.
    let props = layerProps();
    let view = render(<FilmLayer {...props} />);
    fromFilm({ type: "flow-film", event: "ready" });
    fromFilm({ type: "flow-film", event: "playing" });
    advance(54_000);
    fromFilm({ type: "flow-film", event: "handoff", word: WORD, tag: TAG });
    advance(FILM_BACKSTOP_MS * 2);
    expect(props.onClosed).not.toHaveBeenCalled();
    expect(props.onFailed).not.toHaveBeenCalled();
    view.unmount();

    // Closed by the visitor: it is not closed a second time.
    props = layerProps();
    view = render(<FilmLayer {...props} />);
    fromFilm({ type: "flow-film", event: "playing" });
    fireEvent.click(screen.getByRole("button", { name: "Close the film" }));
    advance(FILM_BACKSTOP_MS * 2);
    expect(props.onClosed).toHaveBeenCalledTimes(1);
    expect(props.onFailed).not.toHaveBeenCalled();
    view.unmount();

    // Unmounted (App took the layer away): nothing fires later.
    props = layerProps();
    view = render(<FilmLayer {...props} />);
    fromFilm({ type: "flow-film", event: "playing" });
    view.unmount();
    advance(FILM_BACKSTOP_MS * 2);
    expect(props.onClosed).not.toHaveBeenCalled();
  });

  test("it tells when the lights are down, unless the direct link opened it", () => {
    const onShown = vi.fn();
    const view = render(<FilmLayer {...layerProps({ onShown })} />);
    expect(phase()).toBe("dim");
    advance(FILM_DIM_MS - 1);
    expect(onShown).not.toHaveBeenCalled();
    advance(1);
    expect(onShown).toHaveBeenCalledTimes(1);
    expect(phase()).toBe("hold"); // the film has not said it is ready
    view.unmount();

    const onDirect = vi.fn();
    render(<FilmLayer {...layerProps({ onShown: onDirect, direct: true })} />);
    expect(phase()).toBe("wait");
    advance(FILM_DIM_MS * 2);
    fireEvent.click(screen.getByRole("button", { name: START }));
    advance(FILM_LINE_MS);
    expect(onDirect).not.toHaveBeenCalled();
  });

  test("the film's done event calls onDone; done removes the iframe; landed, it is no longer a dialog", () => {
    const onDone = vi.fn();
    const props = layerProps({ onDone });
    const view = render(<FilmLayer {...props} />);
    fromFilm({ type: "flow-film", event: "ready" });
    fromFilm({ type: "flow-film", event: "done" });
    expect(onDone).toHaveBeenCalledTimes(1);

    // Landed: the page is the visitor's again; the layer only keeps the film's last chord, out of the way.
    const kept = frame();
    view.rerender(<FilmLayer {...props} landed />);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(frame()).toBe(kept); // the same frame: the music goes on
    const layer = document.querySelector(".film-layer")!;
    expect(layer.hasAttribute("inert")).toBe(true);
    expect(layer.getAttribute("aria-hidden")).toBe("true");
    expect(layer.querySelector("button")).toBeNull();
    fireEvent.keyDown(document.body, { key: "Escape" });
    fromFilm({ type: "flow-film", event: "close" });
    fromFilm({ type: "flow-film", event: "error", reason: "late" });
    advance(30_000);
    expect(props.onClosed).not.toHaveBeenCalled();
    expect(props.onFailed).not.toHaveBeenCalled();

    view.rerender(<FilmLayer {...props} landed done />);
    expect(frame()).toBeNull();
  });
});

describe("the lights-down entrance", () => {
  test("one click makes the sound engine in the click itself, before the film's frame exists, wakes it and lends it", () => {
    const frameAtMake: (HTMLIFrameElement | null)[] = [];
    FakeAudioContext.onMake = () => frameAtMake.push(frame());
    mountApp();
    expect(FakeAudioContext.made).toHaveLength(0); // nothing before the click
    fireEvent.click(line());
    expect(FakeAudioContext.made).toHaveLength(1);
    const engine = FakeAudioContext.made[0];
    expect(engine.madeDuring).toBe("click");
    expect(frameAtMake).toEqual([null]);
    expect(engine.resume).toHaveBeenCalledTimes(1);
    expect(engine.sources).toHaveLength(1); // one sample of silence: nothing is heard before the film
    expect(lent()).toBe(engine);
    expect(frame()).toBeTruthy();
  });

  test("the film is told to play only once the lights are down and it is ready, in either order", () => {
    // Ready early: it rises when the dim ends.
    let view = mountApp();
    fireEvent.click(line());
    let film = told();
    advance(100);
    ready();
    advance(FILM_DIM_MS - 100 - 1);
    expect(plays(film)).toHaveLength(0);
    expect(phase()).toBe("dim");
    advance(1);
    expect(film).toHaveBeenCalledWith(PLAY, location.origin);
    expect(plays(film)).toHaveLength(1);
    expect(phase()).toBe("rise");
    advance(FILM_RISE_MS);
    expect(phase()).toBe("open");
    expect(plays(film)).toHaveLength(1);
    view.unmount();

    // Ready late: the dark holds, and it rises the moment the film is ready.
    view = mountApp();
    fireEvent.click(line());
    film = told();
    advance(FILM_DIM_MS);
    expect(phase()).toBe("hold");
    advance(3_000);
    expect(plays(film)).toHaveLength(0);
    ready();
    expect(plays(film)).toHaveLength(1);
    expect(phase()).toBe("rise");
    ready(); // once only
    advance(FILM_RISE_MS);
    expect(plays(film)).toHaveLength(1);
    expect(phase()).toBe("open");
    view.unmount();
  });

  test("a long hold shows the breathing dot after 1.5 s, and only then", () => {
    let view = mountApp();
    fireEvent.click(line());
    advance(FILM_DIM_MS);
    expect(dot()).toBeNull();
    advance(FILM_DOT_MS - 1);
    expect(dot()).toBeNull();
    advance(1);
    expect(dot()).toBeTruthy();
    expect(dot()!.getAttribute("aria-hidden")).toBe("true");
    // The film rises over it, then it goes.
    ready();
    expect(phase()).toBe("rise");
    advance(FILM_RISE_MS);
    expect(dot()).toBeNull();
    view.unmount();

    // Ready before the dim ends: no hold, so no dot.
    view = mountApp();
    fireEvent.click(line());
    advance(FILM_DIM_MS - 10);
    ready();
    advance(10 + FILM_DOT_MS * 2);
    expect(dot()).toBeNull();
    view.unmount();

    // A short hold: no dot either.
    mountApp();
    fireEvent.click(line());
    advance(FILM_DIM_MS + FILM_DOT_MS - 200);
    ready();
    advance(FILM_DOT_MS);
    expect(dot()).toBeNull();
  });

  test("closing during the dim or the hold brings the lights back up: no play, the engine closed, focus on the line", () => {
    const paths: Record<string, () => void> = {
      Escape: () => fireEvent.keyDown(document.activeElement!, { key: "Escape" }),
      "the close button": () => fireEvent.click(screen.getByRole("button", { name: "Close the film" })),
      "the film's close event": () => fromFilm({ type: "flow-film", event: "close" }),
    };
    for (const at of [1_000, FILM_DIM_MS + FILM_DOT_MS + 500]) {
      for (const [path, close] of Object.entries(paths)) {
        const name = `${path} at ${at} ms`;
        const view = mountApp();
        fireEvent.click(line());
        const engine = FakeAudioContext.made.at(-1)!;
        const film = told();
        advance(at);
        expect(phase(), name).toBe(at < FILM_DIM_MS ? "dim" : "hold");
        close();
        expect(film, name).toHaveBeenCalledWith({ type: "flow-film", command: "close" }, location.origin);
        expect(phase(), name).toBe("up");
        expect(document.querySelector(".film-dusk")!.getAttribute("data-phase"), name).toBe("up");
        ready(); // too late: nothing rises now
        advance(FILM_UP_MS - 1);
        expect(screen.getByRole("dialog", { name: "A minute with Flow" }), name).toBeTruthy();
        expect(engine.close, name).not.toHaveBeenCalled(); // the film may still be fading its sound
        advance(1);
        expect(screen.queryByRole("dialog"), name).toBeNull();
        expect(document.querySelector(".film-dusk"), name).toBeNull();
        expect(plays(film), name).toHaveLength(0);
        expect(engine.close, name).toHaveBeenCalledTimes(1);
        expect("flowFilmAudio" in window, name).toBe(false);
        expect(document.activeElement, name).toBe(line());
        // The page inks in again, as on any visit.
        expect(stage().hasAttribute("data-film"), name).toBe(false);
        view.unmount();
      }
    }
  });

  test("a close once the film has risen fades it out as before, and the engine goes with the layer", () => {
    openFromLine();
    const engine = FakeAudioContext.made[0];
    fireEvent.click(screen.getByRole("button", { name: "Close the film" }));
    expect(phase()).toBe("out");
    advance(FILM_OUT_MS - 1);
    expect(engine.close).not.toHaveBeenCalled();
    advance(1);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(engine.close).toHaveBeenCalledTimes(1);
    expect("flowFilmAudio" in window).toBe(false);
  });

  test("opening the film again makes a fresh engine", () => {
    mountApp();
    fireEvent.click(line());
    advance(1_000);
    fireEvent.click(screen.getByRole("button", { name: "Close the film" }));
    advance(FILM_UP_MS);
    fireEvent.click(line());
    expect(FakeAudioContext.made).toHaveLength(2);
    expect(FakeAudioContext.made[0].close).toHaveBeenCalledTimes(1);
    expect(lent()).toBe(FakeAudioContext.made[1]);
  });

  test("the direct link opens dark with one line; its click wakes the lent engine and starts the film", () => {
    window.history.replaceState(null, "", "/?film");
    mountApp();
    // The engine is lent, asleep, before the film's frame exists, so the film loads on it.
    expect(FakeAudioContext.made).toHaveLength(1);
    const engine = FakeAudioContext.made[0];
    expect(engine.resume).not.toHaveBeenCalled();
    expect(lent()).toBe(engine);
    expect(phase()).toBe("wait");
    const start = screen.getByRole("button", { name: START });
    expect(document.activeElement).toBe(start);
    const film = told();
    ready();
    advance(10_000);
    expect(plays(film)).toHaveLength(0); // ready, but waiting for the visitor

    fireEvent.click(start);
    expect(engine.resume).toHaveBeenCalledTimes(1);
    expect(engine.madeDuring).toBeUndefined();
    expect(FakeAudioContext.made).toHaveLength(1);
    expect(document.activeElement).toBe(frame());
    // The line lifts off the dark, then the film rises.
    expect(phase()).toBe("dim");
    advance(FILM_LINE_MS - 1);
    expect(plays(film)).toHaveLength(0);
    advance(1);
    expect(plays(film)).toHaveLength(1);
    expect(screen.queryByRole("button", { name: START })).toBeNull();
    expect(phase()).toBe("rise");
  });

  test("on the direct link a click anywhere on the dark starts it too, and a film still loading holds", () => {
    window.history.replaceState(null, "", "/?film");
    mountApp();
    const film = told();
    fireEvent.click(document.querySelector(".film-layer")!);
    expect(FakeAudioContext.made[0].resume).toHaveBeenCalledTimes(1);
    advance(FILM_LINE_MS);
    expect(phase()).toBe("hold");
    advance(FILM_DOT_MS);
    expect(dot()).toBeTruthy();
    ready();
    expect(plays(film)).toHaveLength(1);
    // A second click (the close mark aside) starts nothing more.
    fireEvent.click(document.querySelector(".film-layer")!);
    expect(FakeAudioContext.made[0].resume).toHaveBeenCalledTimes(1);
  });

  test("on the direct link the close mark closes it before it starts, the engine with it", () => {
    window.history.replaceState(null, "", "/?film");
    mountApp();
    const engine = FakeAudioContext.made[0];
    fireEvent.click(screen.getByRole("button", { name: "Close the film" }));
    expect(engine.resume).not.toHaveBeenCalled();
    expect(phase()).toBe("up");
    advance(FILM_UP_MS);
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(engine.close).toHaveBeenCalledTimes(1);
    expect(document.activeElement).toBe(line());
  });

  test("on the direct link Tab stays between its line and the close mark until it starts", () => {
    window.history.replaceState(null, "", "/?film");
    mountApp();
    const start = screen.getByRole("button", { name: START });
    const close = screen.getByRole("button", { name: "Close the film" });
    expect(frame()!.tabIndex).toBe(-1);
    close.focus();
    fireEvent.keyDown(close, { key: "Tab" });
    expect(document.activeElement).toBe(start);
    fireEvent.keyDown(start, { key: "Tab", shiftKey: true });
    expect(document.activeElement).toBe(close);
  });

  test("with reduced motion the dim is a plain 600 ms fade, and nothing lifts off", () => {
    setReducedMotion(true);
    mountApp();
    fireEvent.click(line());
    const film = told();
    ready();
    expect(document.querySelector(".film-dusk")!.hasAttribute("data-calm")).toBe(true);
    advance(FILM_DIM_CALM_MS - 1);
    expect(plays(film)).toHaveLength(0);
    expect(stage().getAttribute("data-film")).toBe("dim");
    advance(1);
    expect(stage().getAttribute("data-film")).toBe("open");
    expect(plays(film)).toHaveLength(1);
  });

  test("the direct link opens dark from its first frame, with reduced motion too", () => {
    const css = rules("film.css");
    // The rules that set the black sheet's animation, in the cascade's order: by specificity, then source order.
    const winner = (el: Element) => {
      const spec = (sel: string) => {
        const ids = (sel.match(/#/g) ?? []).length;
        const classes = (sel.match(/\.[\w-]+|\[[^\]]+\]|:(?!:|not|is|where)[\w-]+/g) ?? []).length;
        const types = (sel.replace(/\[[^\]]+\]|\([^)]*\)/g, "").match(/(^|[\s>+~])[a-z]+/g) ?? []).length;
        return ids * 1e6 + classes * 1e3 + types;
      };
      const set = css.map((r, i) => ({ r, i }))
        .filter(({ r }) => !r.selector.includes("::") && el.matches(r.selector) && r.declarations.some((d) => /^animation\s*:/.test(d)));
      set.sort((a, b) => spec(a.r.selector) - spec(b.r.selector) || a.i - b.i);
      return set.at(-1)!.r.declarations.find((d) => /^animation\s*:/.test(d));
    };
    for (const calm of [false, true]) {
      setReducedMotion(calm);
      window.history.replaceState(null, "", "/?film");
      const view = mountApp();
      const dusk = document.querySelector(".film-dusk")!;
      expect(dusk.hasAttribute("data-direct")).toBe(true);
      expect(dusk.hasAttribute("data-calm")).toBe(calm);
      expect(winner(dusk.querySelector(".dusk-black")!), `calm ${calm}`).toBe("animation: none");
      view.unmount();
      stopFilmAudio();
    }
  });

  test("the Start page lifts off in the reverse of its entrance, 60 ms apart, the wordmark last", () => {
    render(<App transport={makeScriptedTransport({ speed: 1000 })} scripted />);
    fireEvent.click(line());
    expect(stage().getAttribute("data-film")).toBe("dim");
    const css = rules("film.css");
    const liftOf = (el: Element) => {
      const found = animationsOn(el, css).filter((a) => a.includes("fade-ink"));
      expect(found, el.className).toHaveLength(1);
      const m = /fade-ink \.6s var\(--lift\)(?: (\.\d+)s)? forwards/.exec(found[0]);
      expect(m, found[0]).toBeTruthy();
      return Math.round(parseFloat(m![1] ?? "0") * 1000);
    };
    const q = (sel: string) => document.querySelector(sel)!;
    const slips = document.querySelectorAll(".examples li");
    expect([
      liftOf(q(".start-film")), liftOf(q(".composer")), liftOf(q(".demo")), liftOf(q(".demo-stamp")),
      liftOf(slips[2]), liftOf(slips[1]), liftOf(slips[0]),
      liftOf(q(".start-hint")), liftOf(q(".start-tag")), liftOf(q(".start-word")),
    ]).toEqual([0, 0, 0, 0, 60, 120, 180, 240, 300, 360]);
  });
});

describe("the lights coming back up", () => {
  /** The Web Animations API, which jsdom lacks: each call caught. */
  interface Lift { el: Element; keyframes: Keyframe[]; options: KeyframeAnimationOptions }
  let lifts: Lift[] = [];
  beforeEach(() => {
    lifts = [];
    Element.prototype.animate = function (this: Element, keyframes: Keyframe[] | PropertyIndexedKeyframes | null, options?: number | KeyframeAnimationOptions) {
      lifts.push({ el: this, keyframes: keyframes as Keyframe[], options: options as KeyframeAnimationOptions });
      return { cancel: vi.fn(), finish: vi.fn(), finished: Promise.resolve() } as unknown as Animation;
    } as typeof Element.prototype.animate;
  });
  afterEach(() => {
    delete (Element.prototype as Partial<Element>).animate;
  });

  const sheetOf = (l: Lift) => l.el.className;
  const endOf = (l: Lift) => Number(l.options.delay ?? 0) + Number(l.options.duration);

  test("a close in the hold lifts the dusk in the reverse of its fall: the black first, the edges last, within 0.6 s", () => {
    mountApp();
    fireEvent.click(line());
    advance(FILM_DIM_MS + 500);
    fireEvent.click(screen.getByRole("button", { name: "Close the film" }));
    const dusk = document.querySelector(".film-dusk")!;
    expect(dusk.getAttribute("data-up")).toBe("lift");
    expect(lifts.map(sheetOf)).toEqual(["dusk-black", "dusk-night", "dusk-cool", "dusk-edge"]);
    const starts = lifts.map((l) => Number(l.options.delay ?? 0));
    expect([...starts].sort((a, b) => a - b)).toEqual(starts);
    for (const l of lifts) {
      expect(l.keyframes.at(-1), sheetOf(l)).toEqual({ opacity: 0 });
      expect(l.options.fill, sheetOf(l)).toBe("both"); // each held where it was until its turn
      expect(endOf(l), sheetOf(l)).toBeLessThanOrEqual(FILM_UP_MS);
    }
    expect(Math.max(...lifts.map(endOf))).toBe(FILM_UP_MS);
    advance(FILM_UP_MS);
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  test("with reduced motion only the black lifts, a plain 0.6 s fade", () => {
    setReducedMotion(true);
    mountApp();
    fireEvent.click(line());
    advance(300);
    fireEvent.keyDown(document.activeElement!, { key: "Escape" });
    expect(lifts.map(sheetOf)).toEqual(["dusk-black"]);
    expect(Number(lifts[0].options.delay ?? 0)).toBe(0);
    expect(endOf(lifts[0])).toBe(FILM_UP_MS);
  });

  test("on the direct link, closed before its click, the dark lifts the same way", () => {
    window.history.replaceState(null, "", "/?film");
    mountApp();
    fireEvent.click(screen.getByRole("button", { name: "Close the film" }));
    expect(lifts.map(sheetOf)).toEqual(["dusk-black", "dusk-night", "dusk-cool", "dusk-edge"]);
  });

  test("a close once the film has risen lifts nothing: the layer fades out over the page", () => {
    openFromLine();
    fireEvent.click(screen.getByRole("button", { name: "Close the film" }));
    expect(lifts).toHaveLength(0);
    expect(document.querySelector(".film-dusk")).toBeNull();
  });

  test("without the Web Animations API the dusk clears as one, from where it is", () => {
    delete (Element.prototype as Partial<Element>).animate;
    mountApp();
    fireEvent.click(line());
    advance(1_000);
    fireEvent.click(screen.getByRole("button", { name: "Close the film" }));
    expect(document.querySelector(".film-dusk")!.getAttribute("data-up")).toBe("fade");
  });
});
