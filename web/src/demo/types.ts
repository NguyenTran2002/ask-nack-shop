// The shapes of recorded and scripted conversations (the Demo menu's replays).
import type { TimedEvent } from "../api/player";
import type { MessageKind } from "../api/types";

export interface RecordedRequest {
  kind: MessageKind;
  text: string;
  photo?: string; // public path, e.g. "examples/cubby.jpg"
  events: TimedEvent[];
}
export interface Recording { id: string; title: string; requests: RecordedRequest[] }
export interface RecordingsFile { recorded_on: string | null; recordings: Recording[] }
