// The message box with its photo, Partners and Checkout controls. Minimal body: the look comes later.
import { useRef } from "react";
import type { MessageKind } from "../api/types";
import type { PreparedPhoto } from "../photo";
import type { SheetTab } from "../state/conversation";

export interface ComposerProps {
  draft: string; onDraft: (text: string) => void; onSend: () => void;
  photo: PreparedPhoto | null; photoError: string | null; onPhoto: (file: File) => void; onRemovePhoto: () => void;
  partnersOn: boolean; nudgePartners: boolean; showCheckout: boolean; sheetTab: SheetTab | null; // the open tab, or null
  busy: boolean; onPartners: () => void; onCheckout: () => void;
  replay: { hint: string; next: MessageKind | null } | null; // Task 14; null until then
  inputRef: React.Ref<HTMLInputElement>;
  /** Added by Task 5 (ruling R1): a typed question has been answered, so Partners can search. */
  partnersReady: boolean;
}

export function Composer(p: ComposerProps) {
  const fileRef = useRef<HTMLInputElement>(null);
  return (
    <form
      className="composer"
      onSubmit={(e) => {
        e.preventDefault();
        if (!p.busy) p.onSend();
      }}
    >
      {p.photoError && <p className="photo-error" role="alert">{p.photoError}</p>}
      {p.photo && (
        <span className="photo-chip">
          <img src={p.photo.preview} alt="Your photo" width={40} height={40} />
          <button type="button" onClick={p.onRemovePhoto}>Remove photo</button>
        </span>
      )}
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
      <button type="button" className="attach" onClick={() => fileRef.current?.click()}>Attach photo</button>
      <input
        ref={p.inputRef}
        type="text"
        aria-label="Message NACK"
        placeholder="Ask about any product…"
        maxLength={2000}
        autoComplete="off"
        value={p.draft}
        onChange={(e) => p.onDraft(e.target.value)}
      />
      <button
        type="button"
        className="pill-partners"
        data-on={p.partnersOn || undefined}
        data-open={p.sheetTab === "partners" || undefined}
        disabled={!p.partnersReady}
        aria-disabled={p.busy || undefined}
        title={p.partnersReady ? "Search partner merchants live. Your photo, if any, goes to Shopify’s catalog search." : "Ask NACK something first"}
        onClick={p.onPartners}
      >
        Partners
      </button>
      {p.showCheckout && (
        <button type="button" className="pill-checkout" data-open={p.sheetTab === "cart" || undefined} aria-disabled={p.busy || undefined} onClick={p.onCheckout}>
          Checkout
        </button>
      )}
      <button type="submit" className="send" aria-disabled={p.busy || undefined}>Send</button>
    </form>
  );
}
