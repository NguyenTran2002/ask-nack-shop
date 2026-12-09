import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { StreamOutcome, Transport, TurnRequest } from "../api/client";
import type { TimedEvent } from "../api/player";
import type { ApiEvent } from "../api/types";
import type { PreparedPhoto } from "../photo";
import { initialConversation, reduce } from "../state/conversation";
import { TAKEOVER_MS } from "../state/stage";
import { useSession, type SessionOptions } from "../state/useSession";
import { END_HINT, END_HINT_NO_CART, makeReplayTransport, nextRequest, replayPrompt, type ReplayCursor } from "./replay";
import { cartChangeTurn, checkoutTurn, HELMET_ANSWER, HELMET_Q, helmetTurn, partnersTurn, photoTurn, SCRIPTED_TOUR } from "./scripted";
import type { Recording } from "./types";

let n = 0;
const fakePrepare = vi.fn(async (): Promise<PreparedPhoto> => ({ preview: `blob:replay-${++n}`, data: `DATA${n}`, width: 800, height: 600 }));
const okFetch = () => vi.fn(async (_url: string) => ({ ok: true, blob: async () => new Blob(["jpg"], { type: "image/jpeg" }) }));

function setup(extra: Partial<SessionOptions> = {}) {
  const live: TurnRequest[] = [];
  const transport: Transport = (req) => {
    live.push(req);
    return Promise.resolve<StreamOutcome>("ended");
  };
  const hook = renderHook(() => useSession({ transport, prepare: fakePrepare, calm: () => false, ...extra }));
  const s = () => hook.result.current;
  const prompt = () => replayPrompt(s().replay!, s().conv);
  return { live, hook, s, prompt };
}

/** Let every recorded event of the request now playing arrive (and anything they started settle). */
const playOut = (ms = 20_000) => act(() => vi.advanceTimersByTimeAsync(ms));
const lastT = (events: TimedEvent[]) => events.at(-1)!.t;

