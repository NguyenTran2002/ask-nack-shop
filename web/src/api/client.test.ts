import { describe, expect, test, vi } from "vitest";
import { errorFromStatus, parseSse, streamTurn } from "./client";
import type { ApiEvent, ChatRequest } from "./types";

const enc = new TextEncoder();
const frame = (e: ApiEvent) => `event: ${e.type}\ndata: ${JSON.stringify(e)}\n\n`;
const sse = (...events: ApiEvent[]) => events.map(frame).join("");

/** A Response whose body yields `body` cut at odd byte offsets (7, then 13, then 7, ...). */
function respond(body: string, status = 200, type = "text/event-stream"): Response {
  const bytes = enc.encode(body);
  const cuts = [7, 13];
  let at = 0;
  let n = 0;
  const stream = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (at >= bytes.length) return controller.close();
      const size = cuts[n++ % cuts.length];
      controller.enqueue(bytes.slice(at, at + size));
      at += size;
    },
  });
  return new Response(stream, { status, headers: { "content-type": type } });
}

const body: ChatRequest = { messages: [{ role: "user", content: "a red teapot" }] };
const API = "http://api.test";

async function collect(fetchImpl: typeof fetch, endpoint: "chat" | "partners" = "chat", signal = new AbortController().signal) {
  const events: ApiEvent[] = [];
  const outcome = await streamTurn({ endpoint, body }, (e) => events.push(e), signal, { fetch: fetchImpl, apiUrl: API });
  return { events, outcome };
}

describe("parseSse", () => {
  test("reads frames split across chunks", () => {
    const a = parseSse('event: step\ndata: {"type":"step","label":"Sear');
    expect(a.events).toEqual([]);
    const b = parseSse(a.rest + 'ching"}\n\n');
    expect(b.events).toEqual([{ type: "step", label: "Searching" }]);
    expect(b.rest).toBe("");
  });

  test("joins multi-line data, accepts CRLF and skips comments and bad JSON", () => {
    const r = parseSse(
      ': ping\n\n' +
        'data: {nope\n\n' +
        'data: {"type":\r\ndata: "text","delta":"a"}\r\n\r\n',
    );
    expect(r.events).toEqual([{ type: "text", delta: "a" }]);
    expect(r.rest).toBe("");
  });

  test("ignores event, id and retry lines", () => {
    const r = parseSse('id: 4\nretry: 100\nevent: text\ndata: {"type":"text","delta":"x"}\n\n');
    expect(r.events).toEqual([{ type: "text", delta: "x" }]);
  });
});

describe("errorFromStatus", () => {
  test("maps statuses to UI error codes", () => {
    expect(errorFromStatus(413)).toEqual({ type: "error", code: "too_long", message: "HTTP 413" });
    expect(errorFromStatus(429)).toEqual({ type: "error", code: "rate_limited", message: "HTTP 429" });
    expect(errorFromStatus(400)).toEqual({ type: "error", code: "bad_request", message: "HTTP 400" });
    expect(errorFromStatus(502)).toEqual({ type: "error", code: "network", message: "HTTP 502" });
    expect(errorFromStatus(200)).toEqual({ type: "error", code: "network", message: "HTTP 200" });
  });
});

describe("streamTurn", () => {
  test("posts the body as JSON to /api/chat and delivers every event in order", async () => {
    const fetchImpl = vi.fn(async () =>
      respond(
        sse(
          { type: "step", label: "Searching" },
          { type: "text", delta: "Héllo ☕" },
          { type: "state", state: "opaque" },
          { type: "done", cost_usd: 0.01 },
        ),
      ),
    );
    const { events, outcome } = await collect(fetchImpl as unknown as typeof fetch);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    const [url, init] = fetchImpl.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe(`${API}/api/chat`);
    expect(init.method).toBe("POST");
    expect((init.headers as Record<string, string>)["content-type"]).toBe("application/json");
    expect(JSON.parse(init.body as string)).toEqual(body);
    expect(events.map((e) => e.type)).toEqual(["step", "text", "state", "done"]);
    expect(events[1]).toEqual({ type: "text", delta: "Héllo ☕" });
    expect(outcome).toBe("ended");
  });

  test("a partners request goes to /api/partners", async () => {
    const fetchImpl = vi.fn(async () => respond(sse({ type: "done", cost_usd: 0 })));
    await collect(fetchImpl as unknown as typeof fetch, "partners");
    expect((fetchImpl.mock.calls[0] as unknown as [string])[0]).toBe(`${API}/api/partners`);
  });

  test("an admission refusal is read from its SSE body whatever the status", async () => {
    const refusal: ApiEvent = { type: "error", message: "Slow down", code: "rate_limited" };
    const fetchImpl = vi.fn(async () => respond(sse(refusal), 429));
    const { events, outcome } = await collect(fetchImpl as unknown as typeof fetch);
    expect(events).toEqual([refusal]);
    expect(outcome).toBe("ended");
  });

  test("a non-SSE error body becomes an error event from the status", async () => {
    const cases: [number, string, string][] = [
      [502, "text/html", "network"],
      [429, "text/plain", "rate_limited"],
      [413, "application/json", "too_long"],
      [200, "text/html", "network"],
    ];
    for (const [status, type, code] of cases) {
      const fetchImpl = vi.fn(async () => respond("<html>nope</html>", status, type));
      const { events, outcome } = await collect(fetchImpl as unknown as typeof fetch);
      expect(events).toEqual([{ type: "error", code, message: `HTTP ${status}` }]);
      expect(outcome).toBe("ended");
    }
  });

  test("a failed fetch becomes a network error event", async () => {
    const fetchImpl = vi.fn(async () => {
      throw new TypeError("Failed to fetch");
    });
    const { events, outcome } = await collect(fetchImpl as unknown as typeof fetch);
    expect(events).toHaveLength(1);
    expect(events[0]).toMatchObject({ type: "error", code: "network" });
    expect(outcome).toBe("ended");
  });

  test("a failure while reading the body becomes a network error event", async () => {
    const stream = new ReadableStream<Uint8Array>({
      start(c) {
        c.enqueue(enc.encode(frame({ type: "step", label: "a" })));
      },
      pull() {
        throw new TypeError("connection reset");
      },
    });
    const fetchImpl = vi.fn(async () => new Response(stream, { headers: { "content-type": "text/event-stream" } }));
    const { events } = await collect(fetchImpl as unknown as typeof fetch);
    expect(events.map((e) => (e.type === "error" ? e.code : e.type))).toEqual(["step", "network"]);
  });

  test("aborting ends quietly with no event", async () => {
    const ac = new AbortController();
    const fetchImpl = vi.fn(async (_url: string, init: RequestInit) => {
      return new Promise<Response>((_, reject) => {
        init.signal?.addEventListener("abort", () => reject(new DOMException("aborted", "AbortError")));
      });
    });
    const onEvent = vi.fn();
    const p = streamTurn({ endpoint: "chat", body }, onEvent, ac.signal, { fetch: fetchImpl as unknown as typeof fetch, apiUrl: API });
    ac.abort();
    expect(await p).toBe("aborted");
    expect(onEvent).not.toHaveBeenCalled();
  });
});
