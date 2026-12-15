import { defineConfig } from "vite";

// Builds a single self-contained IIFE: dist/widget.js (served from the CDN as /v1/widget.js).
export default defineConfig({
  esbuild: { jsx: "automatic", jsxImportSource: "preact" },
  build: {
    target: "es2020",
    lib: { entry: "src/index.tsx", name: "ChatbotWidget", formats: ["iife"], fileName: () => "widget.js" },
    minify: "esbuild",
  },
  test: { environment: "node" },
} as never);
