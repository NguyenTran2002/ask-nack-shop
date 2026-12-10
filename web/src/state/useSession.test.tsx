import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, test, vi } from "vitest";
import type { StreamOutcome, Transport, TurnRequest } from "../api/client";
import type { TimedEvent } from "../api/player";
import type { ApiEvent } from "../api/types";
import { HELMET_ANSWER, HELMET_Q, pickScriptedStream } from "../demo/scripted";
import { isCalm, useCalm } from "../hooks/useCalm";
import { PhotoError, type PreparedPhoto } from "../photo";
import { setReducedMotion } from "../test/setup";
import { initialConversation } from "./conversation";
import { EXAMPLES } from "./examples";
import { useSession, type SessionOptions } from "./useSession";

interface Held { onEvent: (e: ApiEvent) => void; events: TimedEvent[]; resolve: (o: StreamOutcome) => void }

/** Records every request and replays its events synchronously; with `hold` the stream stays open until released. */
function fakeTransport(script: (req: TurnRequest, n: number) => TimedEvent[] = (r) => pickScriptedStream(r.body)) {
  const requests: TurnRequest[] = [];
  const signals: AbortSignal[] = [];
  const held: Held[] = [];
  const fake = {
    hold: false,
    requests, signals, held,
    transport: ((req, onEvent, signal) => {
      requests.push(req);
      signals.push(signal);
      const events = script(req, requests.length - 1);
      if (!fake.hold) {
        for (const { event } of events) onEvent(event);
        return Promise.resolve<StreamOutcome>("ended");
      }
      return new Promise<StreamOutcome>((resolve) => held.push({ onEvent, events, resolve })); // ignores the signal, like a transport that is slow to notice
    }) as Transport,
    /** Release a held stream late: all its events, then its end. */
    release(i: number, outcome: StreamOutcome = "ended") {
      held[i].events.forEach(({ event }) => held[i].onEvent(event));
      held[i].resolve(outcome);
    },
  };
  return fake;
}

let n = 0;
const fakePrepare = vi.fn(async (): Promise<PreparedPhoto> => ({ preview: `blob:photo-${++n}`, data: `DATA${n}`, width: 800, height: 600 }));
const pngFile = (type = "image/png", size = 1000) => Object.defineProperty(new Blob(["x"], { type }), "size", { value: size });
let calm = false;

function setup(extra: Partial<SessionOptions> = {}, script?: Parameters<typeof fakeTransport>[0]) {
  const fake = fakeTransport(script);
  const hook = renderHook(() => useSession({ transport: fake.transport, prepare: fakePrepare, calm: () => calm, ...extra }));
  const say = (text: string) => {
    act(() => hook.result.current.setDraft(text));
    act(() => hook.result.current.send());
  };
  return { fake, hook, s: () => hook.result.current, say };
}

