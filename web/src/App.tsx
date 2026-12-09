// The page: one stage, with the pieces each stage shows. All state and actions come from useSession.
import { useEffect, useMemo, useRef } from "react";
import type { Transport } from "./api/client";
import { Composer } from "./components/Composer";
import { Confirmation } from "./components/Confirmation";
import { DemoMenu } from "./components/DemoMenu";
import { DemoStamp } from "./components/DemoStamp";
import { Header } from "./components/Header";
import { Sheet } from "./components/Sheet";
import { Start } from "./components/Start";
import { Thread } from "./components/Thread";
import { isScripted, PHOTOS_TO_TRY, RECORDINGS, type PhotoToTry } from "./demo";
import { replayPrompt } from "./demo/replay";
import type { Recording } from "./demo/types";
import { canCheckout, nudgePartners } from "./state/rules";
import { EXAMPLES, type Example } from "./state/examples";
import type { Stage } from "./state/stage";
import { useSession, type Scene } from "./state/useSession";
import "./styles/takeover.css"; // the stage's take-over after Place order (the conversation lifts off the page)

/** For tests and main.tsx: `transport`, a fake or the scripted API (`?api=scripted`, any build); `initial`, a fixed screen
 *  (dev's `?scene=`); `scripted`, the transport plays scripted turns, so the page wears the "Scripted demo" stamp;
 *  `recordings`, what the Demo menu replays (the recorded ones, plus the scripted tour in dev and with `?api=scripted`). */
export default function App({ transport, initial, scripted = false, recordings = RECORDINGS }: {
  transport?: Transport; initial?: Scene; scripted?: boolean; recordings?: Recording[];
}) {
  const session = useSession({ transport, initial });
  const { conv, stage, order } = session;
  const stepsOpen = initial?.stepsOpen ?? false;
  const inputRef = useRef<HTMLInputElement>(null);

  // A failed first question that the shopper edited away leaves an empty thread: that is the Start page.
  const shown: Stage = stage === "chat" && conv.turns.length === 0 ? "start" : stage;
  const chatting = shown === "chat" || shown === "clearing";
  const sheetOpen = conv.sheet.open;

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
    if (!conversing) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.code !== "KeyN" || !e.altKey || !e.shiftKey || e.ctrlKey || e.metaKey || e.repeat) return;
      e.preventDefault();
      session.restart();
      inputRef.current?.focus({ preventScroll: true });
    };
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [conversing, session.restart]);

  // A sheet NACK opened or changed doesn't take focus, so the thread's status region says so.
  const notice = conv.sheetNews > 0
    ? { key: conv.sheetNews, text: conv.sheet.tab === "partners" ? "Partner offers are open" : "Your cart was updated" }
    : null;

  // The message box has focus on the Start page: on first load and whenever the page returns to it.
  const previous = useRef<Stage | null>(null);
  useEffect(() => {
    if (shown === "start" && previous.current !== "start") inputRef.current?.focus();
    previous.current = shown;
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
  const startOver = () => { session.restart(); inputRef.current?.focus(); };
  const tryPhoto = (p: PhotoToTry) => { void session.attachPhotoFrom(p.photo); inputRef.current?.focus(); };
  const replay = session.replay ? replayPrompt(session.replay, conv) : null;

  return (
    <main className="stage light" data-stage={shown} data-sheet={sheetOpen ? conv.sheet.tab : undefined}>
      <div className="desk" aria-hidden="true" />
      <Header visible={chatting} />
      {(scripted || (session.replay !== null && isScripted(session.replay.recording))) && <DemoStamp />}
      {shown === "start" && <Start examples={EXAMPLES} onExample={example} />}
      {chatting && (
        <Thread
          turns={conv.turns}
          partnersOn={conv.partnersOn}
          stepsOpen={stepsOpen}
          onRetry={retry}
          onEdit={edit}
          onRestart={session.restart}
          onSearchPartners={session.pressPartners}
          notice={notice}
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
          nudgePartners={nudgePartners(conv)}
          showCheckout={canCheckout(conv)}
          sheetTab={sheetOpen ? conv.sheet.tab : null}
          busy={session.busy}
          onPartners={session.pressPartners}
          onCheckout={session.pressCheckout}
          replay={replay}
          inputRef={inputRef}
          partnersReady={partnersReady}
          preparing={session.preparing}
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
      {(conversing || shown === "clearing") && (
        <DemoMenu recordings={recordings} onPick={pick} onNew={startOver} photos={PHOTOS_TO_TRY} onPhoto={tryPhoto} />
      )}
      {(shown === "receipt" || shown === "returning") && order && (
        <Confirmation order={order} leaving={shown === "returning"} onContinue={session.continueChatting} />
      )}
    </main>
  );
}
