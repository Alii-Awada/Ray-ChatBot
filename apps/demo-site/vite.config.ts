import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Two builds share this config: the browser bundle (dist/) and, with --ssr, the renderer that
// scripts/prerender.mjs uses to write one static HTML file per page (see README.md).
export default defineConfig({
  plugins: [react()],
  build: { target: "es2022" },
  test: { environment: "jsdom" },
} as never);
