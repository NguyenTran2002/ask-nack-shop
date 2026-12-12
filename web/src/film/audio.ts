// The sound engine Flow lends the film. Browsers start sound only from a visitor's click or key (Safari strictest of
// all), and the film's own page never gets that click: the visitor clicks Flow's film line. So Flow makes a Web Audio
// context in that click, wakes it silently, and lends it to the film (same origin) as `window.flowFilmAudio`; the film
// plays through it (it takes it only if it looks like an AudioContext, and otherwise makes its own). Nothing is heard
// until the film's first frame: the only sound made here is one sample of silence, which is what unlocks the output on
// iOS. The lent engine is closed when the film's layer has gone (App.tsx).
//
// The direct link has no click to start with, but its film loads at once: `lendFilmAudio` lends an engine asleep
// before the film's frame exists, so the film can load on it, and the visitor's click on the dark wakes it
// (`wakeFilmAudio`). On the film line, `startFilmAudio` does both in the click.

type AudioWindow = Window & { flowFilmAudio?: AudioContext; AudioContext?: typeof AudioContext; webkitAudioContext?: typeof AudioContext };
type SessionNavigator = Navigator & { audioSession?: { type: string } };

let engine: AudioContext | null = null;
/** The browser's audio has been woken on this page: a context has been made here. */
let awake = false;

/** The browser's audio context constructor, if it has one. */
function audioContext(): typeof AudioContext | undefined {
  const w = window as AudioWindow;
  return w.AudioContext ?? w.webkitAudioContext;
}

/**
 * When the pointer or keyboard focus reaches the film line, ahead of the click. A browser's first audio context wakes its
 * audio, which can hold the page for a quarter of a second, and the engine must be made in the click itself, so the
 * lights would go down that much late: here a context is made and closed at once, nothing played, so the click's own is
 * made in a moment. Once per page, and never while an engine is lent. A browser may note in its developer tools that
 * this one was not allowed to start; it was never meant to.
 */
export function warmFilmAudio(): void {
  if (awake || engine) return;
  awake = true;
  const Context = audioContext();
  if (!Context) return;
  try {
    const warm = new Context({ latencyHint: "playback" });
    settle(() => warm.close());
  } catch {
    // the click will try again, and the film has its own way to ask
  }
}

/** The engine lent to the film, made asleep if there is none (or the last one was closed). Null without Web Audio. */
export function lendFilmAudio(): AudioContext | null {
  if (engine && engine.state !== "closed") return engine;
  const w = window as AudioWindow;
  // Safari 16.4 and later: play as media, so an iPad's silent switch does not mute the film. Before the context exists.
  try {
    const session = (navigator as SessionNavigator).audioSession;
    if (session) session.type = "playback";
  } catch {
    // an audio session that refuses the type: the film still plays, as other media do
  }
  const Context = audioContext();
  if (!Context) return null;
  awake = true;
  let made: AudioContext;
  try {
    // The film's own setting: larger buffers, so its music never crackles.
    made = new Context({ latencyHint: "playback" });
  } catch {
    return null;
  }
  engine = made;
  w.flowFilmAudio = made;
  return made;
}

/** In a visitor's click or key: the lent engine (made if need be), woken, with one sample of silence played. */
export function wakeFilmAudio(): AudioContext | null {
  const ctx = lendFilmAudio();
  if (!ctx) return null;
  settle(() => ctx.resume()); // refused: the film asks for a click of its own
  try {
    const silence = ctx.createBufferSource();
    silence.buffer = ctx.createBuffer(1, 1, ctx.sampleRate);
    silence.connect(ctx.destination);
    silence.start(0);
  } catch {
    // no unlock needed, or none possible: the film still has its own way to ask
  }
  return ctx;
}

/** In the click on the film line: a fresh engine, woken and lent (an engine left from an earlier showing is closed). */
export function startFilmAudio(): AudioContext | null {
  stopFilmAudio();
  return wakeFilmAudio();
}

/** The film's layer has gone: the engine is closed and taken back. */
export function stopFilmAudio(): void {
  const ctx = engine;
  engine = null;
  delete (window as AudioWindow).flowFilmAudio;
  if (ctx && ctx.state !== "closed") settle(() => ctx.close());
}

/** Calls `f` and lets it fail quietly, whether it throws or its promise rejects (an older Safari's prefixed context
 *  returns no promise at all). */
function settle(f: () => Promise<unknown> | undefined): void {
  try {
    void Promise.resolve(f()).catch(() => undefined);
  } catch {
    // nothing to undo
  }
}
