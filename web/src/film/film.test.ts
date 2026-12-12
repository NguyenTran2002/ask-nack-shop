import { describe, expect, test } from "vitest";
import { FILM_URL, filmBuilt, filmCommand, filmRequested, parseFilmEvent, screenFits, withoutFilm } from "./film";

describe("the film's contract and screen rule", () => {
  test("the screen rule passes iPads and desktops, never phones", () => {
    expect(screenFits({ width: 1440, height: 900 })).toBe(true);
    expect(screenFits({ width: 768, height: 1024 })).toBe(true); // iPad upright
    expect(screenFits({ width: 744, height: 1133 })).toBe(true); // iPad mini
    expect(screenFits({ width: 430, height: 932 })).toBe(false); // largest phone
    expect(screenFits({ width: 932, height: 430 })).toBe(false); // same phone sideways
    expect(screenFits({ width: 699, height: 1200 })).toBe(false);
  });

  test("the screen rule reads window.screen by default", () => {
    expect(typeof screenFits()).toBe("boolean");
  });

  test("the film lives under Flow's base", () => {
    expect(FILM_URL).toBe(`${import.meta.env.BASE_URL}film/`);
  });

  test("filmBuilt only for '1'", () => {
    expect(filmBuilt("1")).toBe(true);
    expect(filmBuilt("")).toBe(false);
    expect(filmBuilt(undefined)).toBe(false);
  });

  test("the direct link is ?film, and is removed cleanly", () => {
    expect(filmRequested("?film")).toBe(true);
    expect(filmRequested("?api=scripted&film=")).toBe(true);
    expect(filmRequested("?api=scripted")).toBe(false);
    expect(withoutFilm("?film")).toBe("");
    expect(withoutFilm("?api=scripted&film")).toBe("?api=scripted");
    expect(withoutFilm("")).toBe("");
  });

  test("parseFilmEvent accepts the contract and nothing else", () => {
    const box = { x: 1, y: 2, w: 3, h: 4, fontSize: 300, fontWeight: 600 };
    expect(parseFilmEvent({ type: "flow-film", event: "ready" })).toEqual({ event: "ready" });
    expect(parseFilmEvent({ type: "flow-film", event: "playing" })).toEqual({ event: "playing" });
    expect(parseFilmEvent({ type: "flow-film", event: "done" })).toEqual({ event: "done" });
    expect(parseFilmEvent({ type: "flow-film", event: "close" })).toEqual({ event: "close" });
    expect(parseFilmEvent({ type: "flow-film", event: "handoff", word: box, tag: box })).toEqual({ event: "handoff", word: box, tag: box });
    expect(parseFilmEvent({ type: "flow-film", event: "error", reason: "webgl" })).toEqual({ event: "error", reason: "webgl" });
    expect(parseFilmEvent({ type: "flow-film", event: "handoff", word: { ...box, x: "1" }, tag: box })).toBeNull();
    expect(parseFilmEvent({ type: "flow-film", event: "handoff", word: { ...box, h: NaN }, tag: box })).toBeNull();
    expect(parseFilmEvent({ type: "flow-film", event: "handoff", word: box })).toBeNull();
    expect(parseFilmEvent({ type: "flow-film", event: "error" })).toBeNull();
    expect(parseFilmEvent({ type: "other", event: "ready" })).toBeNull();
    expect(parseFilmEvent({ type: "flow-film", event: "dance" })).toBeNull();
    expect(parseFilmEvent("ready")).toBeNull();
    expect(parseFilmEvent(null)).toBeNull();
  });

  test("filmCommand shapes", () => {
    expect(filmCommand("took")).toEqual({ type: "flow-film", command: "took" });
    expect(filmCommand("close")).toEqual({ type: "flow-film", command: "close" });
    expect(filmCommand("play")).toEqual({ type: "flow-film", command: "play" });
  });
});