/** The recorded events of one request, played straight through the reducer: what the replayed turn must equal. */
function reduced(kind: "text" | "partners" | "checkout", text: string, events: TimedEvent[]) {
  return events.reduce((c, { event }) => reduce(c, { type: "event", id: "t", event }), reduce(initialConversation, { type: "send", turn: { id: "t", kind, text } })).turns[0];
}

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout", "performance"] });
  fakePrepare.mockClear();
  vi.mocked(URL.revokeObjectURL).mockClear();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("replay mode", () => {
  test("a replay pre-fills each recorded request and plays its events in order", async () => {
    const { live, s, prompt } = setup();
    act(() => s().startReplay(SCRIPTED_TOUR));
    expect(s().replay).toEqual({ recording: SCRIPTED_TOUR, next: 0 });
    expect(s().stage).toBe("start");
    expect(prompt()).toEqual({ hint: HELMET_Q, next: "text", reopens: [] });

    act(() => s().send());
    expect(s().conv.turns[0]).toMatchObject({ kind: "text", text: HELMET_Q, status: "working" });
    expect(prompt().hint).toBe(""); // while NACK works, the box is empty, as in a live turn
    // The events arrive at their recorded times: the first step at 300 ms, not before.
    await act(() => vi.advanceTimersByTimeAsync(299));
    expect(s().conv.turns[0].steps).toHaveLength(0);
    await act(() => vi.advanceTimersByTimeAsync(1));
    expect(s().conv.turns[0].steps.map((x) => x.label)).toEqual(['Searching the store for "skateboard helmet"']);
    await playOut(lastT(helmetTurn()));
    const first = s().conv.turns[0];
    const want = reduced("text", HELMET_Q, helmetTurn());
    expect(first.status).toBe("done");
    expect(first.answer).toBe(HELMET_ANSWER);
    expect([first.steps, first.citations, first.cards, first.suggestPartners]).toEqual([want.steps, want.citations, want.cards, want.suggestPartners]);
    expect(s().replay?.next).toBe(1);
    expect(prompt()).toEqual({ hint: "Next: press Partners", next: "partners", reopens: [] });

    act(() => s().pressPartners());
    expect(s().conv.turns[1]).toMatchObject({ kind: "partners", status: "working" });
    await playOut(lastT(partnersTurn()));
    expect(s().conv.turns[1].answer).toBe(reduced("partners", "", partnersTurn()).answer);
    expect(s().conv.report).not.toBeNull();
    expect(prompt()).toEqual({ hint: "Next: press Checkout", next: "checkout", reopens: ["partners"] });

    act(() => s().pressCheckout());
    await playOut(lastT(checkoutTurn()));
    expect(s().conv.cart?.lines).toHaveLength(2);
    expect(prompt()).toEqual({ hint: "Make it two of the Zest one", next: "text", reopens: ["partners", "checkout"] });

    act(() => s().send());
    expect(s().conv.turns[3].text).toBe("Make it two of the Zest one");
    await playOut(lastT(cartChangeTurn()));
    expect(s().conv.cart?.lines[0].quantity).toBe(2);
    expect(s().conv.turns.map((t) => t.status)).toEqual(["done", "done", "done", "done"]);
    expect(s().replay?.next).toBe(4);
    expect(prompt().hint).toBe(END_HINT);
    expect(s().conv.state).toBe("scripted-cartchange");
    expect(live).toHaveLength(0); // nothing reached the API
  });

  test("a request's photo is fetched into the composer, and travels with its turn and the Partners press after it", async () => {
    const fetchMock = okFetch();
    vi.stubGlobal("fetch", fetchMock);
    const rec: Recording = {
      id: "photo", title: "A photo, then partners",
      requests: [{ kind: "text", text: "Which is cheaper?", photo: "examples/cubby.jpg", events: photoTurn() }, { kind: "partners", text: "", events: partnersTurn() }],
    };
    const { s, prompt } = setup();
    act(() => s().startReplay(rec));
    expect(s().preparing).toBe(true);
    act(() => s().send()); // the photo is still being prepared: Enter waits for it
    expect(s().conv.turns).toHaveLength(0);
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/examples\/cubby\.jpg$/);
    expect(s().preparing).toBe(false);
    const photo = s().photo!;
    expect(photo.data).toBe(`DATA${n}`);
    expect(prompt().hint).toBe("Which is cheaper?");

    act(() => s().send());
    expect(s().conv.turns[0].photo).toEqual({ preview: photo.preview, data: photo.data });
    expect(s().photo).toBeNull();
    await playOut();
    act(() => s().pressPartners());
    expect(s().conv.turns[1].photo).toEqual({ preview: photo.preview, data: photo.data });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  test("a recorded photo that won't load stops Enter, with the error line, rather than sending the words alone", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false })));
    const rec: Recording = {
      id: "photo", title: "A photo",
      requests: [{ kind: "text", text: "Which is cheaper?", photo: "examples/cubby.jpg", events: photoTurn() }],
    };
    const { live, s } = setup();
    act(() => s().startReplay(rec));
    await act(() => vi.advanceTimersByTimeAsync(0));
    expect(s().photo).toBeNull();
    act(() => s().send());
    expect(s().conv.turns).toHaveLength(0);
    expect(live).toHaveLength(0);
    expect(s().photoError).toBe("That file couldn’t be read as a photo.");
  });

  test("only the next request's kind can be sent", async () => {
    const { s } = setup();
    act(() => s().startReplay(SCRIPTED_TOUR));
    act(() => s().pressPartners());
    act(() => s().pressCheckout());
    expect(s().conv.turns).toHaveLength(0);
    act(() => s().send());
    await playOut();
    // Next is Partners: Enter and Checkout send nothing.
    act(() => s().send());
    act(() => s().pressCheckout());
    expect(s().conv.turns).toHaveLength(1);
    expect(s().replay?.next).toBe(1);
    // A second press while the turn plays is ignored, as in a live turn.
    act(() => s().pressPartners());
    act(() => s().pressPartners());
    expect(s().conv.turns).toHaveLength(2);
  });

  test("after the last request, nothing sends; Checkout still opens the cart, and Place order works", async () => {
    const { live, s, prompt } = setup();
    act(() => s().startReplay(SCRIPTED_TOUR));
    act(() => s().send());
    await playOut();
    act(() => s().pressPartners());
    await playOut();
    act(() => s().pressCheckout());
    await playOut();
    act(() => s().send());
    await playOut();
    expect(prompt()).toEqual({ hint: END_HINT, next: null, reopens: ["checkout"] });
    act(() => s().closeSheet());
    act(() => s().setDraft("Something else"));
    act(() => s().send());
    act(() => s().pressPartners());
    act(() => s().pressCheckout());
    expect(s().conv.turns).toHaveLength(4);
    expect(live).toHaveLength(0);
    expect(s().conv.sheet).toEqual({ open: true, tab: "cart" }); // Checkout reopened the cart: it sends nothing
    act(() => s().placeOrder());
    expect(s().stage).toBe("clearing");
    expect(s().order?.lines.map((l) => l.quantity)).toEqual([2, 1]);
  });

  test("a recording that ends without a cart says so without Place order", async () => {
    const { s, prompt } = setup();
    act(() => s().startReplay({ id: "one", title: "One question", requests: [{ kind: "text", text: HELMET_Q, events: helmetTurn() }] }));
    act(() => s().send());
    await playOut();
    expect(prompt()).toEqual({ hint: END_HINT_NO_CART, next: null, reopens: [] });
  });

  test("Continue chatting leaves replay mode", async () => {
    const { live, s } = setup();
    act(() => s().startReplay(SCRIPTED_TOUR));
    for (const press of ["send", "pressPartners", "pressCheckout", "send"] as const) {
      act(() => s()[press]());
      await playOut();
    }
    act(() => s().placeOrder());
    await act(() => vi.advanceTimersByTimeAsync(TAKEOVER_MS));
    expect(s().stage).toBe("receipt");
    act(() => s().continueChatting());
    expect(s().replay).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(1000));
    expect(s().stage).toBe("start");
    // The next question is live, with no replayed history and no placeholder token.
    act(() => s().setDraft("A wooden train set under $40"));
    act(() => s().send());
    expect(live).toEqual([{ endpoint: "chat", body: { messages: [{ role: "user", content: "A wooden train set under $40" }] } }]);
  });

  test("Start over leaves replay mode and stops the request playing", async () => {
    const { s } = setup();
    act(() => s().startReplay(SCRIPTED_TOUR));
    act(() => s().send());
    await act(() => vi.advanceTimersByTimeAsync(1000));
    act(() => s().restart());
    expect(s().replay).toBeNull();
    expect(s().conv).toEqual(initialConversation);
    await playOut();
    expect(s().conv).toEqual(initialConversation); // its late events never arrive
  });

  test("starting a replay mid-turn starts it fresh", async () => {
    const { s, prompt } = setup();
    act(() => s().startReplay(SCRIPTED_TOUR));
    act(() => s().send());
    await act(() => vi.advanceTimersByTimeAsync(1000));
    act(() => s().startReplay(SCRIPTED_TOUR));
    expect(s().conv.turns).toHaveLength(0);
    expect(s().replay?.next).toBe(0);
    await playOut();
    expect(s().conv.turns).toHaveLength(0);
    expect(prompt().hint).toBe(HELMET_Q);
  });

  test("the shopper's own photo and words don't enter a replay", async () => {
    const { s } = setup();
    act(() => s().startReplay(SCRIPTED_TOUR));
    await act(() => s().attachPhoto(Object.defineProperty(new Blob(["x"], { type: "image/png" }), "size", { value: 10 })));
    act(() => s().setDraft("my own words"));
    expect(s().photo).toBeNull();
    expect(s().draft).toBe("");
    act(() => s().send());
    expect(s().conv.turns[0].text).toBe(HELMET_Q);
  });

  test("exitReplay leaves the replay for a fresh live conversation; outside a replay it does nothing", async () => {
    const { live, s } = setup();
    act(() => s().setDraft("my words"));
    act(() => s().exitReplay());
    expect(s().draft).toBe("my words");
    act(() => s().startReplay(SCRIPTED_TOUR));
    act(() => s().send());
    await playOut();
    act(() => s().exitReplay());
    expect(s().replay).toBeNull();
    expect(s().conv).toEqual(initialConversation);
    expect(s().stage).toBe("start");
    act(() => s().setDraft("A wooden train set under $40"));
    act(() => s().send());
    expect(live[0].body).toEqual({ messages: [{ role: "user", content: "A wooden train set under $40" }] });
  });

  test("an example slip leaves the replay and asks its question live", async () => {
    const { live, s } = setup();
    act(() => s().startReplay(SCRIPTED_TOUR));
    await act(() => s().sendExample({ text: "A wooden train set under $40" }));
    expect(s().replay).toBeNull();
    expect(live[0].body.messages).toEqual([{ role: "user", content: "A wooden train set under $40" }]);
  });
});

