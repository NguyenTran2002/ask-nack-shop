// `?api=scripted` plays the scripted turns (scripted.ts) instead of calling the API, in a production build as in dev
// (the lead's decision in the final fix wave; Task 5 had kept it dev-only). The scripted module comes in through a
// dynamic import that runs only with the parameter, so Vite builds it as a chunk of its own: a normal load never
// requests it, and the main bundle carries no fixtures. While it plays, the page wears the "Scripted demo" stamp
// (DemoStamp), so a scripted turn is never taken for live NACK.
// The same chunk carries the scripted tour for the Demo menu: listed with `?api=scripted` in any build, and always in dev
// (a replay plays its own recorded events, so it needs no API), never in a plain production load.
import type { Transport } from "../api/client";
import { withDetails, type DetailSource } from "../api/detail";
import type { Recording } from "./types";

export const wantsScripted = (search: string): boolean => new URLSearchParams(search).get("api") === "scripted";

/** The scripted transport when the page's query asks for it, else undefined (the live API). */
export async function scriptedTransport(search: string): Promise<Transport | undefined> {
  if (!wantsScripted(search)) return undefined;
  const { makeScriptedTransport } = await import("./scripted");
  return makeScriptedTransport();
}

/** The scripted tour for the Demo menu, with `?api=scripted` or in dev; else undefined (and the chunk is not fetched). */
export async function scriptedTour(search: string, dev: boolean = import.meta.env.DEV): Promise<Recording | undefined> {
  if (!wantsScripted(search) && !dev) return undefined;
  const { SCRIPTED_TOUR } = await import("./scripted");
  return SCRIPTED_TOUR;
}

/** Where the product detail view reads a store product when the scripted demo can play (`?api=scripted`, or dev): the
 *  scripted products' own details first, offline, then the live API; else undefined (the live API alone). */
export async function scriptedDetails(search: string, dev: boolean = import.meta.env.DEV): Promise<DetailSource | undefined> {
  if (!wantsScripted(search) && !dev) return undefined;
  const { SCRIPTED_DETAILS } = await import("./scripted");
  return withDetails(SCRIPTED_DETAILS);
}
