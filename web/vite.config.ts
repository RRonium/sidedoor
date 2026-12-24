import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the API runs on :8000 and Vite proxies /api to it, so the browser sees one
// origin. In production FastAPI serves web/dist itself.
export default defineConfig({
  plugins: [react()],
  envDir: "..", // the one .env at the repo root; only names starting with VITE_ reach the browser
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: true } },
  },
  build: { outDir: "dist", sourcemap: false, chunkSizeWarningLimit: 900 },
});
