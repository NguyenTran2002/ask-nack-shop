// What the page does differently in dev, read from the URL: `?scene=<name>` starts on a fixed screen (`&steps=open`
// opens its steps). main.tsx imports this only when `import.meta.env.DEV`, so none of it (nor the scenes' fixtures) is
// built. (`?api=scripted` is demo/load.ts's, in any build.)
import type { Scene } from "../state/useSession";
import { sceneFromSearch } from "./scenes";

export function devBoot(search: string): { initial?: Scene } {
  return { initial: sceneFromSearch(search) ?? undefined };
}
