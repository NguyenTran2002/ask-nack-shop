// What the shopper reads when a turn fails. Server messages are shown only where the table says so.
import type { UiErrorCode } from "../api/types";

export type ErrorAction = "retry" | "edit" | "restart" | null;

const COPY: Partial<Record<UiErrorCode, { text: string | null; action: ErrorAction }>> = {
  rate_limited: { text: "Flow is resting for a bit; try again in a minute.", action: "retry" },
  budget_exhausted: { text: null, action: null },
  partner_limit: { text: null, action: "restart" },
  too_long: { text: "That message is too long for NACK. Try a shorter one.", action: "edit" },
  bad_photo: { text: "NACK couldn’t read that photo. Try a JPEG, PNG or WebP.", action: "edit" },
  photo_too_large: { text: "That photo is too large. Try a smaller one.", action: "edit" },
  bad_state: { text: "This conversation got out of step. Start a new one to keep going.", action: "restart" },
  unavailable: { text: "Partner search isn’t available right now. NACK can still help with what Flow carries.", action: "retry" },
  bad_request: { text: "NACK couldn’t read that request. Try sending it again.", action: "retry" },
  network: { text: "Flow can’t reach NACK right now. Try again in a moment.", action: "retry" },
};
const INTERNAL = { text: "Something went wrong while answering. Try again.", action: "retry" as ErrorAction };

export function errorCopy(code: UiErrorCode, serverMessage: string): { text: string; action: ErrorAction } {
  const row = Object.hasOwn(COPY, code) ? COPY[code]! : INTERNAL;
  return { text: row.text ?? serverMessage, action: row.action };
}

/** When a server message that should be shown is blank. */
const FALLBACK = "Something went wrong while answering.";

/** The words a failed turn's note shows, and the page says aloud: the copy above, never blank. */
export function errorWords(code: UiErrorCode, serverMessage: string): string {
  return errorCopy(code, serverMessage).text.trim() || FALLBACK;
}
