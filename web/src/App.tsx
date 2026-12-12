// The page: one stage, with the pieces each stage shows. All state and actions come from useSession. Over it all, the
// product detail view (ProductDetail.tsx), which anything showing a product opens through the detail context, and the
// film's layer (FilmLayer.tsx), which the Start page's film line or the direct link (`?film`) opens; while either is
// open, the rest of the page is inert and still. At the film's end the layer hands the page back (Handoff.tsx).
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { flushSync } from "react-dom";
import type { Transport } from "./api/client";
import { liveDetails, type DetailSource } from "./api/detail";
import { Composer } from "./components/Composer";
import { Confirmation } from "./components/Confirmation";
import { DemoMenu } from "./components/DemoMenu";
import { DemoStamp } from "./components/DemoStamp";
import { FilmLayer } from "./components/FilmLayer";
import { FILM_KEEP_MS, Handoff } from "./components/Handoff";
import { Header } from "./components/Header";
import { DetailModal } from "./components/ProductDetail";
import { Sheet } from "./components/Sheet";
import { FILM_FAILED, Start } from "./components/Start";
import { Thread } from "./components/Thread";
import { isScripted, PHOTOS_TO_TRY, RECORDINGS, type PhotoToTry } from "./demo";
import { replayPrompt } from "./demo/replay";
import type { Recording } from "./demo/types";
import { lendFilmAudio, startFilmAudio, stopFilmAudio, warmFilmAudio } from "./film/audio";
import { filmBuilt, filmRequested, screenFits, withoutFilm, type Box } from "./film/film";
import { REDUCED_FADE_MS } from "./film/handoff";
import { isCalm } from "./hooks/useCalm";
import { useKeyboardModality } from "./hooks/useKeyboardModality";
import { installPress } from "./motion/press";
import { useAnnouncements } from "./state/announce";
import { DetailContext, type DetailTarget } from "./state/detail";
import { canCheckout, nudgePartners } from "./state/rules";
import { EXAMPLES, type Example } from "./state/examples";
import type { Stage } from "./state/stage";
import { useSession, type Scene } from "./state/useSession";
import "./styles/takeover.css"; // the stage's take-over after Place order (the conversation lifts off the page)
import "./styles/film.css"; // the film's layer, and the page under it
import "./styles/narrow.css"; // narrow windows (under 760 px): after every component's sheet, so its rules win

/** Where the film stands (FilmLayer.tsx): closed; its layer open over the page; handing the page back at its end; or
 *  landed, its last shot become the Start page. */
type FilmState = "closed" | "open" | "handoff" | "landed";

/** The film's layer, which outlives the page's film state: mounted from an open until a close, or, once the page has
 *  landed, until the film is done (its last chord has rung out), `FILM_KEEP_MS` at most. `id` makes each open a fresh
 *  layer. */
interface FilmLayerState { id: number; landed: boolean }

/** For tests and main.tsx: `transport`, a fake or the scripted API (`?api=scripted`, any build); `initial`, a fixed screen
 *  (dev's `?scene=`); `scripted`, the transport plays scripted turns, so the page wears the "Scripted demo" stamp;
 *  `recordings`, what the Demo menu replays (the recorded ones, plus the scripted tour in dev and with `?api=scripted`);
 *  `details`, where the product detail view reads a store product (the live API, or the scripted demo's own first);
 *  `detail`, a product detail view open from the start (dev's `?detail=`). */
