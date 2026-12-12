import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import App from "../App";
import { makeScriptedTransport } from "../demo/scripted";
import { FILM_URL, type Box } from "../film/film";
import { BEAT_MS } from "../state/announce";
import { FILM_BACKSTOP_MS, FILM_READY_MS, FilmLayer, type FilmLayerProps } from "./FilmLayer";

const LINE = /A minute with Flow/;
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

/** The Start page with the film line, clicked, and the layer's fade-in over. */
function openFromLine() {
  const view = mountApp();
  fireEvent.click(line());
  advance(600);
  return view;
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubEnv("VITE_FILM", "1");
  screenOf(1440, 900);
  pageHidden = false;
  Object.defineProperty(document, "hidden", { configurable: true, get: () => pageHidden });
});

afterEach(() => {
  cleanup();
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
    // Focus is in the film, so Space or Enter reach its title screen.
    expect(document.activeElement).toBe(f);
  });

  test("the page sinks into the layer's dark only once its 600 ms fade-in ends", () => {
    mountApp();
    fireEvent.click(line());
    expect(stage().hasAttribute("data-film")).toBe(false);
    advance(599);
    expect(stage().hasAttribute("data-film")).toBe(false);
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
    // Silence: 30 s without a word from the film.
    let view = openFromLine();
    advance(30_000 - 600 - 1);
    expect(screen.getByRole("dialog", { name: "A minute with Flow" })).toBeTruthy();
    advance(1);
    advance(400);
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

    // An error from the film, here after it said it was ready.
    view = openFromLine();
    fromFilm({ type: "flow-film", event: "ready" });
    const film = told();
    fromFilm({ type: "flow-film", event: "error", reason: "WebGL is not available" });
    expect(film).toHaveBeenCalledWith({ type: "flow-film", command: "close" }, location.origin);
    advance(400);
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
    // No page to fade from: the page is under the dark from the first frame, and focus is in the film.
    expect(stage().getAttribute("data-film")).toBe("open");
    expect(document.activeElement).toBe(frame());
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
    advance(400);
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
    expect(page.hasAttribute("inert")).toBe(true); // through the fade
    advance(400);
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
    advance(400);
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

  test("it tells when it has faded in, unless the direct link opened it", () => {
    const onShown = vi.fn();
    const view = render(<FilmLayer {...layerProps({ onShown })} />);
    expect(screen.getByRole("dialog").getAttribute("data-phase")).toBe("in");
    advance(599);
    expect(onShown).not.toHaveBeenCalled();
    advance(1);
    expect(onShown).toHaveBeenCalledTimes(1);
    expect(screen.getByRole("dialog").getAttribute("data-phase")).toBe("open");
    view.unmount();

    render(<FilmLayer {...layerProps({ onShown, direct: true })} />);
    expect(screen.getByRole("dialog").getAttribute("data-phase")).toBe("open");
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
