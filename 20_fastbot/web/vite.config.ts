/// <reference types="vitest" />
import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { fileURLToPath } from "node:url";

// The build lands inside the Python package, so `python -m deltabot.fastbot dashboard` serves it with no Node
// at runtime. `npm run dev` proxies the read-only API to a running dashboard (default 127.0.0.1:8765).
const outDir = fileURLToPath(new URL("../src/deltabot/fastbot/static", import.meta.url));
const api = process.env.FASTBOT_API ?? "http://127.0.0.1:8765";

export default defineConfig({
  plugins: [react()],
  base: "/",
  build: {
    outDir,
    emptyOutDir: true,
    target: "es2022",
    assetsInlineLimit: 0, // CSP: fonts and images must be same-origin files, never data: URIs
    modulePreload: { polyfill: false },
    sourcemap: false,
    chunkSizeWarningLimit: 700,
    rollupOptions: {
      output: {
        manualChunks: { react: ["react", "react-dom"], charts: ["lightweight-charts"] },
      },
    },
  },
  server: {
    port: 5173,
    strictPort: true,
    proxy: { "/api": { target: api, changeOrigin: true } },
  },
  test: {
    environment: "jsdom",
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
