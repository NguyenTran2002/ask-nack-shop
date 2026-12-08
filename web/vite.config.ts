import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// `make web-dev`: the dev server proxies /api to the local API, so VITE_API_URL can stay empty.
// Relative asset URLs: the same build serves at any path prefix.
export default defineConfig({
  base: "./",
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://localhost:8000" } },
  test: { environment: "jsdom", setupFiles: ["src/test/setup.ts"], include: ["src/**/*.test.{ts,tsx}"] },
});