describe("photos to try", () => {
  test("a photo goes into the composer and nothing is sent", async () => {
    const fetchMock = okFetch();
    vi.stubGlobal("fetch", fetchMock);
    const { live, s } = setup();
    await act(() => s().attachPhotoFrom("examples/helmet.jpg"));
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/examples\/helmet\.jpg$/);
    expect(s().photo?.data).toBe(`DATA${n}`);
    expect(s().conv.turns).toHaveLength(0);
    expect(live).toHaveLength(0);
  });

  test("during a replay, a photo starts a fresh live conversation with it", async () => {
    vi.stubGlobal("fetch", okFetch());
    const { live, s } = setup();
    act(() => s().startReplay(SCRIPTED_TOUR));
    act(() => s().send());
    await playOut();
    await act(() => s().attachPhotoFrom("examples/dinosaurs.jpg"));
    expect(s().replay).toBeNull();
    expect(s().conv.turns).toHaveLength(0);
    expect(s().stage).toBe("start");
    act(() => s().setDraft("Are these a good price?"));
    act(() => s().send());
    expect(live[0].body).toEqual({ messages: [{ role: "user", content: "Are these a good price?" }], photo: `DATA${n}` });
  });

  test("a photo that won't load says so", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false })));
    const { s } = setup();
    await act(() => s().attachPhotoFrom("examples/helmet.jpg"));
    expect(s().photo).toBeNull();
    expect(s().photoError).toBe("That file couldn’t be read as a photo.");
  });
});

