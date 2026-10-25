/// <reference types="vitest/config" />
import path from "node:path"

import tailwindcss from "@tailwindcss/vite"
import react from "@vitejs/plugin-react"
import { defineConfig } from "vite"

// In development (`npm run dev`), API calls go through Vite to a local
// `eyetek serve` (EYETEK_URL, default http://127.0.0.1:8080). The browser's
// Origin header is dropped on the way: the server refuses cross-origin
// requests, and through the proxy the page's origin is Vite's, not its own.
const target = process.env.EYETEK_URL ?? "http://127.0.0.1:8080"

export default defineConfig({
  plugins: [react(), tailwindcss()],
  resolve: {
    alias: { "@": path.resolve(import.meta.dirname, "src") },
  },
  server: {
    proxy: {
      "/api": {
        target,
        ws: true,
        changeOrigin: true,
        configure: (proxy) => {
          proxy.on("proxyReq", (req) => req.removeHeader("origin"))
          proxy.on("proxyReqWs", (req) => req.removeHeader("origin"))
        },
      },
    },
  },
  // The build goes straight into the eyetek package, which serves it
  build: {
    outDir: "../packages/eyetek/src/eyetek/webui",
    emptyOutDir: true,
    // Served from the local server, so one bundle is fine
    chunkSizeWarningLimit: 1024,
  },
  test: {
    environment: "node",
  },
})
