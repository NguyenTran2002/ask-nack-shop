import { describe, expect, test } from "vitest";
import type { UiErrorCode } from "../api/types";
import { errorCopy, type ErrorAction } from "./errors";

const TABLE: [UiErrorCode, string, ErrorAction][] = [
  ["rate_limited", "Flow is resting for a bit; try again in a minute.", "retry"],
  ["budget_exhausted", "Server text", null],
  ["partner_limit", "Server text", "restart"],
  ["too_long", "That message is too long for NACK. Try a shorter one.", "edit"],
  ["bad_photo", "NACK couldn’t read that photo. Try a JPEG, PNG or WebP.", "edit"],
  ["photo_too_large", "That photo is too large. Try a smaller one.", "edit"],
  ["bad_state", "This conversation got out of step. Start a new one to keep going.", "restart"],
  ["unavailable", "Partner search isn’t available right now. NACK can still help with what Flow carries.", "retry"],
  ["bad_request", "NACK couldn’t read that request. Try sending it again.", "retry"],
  ["internal", "Something went wrong while answering. Try again.", "retry"],
  ["network", "Flow can’t reach NACK right now. Try again in a moment.", "retry"],
];

describe("errorCopy", () => {
  test.each(TABLE)("errorCopy(%s)", (code, text, action) => {
    expect(errorCopy(code, "Server text")).toEqual({ text, action });
  });
  test("inherited object keys read as internal, not as copy rows", () => {
    for (const key of ["constructor", "toString", "__proto__", "hasOwnProperty"]) {
      expect(errorCopy(key as UiErrorCode, "x")).toEqual({ text: "Something went wrong while answering. Try again.", action: "retry" });
    }
  });
  test("an unknown code reads as internal", () => {
    expect(errorCopy("nope" as UiErrorCode, "x")).toEqual({ text: "Something went wrong while answering. Try again.", action: "retry" });
  });
});
