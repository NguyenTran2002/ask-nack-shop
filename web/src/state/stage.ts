// The page's stage machine. `calm` (reduced motion) skips the clearing and returning passes.
export type Stage = "start" | "chat" | "clearing" | "receipt" | "returning";
export type StageEvent = "turnSent" | "placeOrder" | "takeoverDone" | "continue" | "returnDone" | "reset";

export const TAKEOVER_MS = 680;
export const RETURN_MS = 700;

export function nextStage(stage: Stage, ev: StageEvent, calm: boolean): Stage {
  if (ev === "reset") return "start";
  switch (stage) {
    case "start": return ev === "turnSent" ? "chat" : stage;
    case "chat": return ev === "placeOrder" ? (calm ? "receipt" : "clearing") : stage;
    case "clearing": return ev === "takeoverDone" ? "receipt" : stage;
    case "receipt": return ev === "continue" ? (calm ? "start" : "returning") : stage;
    case "returning": return ev === "returnDone" ? "start" : stage;
  }
}
