import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import App from "./App";

// Dev only: `?still=1` stops all motion (screenshots), `?rm=1` forces reduced motion, and dev/boot.ts
// reads `?scene=` and `?api=scripted`. The dynamic import keeps the fixtures out of the production build.
async function boot() {
  let dev = {};
  if (import.meta.env.DEV) {
    const params = new URLSearchParams(window.location.search);
    if (params.get("still") === "1") document.documentElement.classList.add("still");
    if (params.get("rm") === "1") document.documentElement.classList.add("rm");
    dev = (await import("./dev/boot")).devBoot(window.location.search);
  }
  createRoot(document.getElementById("root")!).render(
    <StrictMode>
      <App {...dev} />
    </StrictMode>,
  );
}

void boot();