export default function App({ transport, initial, scripted = false, recordings = RECORDINGS, details = liveDetails, detail: openAtStart = null }: {
  transport?: Transport; initial?: Scene; scripted?: boolean; recordings?: Recording[]; details?: DetailSource;
  detail?: DetailTarget | null;
}) {
  const stageRef = useRef<HTMLElement>(null);
  const session = useSession({ transport, initial });
  useKeyboardModality(); // the message box's ring shows for keyboard users (composer.css)
  useEffect(() => installPress(), []); // a ring of ink opens where a piece is pressed (motion.css, motion/press.ts)
  const { conv, stage, order } = session;
  const stepsOpen = initial?.stepsOpen ?? false;
  const inputRef = useRef<HTMLInputElement>(null);
  const [detail, setDetail] = useState<DetailTarget | null>(openAtStart);
  const openDetail = useCallback((target: DetailTarget) => setDetail(target), []);
  const closeDetail = useCallback(() => setDetail(null), []);
  // A new conversation closes the detail view with the old one (its product belongs to the conversation that's gone).
  const { restart: restartSession } = session;
  const restart = useCallback(() => { setDetail(null); restartSession(); }, [restartSession]);

  // A failed first question that the shopper edited away leaves an empty thread: that is the Start page.
  const shown: Stage = stage === "chat" && conv.turns.length === 0 ? "start" : stage;
  const chatting = shown === "chat" || shown === "clearing";
  const sheetOpen = conv.sheet.open;

  // The film. `open` and `handoff`: its layer covers the page, which is inert; `landed`: its last shot has become this
  // Start page (the hand-off), which keeps its wordmark and tagline in place while it shows. On the click the page's
  // pieces lift off as the lights go down (`data-film="dim"`, film.css), and once they are down it rests under the dark
  // (`"open"`); on the direct link it is under the dark at once. The link opens it on load where the film can play, and
  // leaves the address without `film`; on a phone the Start page says where it plays instead. After a failure the page
  // says the film couldn't load, for the rest of the visit.
  //
  // The film plays through a sound engine Flow lends it (film/audio.ts), made before the film's frame exists: in the
  // click on the film line, or, on the direct link, asleep now, for the click on the dark to wake. It is closed when
  // the layer, and the frame with it, has gone. (The initializer may run twice in development: lending is idempotent.)
  const [filmAtLoad] = useState(() => {
    const asked = filmBuilt() && filmRequested(window.location.search);
    const open = asked && screenFits();
    if (open) lendFilmAudio();
    return { open, note: asked && !screenFits() };
  });
  const [filmState, setFilmState] = useState<FilmState>(filmAtLoad.open ? "open" : "closed");
  const [filmLayer, setFilmLayer] = useState<FilmLayerState | null>(filmAtLoad.open ? { id: 0, landed: false } : null);
  const [filmEnd, setFilmEnd] = useState<{ word: Box; tag: Box; reduced: boolean } | null>(null);
  const [filmNote, setFilmNote] = useState<"note" | "failed" | null>(filmAtLoad.note ? "note" : null);
  const [filmDirect, setFilmDirect] = useState(filmAtLoad.open);
  const [filmSunk, setFilmSunk] = useState(filmAtLoad.open);
  const filmNow = useRef(filmState);
  useLayoutEffect(() => {
    filmNow.current = filmState;
  });
  const filmCovers = filmState === "open" || filmState === "handoff";
  const filmLine = filmNote === "failed" ? "failed" : filmBuilt() && screenFits() ? "line" : filmNote ?? undefined;
  const dataFilm = filmState === "landed" ? "landed" : filmCovers ? (filmSunk ? "open" : "dim") : undefined;

  useEffect(() => {
    if (!filmAtLoad.open) return;
    const { pathname, search, hash } = window.location;
    if (filmRequested(search)) window.history.replaceState(window.history.state, "", pathname + withoutFilm(search) + hash);
  }, [filmAtLoad]);

  const openFilm = useCallback(() => {
    startFilmAudio(); // in the click itself: the browser lets sound start only from the visitor's gesture
    setFilmDirect(false);
    setFilmSunk(false);
    setFilmEnd(null);
    setFilmLayer((l) => ({ id: (l?.id ?? 0) + 1, landed: false }));
    setFilmState("open");
  }, []);
  const filmShown = useCallback(() => setFilmSunk(true), []);
  // A failure while the page is being handed back changes nothing: the film has played.
  const filmFailed = useCallback(() => {
    if (filmNow.current !== "handoff") setFilmNote("failed");
  }, []);

  // The hand-off (Handoff.tsx). Flow's own wordmark and tagline go on the page over the film's first, then the film is
  // told to drop its own (flushSync: they are drawn before the film hears). With reduced motion, or with no Start page
  // under the film to land on, nothing travels: the page lands at once and the film's last shot cross-fades into it,
  // its words with it, so the film is told only once the fade is over. (So too if the film's boxes are empty.)
  const filmHandoff = useCallback((e: { word: Box; tag: Box }, post: (c: "took" | "close") => void) => {
    const drawn = (b: Box) => b.w > 0 && b.h > 0 && b.fontSize > 0;
    const reduced = isCalm() || !stageRef.current?.querySelector(".start .start-word") || !drawn(e.word) || !drawn(e.tag);
    flushSync(() => {
      setFilmEnd({ word: e.word, tag: e.tag, reduced });
      setFilmState("handoff");
    });
    if (reduced) window.setTimeout(() => post("took"), REDUCED_FADE_MS);
    else post("took");
  }, []);
  const filmTargets = useCallback(() => {
    const at = (sel: string) => stageRef.current?.querySelector(`.start ${sel}`)?.getBoundingClientRect() ?? new DOMRect();
    return { word: at(".start-word"), tag: at(".start-tag") };
  }, []);
  // Landed: the Start page is the visitor's, the cursor in its ask box (in the commit that lifts the page's inertness and
  // takes the travelling wordmark away). The layer stays, out of the way, for the film's last chord.
  const filmLanding = useRef(false);
  const filmLanded = useCallback(() => {
    filmLanding.current = true;
    setFilmState("landed");
    setFilmLayer((l) => l && { ...l, landed: true });
  }, []);
  useLayoutEffect(() => {
    if (filmState !== "landed" || !filmLanding.current) return;
    filmLanding.current = false;
    inputRef.current?.focus({ preventScroll: true });
  }, [filmState]);
  // The film is done (its music has ended): the layer goes, once the page has landed; before that it is not the end yet.
  const filmEnded = useCallback(() => setFilmLayer((l) => (l?.landed ? null : l)), []);
  // The layer has gone (closed, or its frame kept for the last chord no longer): the film's engine goes with it, or
  // sounds the film scheduled on it would play on. No cleanup on unmount: StrictMode's development remount would run it
  // and close the engine the direct link lent before its frame existed (the page itself never unmounts).
  useEffect(() => {
    if (filmLayer === null) stopFilmAudio();
  }, [filmLayer]);
  const filmKept = filmLayer?.landed ? filmLayer.id : null;
  useEffect(() => {
    if (filmKept === null) return;
    const t = window.setTimeout(() => setFilmLayer((l) => (l?.id === filmKept ? null : l)), FILM_KEEP_MS);
    return () => window.clearTimeout(t);
  }, [filmKept]);

  // Closed: the page comes back with its usual entrance, and focus goes back to the film line (or, after a failure,
  // which takes the line away, to the message box) once the page is no longer inert. A close during the hand-off lands
  // the page at once instead, with nothing left travelling over it.
  const filmBack = useRef(false);
  const filmClosed = useCallback(() => {
    if (filmNow.current === "handoff") {
      setFilmEnd(null);
      filmLanded();
      return;
    }
    filmBack.current = true;
    setFilmSunk(false);
    setFilmState("closed");
    setFilmLayer(null);
  }, [filmLanded]);
  useEffect(() => {
    if (filmState !== "closed" || !filmBack.current) return;
    filmBack.current = false;
    const line = stageRef.current?.querySelector<HTMLElement>("button.start-film");
    (line ?? inputRef.current)?.focus({ preventScroll: true });
  }, [filmState]);
  // The landed state belongs to the Start page the film landed on: once the stage leaves it, a later fresh Start page
  // inks in in full (the layer may stay a moment longer, unseen, for the last chord).
  useEffect(() => {
    if (filmState === "landed" && shown !== "start") setFilmState("closed");
  }, [filmState, shown]);

  // Escape closes the sheet, whoever opened it, and puts the shopper back in the message box.
  useEffect(() => {
    if (!sheetOpen) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.isComposing) return; // an Escape that ends an IME composition is the input method's
      inputRef.current?.focus({ preventScroll: true });
      session.closeSheet();
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [sheetOpen, session.closeSheet]);

  // Alt+Shift+N starts a new conversation from anywhere on the page, as the Demo menu's New conversation does (the code,
  // not the key: with Option held, macOS types another character).
  const conversing = shown === "start" || shown === "chat";
  useEffect(() => {
    if (!conversing || filmCovers) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.code !== "KeyN" || !e.altKey || !e.shiftKey || e.ctrlKey || e.metaKey || e.repeat) return;
      e.preventDefault();
      restart();
      inputRef.current?.focus({ preventScroll: true });
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [conversing, restart, filmCovers]);

  // The page's own voice: what happened (NACK answered, a failure, a sheet NACK opened or changed, which takes no focus,
  // the order), said once each in a polite live region that is there on every stage (state/announce.ts). The film's
  // failure note too, once its layer has gone: a region outside an open dialog may go unheard.
  const announced = useAnnouncements(conv, order, filmNote === "failed" && filmLayer === null ? FILM_FAILED : null);

  // The message box has focus on the Start page: on first load and whenever the page returns to it (unless the film
  // opened over it from the direct link: the film has focus then).
  const previous = useRef<Stage | null>(null);
  useEffect(() => {
    if (shown === "start" && previous.current !== "start" && !filmCovers) inputRef.current?.focus();
    previous.current = shown;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shown]);

  const partnersReady = useMemo(() => conv.turns.some((t) => t.kind === "text" && t.status === "done"), [conv.turns]);

  // Retry and Edit message take their button away with the note, so focus goes back to the message box.
  const retry = (id: string) => { session.retry(id); inputRef.current?.focus(); };
  const edit = (id: string) => { session.edit(id); inputRef.current?.focus(); };
  // So does an example: its slip goes with the Start page, and the shopper can type a follow-up at once.
  const example = (ex: Example) => { void session.sendExample(ex); inputRef.current?.focus(); };
  // The Demo menu's items leave the presenter in the message box: on a replay's first request, a fresh page, or a photo
  // waiting for its question.
  const pick = (rec: Recording) => { session.startReplay(rec); inputRef.current?.focus(); };
  const startOver = () => { restart(); inputRef.current?.focus(); };
  const tryPhoto = (p: PhotoToTry) => { void session.attachPhotoFrom(p.photo); inputRef.current?.focus(); };
  const replay = session.replay ? replayPrompt(session.replay, conv) : null;

  // In a replay, a typed request after a pill's: Enter plays it, so focus leaves the pill (or nowhere, as a click leaves it
  // in Safari) for the message box.
  const replayNext = replay?.next ?? null;
  const replayAt = session.replay?.next ?? null;
  useEffect(() => {
    if (replayNext !== "text") return;
    const at = document.activeElement;
    if (!at || at === document.body || at.closest(".pill")) inputRef.current?.focus({ preventScroll: true });
  }, [replayNext, replayAt]);

  // In a replay NACK's partner suggestion, and the Partners pill's nudge, show only when Partners is what plays next:
  // otherwise "Search partners" could do nothing.
  const partnersNext = replay === null || replay.next === "partners";

  // Leaving the conversation (Place order, a new conversation) closes the detail view with it.
  useEffect(() => {
    if (shown !== "chat" && shown !== "start") setDetail(null);
  }, [shown]);

  return (
    <main ref={stageRef} className="stage light" data-stage={shown} data-sheet={sheetOpen ? conv.sheet.tab : undefined}
      data-detail={detail ? "" : undefined} data-film={dataFilm}>
      <DetailContext value={openDetail}>
      {/* Everything but the detail view, the film's layer and the page's voice: inert while the view or the film covers
          it (a box of its own only for inertness: `display: contents`, so the stage still lays out each piece). */}
      <div className="stage-page" inert={detail !== null || filmCovers || undefined}>
      <div className="desk" aria-hidden="true" />
      <Header visible={chatting} />
      {(scripted || (session.replay !== null && isScripted(session.replay.recording))) && <DemoStamp />}
      {shown === "start" && <Start examples={EXAMPLES} onExample={example} locked={conv.locked} film={filmLine} onFilm={openFilm}
        onFilmNear={warmFilmAudio} />}
      {chatting && (
        <Thread
          turns={conv.turns}
          partnersOn={conv.partnersOn}
          stepsOpen={stepsOpen}
          onRetry={retry}
          onEdit={edit}
          onRestart={restart}
          onSearchPartners={session.pressPartners}
          suggest={partnersNext}
        />
      )}
      {(shown === "start" || chatting) && (
        <Composer
          draft={session.draft}
          onDraft={session.setDraft}
          onSend={session.send}
          photo={session.photo}
          photoError={session.photoError}
          onPhoto={(file) => void session.attachPhoto(file)}
          onRemovePhoto={session.removePhoto}
          partnersOn={conv.partnersOn}
          nudgePartners={nudgePartners(conv) && partnersNext}
          showCheckout={canCheckout(conv)}
          sheetTab={sheetOpen ? conv.sheet.tab : null}
          busy={session.busy}
          onPartners={session.pressPartners}
          onCheckout={session.pressCheckout}
          replay={replay}
          inputRef={inputRef}
          partnersReady={partnersReady}
          preparing={session.preparing}
          locked={conv.locked}
        />
      )}
      <Sheet
        open={sheetOpen}
        tab={conv.sheet.tab}
        report={conv.report}
        cart={conv.cart}
        busy={session.busy}
        onTab={session.openSheet}
        onClose={session.closeSheet}
        onPlaceOrder={session.placeOrder}
        fallbackFocus={inputRef}
        openedBy={conv.sheetBy}
        returnFocus={stage === "chat"}
      />
      {/* Through the take-over it stays for its fade, inert: nothing may start over under the order being placed. */}
      {(conversing || shown === "clearing") && (
        <DemoMenu recordings={recordings} onPick={pick} onNew={startOver} photos={PHOTOS_TO_TRY} onPhoto={tryPhoto}
          active={conversing && !filmCovers} />
      )}
      {(shown === "receipt" || shown === "returning") && order && (
        <Confirmation order={order} leaving={shown === "returning"} onContinue={session.continueChatting} />
      )}
      </div>
      <DetailModal target={detail} report={conv.report} source={details} onClose={closeDetail} fallbackFocus={inputRef} />
      </DetailContext>
      {filmLayer && (
        <FilmLayer
          key={filmLayer.id}
          direct={filmDirect}
          onShown={filmShown}
          onClosed={filmClosed}
          onFailed={filmFailed}
          onHandoff={filmHandoff}
          onDone={filmEnded}
          done={false /* the whole layer goes instead (filmEnded) */}
          landed={filmLayer.landed}
          handoff={filmEnd && (filmState === "handoff" || filmState === "landed") ? (frame) => (
            <Handoff word={filmEnd.word} tag={filmEnd.tag} targets={filmTargets} frame={frame} reduced={filmEnd.reduced}
              onLanded={filmLanded} />
          ) : undefined}
        />
      )}
      <p className="announcer visually-hidden" aria-live="polite" aria-atomic="true">{announced}</p>
    </main>
  );
}