describe("the replay transport", () => {
  const rec: Recording = { id: "r", title: "r", requests: [{ kind: "text", text: "q", events: helmetTurn() }, { kind: "checkout", text: "", events: checkoutTurn() }] };

  test("it plays the next request's events at their times, then advances", async () => {
    let cursor: ReplayCursor = { recording: rec, next: 0 };
    const advance = vi.fn(() => { cursor = { ...cursor, next: cursor.next + 1 }; });
    const transport = makeReplayTransport(() => cursor, advance);
    const got: ApiEvent[] = [];
    const outcome = transport({ endpoint: "chat", body: { messages: [] } }, (e) => got.push(e), new AbortController().signal);
    await vi.advanceTimersByTimeAsync(lastT(helmetTurn()) - 1);
    expect(advance).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(1);
    expect(await outcome).toBe("ended");
    expect(got).toEqual(helmetTurn().map((e) => e.event));
    expect(advance).toHaveBeenCalledTimes(1);
    expect(nextRequest(cursor)?.kind).toBe("checkout");
  });

  test("an aborted play does not advance", async () => {
    const advance = vi.fn();
    const ac = new AbortController();
    const outcome = makeReplayTransport(() => ({ recording: rec, next: 0 }), advance)({ endpoint: "chat", body: { messages: [] } }, () => {}, ac.signal);
    await vi.advanceTimersByTimeAsync(1000);
    ac.abort();
    expect(await outcome).toBe("aborted");
    await vi.advanceTimersByTimeAsync(20_000);
    expect(advance).not.toHaveBeenCalled();
  });

  test("past the last request there is nothing to play", () => {
    expect(nextRequest({ recording: rec, next: 2 })).toBeNull();
  });
});
