// The page: one stage, with the pieces each stage shows. All state and actions come from useSession.
import { useEffect, useMemo, useRef } from "react";
import type { Transport } from "./api/client";
import { Composer } from "./components/Composer";
import { Confirmation } from "./components/Confirmation";
import { Header } from "./components/Header";
import { Sheet } from "./components/Sheet";
import { Start } from "./components/Start";
import { Thread } from "./components/Thread";
import { canCheckout, nudgePartners } from "./state/rules";
import { EXAMPLES } from "./state/examples";
import type { Stage } from "./state/stage";
import { useSession, type Scene } from "./state/useSession";

/** `transport` and `initial` are for tests and for dev (main.tsx passes them from `dev/boot.ts`): a fake or scripted API, a fixed screen. */
export default function App({ transport, initial }: { transport?: Transport; initial?: Scene }) {
  const session = useSession({ transport, initial });
  const { conv, stage, order } = session;
  const stepsOpen = initial?.stepsOpen ?? false;
  const inputRef = useRef<HTMLInputElement>(null);

  // A failed first question that the shopper edited away leaves an empty thread: that is the Start page.
  const shown: Stage = stage === "chat" && conv.turns.length === 0 ? "start" : stage;
  const chatting = shown === "chat" || shown === "clearing";
  const sheetOpen = conv.sheet.open;

  useEffect(() => {
    if (!sheetOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && session.closeSheet();
    document.addEventListener("keydown", onKey);
    return () => document.removeEventListener("keydown", onKey);
  }, [sheetOpen, session.closeSheet]);

  const previous = useRef(shown);
  useEffect(() => {
    if (shown === "start" && previous.current !== "start") inputRef.current?.focus();
    previous.current = shown;
  }, [shown]);

  const partnersReady = useMemo(() => conv.turns.some((t) => t.kind === "text" && t.status === "done"), [conv.turns]);

  // Retry and Edit message take their button away with the note, so focus goes back to the message box.
  const retry = (id: string) => { session.retry(id); inputRef.current?.focus(); };
  const edit = (id: string) => { session.edit(id); inputRef.current?.focus(); };

  return (
    <main className="stage light" data-stage={shown} data-sheet={sheetOpen ? conv.sheet.tab : undefined}>
      <div className="desk" aria-hidden="true" />
      <Header visible={chatting} />
      {shown === "start" && <Start examples={EXAMPLES} onExample={(ex) => void session.sendExample(ex)} />}
      {chatting && (
        <Thread
          turns={conv.turns}
          partnersOn={conv.partnersOn}
          stepsOpen={stepsOpen}
          onRetry={retry}
          onEdit={edit}
          onRestart={session.restart}
          onSearchPartners={session.pressPartners}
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
          replay={null}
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
      />
      {(shown === "receipt" || shown === "returning") && order && (
        <Confirmation order={order} leaving={shown === "returning"} onContinue={session.continueChatting} />
      )}
      <div className="visually-hidden" aria-live="polite" />
    </main>
  );
}
