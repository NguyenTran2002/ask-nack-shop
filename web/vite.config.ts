import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// `make web-dev`: the dev server (and `vite preview`) proxies /api to the local API, so VITE_API_URL can stay empty.
// API_PORT moves it off 8000 when another program holds that port (`make api API_PORT=8010` with `make web-dev API_PORT=8010`).
// Relative asset URLs: the same build serves at any path prefix.
export default defineConfig({
  base: "./",
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": `http://localhost:${process.env.API_PORT || "8000"}` } },
  test: { environment: "jsdom", setupFiles: ["src/test/setup.ts"], include: ["src/**/*.test.{ts,tsx}"] },
});
