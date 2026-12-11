// The message box: a strip of washi along the bottom of the page with the photo button, the photo chip (a print tucked
// into the strip, rising above it, which opens the photo full size), the question, and the Partners and Checkout pills
// (styles/composer.css). Enter sends. Each pill holds its icon and its
// word: wide, the word shows; below 760 px only the icon does (styles/narrow.css), and the word stays its name.
import { useCallback, useId, useRef, type Ref } from "react";
import type { MessageKind } from "../api/types";
import { Paper } from "../paper/Paper";
import type { PreparedPhoto } from "../photo";
import type { SheetTab } from "../state/conversation";
import { useOpenDetail } from "../state/detail";
import "../styles/composer.css";
import { CameraIcon, CheckoutIcon, CloseIcon, PartnersIcon } from "./Icons";

export interface ComposerProps {
  draft: string; onDraft: (text: string) => void; onSend: () => void;
  photo: PreparedPhoto | null; photoError: string | null; onPhoto: (file: File) => void; onRemovePhoto: () => void;
  partnersOn: boolean; nudgePartners: boolean; showCheckout: boolean; sheetTab: SheetTab | null; // the open tab, or null
  busy: boolean; onPartners: () => void; onCheckout: () => void;
  /** A replay (Task 14, demo/replay.ts): the read-only hint, the control the recording plays next, and the pills that
   *  would only reopen their sheet (no request), which work whatever comes next. Null outside a replay. */
  replay: { hint: string; next: MessageKind | null; reopens?: MessageKind[] } | null;
  inputRef: React.Ref<HTMLInputElement>;
  /** Added by Task 5 (ruling R1): a typed question has been answered, so Partners can search. */
  partnersReady: boolean;
  /** Added by Task 7: a photo the shopper attached is still being prepared, so Enter waits for it. */
  preparing: boolean;
  /** The server stopped this conversation: nothing can be sent, typed or attached until a new chat. */
  locked?: boolean;
}

const MAX_CHARS = 2000;
const COUNT_FROM = 1800;
const PARTNERS_TITLE = "Search partner merchants live. Your photo, if any, goes to Shopify’s catalog search.";
const PARTNERS_FIRST = "Ask NACK something first";
/** The mockup's deckle seed for the composer (its eleventh torn piece, `17 + 10 * 37`). */
const COMPOSER_SEED = 387;

const thousands = (n: number) => n.toLocaleString("en-US");

function assignRef<T>(ref: Ref<T> | undefined, value: T | null) {
  if (typeof ref === "function") ref(value);
  else if (ref) ref.current = value;
}

export function Composer(p: ComposerProps) {
  const openDetail = useOpenDetail();
  const fileRef = useRef<HTMLInputElement>(null);
  const textRef = useRef<HTMLInputElement | null>(null);
  const { inputRef } = p;
  const setTextRef = useCallback((el: HTMLInputElement | null) => {
    textRef.current = el;
    assignRef(inputRef, el);
  }, [inputRef]);
  const noteId = useId();

  const { replay } = p;
  /** A control waits while a turn is working, once the conversation is stopped, and in a replay unless it is the step the recording plays next (or a pill
   *  that would only reopen its sheet). */
  const locked = p.locked === true;
  const waits = (kind: MessageKind) => p.busy || locked || (replay !== null && replay.next !== kind && !replay.reopens?.includes(kind));
  const typedWaits = waits("text") || p.preparing;
  const partnersWaits = waits("partners");
  const checkoutWaits = waits("checkout");
  // The pill's state for assistive tech, as a description, so its name stays "Partners".
  const partnersNote = !p.partnersReady ? PARTNERS_FIRST : p.partnersOn ? "Partners are on" : null;
  const nudge = p.nudgePartners && p.partnersReady && !p.busy;
  const chars = replay ? 0 : p.draft.length;

  return (
    <Paper
      as="form"
      seed={COMPOSER_SEED}
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        if (!typedWaits) p.onSend();
      }}
    >
      {p.photoError && <p className="c-error" role="alert">{p.photoError}</p>}
      {/* A replay's photo is the recording's: it can't be swapped or taken off. */}
      <button type="button" className="c-photo" aria-label="Add a photo" disabled={locked} aria-disabled={replay !== null || locked || undefined}
        onClick={() => replay === null && !locked && fileRef.current?.click()}>
        <CameraIcon />
      </button>
      <input
        ref={fileRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        hidden
        tabIndex={-1}
        onChange={(e) => {
          const file = e.target.files?.[0];
          e.target.value = "";
          if (file) p.onPhoto(file);
        }}
      />
      {(p.photo || p.preparing) && (
        <span className="c-chip" aria-busy={p.preparing || undefined}>
          {/* The mount stays while the photo is prepared; each new photo soaks into it, and opens full size. */}
          {p.photo ? (
            <button type="button" className="c-chip-mount" aria-label="Your photo, open full size" aria-haspopup="dialog"
              onClick={() => p.photo && openDetail({ kind: "photo", src: p.photo.preview })}>
              <img key={p.photo.preview} src={p.photo.preview} alt="Your photo" />
            </button>
          ) : <span className="c-chip-mount" />}
          {replay === null && <button
            type="button"
            className="c-chip-remove"
            aria-label="Remove photo"
            onClick={() => {
              p.onRemovePhoto();
              textRef.current?.focus(); // the button is about to go; keep the shopper in the message
            }}
          >
            <CloseIcon size={10} strokeWidth={2} />
          </button>}
        </span>
      )}
      <input
        ref={setTextRef}
        type="text"
        aria-label="Message NACK"
        placeholder="Ask about any product…"
        maxLength={MAX_CHARS}
        autoComplete="off"
        enterKeyHint="send"
        readOnly={replay !== null}
        disabled={locked}
        aria-disabled={locked || undefined}
        data-instruction={(replay !== null && replay.next !== "text") || undefined}
        value={replay ? replay.hint : p.draft}
        onChange={(e) => p.onDraft(e.target.value)}
      />
      {chars >= COUNT_FROM && <span className="c-count">{`${thousands(chars)} / ${thousands(MAX_CHARS)}`}</span>}
      <div className="pills">
        <button
          type="button"
          className="pill pill-partners"
          data-on={p.partnersOn || undefined}
          data-open={p.sheetTab === "partners" || undefined}
          data-cue={replay?.next === "partners" || undefined}
          data-nudge={nudge || undefined}
          disabled={!p.partnersReady}
          aria-disabled={partnersWaits || undefined}
          aria-describedby={partnersNote ? noteId : undefined}
          title={p.partnersReady ? PARTNERS_TITLE : PARTNERS_FIRST}
          onClick={() => !partnersWaits && p.onPartners()}
        >
          <PartnersIcon />
          <span className="pill-label">Partners</span>
        </button>
        {p.showCheckout && (
          <button
            type="button"
            className="pill pill-checkout"
            data-open={p.sheetTab === "cart" || undefined}
            data-cue={replay?.next === "checkout" || undefined}
            aria-disabled={checkoutWaits || undefined}
            onClick={() => !checkoutWaits && p.onCheckout()}
          >
            <CheckoutIcon />
            <span className="pill-label">Checkout</span>
          </button>
        )}
      </div>
      {partnersNote && <span id={noteId} className="visually-hidden">{partnersNote}</span>}
    </Paper>
  );
}
