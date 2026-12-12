# The film's lights-down entrance — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** One click on "A minute with Flow" lifts the Start page off, dims the light into the film's night and starts the film, with no title screen and no second click.

**Architecture:** Flow starts a silent Web Audio context on the click and lends it to the film (same origin) as `window.flowFilmAudio`; Flow choreographs the lift-off, the dim and the hold; the film's Flow mode drops its title screen, waits for a new `play` command, and plays through the lent context.

**Spec:** `docs/superpowers/specs/2026-12-11-film-design.md`, section "Amendment: the lights-down entrance" (it overrides the title-screen parts). Earlier plan: `docs/superpowers/plans/2026-12-11-film.md` (its Global Constraints still bind, except the title-screen copy).

## Global Constraints

- Same rules as before: on `main`; subagents never commit; the orchestrator commits by path; no deploy; the talk build of the film (no `VITE_FILM_HOST`) unchanged; public-repo text neutral.
- New command Flow → film: `{ type: "flow-film", command: "play" }` (sent with `location.origin`, like `took` and `close`). Events unchanged.
- The lent engine: Flow sets `window.flowFilmAudio` to its `AudioContext` before the iframe is created and deletes it after closing the context. The film uses `window.parent.flowFilmAudio` only if it quacks like an AudioContext (`createGain`, `decodeAudioData`, `resume`, `state`; never `instanceof`, which fails across documents); otherwise it makes its own.
- Timings: lift-off with `fade-ink` and `var(--lift)`, pieces about 60 ms apart in reverse entrance order, each about 600 ms; the dim 2500 ms (warm paper → cool dusk → black, edges first); the hold's dot appears after 1500 ms of holding and breathes (opacity about .15 to .45, 2.4 s cycle); close during dim or hold: lights back up over 600 ms, then Start's usual entrance; reduced motion: a 600 ms fade to black.
- Copy: direct link `A minute with Flow · click to start · sound on` (Flow); refused engine `Click to start` (the film). Remove the title screen's copy and the turn-sideways copy from the film's Flow mode.
- Nothing is audible before the film's first frame (an iOS unlock may play one silent buffer).

---

### Task A: the film waits for `play` and plays through the lent engine (presentation repo)

**Files:** `../presentation/src/scenes/ad/embed.ts`, `../presentation/scripts/embed.test.mjs`, `../presentation/src/scenes/ad/AdScene.ts`, `../presentation/src/scenes/ad/audio/transport.ts`, `../presentation/src/scenes/ad/ad.css` (remove what the title screen no longer needs).

**Interfaces:** `parseCommand` accepts `"play"`; `export function lentContext(w: { flowFilmAudio?: unknown } | null): AudioContext | null` (the duck-typed check); `Transport` can be given an existing context (and then never closes it on dispose; it disconnects its own nodes).

- [ ] Tests first (`embed.test.mjs`): `parseCommand({type:"flow-film",command:"play"}) === "play"`; `lentContext` returns the object for a context-shaped stub and `null` for `{}`, a string, `null`, and a stub missing `decodeAudioData`.
- [ ] In Flow mode: no hint, no play mark, no title; the curtain stays black until play. `ready` as before. On `play`: if the context is `running`, play from 0; else call `resume()`, and if it is still not running after about 300 ms show one quiet `Click to start` line on the dark and start on the next click inside the film. Escape still forwards `close`. Clicks and Space before `play` do nothing.
- [ ] Talk mode unchanged: re-run the four-frame comparison against `/private/tmp/claude-501/s/309554379571/scratchpad/film/`.
- [ ] `npm run typecheck && npm test`; report to `…/sdd/2026-12-12-entrance/task-a-report.md`.

### Task B: Flow's lift-off, lights down, hold and sound start (ask-nack-shop)

**Files:** `web/src/components/FilmLayer.tsx` and its test, `web/src/App.tsx`, `web/src/styles/film.css`, `web/src/styles/start.css` if needed, a new `web/src/film/audio.ts` with its test; docs: `ARCHITECTURE.md` (Section 8 and F101: the entrance), `docs/superpowers/specs` untouched.

**Interfaces:** `export function startFilmAudio(): AudioContext | null` (in the click handler: set `navigator.audioSession.type` when present, create the context, `resume()`, play one silent one-sample buffer, set `window.flowFilmAudio`); `export function stopFilmAudio(): void` (close it, delete the property). FilmLayer phases: `dim` → `hold` (only if not ready) → `rise` (send `play`, show the frame) → the existing `open`; `data-film="open"` is set when the dim ends.

- [ ] Tests first (fake timers, a stubbed `AudioContext`): one click creates the context synchronously in the handler and sets `window.flowFilmAudio`; `play` is posted only when both the dim has ended (2500 ms) and `ready` has arrived, in either order; the dot shows after 1500 ms of holding and not before; close during the dim and during the hold: no `play`, the context is closed, `window.flowFilmAudio` removed, focus back on the line, Start re-enters; the direct link shows the click-to-start line and starts on its click; reduced motion: the dim is 600 ms; the existing 30 s visible-ready timer, backstop and hand-off tests still pass.
- [ ] The look: the lift-off order and the dim's colours (warm paper → cool dusk → black, edges first) checked in real Chrome with frames every 200 ms (scratchpad), as the hand-off task did; the film's first frame must follow the dim's black with no flash.
- [ ] `cd web && npm test`, `npx tsc --noEmit`; report to `…/sdd/2026-12-12-entrance/task-b-report.md`.

### Then
- [ ] Review each task; rebuild `make web-local`; check the whole journey in Chrome; hand Nguyen http://localhost:8088/.
