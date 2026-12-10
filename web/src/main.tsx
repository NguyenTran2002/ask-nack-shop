import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
// The base sheets, before App, so every component's own sheet comes after them.
import "./styles/fonts.css";
import "./styles/tokens.css";
import "./styles/base.css";
import "./styles/paper.css";
import "./styles/motion.css";
import App from "./App";
import { RECORDINGS } from "./demo";
import { scriptedDetails, scriptedTour, scriptedTransport } from "./demo/load";
import type { DetailTarget } from "./state/detail";
import type { Scene } from "./state/useSession";

// In any build, `?api=scripted` plays scripted turns instead of calling the API (demo/load.ts: a chunk of its own,
// fetched only then), lists the scripted tour in the Demo menu, as dev always does, and opens the scripted products'
// details offline. Dev only: `?still=1` stops all motion (screenshots), `?rm=1` forces reduced motion, and dev/boot.ts
// reads `?scene=` and `&detail=`; that dynamic import keeps the scenes out of the production build.
async function boot() {
  const search = window.location.search;
  let initial: Scene | undefined;
  let detail: DetailTarget | undefined;
  if (import.meta.env.DEV) {
    const params = new URLSearchParams(search);
    if (params.get("still") === "1") document.documentElement.classList.add("still");
    if (params.get("rm") === "1") document.documentElement.classList.add("rm");
    ({ initial, detail } = (await import("./dev/boot")).devBoot(search));
  }
  const [transport, tour, details] = await Promise.all([scriptedTransport(search), scriptedTour(search), scriptedDetails(search)]);
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App
        initial={initial}
        transport={transport}
        scripted={transport !== undefined}
        recordings={tour ? [...RECORDINGS, tour] : RECORDINGS}
        details={details}
        detail={detail}
      />
    </StrictMode>,
  );
}

void boot();
