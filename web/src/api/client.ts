// The SSE-over-POST client. The API streams `data: <json>` frames (the JSON carries `type`);
// fetch + a stream reader is used because EventSource cannot POST.
import type { ApiEvent, ChatRequest } from "./types";

export const API_URL: string = import.meta.env.VITE_API_URL ?? "";

export type Endpoint = "chat" | "partners";
export interface TurnRequest { endpoint: Endpoint; body: ChatRequest }
/** "aborted": the caller's signal fired; the turn ended quietly, with no event. */
export type StreamOutcome = "ended" | "aborted";
/** One way to run a turn: the live API, or a scripted player. Events arrive on `onEvent`. */
export type Transport = (req: TurnRequest, onEvent: (e: ApiEvent) => void, signal: AbortSignal) => Promise<StreamOutcome>;

/**
 * Parse every complete frame in `buffer`; `rest` is the unfinished tail to prepend to the next
 * chunk. Only `data:` lines count (`event:`, `id:`, `retry:` and `:` comments are ignored); a
 * frame whose JSON does not parse is skipped.
 */
export function parseSse(buffer: string): { events: ApiEvent[]; rest: string } {
  // A trailing lone CR may be the first half of a CRLF split across chunks: hold it back.
  const tail = buffer.endsWith("\r") ? "\r" : "";
  let text = buffer.slice(0, buffer.length - tail.length).replace(/\r\n?/g, "\n");
  const events: ApiEvent[] = [];
  let end: number;
  while ((end = text.indexOf("\n\n")) >= 0) {
    const frame = text.slice(0, end);
    text = text.slice(end + 2);
    const data = frame
      .split("\n")
      .filter((line) => line.startsWith("data:"))
      .map((line) => line.slice(5).replace(/^ /, ""))
      .join("\n");
    if (!data) continue;
    try {
      events.push(JSON.parse(data) as ApiEvent);
    } catch {
      // a broken frame is skipped, not fatal
    }
  }
  return { events, rest: text + tail };
}

/** The error event for a response that was not an SSE body (a 200 included: a proxy or SPA page). */
export function errorFromStatus(status: number): ApiEvent {
  const code = status === 413 ? "too_long" : status === 429 ? "rate_limited" : status === 400 ? "bad_request" : "network";
  return { type: "error", code, message: `HTTP ${status}` };
}

const isAbort = (e: unknown) => e instanceof DOMException ? e.name === "AbortError" : (e as { name?: string })?.name === "AbortError";

/**
 * POST the turn and call `onEvent` for every server-sent event, in order. Network failures and
 * aborts are reported as a quiet outcome or one `network` error event, never thrown; an exception
 * thrown by `onEvent` itself is the caller's bug and propagates (the stream is cancelled first).
 */
export async function streamTurn(
  req: TurnRequest,
  onEvent: (e: ApiEvent) => void,
  signal: AbortSignal,
  opts: { fetch?: typeof fetch; apiUrl?: string } = {},
): Promise<StreamOutcome> {
  const doFetch = opts.fetch ?? fetch;
  const apiUrl = opts.apiUrl ?? API_URL;
  const failed = (e: unknown): StreamOutcome => {
    if (signal.aborted || isAbort(e)) return "aborted";
    onEvent({ type: "error", code: "network", message: e instanceof Error ? e.message : "network error" });
    return "ended";
  };
  let r: Response;
  try {
    r = await doFetch(`${apiUrl}/api/${req.endpoint}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(req.body),
      signal,
    });
  } catch (e) {
    return failed(e);
  }
  if (!r.body || !(r.headers.get("content-type") ?? "").startsWith("text/event-stream")) {
    onEvent(errorFromStatus(r.status));
    return "ended";
  }
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  try {
    let buffer = "";
    for (;;) {
      let chunk: ReadableStreamReadResult<string>;
      try {
        chunk = await reader.read();
      } catch (e) {
        return failed(e);
      }
      if (chunk.done) break;
      const parsed = parseSse(buffer + chunk.value);
      buffer = parsed.rest;
      for (const e of parsed.events) onEvent(e);
    }
    for (const e of parseSse(buffer + "\n\n").events) onEvent(e);
    return "ended";
  } finally {
    reader.cancel().catch(() => {}); // a no-op after a clean end; frees the connection when onEvent threw
  }
}

export const liveTransport: Transport = (req, onEvent, signal) => streamTurn(req, onEvent, signal);
