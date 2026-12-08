import { expect, test } from "vitest";
import { RETURN_MS, TAKEOVER_MS, nextStage, type Stage, type StageEvent } from "./stage";

test("the timings are the look spec's", () => {
  expect(TAKEOVER_MS).toBe(680);
  expect(RETURN_MS).toBe(700);
});

test.each<[Stage, StageEvent, boolean, Stage]>([
  ["start", "turnSent", false, "chat"], ["chat", "placeOrder", false, "clearing"],
  ["chat", "placeOrder", true, "receipt"], ["clearing", "takeoverDone", false, "receipt"],
  ["receipt", "continue", false, "returning"], ["receipt", "continue", true, "start"],
  ["returning", "returnDone", false, "start"], ["chat", "reset", false, "start"],
  ["receipt", "turnSent", false, "receipt"], ["start", "placeOrder", false, "start"],
  ["chat", "turnSent", false, "chat"], ["clearing", "reset", false, "start"],
  ["receipt", "reset", false, "start"], ["returning", "reset", true, "start"],
  ["clearing", "turnSent", false, "clearing"], ["chat", "takeoverDone", false, "chat"],
])("nextStage(%s, %s, calm=%s) = %s", (s, e, calm, want) => expect(nextStage(s, e, calm)).toBe(want));
