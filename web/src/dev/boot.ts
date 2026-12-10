// What the page does differently in dev, read from the URL: `?scene=<name>` starts on a fixed screen (`&steps=open`
// opens its steps), and `&detail=` opens the product detail view on it (scenes.ts, `detailFromSearch`). main.tsx imports
// this only when `import.meta.env.DEV`, so none of it (nor the scenes' fixtures) is built. (`?api=scripted` is
// demo/load.ts's, in any build.)
import type { DetailTarget } from "../state/detail";
import type { Scene } from "../state/useSession";
import { detailFromSearch, sceneFromSearch } from "./scenes";

export function devBoot(search: string): { initial?: Scene; detail?: DetailTarget } {
  const initial = sceneFromSearch(search);
  return { initial: initial ?? undefined, detail: detailFromSearch(search, initial) ?? undefined };
}
