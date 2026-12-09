// The Demo menu's content. RECORDINGS are real conversations recorded from the API by web/scripts/record_demos.py
// (recordings.json): the only ones a production build lists, and part of the main bundle. The scripted tour is not
// imported here: it comes with the scripted chunk (load.ts, `scriptedTour`), in dev and with `?api=scripted`, so the main
// bundle carries no fixtures. PHOTOS_TO_TRY are the spare example photos for a live demo (the plan's ruling R3).
import file from "./recordings.json";
import type { Recording, RecordingsFile } from "./types";

const data = file as RecordingsFile;

export const RECORDED_ON: string | null = data.recorded_on;
export const RECORDINGS: Recording[] = data.recordings;

/** A scripted recording (fixture data, not live NACK): its id starts "scripted-", as its state tokens do. */
export const isScripted = (rec: Recording): boolean => rec.id.startsWith("scripted-");

/** How long a recording plays, in seconds: the sum of each request's last event time. */
export function duration(rec: Recording): number {
  return rec.requests.reduce((ms, r) => ms + (r.events.at(-1)?.t ?? 0), 0) / 1000;
}

/** Seconds as m:ss, rounded to the second (72 → "1:12"). */
export function formatDuration(seconds: number): string {
  const s = Math.round(seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export interface PhotoToTry { label: string; photo: string } // photo: a public path relative to the page

/** web/public/examples, described as web/scripts/example_photos.json describes them. */
export const PHOTOS_TO_TRY: PhotoToTry[] = [
  { label: "A used skate helmet", photo: "examples/helmet.jpg" },
  { label: "Four toy dinosaurs", photo: "examples/dinosaurs.jpg" },
];
