import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Two builds share this config: the browser bundle (dist/) and, with --ssr, the renderer that
// scripts/prerender.mjs uses to write one static HTML file per page (see README.md).
export default defineConfig({
  plugins: [react()],
  build: { target: "es2022" },
  // `npm run dev`: the page loads /widget/widget.js and calls /v1/ on its own origin (index.html),
  // so forward them to the running stack, as nginx does in Docker.
  server: {
    proxy: { "/widget": "http://localhost:8080", "/v1": "http://localhost:8080" },
  },
  test: { environment: "jsdom" },
} as never);
