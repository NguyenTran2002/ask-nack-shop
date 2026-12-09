// The page's session: the conversation, the stage, the order and the composer, with every action
// the UI takes. State lives in refs as well as React state, so each action reads the latest value
// (never a stale render) and a reset can cut off a running stream for good.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MessageKind } from "../api/types";
import { liveTransport, type StreamOutcome, type Transport, type TurnRequest } from "../api/client";
import { isCalm } from "../hooks/useCalm";
import { checkPhotoFile, PhotoError, preparePhoto, type PreparedPhoto } from "../photo";
import { initialConversation, reduce, type Action, type Conversation, type SheetTab, type TurnPhoto } from "./conversation";
import type { Example } from "./examples";
import { buildRequest } from "./history";
import { makeOrder, type Order } from "./order";
import { checkoutAction, isBusy, lastTypedPhoto, partnersAction } from "./rules";
import { nextStage, RETURN_MS, TAKEOVER_MS, type Stage, type StageEvent } from "./stage";

export interface Scene { conv: Conversation; stage: Stage; order: Order | null; stepsOpen: boolean } // Task 5 builds them
export interface SessionOptions {
  transport?: Transport;                              // default: liveTransport (Task 5 passes the scripted one in dev)
  prepare?: (file: Blob) => Promise<PreparedPhoto>;   // default: preparePhoto
  calm?: () => boolean;                               // default: isCalm
  initial?: Scene;
}
export interface Session {
  conv: Conversation; stage: Stage; order: Order | null; busy: boolean;
  draft: string; setDraft(text: string): void;
  photo: PreparedPhoto | null; photoError: string | null;
  preparing: boolean;                                 // a photo the shopper attached is still being prepared
  attachPhoto(file: Blob): Promise<void>; removePhoto(): void;
  send(): void;                                       // the draft and attached photo as a typed turn
  sendExample(ex: Example): Promise<void>;            // fetches ex.photo (BASE_URL-relative) when set, then sends
  pressPartners(): void; pressCheckout(): void;
  retry(turnId: string): void; edit(turnId: string): void; restart(): void;
  openSheet(tab: SheetTab): void; closeSheet(): void;
  placeOrder(): void; continueChatting(): void;
}

const UNREADABLE = "That file couldn’t be read as a photo.";
/** Photo errors that make no sense to put back: the same photo would fail again. */
const BAD_PHOTO_CODES = ["bad_photo", "photo_too_large"];

// Unique for the page's life and never reset, so a late event from before a reset cannot match a new turn.
let turnCounter = 0;
const newTurnId = (): string => `turn-${++turnCounter}`;

/** A value in React state that is also readable synchronously, by the latest write. */
function useCell<T>(initial: T) {
  const [value, setValue] = useState(initial);
  const ref = useRef(initial);
  const set = useCallback((next: T) => {
    ref.current = next;
    setValue(next);
  }, []);
  return { value, ref, set };
}