beforeEach(() => {
  calm = false;
  fakePrepare.mockClear();
  vi.mocked(URL.revokeObjectURL).mockClear();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe("sending", () => {
  test("the first send posts one user message and no state, then moves start to chat", () => {
    const { fake, s, say } = setup();
    expect(s().stage).toBe("start");
    say(HELMET_Q);
    expect(fake.requests[0]).toEqual({ endpoint: "chat", body: { messages: [{ role: "user", content: HELMET_Q }] } });
    expect(s().stage).toBe("chat");
    expect(s().draft).toBe("");
    expect(s().conv.turns[0].status).toBe("done");
  });

  test("the next send carries the answer, its citations and the signed state", () => {
    const { fake, s, say } = setup();
    say(HELMET_Q);
    say("Make it two of the Zest one");
    const { messages, state } = fake.requests[1].body;
    expect(messages).toHaveLength(3);
    expect(messages[1]).toEqual({ role: "assistant", content: HELMET_ANSWER, citations: ["B01MYTOKV8", "B00M553N6G", "B0714JQV6D"] });
    expect(messages[2]).toEqual({ role: "user", content: "Make it two of the Zest one" });
    expect(state).toBe("scripted-helmet");
    expect(s().conv.turns).toHaveLength(2);
  });

  test("a blank draft with no photo does nothing", () => {
    const { fake, s, say } = setup();
    say("   ");
    expect(fake.requests).toHaveLength(0);
    expect(s().stage).toBe("start");
  });

  test("a photo travels with its own turn only", async () => {
    const { fake, s, say } = setup();
    await act(() => s().attachPhoto(pngFile()));
    expect(s().photo?.data).toBe("DATA" + n);
    say("Which is cheaper?");
    expect(fake.requests[0].body.photo).toBe("DATA" + n);
    expect(s().photo).toBeNull();
    say("And the next one?");
    expect(fake.requests[1].body.photo).toBeUndefined();
  });

  test("a photo alone is a turn", async () => {
    const { fake, s } = setup();
    await act(() => s().attachPhoto(pngFile()));
    act(() => s().send());
    expect(fake.requests[0].body.messages).toEqual([{ role: "user", content: "" }]);
  });

  test("a send while a turn is working is ignored", () => {
    const { fake, s, say } = setup();
    fake.hold = true;
    say(HELMET_Q);
    expect(s().busy).toBe(true);
    say("A second question");
    expect(fake.requests).toHaveLength(1);
    expect(s().draft).toBe("A second question"); // kept, not lost
    act(() => s().pressPartners());
    act(() => s().pressCheckout());
    expect(fake.requests).toHaveLength(1);
  });

  test("a stream that closes without done fails its turn", async () => {
    const { s, say } = setup({}, () => [{ t: 0, event: { type: "step", label: "Searching" } }]);
    say(HELMET_Q);
    await act(async () => {});
    expect(s().conv.turns[0].status).toBe("error");
    expect(s().busy).toBe(false);
  });
});

describe("the pills", () => {
  test("Partners posts a pressed turn to /api/partners with the latest typed photo, once, on its question", async () => {
    const { fake, s, say } = setup();
    await act(() => s().attachPhoto(pngFile()));
    const data = s().photo!.data;
    say(HELMET_Q);
    act(() => s().pressPartners());
    const req = fake.requests[1];
    expect(req.endpoint).toBe("partners");
    expect(req.body.messages.at(-1)).toEqual({ role: "user", content: "", kind: "partners" });
    expect(req.body.messages[0]).toEqual({ role: "user", content: HELMET_Q, photo: data });
    expect("photo" in req.body).toBe(false); // the API searches with the question's photo (F77)
    expect(req.body.state).toBe("scripted-photo");
  });

  test("Partners opens the sheet when the latest report is still current", () => {
    const { fake, s, say } = setup();
    say(HELMET_Q);
    act(() => s().pressPartners());
    act(() => s().closeSheet());
    expect(s().conv.sheet.open).toBe(false);
    act(() => s().pressPartners());
    expect(fake.requests).toHaveLength(2);
    expect(s().conv.sheet).toEqual({ open: true, tab: "partners" });
  });

  test("Partners searches again after a new typed question", () => {
    const { fake, s, say } = setup();
    say(HELMET_Q);
    act(() => s().pressPartners());
    say("Anything cheaper?");
    act(() => s().pressPartners());
    expect(fake.requests.map((r) => r.endpoint)).toEqual(["chat", "partners", "chat", "partners"]);
  });

  test("Checkout posts a pressed checkout turn to /api/chat", () => {
    const { fake, s, say } = setup();
    say(HELMET_Q);
    act(() => s().pressCheckout());
    const req = fake.requests[1];
    expect(req.endpoint).toBe("chat");
    expect(req.body.messages.at(-1)).toEqual({ role: "user", content: "", kind: "checkout" });
    expect(req.body.photo).toBeUndefined();
    expect(s().conv.cart?.lines).toHaveLength(2);
  });

  test("Checkout opens the cart sheet while the cart is current", () => {
    const { fake, s, say } = setup();
    say(HELMET_Q);
    act(() => s().pressCheckout());
    act(() => s().closeSheet());
    act(() => s().pressCheckout());
    expect(fake.requests).toHaveLength(2);
    expect(s().conv.sheet).toEqual({ open: true, tab: "cart" });
  });
});

describe("retry and edit", () => {
  const failFirst = (code: string) => (req: TurnRequest, i: number): TimedEvent[] =>
    i === 0 ? pickScriptedStream({ messages: [{ role: "user", content: `!${code}` }] }) : pickScriptedStream(req.body);

  test("retry re-sends the failed turn's request unchanged", () => {
    const { fake, s, say } = setup({}, failFirst("rate_limited"));
    say(HELMET_Q);
    const turn = s().conv.turns[0];
    expect(turn.status).toBe("error");
    act(() => s().retry(turn.id));
    expect(fake.requests).toHaveLength(2);
    expect(fake.requests[1]).toEqual(fake.requests[0]);
    expect(s().conv.turns).toHaveLength(1);
    expect(s().conv.turns[0].status).toBe("done");
  });

  test("Checkout cut off after its state event: Retry carries the token from before it, matching the empty cart", async () => {
    // The checkout stream dies after `state` (the token signed with the full cart arrived), before `done`.
    const cutAfterState = (req: TurnRequest, i: number): TimedEvent[] => {
      const events = pickScriptedStream(req.body);
      return i === 1 ? events.slice(0, events.findIndex(({ event }) => event.type === "state") + 1) : events;
    };
    const { fake, s, say } = setup({}, cutAfterState);
    say(HELMET_Q);
    act(() => s().pressCheckout());
    await act(async () => {});
    const turn = s().conv.turns[1];
    expect(turn.status).toBe("error");
    expect([s().conv.cart, s().conv.sheet.open, s().conv.state]).toEqual([null, false, "scripted-helmet"]);
    act(() => s().retry(turn.id));
    // The API adds to an existing cart line, so a token signed with the full cart would make every line "2 ×".
    expect(fake.requests[2].body.state).toBe("scripted-helmet");
    expect(fake.requests[2]).toEqual(fake.requests[1]);
    expect(s().conv.cart?.lines.map((l) => l.quantity)).toEqual([1, 1]);
  });

  test("a stale end after a retry is ignored", async () => {
    const { fake, s, say } = setup();
    fake.hold = true;
    say(HELMET_Q);
    // the first attempt fails (an error event) but its stream stays open
    act(() => fake.held[0].onEvent({ type: "error", code: "network", message: "x" }));
    const id = s().conv.turns[0].id;
    expect(s().conv.turns[0].status).toBe("error");
    act(() => s().retry(id));
    expect(s().conv.turns[0].status).toBe("working");
    expect(fake.signals[0].aborted).toBe(true); // starting an attempt cuts off the last
    // the old stream now speaks and ends, late: neither may touch the new attempt
    await act(async () => {
      fake.release(0, "ended");
    });
    expect(s().conv.turns[0].status).toBe("working");
    expect(s().conv.turns[0].answer).toBe("");
    // the new attempt finishes normally
    await act(async () => {
      fake.release(1);
    });
    expect(s().conv.turns[0].status).toBe("done");
    expect(s().conv.turns[0].answer).toBe(HELMET_ANSWER);
  });

  test("edit removes the failed turn and puts its text back in the draft", () => {
    const { s, say } = setup({}, failFirst("too_long"));
    say(HELMET_Q);
    act(() => s().edit(s().conv.turns[0].id));
    expect(s().conv.turns).toHaveLength(0);
    expect(s().draft).toBe(HELMET_Q);
  });

  test("edit puts the photo back too, unless the photo was the problem", async () => {
    for (const [code, restored] of [["too_long", true], ["bad_photo", false], ["photo_too_large", false]] as const) {
      const { s, say } = setup({}, failFirst(code));
      await act(() => s().attachPhoto(pngFile()));
      const preview = s().photo!.preview;
      say("Is this good?");
      expect(s().photo).toBeNull();
      act(() => s().edit(s().conv.turns[0].id));
      expect(s().draft).toBe("Is this good?");
      expect(s().photo?.preview ?? null).toBe(restored ? preview : null);
      expect(vi.mocked(URL.revokeObjectURL).mock.calls.some(([u]) => u === preview)).toBe(!restored);
    }
  });
});

describe("photos in the composer", () => {
  test("a refused file sets a plain message and prepares nothing", async () => {
    const { s } = setup();
    await act(() => s().attachPhoto(pngFile("image/heic")));
    expect(s().photoError).toBe("Use a JPEG, PNG or WebP photo.");
    expect(fakePrepare).not.toHaveBeenCalled();
    expect(s().photo).toBeNull();
  });

  test("a PhotoError from prepare lands in photoError; a good photo clears it", async () => {
    const { s } = setup();
    fakePrepare.mockRejectedValueOnce(new PhotoError());
    await act(() => s().attachPhoto(pngFile()));
    expect(s().photoError).toBe("That file couldn’t be read as a photo.");
    await act(() => s().attachPhoto(pngFile()));
    expect(s().photoError).toBeNull();
    expect(s().photo).not.toBeNull();
  });

  test("preparing is true while a photo is being prepared, until it is ready or removed", async () => {
    const { s } = setup();
    let finish!: (photo: PreparedPhoto) => void;
    fakePrepare.mockImplementationOnce(() => new Promise<PreparedPhoto>((resolve) => (finish = resolve)));
    let pending!: Promise<void>;
    act(() => {
      pending = s().attachPhoto(pngFile());
    });
    expect(s().preparing).toBe(true);
    await act(async () => {
      finish({ preview: "blob:ready", data: "READY", width: 800, height: 600 });
      await pending;
    });
    expect(s().preparing).toBe(false);
    expect(s().photo?.preview).toBe("blob:ready");

    fakePrepare.mockImplementationOnce(() => new Promise<PreparedPhoto>(() => {}));
    act(() => void s().attachPhoto(pngFile()));
    expect(s().preparing).toBe(true);
    act(() => s().removePhoto());
    expect(s().preparing).toBe(false);
  });

  test("a replaced photo's preview is revoked; removing one revokes it too", async () => {
    const { s } = setup();
    await act(() => s().attachPhoto(pngFile()));
    const first = s().photo!.preview;
    await act(() => s().attachPhoto(pngFile()));
    expect(URL.revokeObjectURL).toHaveBeenCalledWith(first);
    const second = s().photo!.preview;
    act(() => s().removePhoto());
    expect(s().photo).toBeNull();
    expect(URL.revokeObjectURL).toHaveBeenCalledWith(second);
  });

  test("sendExample fetches the example's photo, prepares it and sends it with the text", async () => {
    const fetchMock = vi.fn(async (_url: string) => ({ ok: true, blob: async () => new Blob(["jpg"], { type: "image/jpeg" }) }));
    vi.stubGlobal("fetch", fetchMock);
    const { fake, s } = setup();
    await act(() => s().sendExample(EXAMPLES[0]));
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/examples\/horse\.jpg$/);
    expect(fake.requests[0].body.messages).toEqual([{ role: "user", content: "Do you carry this?" }]);
    expect(fake.requests[0].body.photo).toBe("DATA" + n);
    expect(s().stage).toBe("chat");
  });

  test("sendExample without a photo fetches nothing", async () => {
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    const { fake, s } = setup();
    await act(() => s().sendExample(EXAMPLES[1]));
    expect(fetchMock).not.toHaveBeenCalled();
    expect(fake.requests[0].body.messages[0].content).toBe("What’s a fair price for a Triple Eight Sweatsaver helmet?");
  });

  test("sendExample with a photo that will not load sends nothing and says so", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => ({ ok: false })));
    const { fake, s } = setup();
    await act(() => s().sendExample(EXAMPLES[0]));
    expect(fake.requests).toHaveLength(0);
    expect(s().photoError).toBe("That file couldn’t be read as a photo.");
  });
});

