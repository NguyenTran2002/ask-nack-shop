// `?api=scripted` plays the scripted turns (scripted.ts) instead of calling the API, in a production build as in dev
// (the lead's decision in the final fix wave; Task 5 had kept it dev-only). The scripted module comes in through a
// dynamic import that runs only with the parameter, so Vite builds it as a chunk of its own: a normal load never
// requests it, and the main bundle carries no fixtures. While it plays, the page wears the "Scripted demo" stamp
// (DemoStamp), so a scripted turn is never taken for live NACK.
import type { Transport } from "../api/client";

export const wantsScripted = (search: string): boolean => new URLSearchParams(search).get("api") === "scripted";

/** The scripted transport when the page's query asks for it, else undefined (the live API). */
export async function scriptedTransport(search: string): Promise<Transport | undefined> {
  if (!wantsScripted(search)) return undefined;
  const { makeScriptedTransport } = await import("./scripted");
  return makeScriptedTransport();
}