export function useSession(opts: SessionOptions = {}): Session {
  const optsRef = useRef(opts);
  optsRef.current = opts;

  const convCell = useCell<Conversation>(opts.initial?.conv ?? initialConversation);
  const stageCell = useCell<Stage>(opts.initial?.stage ?? "start");
  const orderCell = useCell<Order | null>(opts.initial?.order ?? null);
  const draftCell = useCell("");
  const photoCell = useCell<PreparedPhoto | null>(null);
  const errorCell = useCell<string | null>(null);
  const preparingCell = useCell(false);

  const generation = useRef(0);              // bumped by every reset and by unmount
  const attachToken = useRef(0);             // the newest photo preparation; older ones are dropped
  const controller = useRef<AbortController | null>(null);
  const timers = useRef(new Set<ReturnType<typeof setTimeout>>());
  const prepared = useRef(new Map<string, PreparedPhoto>()); // every preview this hook made, by object URL

  const actions = useMemo(() => {
    const o = () => optsRef.current;
    const calm = () => (o().calm ?? isCalm)();
    const conv = () => convCell.ref.current;

    const commit = (action: Action) => {
      const next = reduce(convCell.ref.current, action);
      if (next !== convCell.ref.current) convCell.set(next);
    };
    const goStage = (ev: StageEvent): Stage => {
      const next = nextStage(stageCell.ref.current, ev, calm());
      stageCell.set(next);
      return next;
    };
    const later = (fn: () => void, ms: number) => {
      const id = setTimeout(() => {
        timers.current.delete(id);
        fn();
      }, ms);
      timers.current.add(id);
    };
    const clearTimers = () => {
      for (const id of timers.current) clearTimeout(id);
      timers.current.clear();
    };
    const revoke = (preview: string) => {
      prepared.current.delete(preview);
      URL.revokeObjectURL(preview);
    };
    const inUse = (preview: string) => conv().turns.some((t) => t.photo?.preview === preview) || photoCell.ref.current?.preview === preview;

    /** Both stages in which the composer works; also false while a turn is running. */
    const canRun = () => (stageCell.ref.current === "start" || stageCell.ref.current === "chat") && !isBusy(conv());
    const inChat = () => stageCell.ref.current === "start" || stageCell.ref.current === "chat";

    /**
     * Run one attempt of a turn's request. Each attempt (a send or a retry) has its own controller:
     * starting one aborts the last, and an attempt's events and its end count only while it is still
     * the current attempt and no reset has happened since. A turn id alone cannot tell attempts apart.
     */
    function run(id: string, req: TurnRequest) {
      controller.current?.abort();
      const mine = new AbortController();
      controller.current = mine;
      const gen = generation.current;
      const live = () => !mine.signal.aborted && controller.current === mine && generation.current === gen;
      const transport = o().transport ?? liveTransport;
      let outcome: Promise<StreamOutcome>;
      try {
        outcome = transport(req, (event) => live() && commit({ type: "event", id, event }), mine.signal);
      } catch {
        outcome = Promise.resolve("ended");
      }
      outcome
        .catch((): StreamOutcome => "ended")
        .then((result) => {
          if (result === "ended" && live()) commit({ type: "end", id });
          if (controller.current === mine) controller.current = null;
        });
    }

    /** Add a turn and run it; false when a turn is already working or the page is not in a chat stage. */
    function dispatchSend(kind: MessageKind, text: string, photo?: TurnPhoto): boolean {
      if (!canRun()) return false;
      const id = newTurnId();
      commit({ type: "send", turn: { id, kind, text, ...(photo ? { photo: { preview: photo.preview, data: photo.data } } : {}) } });
      goStage("turnSent");
      run(id, buildRequest(conv(), id));
      return true;
    }

    /** Stop everything of the old conversation: stream, timers, previews, the composer. */
    function resetConversation() {
      generation.current++;
      attachToken.current++;
      preparingCell.set(false);
      controller.current?.abort();
      controller.current = null;
      clearTimers();
      const previews = new Set([...prepared.current.keys(), ...conv().turns.flatMap((t) => (t.photo ? [t.photo.preview] : []))]);
      if (photoCell.ref.current) previews.add(photoCell.ref.current.preview);
      for (const p of previews) revoke(p);
      commit({ type: "reset" });
      draftCell.set("");
      photoCell.set(null);
      errorCell.set(null);
    }

    return {
      setDraft: (text: string) => draftCell.set(text),

      async attachPhoto(file: Blob) {
        const refusal = checkPhotoFile(file);
        if (refusal) return errorCell.set(refusal);
        errorCell.set(null);
        const token = ++attachToken.current;
        preparingCell.set(true);
        try {
          const photo = await (o().prepare ?? preparePhoto)(file);
          if (token !== attachToken.current) return URL.revokeObjectURL(photo.preview); // replaced or reset meanwhile
          prepared.current.set(photo.preview, photo);
          const old = photoCell.ref.current;
          photoCell.set(photo);
          if (old && !inUse(old.preview)) revoke(old.preview);
        } catch (e) {
          if (token === attachToken.current) errorCell.set(e instanceof PhotoError ? e.message : UNREADABLE);
        } finally {
          if (token === attachToken.current) preparingCell.set(false); // a newer attach or a removal owns the flag now
        }
      },

      removePhoto() {
        attachToken.current++; // a photo still being prepared is dropped too
        preparingCell.set(false);
        const old = photoCell.ref.current;
        photoCell.set(null);
        errorCell.set(null);
        if (old && !inUse(old.preview)) revoke(old.preview);
      },

      send() {
        const text = draftCell.ref.current.trim();
        const photo = photoCell.ref.current;
        if (!text && !photo) return;
        if (!dispatchSend("text", text, photo ?? undefined)) return;
        draftCell.set("");
        photoCell.set(null);
        errorCell.set(null);
      },

      async sendExample(ex: Example) {
        if (!canRun()) return;
        let photo: PreparedPhoto | undefined;
        if (ex.photo) {
          const gen = generation.current;
          try {
            const r = await fetch(`${import.meta.env.BASE_URL}${ex.photo}`);
            if (!r.ok) throw new PhotoError();
            photo = await (o().prepare ?? preparePhoto)(await r.blob());
          } catch (e) {
            if (gen === generation.current) errorCell.set(e instanceof PhotoError ? e.message : UNREADABLE);
            return;
          }
          if (gen !== generation.current) return URL.revokeObjectURL(photo.preview);
          prepared.current.set(photo.preview, photo);
        }
        if (!dispatchSend("text", ex.text, photo) && photo) revoke(photo.preview);
      },

      pressPartners() {
        if (partnersAction(conv()) === "open") {
          if (inChat()) commit({ type: "sheet", open: true, tab: "partners" });
          return;
        }
        dispatchSend("partners", "", lastTypedPhoto(conv()));
      },

      pressCheckout() {
        if (checkoutAction(conv()) === "open") {
          if (inChat()) commit({ type: "sheet", open: true, tab: "cart" });
          return;
        }
        dispatchSend("checkout", "");
      },

      retry(turnId: string) {
        const turn = conv().turns.find((t) => t.id === turnId);
        if (!turn || turn.status !== "error" || !canRun()) return;
        commit({ type: "retry", id: turnId });
        run(turnId, buildRequest(conv(), turnId));
      },

      edit(turnId: string) {
        const turn = conv().turns.find((t) => t.id === turnId);
        if (!turn || turn.status !== "error" || isBusy(conv())) return;
        commit({ type: "remove", id: turnId });
        if (turn.kind !== "text") return; // a pressed turn has no text to put back
        draftCell.set(turn.text);
        const keep = turn.photo && !BAD_PHOTO_CODES.includes(turn.error?.code ?? "");
        const old = photoCell.ref.current;
        if (turn.photo && keep) {
          photoCell.set(prepared.current.get(turn.photo.preview) ?? { ...turn.photo, width: 0, height: 0 });
          if (old && old.preview !== turn.photo.preview && !inUse(old.preview)) revoke(old.preview);
        } else if (turn.photo && !inUse(turn.photo.preview)) {
          revoke(turn.photo.preview);
        }
        errorCell.set(null);
      },

      restart() {
        resetConversation();
        orderCell.set(null);
        stageCell.set(nextStage(stageCell.ref.current, "reset", calm()));
      },

      openSheet: (tab: SheetTab) => commit({ type: "sheet", open: true, tab }),
      closeSheet: () => commit({ type: "sheet", open: false }),

      placeOrder() {
        const cart = conv().cart;
        if (!cart || cart.lines.length === 0 || isBusy(conv()) || stageCell.ref.current !== "chat") return;
        orderCell.set(makeOrder(cart));
        commit({ type: "sheet", open: false });
        if (goStage("placeOrder") === "clearing") later(() => goStage("takeoverDone"), TAKEOVER_MS);
      },

      continueChatting() {
        if (stageCell.ref.current !== "receipt") return;
        resetConversation();
        if (goStage("continue") === "returning") {
          later(() => {
            goStage("returnDone");
            orderCell.set(null);
          }, RETURN_MS);
        } else {
          orderCell.set(null);
        }
      },

      /** On unmount: no stream, no timer, no late write. */
      dispose() {
        generation.current++;
        controller.current?.abort();
        controller.current = null;
        clearTimers();
      },
    };
    // The cells' refs and setters are stable; everything else is read through refs.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => () => actions.dispose(), [actions]);

  const { dispose: _dispose, ...api } = actions;
  return {
    conv: convCell.value, stage: stageCell.value, order: orderCell.value, busy: isBusy(convCell.value),
    draft: draftCell.value, photo: photoCell.value, photoError: errorCell.value, preparing: preparingCell.value,
    ...api,
  };
}
