// What the page does differently in dev, read from the URL: `?scene=<name>` starts on a fixed screen
// (`&steps=open` opens its steps) and `?api=scripted` plays scripted turns instead of calling the API.
// main.tsx imports this only when `import.meta.env.DEV`, so none of it (nor the fixtures) is built.
import type { Transport } from "../api/client";
import { makeScriptedTransport } from "../demo/scripted";
import type { Scene } from "../state/useSession";
import { sceneFromSearch } from "./scenes";

export function devBoot(search: string): { initial?: Scene; transport?: Transport } {
  return {
    initial: sceneFromSearch(search) ?? undefined,
    transport: new URLSearchParams(search).get("api") === "scripted" ? makeScriptedTransport() : undefined,
  };
}
