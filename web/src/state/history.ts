// The stateless API takes the whole history on every request: build it from the finished turns.
import type { TurnRequest } from "../api/client";
import type { ChatMessage } from "../api/types";
import type { Conversation, Turn } from "./conversation";

export const MAX_HISTORY = 20;
export const MAX_HISTORY_CHARS = 40_000;
export const MAX_CITATIONS = 20;

function userMessage(turn: Turn): ChatMessage {
  return turn.kind === "text" ? { role: "user", content: turn.text } : { role: "user", content: "", kind: turn.kind };
}

/** Each finished turn as its user message and the assistant's answer; failed and unfinished turns are left out. */
export function toMessages(turns: Turn[]): ChatMessage[] {
  return turns.flatMap((turn): ChatMessage[] => {
    if (turn.status !== "done") return [];
    const assistant: ChatMessage = { role: "assistant", content: turn.answer };
    if (turn.citations.length) assistant.citations = turn.citations.slice(0, MAX_CITATIONS);
    return [userMessage(turn), assistant];
  });
}

/** Drop the oldest messages (whole pairs: the front is always a user message) until both limits hold; the last message always stays. */
export function trimHistory(messages: ChatMessage[], maxMessages = MAX_HISTORY, maxChars = MAX_HISTORY_CHARS): ChatMessage[] {
  const last = messages.length - 1;
  let start = 0;
  let chars = messages.reduce((n, m) => n + m.content.length, 0);
  while (start < last && (messages.length - start > maxMessages || chars > maxChars)) {
    chars -= messages[start++].content.length;
    while (start < last && messages[start].role !== "user") chars -= messages[start++].content.length;
  }
  return messages.slice(start);
}

/** The request for one turn: the finished turns before it, then its own user message. */
export function buildRequest(conv: Conversation, turnId: string): TurnRequest {
  const index = conv.turns.findIndex((t) => t.id === turnId);
  const turn = conv.turns[index];
  const messages = trimHistory([...toMessages(conv.turns.slice(0, index)), userMessage(turn)]);
  return {
    endpoint: turn.kind === "partners" ? "partners" : "chat",
    body: { messages, ...(conv.state ? { state: conv.state } : {}), ...(turn.photo ? { photo: turn.photo.data } : {}) },
  };
}