describe("the order and the reset", () => {
  const orderUpTo = (ctx: ReturnType<typeof setup>) => {
    ctx.say(HELMET_Q);
    act(() => ctx.s().pressCheckout());
  };

  test("Place order snapshots the cart: clearing, then the receipt after 680 ms", () => {
    vi.useFakeTimers();
    const ctx = setup();
    orderUpTo(ctx);
    const { s } = ctx;
    expect(s().conv.sheet).toEqual({ open: true, tab: "cart" });
    const cart = s().conv.cart!;
    act(() => s().placeOrder());
    expect(s().stage).toBe("clearing");
    expect(s().order?.number).toMatch(/^FLOW-[2-9A-HJKMNP-Z]{6}$/);
    expect(s().order?.subtotal).toBe(cart.subtotal);
    expect(s().order?.lines).toEqual(cart.lines);
    expect(s().conv.sheet.open).toBe(false);
    act(() => void vi.advanceTimersByTime(679));
    expect(s().stage).toBe("clearing");
    act(() => void vi.advanceTimersByTime(1));
    expect(s().stage).toBe("receipt");
  });

  test("Place order forgets every turn's record, so the next request carries none (F77)", () => {
    const withRecords = (req: TurnRequest, i: number): TimedEvent[] =>
      pickScriptedStream(req.body).map((e) => (e.event.type === "state" ? { ...e, event: { ...e.event, record: `REC${i}` } } : e));
    const ctx = setup({}, withRecords);
    orderUpTo(ctx);
    const { s, fake } = ctx;
    expect(s().conv.turns.map((t) => t.record)).toEqual(["REC0", "REC1"]);
    expect(fake.requests[1].body.messages[1]).toMatchObject({ role: "assistant", record: "REC0" });
    act(() => s().placeOrder());
    expect(s().conv.turns.every((t) => t.record === undefined)).toBe(true);
  });

  test("Place order needs cart lines, and is ignored while a turn is working", () => {
    const ctx = setup();
    ctx.say(HELMET_Q);
    act(() => ctx.s().placeOrder());
    expect(ctx.s().stage).toBe("chat");
    expect(ctx.s().order).toBeNull();
    act(() => ctx.s().pressCheckout());
    ctx.fake.hold = true;
    ctx.say("Make it two of the Zest one");
    expect(ctx.s().busy).toBe(true);
    act(() => ctx.s().placeOrder());
    expect(ctx.s().stage).toBe("chat");
  });

  test("Continue chatting starts a brand-new conversation", () => {
    vi.useFakeTimers();
    const ctx = setup();
    orderUpTo(ctx);
    const { s, fake } = ctx;
    act(() => s().placeOrder());
    act(() => void vi.advanceTimersByTime(680));
    act(() => s().setDraft("half typed"));
    act(() => s().continueChatting());
    expect(s().conv).toEqual(initialConversation);
    expect(s().draft).toBe("");
    expect(s().photo).toBeNull();
    expect(s().stage).toBe("returning");
    expect(s().order).not.toBeNull(); // the receipt is still fading
    act(() => void vi.advanceTimersByTime(700));
    expect(s().stage).toBe("start");
    expect(s().order).toBeNull();
    ctx.say("A new question");
    expect(fake.requests.at(-1)!.body).toEqual({ messages: [{ role: "user", content: "A new question" }] });
  });

  test("Continue chatting only works from the receipt", () => {
    const { s, say } = setup();
    say(HELMET_Q);
    act(() => s().continueChatting());
    expect(s().stage).toBe("chat");
    expect(s().conv.turns).toHaveLength(1);
  });

  test("restart aborts a running stream", () => {
    const { fake, s, say } = setup();
    fake.hold = true;
    say(HELMET_Q);
    act(() => s().restart());
    expect(fake.signals[0].aborted).toBe(true);
    expect(s().conv).toEqual(initialConversation);
    expect(s().stage).toBe("start");
    expect(s().busy).toBe(false);
  });

  test("restart revokes every photo preview and clears the composer", async () => {
    const { s, say } = setup();
    await act(() => s().attachPhoto(pngFile()));
    const sent = s().photo!.preview;
    say("With a photo");
    await act(() => s().attachPhoto(pngFile()));
    const draftPhoto = s().photo!.preview;
    act(() => s().restart());
    expect(URL.revokeObjectURL).toHaveBeenCalledWith(sent);
    expect(URL.revokeObjectURL).toHaveBeenCalledWith(draftPhoto);
    expect(s().photo).toBeNull();
    expect(s().draft).toBe("");
  });

  test("reduced motion skips clearing and returning", () => {
    vi.useFakeTimers();
    calm = true;
    const ctx = setup();
    orderUpTo(ctx);
    const { s } = ctx;
    act(() => s().placeOrder());
    expect(s().stage).toBe("receipt");
    act(() => s().continueChatting());
    expect(s().stage).toBe("start");
    expect(s().order).toBeNull();
  });

  test("late events from an aborted stream are ignored", async () => {
    const { fake, s, say } = setup();
    fake.hold = true;
    say(HELMET_Q);
    const oldId = s().conv.turns[0].id;
    act(() => s().restart());
    say("A fresh question"); // a new turn, running while the old stream is still open
    const newId = s().conv.turns[0].id;
    expect(newId).not.toBe(oldId); // ids are never reused across a reset
    const before = s().conv;
    await act(async () => {
      fake.release(0, "ended"); // every old event, then its end
    });
    expect(s().conv).toBe(before);
    expect(s().conv.turns[0].status).toBe("working");
    expect(s().conv.state).toBeNull();
  });

  test("late events from a stream that was running when the page restarted do not revive the thread", async () => {
    const { fake, s, say } = setup();
    fake.hold = true;
    say(HELMET_Q);
    act(() => s().restart());
    await act(async () => {
      fake.release(0);
    });
    expect(s().conv).toEqual(initialConversation);
  });

  test("unmounting aborts a running stream", () => {
    const { fake, hook, say } = setup();
    fake.hold = true;
    say(HELMET_Q);
    hook.unmount();
    expect(fake.signals[0].aborted).toBe(true);
  });

  test("unmounting clears pending timers", () => {
    vi.useFakeTimers();
    const ctx = setup();
    orderUpTo(ctx);
    act(() => ctx.s().placeOrder());
    ctx.hook.unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});

describe("calm", () => {
  afterEach(() => {
    setReducedMotion(false);
    document.documentElement.className = "";
  });

  test("isCalm follows the system setting and the rm and still classes", () => {
    expect(isCalm()).toBe(false);
    setReducedMotion(true);
    expect(isCalm()).toBe(true);
    setReducedMotion(false);
    for (const c of ["rm", "still"]) {
      document.documentElement.classList.add(c);
      expect(isCalm()).toBe(true);
      document.documentElement.classList.remove(c);
    }
    expect(isCalm()).toBe(false);
  });

  test("useCalm updates live", async () => {
    const { result } = renderHook(() => useCalm());
    expect(result.current).toBe(false);
    await act(async () => {
      document.documentElement.classList.add("rm");
    });
    expect(result.current).toBe(true);
    await act(async () => {
      document.documentElement.classList.remove("rm");
    });
    expect(result.current).toBe(false);
    // The system setting, both ways (the test helper notifies its listeners on every change).
    act(() => setReducedMotion(true));
    expect(result.current).toBe(true);
    act(() => setReducedMotion(false));
    expect(result.current).toBe(false);
  });
});
